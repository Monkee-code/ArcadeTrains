"""Console games: each emulator is told about your train controller just before its game starts.

Three ways, whichever the emulator understands:
  straight      the emulator reads the controller itself (ZUIKI and Generic in DuckStation and PCSX2, and so on)
  keys          the launcher taps a key for each notch (DuckStation with any other controller, PCSX2's Train Mascon)
  network pad   the launcher sends the Nintendo 64 controller's button patterns to RetroArch, as its Network RetroPad
The last two only work while the launcher runs, which it does until the game ends.

The numbers behind this: PCSX2's pcsx2/USB/usb-pad/usb-train.cpp (notch limits, the Train Mascon's handle count),
DuckStation's src/core/ddgo_controller.cpp, RetroArch's input_driver (struct remote_message), and the SDL mappings of
github.com/MarcRiera/ddgo-pnp-controller for the Nintendo 64 pattern.
"""
from __future__ import annotations

import ctypes
import socket
import struct
from pathlib import Path

import mascon
from mascon import EMERGENCY, Controller, Reading

# ---------------------------------------------------------------------------
# Files


def set_ini(path: Path, section: str, values: dict) -> None:
    """Set keys of one [section] ("" is the top of a file without sections); a list writes the key once per value."""
    text = path.read_text(encoding="utf-8-sig", errors="replace") if path.is_file() else ""
    lines = text.splitlines()
    if section:
        head = f"[{section}]".lower()
        start = next((i for i, l in enumerate(lines) if l.strip().lower() == head), None)
        if start is None:
            lines += ([""] if lines else []) + [f"[{section}]"]
            start = len(lines) - 1
    else:
        start = -1
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    names = {k.lower() for k in values}
    body = [l for l in lines[start + 1:end] if l.split("=", 1)[0].strip().lower() not in names]
    while body and not body[-1].strip():
        body.pop()
    for k, v in values.items():
        body += [f"{k} = {x}" for x in (v if isinstance(v, (list, tuple)) else [v])]
    new = "\n".join(lines[:start + 1] + body + ([""] if end < len(lines) else []) + lines[end:]) + "\n"
    if new != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new, encoding="utf-8", newline="\n")


def plain_joystick_env(controllers: list) -> dict:
    """Keeps the emulators' SDL from treating a train controller as a gamepad, and from reading it another way than the
    launcher does, so axes and buttons keep their numbers."""
    ids = dict.fromkeys(mascon.ids_of(c.guid)[:2] for c in controllers if c.is_train)
    env = {"SDL_JOYSTICK_HIDAPI_SWITCH": "0", "SDL_JOYSTICK_WGI": "0", "SDL_JOYSTICK_GAMEINPUT": "0",
           "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS": "1"}
    if ids:
        env["SDL_GAMECONTROLLER_IGNORE_DEVICES"] = ",".join(f"0x{v:04x}/0x{p:04x}" for v, p in ids)
    return env


# ---------------------------------------------------------------------------
# Keys: scan codes, as a real keyboard sends them (0x100: the extended ones)

SCAN = {**{c: s for c, s in zip("1234567890", range(0x02, 0x0C))}, **{c: 0x10 + i for i, c in enumerate("QWERTYUIOP")},
        **{c: 0x1E + i for i, c in enumerate("ASDFGHJKL")}, **{c: 0x2C + i for i, c in enumerate("ZXCVBNM")}}


def send_key(scan: int, down: bool) -> None:
    u = ctypes.windll.user32
    u.keybd_event(u.MapVirtualKeyW(scan & 0xFF | (0xE000 if scan & 0x100 else 0), 3), scan & 0xFF,
                  (1 if scan & 0x100 else 0) | (0 if down else 2), 0)


class KeyTaps:
    """Taps keys one after another, each held for a moment, and only while the game has the keyboard."""
    HOLD, PAUSE = 0.05, 0.03

    def __init__(self, send=send_key):
        self.send = send
        self.queue: list = []
        self.down: int | None = None
        self.wait = 0.0

    def tap(self, key: str):
        self.queue.append(SCAN[key])

    def update(self, dt: float, in_front: bool):
        self.wait -= dt
        if self.wait > 0:
            return
        if self.down is not None:
            self.release()
            self.wait = self.PAUSE
        elif self.queue and in_front:
            self.down = self.queue.pop(0)
            self.send(self.down, True)
            self.wait = self.HOLD

    def release(self):
        if self.down is not None:
            self.send(self.down, False)
            self.down = None


class NotchKeys:
    """DuckStation's Densha de Go! controller has a key for each position of each handle."""
    POWER, BRAKE = "123456", "QWERTYUIOP"

    def __init__(self, send=send_key):
        self.keys = KeyTaps(send)
        self.power = self.brake = None

    def update(self, r: Reading, dt: float, in_front: bool):
        if in_front:  # a notch reached while another window was in front is told when the game is back
            if r.power is not None and r.power != self.power:
                self.power = r.power
                self.keys.tap(self.POWER[min(r.power, 5)])
            if r.brake is not None and r.brake != self.brake:
                self.brake = r.brake
                self.keys.tap(self.BRAKE[min(r.brake, EMERGENCY)])
        self.keys.update(dt, in_front)

    def release(self):
        self.keys.release()


class StepKeys:
    """PCSX2's Train Mascon has one handle that goes a step up or down per press: 0 emergency, 1-6 brake 6 to 1,
    7 neutral, 8-12 power 1 to 5. It starts at 0."""
    UP, DOWN = "2", "1"

    def __init__(self, send=send_key):
        self.keys = KeyTaps(send)
        self.at = 0

    @staticmethod
    def position(notch: int) -> int:
        if notch <= -EMERGENCY:
            return 0
        return 7 + min(notch, 5) if notch >= 0 else 7 - min(-notch, 6)

    def update(self, r: Reading, dt: float, in_front: bool):
        if r.notch is not None and not self.keys.queue and self.keys.down is None and in_front:
            want = self.position(r.notch)
            if want != self.at:
                up = want > self.at
                self.keys.tap(self.UP if up else self.DOWN)
                self.at += 1 if up else -1
                if want == 0 and self.at == 0:  # at the end stop extra presses do no harm: the count is right again
                    for _ in range(3):
                        self.keys.tap(self.DOWN)
        self.keys.update(dt, in_front)

    def release(self):
        self.keys.release()


# RetroPad button numbers
B, Y, SELECT, START, UP, DOWN, LEFT, RIGHT, A, X, L, R, L2, R2 = range(14)
N64_POWER = {v: k for k, v in mascon.POWER_BITS.items()}
N64_BRAKE = {v: k for k, v in mascon.BRAKE_BITS.items()}
N64_BITS = {("brake", 1): R, ("brake", 2): L, ("brake", 3): A, ("brake", 4): X,
            ("power", 1): RIGHT, ("power", 2): UP, ("power", 3): L2}
N64_BUTTONS = {"a": Y, "b": B, "c": SELECT, "start": START, "select": R2}


class NetworkPad:
    """Your controller as the Nintendo 64's train controller in port 3, and its pad as the gamepad in port 1 (the game
    wants one there). RetroArch listens on this PC only for the launcher's own packets: port + player."""
    PLAYERS = {1: 0, 3: 2}

    def __init__(self, names: dict, port: int = 55400, send=None):
        """names: what this controller calls the buttons -> a, b, c, start, select."""
        self.names, self.port = names, port
        self.sock = None
        if send is None:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            send = self.sock.sendto
        self.send = send
        self.sent: dict = {}
        self.age = 0.0
        self.last = (0, EMERGENCY)  # a handle between two notches keeps its last one

    def wanted(self, r: Reading) -> dict:
        power = self.last[0] if r.power is None else min(r.power, 5)
        brake = self.last[1] if r.brake is None else r.brake
        self.last = (power, brake)
        three = {N64_BITS["power", i] for i in N64_POWER[power]} | {N64_BITS["brake", i] for i in N64_BRAKE[brake]}
        one = set()
        for n in r.pressed:
            n = self.names.get(n, n)
            if n in N64_BUTTONS:
                three.add(N64_BUTTONS[n])
                if n in ("a", "b", "start"):
                    one.add({"a": B, "b": Y, "start": START}[n])
            elif n in mascon.DIRECTIONS:
                one.add({"up": UP, "down": DOWN, "left": LEFT, "right": RIGHT}[n])
        return {1: one, 3: three}

    def update(self, r: Reading, dt: float, in_front: bool = True):
        self.age += dt
        again = self.age > 0.5  # packets can be lost, and RetroArch may not have been listening yet
        if again:
            self.age = 0.0
        for player, down in self.wanted(r).items():
            for button in range(14):
                on = button in down
                if again or self.sent.get((player, button)) != on:
                    self.sent[player, button] = on
                    # int port, device (1: RetroPad), index, id; unsigned short state; two bytes of padding
                    self.send(struct.pack("<iiiiHxx", player - 1, 1, 0, button, int(on)),
                              ("127.0.0.1", self.port + self.PLAYERS[player]))

    def release(self):
        if self.sock:
            self.sock.close()


# ---------------------------------------------------------------------------
# DuckStation

PS_KEYS = {"Up": "Up", "Down": "Down", "Left": "Left", "Right": "Right", "Cross": "Z", "Circle": "X", "Square": "A",
           "Triangle": "S", "L1": "Q", "R1": "W", "L2": "E", "R2": "R", "Start": "Return", "Select": "Backspace"}
# The PlayStation train controller as a plain digital pad (ddgo's SDL mapping, ds's bit table)
PS_TRAIN_PAD = {"Square": 0, "Cross": 1, "Circle": 2, "Up": 4, "Down": 5, "Select": 8, "Start": 9, "L1": 10, "L2": 11,
                "R1": 12, "R2": 13, "Triangle": 14, "Left": 15, "Right": 16}
DDGO_KEYS = {"A": "Z", "B": "X", "C": "C", "Start": "Return", "Select": "Backspace"}
DDGO_POWER = ["VirtualPowerOff"] + [f"VirtualPower{i}" for i in range(1, 6)]
DDGO_BRAKE = ["VirtualBrakeReleased"] + [f"VirtualBrake{i}" for i in range(1, 9)] + ["VirtualBrakeEmergency"]
# What a controller calls the Densha de Go! buttons. The Plug & Play sends its A, B, C, D as the Switch's Y, B, A, X
NAMES = {"zuiki": {"y": "a", "b": "b", "a": "c", "x": "d"}}


def named(c: Controller) -> dict:
    """{A, B, C, D, Start, Select: button number} of a controller."""
    own = NAMES.get(c.mode_id, {})
    out = {}
    if c.mode:
        for i, n in c.mode.buttons.items():
            n = own.get(n, n if c.mode_id != "zuiki" or n in ("start", "select") else "")
            if n in ("a", "b", "c", "d", "start", "select"):
                out[n.capitalize()] = i
    else:  # a learned one: the button that starts a game is A, the Menu's is Start
        for name, action in c.actions.items():
            i = c.button_index(name)
            if i is not None and (n := {"select": "A", "back": "Start", "next_tab": "B", "prev_tab": "C"}.get(action)):
                out[n] = i
    return out


def duckstation(exe_dir: Path, c: Controller | None, n: int, opts: dict) -> tuple:
    ini = exe_dir / "settings.ini"
    set_ini(ini, "Main", {"SetupWizardIncomplete": "false", "ConfirmPowerOff": "false", "SaveStateOnExit": "false",
                          "StartFullscreen": "true"})
    set_ini(ini, "AutoUpdater", {"CheckAtStartup": "false"})
    set_ini(ini, "InputSources", {"SDL": "true", "DInput": "false", "XInput": "false"})
    set_ini(ini, "BIOS", {"SearchDirectory": "bios"})
    set_ini(ini, "Console", {"Region": "NTSC-J"})
    set_ini(ini, "GPU", {"Renderer": "D3D11", "ResolutionScale": 1 if opts.get("crt") else 4})
    set_ini(ini, "GameList", {"RecursivePaths": "../../ROMs/psx"})
    clear = {k: [] for k in (*PS_KEYS, *DDGO_KEYS, *DDGO_POWER, *DDGO_BRAKE, "Power", "Brake", "AnalogSensitivity",
                             "AnalogDeadzone")}
    bridge = None
    if c is None:  # the keyboard, or whatever pad DuckStation is set up for
        pad = {"Type": "DigitalController", **{k: f"Keyboard/{v}" for k, v in PS_KEYS.items()}}
    elif c.mode and c.mode.read is mascon.console_handles:
        pad = {"Type": "DigitalController", **{k: f"SDL-{n}/Button{i}" for k, i in PS_TRAIN_PAD.items()}}
    else:
        pad = {"Type": "DDGoController"}
        buttons = named(c)
        for k, key in DDGO_KEYS.items():
            pad[k] = [f"Keyboard/{key}"] + ([f"SDL-{n}/Button{buttons[k]}"] if k in buttons else [])
        if c.mode_id == "zuiki":  # its axis fits DuckStation's notches exactly at 100%: see test_emus.py
            pad |= {"Power": f"SDL-{n}/+Axis1", "Brake": f"SDL-{n}/-Axis1", "AnalogSensitivity": "1.0",
                    "AnalogDeadzone": "0.05"}
        else:
            bridge = NotchKeys()
            pad |= {name: f"Keyboard/{k}" for name, k in zip(DDGO_POWER + DDGO_BRAKE,
                                                             NotchKeys.POWER + NotchKeys.BRAKE)}
    set_ini(ini, "Pad1", {**clear, **pad})
    set_ini(ini, "Pad2", {"Type": "None"})
    return [], bridge


# ---------------------------------------------------------------------------
# PCSX2: train controllers plug into its first USB port

USB_TYPES = {"type2": 0, "shinkansen": 1, "ryojouhen": 2, "mascon": 3}
USB_PREFIX = "TrainController_"
USB_BINDS = {  # the emulated controller's button: the Densha de Go! button, the same thing on the keyboard
    "type2": {"A": ("A", "Z"), "B": ("B", "X"), "C": ("C", "C"), "D": ("D", "V"), "Select": ("Select", "Backspace"),
              "Start": ("Start", "Return")},
    "ryojouhen": {"Announce": ("A", "Z"), "Horn": ("B", "X"), "LeftDoor": ("C", "C"), "RightDoor": ("D", "V"),
                  "Select": ("Select", "Backspace"), "Start": ("Start", "Return")},
    "mascon": {"A": ("A", "Z"), "B": ("B", "X"), "C": ("C", "C"), "ATS": ("D", "V"), "Select": ("Select", "Backspace"),
               "Start": ("Start", "Return")},
}
USB_BINDS["shinkansen"] = USB_BINDS["type2"]
USB_ALL = ["Power", "Brake", "Up", "Down", "Left", "Right", "A", "B", "C", "D", "Select", "Start", "Announce", "Horn",
           "LeftDoor", "RightDoor", "Camera", "ATS", "Close", "PowerUp", "PowerDown", "ReverserUp", "ReverserDown",
           "Passthrough", "subtype"]
HATS = {"Up": "North", "Down": "South", "Left": "West", "Right": "East"}


def pcsx2(exe_dir: Path, c: Controller | None, n: int, opts: dict) -> tuple:
    """opts["usb"]: which of its train controllers the game was made for (USB_TYPES)."""
    ini = exe_dir / "inis" / "PCSX2.ini"
    set_ini(ini, "UI", {"SettingsVersion": 1, "SetupWizardIncomplete": "false", "ConfirmShutdown": "false",
                        "StartFullscreen": "true", "HideMouseCursor": "true"})
    set_ini(ini, "AutoUpdater", {"CheckAtStartup": "false"})
    set_ini(ini, "InputSources", {"Keyboard": "true", "Mouse": "true", "SDL": "true", "DInput": "false",
                                  "XInput": "false"})
    set_ini(ini, "EmuCore/GS", {"Renderer": 3, "upscale_multiplier": 1 if opts.get("crt") else 3})
    pad = {"Type": "DualShock2", **{k: f"Keyboard/{v}" for k, v in PS_KEYS.items()}}
    usb: dict = {}
    bridge = None
    kind = opts.get("usb", "type2")
    js = f"SDL-{n}/"
    if c is None:
        pass
    elif c.mode and c.mode.read is mascon.console_handles:
        pad |= {k: f"{js}JoyButton{i}" for k, i in PS_TRAIN_PAD.items()}
    elif kind == "mascon" or c.mode_id in ("zuiki", "generic", "dgoc44u", "dgc255"):
        own_notches = c.mode_id in ("dgoc44u", "dgc255") and kind != "mascon"
        if own_notches:
            kind = "type2"  # these send the Type 2's own numbers, which every one of the games takes
        usb["subtype"] = USB_TYPES[kind]
        buttons = named(c)
        for name, (button, key) in USB_BINDS[kind].items():
            usb[name] = [f"Keyboard/{key}"] + ([f"{js}JoyButton{buttons[button]}"] if button in buttons else [])
        for name, side in HATS.items():
            usb[name] = [f"Keyboard/{name}"]
            if c.mode and c.mode.hat:
                usb[name].append(f"{js}Hat0{side}")
            elif c.mode and (chord := next((b for b, d in c.mode.chords.items() if d == name.lower()), None)):
                usb[name].append(f"{js}JoyButton{buttons['Select']} & {js}JoyButton{buttons[chord.upper()]}")
        if kind == "mascon":
            bridge = StepKeys()
            usb |= {"PowerUp": f"Keyboard/{StepKeys.UP}", "PowerDown": f"Keyboard/{StepKeys.DOWN}",
                    "ReverserUp": ["Keyboard/4"], "ReverserDown": ["Keyboard/3"]}
            if c.mode_id == "zuiki":
                usb["ReverserUp"].append(f"{js}JoyButton5")
                usb["ReverserDown"].append(f"{js}JoyButton4")
        elif own_notches:
            usb |= {"Passthrough": "true", "Power": f"{js}FullJoyAxis1", "Brake": f"{js}FullJoyAxis0"}
        elif c.mode_id == "zuiki":
            usb |= {"Power": f"{js}+JoyAxis1", "Brake": f"{js}-JoyAxis1"}
        else:
            usb |= {"Power": f"{js}+JoyAxis1", "Brake": f"{js}+JoyAxis0"}
        pad = {"Type": "DualShock2"}  # the same keys would press both
    set_ini(ini, "Pad1", {**{k: [] for k in PS_KEYS}, **pad})
    set_ini(ini, "Pad2", {"Type": "None"})
    set_ini(ini, "USB1", {**{USB_PREFIX + k: [] for k in USB_ALL}, **{USB_PREFIX + k: v for k, v in usb.items()},
                          "Type": "TrainController" if usb else "None"})
    set_ini(ini, "USB2", {"Type": "None"})
    return [], bridge


# ---------------------------------------------------------------------------
# RetroArch, with Mupen64Plus-Next for the Nintendo 64


def retroarch(exe_dir: Path, c: Controller | None, n: int, opts: dict) -> tuple:
    cfg = exe_dir / "arcadetrains.cfg"
    core = exe_dir / "arcadetrains-core-options.cfg"
    q = lambda d: {k: f'"{v}"' for k, v in d.items()}
    set_ini(core, "", q({"mupen64plus-alt-map": "True" if c else "False"}))
    set_ini(cfg, "", q({
        "config_save_on_exit": "false", "video_fullscreen": "true", "video_windowed_fullscreen": "true",
        "video_driver": "glcore", "video_shader_enable": "true", "video_font_enable": "false",
        "pause_nonactive": "false", "quit_press_twice": "false", "check_firmware_before_loading": "false",
        "menu_driver": "rgui", "input_max_users": "4", "global_core_options": "true",
        "core_options_path": ":\\" + core.name, "libretro_directory": ":\\cores", "libretro_info_path": ":\\info",
        "system_directory": ":\\system", "savefile_directory": ":\\saves", "savestate_directory": ":\\states",
        "video_shader_dir": ":\\shaders", "input_autodetect_enable": "true" if c is None else "false",
        "network_cmd_enable": "false", "network_remote_base_port": "55400",
        "network_remote_enable": "true" if c else "false",
        **{f"network_remote_enable_user_p{i}": "true" if c and i in NetworkPad.PLAYERS else "false" for i in range(1, 5)},
    }))
    args = ["--config", str(cfg)]
    shader = exe_dir / "shaders" / "shaders_slang" / "crt" / "crt-royale.slangp"
    if opts.get("crt") and shader.is_file():
        args += [f"--set-shader={shader}"]
    if c is None:
        return args, None
    own = NAMES.get(c.mode_id, {})
    if not c.mode:
        own = {name: {"select": "a", "back": "start", "next_tab": "b", "prev_tab": "c"}.get(a, name)
               for name, a in c.actions.items()}
    return args, NetworkPad(own)


# ---------------------------------------------------------------------------

WRITERS = {"duckstation": duckstation, "pcsx2": pcsx2, "retroarch": retroarch}


def prepare(kind: str, exe: Path, c: Controller | None, order: int, others: list, opts: dict) -> tuple:
    """(arguments to add, environment to add, bridge or None) for the emulator about to start."""
    args, bridge = WRITERS[kind](exe.parent, c, order, opts)
    return args, plain_joystick_env(others), bridge

