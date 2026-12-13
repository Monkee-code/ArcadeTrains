"""Train controllers (master controllers): what is plugged in, where its handles stand, and how they work the menu.

Every known controller mode is a Mode: how to recognise it, how its handles become notches, and what its buttons are
called. Handles can be an axis (ZUIKI, DGOC-44U), or a pattern of buttons (the PlayStation, Nintendo 64, Saturn and
Dreamcast kinds). Any other controller is learned once (Menu > Learn your controls) and kept in controls.json.

Where the numbers come from:
  ddgo  https://github.com/MarcRiera/ddgo-pnp-controller   README and src/controller/emulated/*.rs (GPL-3.0; facts only)
  obve  https://github.com/leezer3/OpenBVE                 source/Plugins/DenshaDeGoInput (the ZUIKI's ranges)
  ds    https://github.com/stenzek/duckstation             src/core/ddgo_controller.cpp (the PlayStation patterns)
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

EMERGENCY = 9  # the brake's last position, whatever the number of service notches


@dataclass
class Reading:
    """Where a controller stands: power 0-13, brake 0-8 or EMERGENCY; None while a handle is between two notches."""
    power: int | None = 0
    brake: int | None = 0
    pressed: frozenset = frozenset()

    @property
    def notch(self) -> int | None:
        """One number for both handles: above 0 is power, below 0 brake, 0 neutral."""
        if self.power is None or self.brake is None:
            return None
        return -self.brake if self.brake else self.power


def axis_byte(v: float) -> int:
    """SDL's -1..1 as the byte the controller sent."""
    return max(0, min(255, round((v + 1) * 127.5)))


def nearest(value: int, table: list, reach: int) -> int | None:
    """The position in table closest to value, or None when nothing is within reach (the handle is on its way)."""
    i = min(range(len(table)), key=lambda k: abs(table[k] - value))
    return i if abs(table[i] - value) <= reach else None


# -- handles: each takes the joystick and gives (power, brake)

# ddgo: emulated/zuiki.rs; the same positions as obve's ranges
ZUIKI_BRAKE = [0x80, 0x65, 0x57, 0x49, 0x3C, 0x2E, 0x20, 0x13, 0x05, 0x00]  # released, B1-B8, emergency
ZUIKI_POWER = [0x80, 0x9F, 0xB7, 0xCE, 0xE6, 0xFF]


def zuiki_handles(js) -> tuple:
    v = axis_byte(js.get_axis(1)) if js.get_numaxes() > 1 else 0x80
    if v > 0x84:
        return nearest(v, ZUIKI_POWER, 12), 0
    return 0, nearest(v, ZUIKI_BRAKE, 12)


# ddgo: emulated/dgoc44u.rs. 0xFF: between two notches
DGOC_BRAKE = [0x79, 0x8A, 0x94, 0x9A, 0xA2, 0xA8, 0xAF, 0xB2, 0xB5, 0xB9]
DGOC_POWER = [0x81, 0x6D, 0x54, 0x3F, 0x21, 0x00]


def dgoc_handles(js) -> tuple:
    if js.get_numaxes() < 2:
        return 0, 0
    b, p = axis_byte(js.get_axis(0)), axis_byte(js.get_axis(1))
    if b in (0x7F, 0x80) and p in (0x7F, 0x80):  # Windows before the controller's first report
        return None, None
    return nearest(p, DGOC_POWER, 8), nearest(b, DGOC_BRAKE, 6)


# ddgo: emulated/generic.rs
GENERIC_BRAKE = [0x80, 0x91, 0x9F, 0xAD, 0xBB, 0xC9, 0xD7, 0xE5, 0xF3, 0xFF]
GENERIC_POWER = [0x80, 0x94, 0xAC, 0xCC, 0xE4, 0xFF]


def generic_handles(js) -> tuple:
    if js.get_numaxes() < 2:
        return 0, 0
    return (nearest(axis_byte(js.get_axis(1)), GENERIC_POWER, 8),
            nearest(axis_byte(js.get_axis(0)), GENERIC_BRAKE, 7))


# ddgo and ds: which of POWER1-3 and BRAKE1-4 are held in each position
POWER_BITS = {(2, 3): 0, (1, 3): 1, (3,): 2, (1, 2): 3, (2,): 4, (1,): 5}
BRAKE_BITS = {(2, 3, 4): 0, (1, 3, 4): 1, (3, 4): 2, (1, 2, 4): 3, (2, 4): 4, (1, 4): 5, (4,): 6, (1, 2, 3): 7,
              (2, 3): 8, (): EMERGENCY}


def console_handles(js) -> tuple:
    down = [bool(js.get_button(i)) if i < js.get_numbuttons() else False for i in range(17)]
    brake = tuple(i for i in (1, 2, 3, 4) if down[9 + i])
    power = tuple(i for i in (1, 2, 3) if down[13 + i])
    if not any(down):  # nothing reported yet
        return None, None
    return POWER_BITS.get(power), BRAKE_BITS.get(brake)


@dataclass
class Mode:
    id: str
    name: str  # as people should read it
    handles: int  # 1 or 2
    read: object  # js -> (power, brake)
    buttons: dict  # index -> name
    hold: str = ""  # what to hold on a modded Densha de Go! Plug & Play while plugging it in
    hat: bool = True
    chords: dict = field(default_factory=dict)  # with Select held: button name -> direction
    actions: dict = field(default_factory=dict)  # what the buttons do in the menu
    quit: tuple = (("start", "select"),)  # any of these, held together, ends a game


ACTIONS = {"a": "select", "b": "back", "start": "back", "c": "next_tab", "d": "prev_tab"}
CONSOLE_BUTTONS = {0: "a", 1: "b", 2: "c", 3: "d", 4: "up", 5: "down", 6: "left", 7: "right", 8: "select", 9: "start"}

MODES = {m.id: m for m in [
    # A Plug & Play in this mode sends its A as the Switch's Y, so Y and A both start a game
    Mode("zuiki", "One handle (ZUIKI MasCon, Switch)", 1, zuiki_handles,
         {0: "y", 1: "b", 2: "a", 3: "x", 4: "l", 5: "r", 7: "zr", 8: "select", 9: "start", 12: "home"},
         hold="UP", actions={"a": "select", "y": "select", "b": "back", "start": "back", "x": "next_tab",
                             "r": "next_tab", "l": "prev_tab"}, quit=(("start", "select"), ("home",))),
    Mode("dgoc44u", "Two handles, PC (DGOC-44U)", 2, dgoc_handles,
         {0: "b", 1: "a", 2: "c", 3: "d", 4: "select", 5: "start"}, hold="RIGHT", hat=False,
         chords={"d": "up", "b": "down", "a": "left", "c": "right"}, actions=ACTIONS),
    Mode("dgc255", "One handle, PC (DGC-255)", 1, dgoc_handles,
         {0: "b", 1: "a", 2: "c", 3: "d", 4: "select", 5: "start"}, actions=ACTIONS),
    Mode("generic", "Generic train controller", 2, generic_handles, CONSOLE_BUTTONS, hold="A", hat=False,
         actions=ACTIONS),
    # The PlayStation kind holds up and down all the time, so its pad can't be used here
    Mode("ps1", "PlayStation, two handles", 2, console_handles,
         {0: "a", 1: "b", 2: "c", 3: "d", 8: "select", 9: "start"}, hold="DOWN, power handle at 0", hat=False,
         actions=ACTIONS),
    Mode("n64", "Nintendo 64, two handles", 2, console_handles, {0: "a", 1: "b", 2: "c", 8: "select", 9: "start"},
         hold="DOWN, power handle at 1", hat=False, actions=ACTIONS),
    Mode("saturn", "Saturn, two handles", 2, console_handles, {0: "a", 1: "b", 2: "c", 8: "select", 9: "start"},
         hold="DOWN, power handle at 2", hat=False, actions=ACTIONS),
    Mode("dreamcast", "Dreamcast, two handles", 2, console_handles,
         {0: "a", 1: "b", 2: "c", 8: "select", 9: "start"}, hold="DOWN, power handle at 3", hat=False, actions=ACTIONS),
]}
MODE_NAMES = {**{m.id: m.name for m in MODES.values()}, "learned": "Learned controller", "other": "Other controller"}
ORDER = [*MODES, "learned", "other"]  # which one a game gets when several are plugged in: the ZUIKI first

# 0F0D:00C1 is the first ZUIKI (and Hori's Switch pad, which nobody can tell apart); 33DD:0001-000B are ZUIKI's own
ZUIKI_IDS = {(0x0F0D, 0x00C1), *((0x33DD, p) for p in range(1, 0x0C))}
CRC = {0x4F5B: "ps1", 0xFAB2: "n64", 0xD4AC: "saturn", 0x2079: "dreamcast"}  # SDL's checksum of each mode's name
NAMED = (("ps1", "ps1"), ("playstation", "ps1"), ("n64", "n64"), ("sat", "saturn"), ("dc two", "dreamcast"),
         ("dreamcast", "dreamcast"), ("generic", "generic"))


def ids_of(guid: str) -> tuple:
    """(maker, product, checksum of the name) from an SDL GUID."""
    try:
        raw = bytes.fromhex(guid)
    except ValueError:
        return 0, 0, 0
    if len(raw) != 16:
        return 0, 0, 0
    return (int.from_bytes(raw[4:6], "little"), int.from_bytes(raw[8:10], "little"),
            int.from_bytes(raw[2:4], "little"))


def identify(js) -> str | None:
    """The mode of a plugged-in controller, or None for one that isn't known."""
    vid, pid, crc = ids_of(js.get_guid())
    if (vid, pid) in ZUIKI_IDS:
        return "zuiki"
    if (vid, pid) == (0x0AE4, 0x0003):  # both PC controllers have it; only the one-handle one has a hat
        return "dgc255" if js.get_numhats() else "dgoc44u"
    if (vid, pid) == (0x1209, 0xD500):  # five modes share this one
        name = js.get_name().lower()
        for word, mode in NAMED:
            if word in name:
                return mode
        if crc in CRC:
            return CRC[crc]
        return "ps1" if js.get_numbuttons() >= 17 else "generic"
    return None


# ---------------------------------------------------------------------------
# Controllers that aren't known: learned handles


def snapshot(js) -> dict:
    return {"axes": [js.get_axis(i) for i in range(js.get_numaxes())],
            "buttons": [i for i in range(js.get_numbuttons()) if js.get_button(i)],
            "hats": [list(js.get_hat(i)) for i in range(js.get_numhats())]}


def learn_handle(rest: dict, full: dict, ignore: tuple = ()) -> dict | None:
    """What moved between two snapshots: an axis, or else the buttons and hats that changed. None: nothing did."""
    moved = [(abs(b - a), i) for i, (a, b) in enumerate(zip(rest["axes"], full["axes"]))]
    far, i = max(moved, default=(0, 0))
    if far > 0.15:
        return {"kind": "axis", "index": i, "rest": rest["axes"][i], "full": full["axes"][i]}
    buttons = [b for b in sorted(set(rest["buttons"]) ^ set(full["buttons"])) if b not in ignore]
    hats = [i for i, (a, b) in enumerate(zip(rest["hats"], full["hats"])) if a != b]
    if buttons or hats:
        return {"kind": "pattern", "buttons": buttons, "hats": hats,
                "rest": {"buttons": [b for b in buttons if b in rest["buttons"]],
                         "hats": [rest["hats"][i] for i in hats]}}
    return None


def learned_notch(js, h: dict | None, notches: int) -> int:
    """0 at rest; an axis is cut into notches, a pattern only says 'moved'."""
    if not h:
        return 0
    if h["kind"] == "axis":
        if h["index"] >= js.get_numaxes() or h["full"] == h["rest"]:
            return 0
        t = (js.get_axis(h["index"]) - h["rest"]) / (h["full"] - h["rest"])
        return max(0, min(notches, int(t * notches + 0.55)))
    s = snapshot(js)
    now = {"buttons": [b for b in h["buttons"] if b in s["buttons"]],
           "hats": [s["hats"][i] for i in h["hats"] if i < len(s["hats"])]}
    return 0 if now == h["rest"] else 1


# ---------------------------------------------------------------------------


class Controller:
    """One plugged-in controller: its mode, its handles and buttons, and what they do in the menu."""

    def __init__(self, js, saved: dict | None = None):
        self.js = js
        self.guid, self.name = js.get_guid(), js.get_name()
        saved = saved or {}
        known = identify(js)
        self.handles = saved.get("handles") or {}
        self.mode_id = known or ("learned" if self.handles else "other")
        self.mode: Mode | None = MODES.get(known or "")
        if saved.get("actions"):
            self.actions = dict(saved["actions"])
        elif self.mode:
            self.actions = dict(self.mode.actions)
        else:  # an ordinary gamepad, until it's learned
            self.actions = {"button 1": "select", "button 2": "back", "button 8": "back"}
        quits = saved.get("quit")
        self.quit = [tuple(q) for q in quits] if quits else (
            list(self.mode.quit) if self.mode else [("button 7", "button 8")])

    @property
    def is_train(self) -> bool:
        return self.mode_id != "other"

    @property
    def mode_name(self) -> str:
        return MODE_NAMES[self.mode_id] if self.mode else self.name

    def button_name(self, i: int) -> str:
        return self.mode.buttons.get(i, "") if self.mode else f"button {i + 1}"

    def button_index(self, name: str) -> int | None:
        if self.mode:
            return next((i for i, n in self.mode.buttons.items() if n == name), None)
        return int(name[7:]) - 1 if name.startswith("button ") else None

    def pressed(self) -> set:
        js = self.js
        out = {self.button_name(i) for i in range(js.get_numbuttons()) if js.get_button(i)} - {""}
        if js.get_numhats() and (not self.mode or self.mode.hat):
            x, y = js.get_hat(0)
            out |= {n for n, on in (("left", x < 0), ("right", x > 0), ("up", y > 0), ("down", y < 0)) if on}
        chords = self.mode.chords if self.mode else {}
        if chords and "select" in out:
            out = {chords.get(n, n) for n in out}
        return out

    def read(self) -> Reading:
        if self.mode:
            power, brake = self.mode.read(self.js)
        else:
            power = learned_notch(self.js, self.handles.get("power"), 5)
            brake = learned_notch(self.js, self.handles.get("brake"), 8)
        return Reading(power, brake, frozenset(self.pressed()))


DIRECTIONS = ("up", "down", "left", "right")


class Navigator:
    """Turns one controller into menu actions.

    Moving a handle away from neutral by a notch is one step: power goes on, brake goes back. The way back to neutral
    does nothing, and a handle left in a notch does nothing more, so nothing scrolls by itself. Emergency parks the
    handle: "park" undoes what the swing through the brake notches moved. Buttons and handles that were already held
    when the controller was plugged in (that is how its mode is chosen) wait until they are let go.
    """
    SETTLE = 0.05  # seconds a notch must last: handles pass through others on their way
    REPEAT_DELAY, REPEAT = 0.4, 0.11  # the directional pad, as the keyboard

    def __init__(self):
        self.notch: int | None = None  # the last one that settled
        self.trying: int | None = None
        self.tried = 0.0
        self.held: set | None = None
        self.repeat: dict = {}

    def reset(self):
        """After a game: wherever the handles and buttons are now is where they start."""
        self.__init__()

    def handle_steps(self, notch: int | None, dt: float) -> list:
        if notch is None:
            self.trying = None
            return []
        if notch != self.trying:
            self.trying, self.tried = notch, 0.0
            return []
        self.tried += dt
        if self.tried < self.SETTLE or notch == self.notch:
            return []
        old, self.notch = self.notch, notch
        if old is None:
            return []
        if notch == -EMERGENCY:
            return ["park"] if old > -EMERGENCY else []
        if old == -EMERGENCY:
            return []
        if notch > 0:
            n, step = notch - max(old, 0), "next"
        elif notch < 0:
            n, step = -notch - max(-old, 0), "prev"
        else:
            return []
        if n <= 0:
            return []
        return (["swing"] if old * notch <= 0 else []) + [step] * n

    def update(self, reading: Reading, actions: dict, dt: float) -> list:
        out = self.handle_steps(reading.notch, dt)
        now = set(reading.pressed)
        if self.held is None:
            self.held = now
            return out
        for name in sorted(now - self.held):
            if name in DIRECTIONS:
                out.append(name)
                self.repeat[name] = self.REPEAT_DELAY
            elif name in actions:
                out.append(actions[name])
        for name in list(self.repeat):
            if name not in now:
                del self.repeat[name]
                continue
            self.repeat[name] -= dt
            if self.repeat[name] <= 0:
                self.repeat[name] = self.REPEAT
                out.append(name)
        self.held = now
        return out


class Pads:
    """Every plugged-in controller, the ZUIKI first."""

    def __init__(self, saved: dict | None = None):
        self.saved = saved if saved is not None else {}
        self.by_iid: dict = {}
        self.nav: dict = {}

    def open_all(self):
        import pygame
        for i in range(pygame.joystick.get_count()):
            self.add(i)

    def add(self, device_index: int):
        import pygame
        try:
            self.add_joystick(pygame.joystick.Joystick(device_index))
        except pygame.error:
            return

    def add_joystick(self, js):
        iid = js.get_instance_id()
        if iid not in self.by_iid:
            self.by_iid[iid] = Controller(js, self.saved.get(device_key(js)))
            self.nav[iid] = Navigator()

    def remove(self, iid):
        self.by_iid.pop(iid, None)
        self.nav.pop(iid, None)

    def relearn(self, saved: dict):
        """Controls.json changed: the same devices, with their new settings."""
        self.saved = saved
        for iid, c in list(self.by_iid.items()):
            self.by_iid[iid] = Controller(c.js, saved.get(device_key(c.js)))
        self.reset()

    def all(self) -> list:
        return sorted(self.by_iid.values(), key=lambda c: ORDER.index(c.mode_id))

    def main(self) -> Controller | None:
        """The train controller a game gets."""
        return next((c for c in self.all() if c.is_train), None)

    def order_index(self, c: Controller) -> int:
        """Its number among the joysticks, as the emulators count them."""
        return list(self.by_iid.values()).index(c)

    def reset(self):
        for iid in self.nav:
            self.nav[iid] = Navigator()

    def update(self, dt: float) -> list:
        out = []
        for iid, c in self.by_iid.items():
            out += self.nav[iid].update(c.read(), c.actions, dt)
        return out

    def quit_held(self) -> bool:
        return any(any(set(q) <= c.pressed() for q in c.quit) for c in self.by_iid.values())


def device_key(js) -> str:
    """What controls.json knows a device by. The GUID holds its name's checksum, so modes stay apart."""
    return f"{js.get_guid()} {js.get_name()}"


# ---------------------------------------------------------------------------
# Learn your controls


class Learner:
    """One step at a time: handles only for a controller that isn't known, then the buttons.

    A handle is confirmed with the button chosen in the first step, so nothing is learned from a handle that only
    passed by. Everything must be let go between two steps.
    """
    FIRST = ("select", "Handles in neutral, brake released. Press the button that STARTS a game",
             "That button also confirms the next steps.")
    HANDLES = [("power", "Push the POWER handle as far as it goes, hold it there and press that button again",
                "Enter skips it if it has none."),
               ("brake", "Full BRAKE, but not emergency. Hold it there and press that button again",
                "Enter skips it if it has none.")]
    REST = [("back", "Press the button for the MENU", "It also goes back."),
            ("next_tab", "Press the button for the NEXT group of games", "Enter skips it."),
            ("prev_tab", "Press the button for the PREVIOUS group", "Enter skips it."),
            ("quit", "Hold TWO buttons that END a game, then let go", "Enter skips it: holding Esc always works.")]

    def __init__(self, pads: Pads):
        self.pads = pads
        self.steps = [self.FIRST]
        self.step = 0
        self.controller: Controller | None = None
        self.rest: dict = {}
        self.actions: dict = {}
        self.handles: dict = {}
        self.quit: list = []
        self.combo: set = set()
        self.waiting = True  # for everything to be let go
        self.message = ""
        self.done = False
        self.last = ""

    @property
    def current(self) -> tuple:
        return self.steps[min(self.step, len(self.steps) - 1)]

    def skip(self):
        if self.step:  # the first one decides which controller this is about
            self.next("Skipped")

    def next(self, said: str):
        self.last, self.message = said, ""
        self.step += 1
        self.waiting, self.combo = True, set()
        self.done = self.step >= len(self.steps)

    def buttons_of(self, c: Controller) -> set:
        return c.pressed() - set(DIRECTIONS)

    def update(self, dt: float):
        if self.done:
            return
        key = self.current[0]
        cs = [self.controller] if self.controller else self.pads.all()
        down = {c: self.buttons_of(c) for c in cs}
        if key in ("power", "brake") and self.controller:  # a handle can be made of buttons: only the confirm one counts
            ok = next(iter(self.actions))
            down = {self.controller: down[self.controller] & {ok}}
        if self.waiting:
            self.waiting = any(down.values())
            return
        for c, names in down.items():
            if key == "quit":
                self.combo |= names
                if self.combo and not names:
                    if len(self.combo) >= 2:
                        self.quit = [sorted(self.combo)]
                        self.next(" + ".join(sorted(self.combo)))
                    else:
                        self.message, self.combo = "That was one button: hold two", set()
                return
            if not names:
                continue
            name = sorted(names)[0]
            if key == "select":
                self.controller = c
                self.rest = snapshot(c.js)
                i = c.button_index(name)
                self.rest["buttons"] = [b for b in self.rest["buttons"] if b != i]
                self.actions[name] = "select"
                self.steps = [self.FIRST] + ([] if c.mode else self.HANDLES) + self.REST
                self.next(f"{c.mode_name}: {name}")
            elif key in ("power", "brake"):
                h = learn_handle(self.rest, snapshot(c.js), (c.button_index(name),))
                if h is None:
                    self.message, self.waiting = "Nothing moved: push the handle first, or Enter to skip", True
                    return
                self.handles[key] = h
                self.next("Got it")
            elif name in self.actions:
                self.message, self.waiting = f"{name} is already used: press another one", True
            else:
                self.actions[name] = key
                self.next(name)
            return

    def result(self) -> tuple:
        """(key in controls.json, what to keep)."""
        c = self.controller
        out = {"name": c.name, "actions": self.actions}
        if self.handles:
            out["handles"] = self.handles
        if self.quit:
            out["quit"] = self.quit
        return device_key(c.js), out


def load_controls(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("devices", {}) if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_controls(path: Path, devices: dict) -> None:
    path.write_text(json.dumps({"devices": devices}, indent=2), encoding="utf-8")
