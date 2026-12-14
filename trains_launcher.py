"""ArcadeTrains: one fullscreen menu for train games, used entirely from a train controller. Made from ArcadeFlight.

Games, emulators and paths live in launcher.json; where the games are on one PC goes in local-games.json. What a
controller is and how its levers work the menu is in mascon.py, Steam's games in steam.py, the emulators in emus.py.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

# Keep reading the controller while a game has the focus, for the quit buttons and the emulators' notches.
os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
os.environ.setdefault("SDL_JOYSTICK_WGI", "0")  # DirectInput counts axes and devices the way the emulators do
# SDL would turn a ZUIKI into a Switch gamepad with other button numbers
os.environ.setdefault("SDL_JOYSTICK_HIDAPI_SWITCH", "0")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import pygame  # noqa: E402

import artwork  # noqa: E402
import cabinet  # noqa: E402
import crt  # noqa: E402
import emus  # noqa: E402
import mascon  # noqa: E402
import screen  # noqa: E402
import steam  # noqa: E402

# The launcher's folder: next to the exe when it's packaged (PyInstaller), else next to this file. Every
# relative path in launcher.json starts here, so the whole folder can move to another drive or PC.
# ARCADETRAINS_HOME stands in for it while working on the source.
APP_DIR = Path(os.environ.get("ARCADETRAINS_HOME")
               or Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent)
CONFIG_PATH = APP_DIR / "launcher.json"
LOCAL_PATH = APP_DIR / "local-games.json"  # where this PC's games are, and games only it has
CONTROLS_PATH = APP_DIR / "controls.json"
ART_DIR = APP_DIR / "art"
LOG_PATH = APP_DIR / "launcher.log"
STATE_PATH = APP_DIR / "state.json"  # view, last tab and game
# Files packed into the exe (PyInstaller's _MEIPASS), else beside this file: the window's icon
RES_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ICON_PATH = RES_DIR / "icon" / "ArcadeTrains-icon.png"

W, H = 1280, 720
SETUP_LEFT = 660  # where a game's controller table starts
COLS, ROWS_VISIBLE = 5, 3
TILE_W, TILE_H = 220, 124
GAP_X, GAP_Y = 18, 18
GRID_LEFT = (W - (COLS * TILE_W + (COLS - 1) * GAP_X)) // 2
GRID_TOP = 96
ROW_STEP = TILE_H + GAP_Y
CARD_W, CARD_H = 460, 270  # the carousel's centre card
VIEWS = ("grid", "carousel")

BG = (11, 13, 19)
TEXT = (236, 238, 244)
DIM = (150, 156, 172)
FAINT = (92, 98, 114)
GREEN = (80, 205, 125)
AMBER = (236, 172, 64)
RED = (236, 92, 84)

# ---------------------------------------------------------------------------
# Config and launching


@dataclass
class Game:
    id: str
    title: str
    system: str
    year: int | None = None
    lang: str = ""  # its title in its own language
    emulator: str | None = None
    rom: str | None = None  # its file, without the ending; * stands for anything
    opts: dict | None = None  # what its emulator must know: {"usb": "type2"}
    exe: str | None = None
    link: str | None = None  # instead of an exe: "steam://rungameid/588030"
    shortcut: str | None = None  # instead of an exe: a .lnk that starts it through DisplayMagician
    magician: str | None = None  # that shortcut's number there, to see what it points at
    track: str | None = None  # the folder its programs run from, when the launcher doesn't start them itself
    args: list | None = None
    cwd: str | None = None
    note: str = ""
    url: str | None = None
    versions: list | None = None  # other ways to play it: [{"id", "label", "shortcut" or "exe", ...}]
    version_label: str | None = None
    helper: str | None = None  # a program from "helpers" that must run beside it with some controllers
    tools: list | None = None  # its own tools for the Menu: [{"label", "file"}], from its folder
    needs: list | None = None  # what it can't do without: [{"file": "a/*|b", "what": "routes", "say"}], from its folder
    plugin: dict | None = None  # what one controller needs there: {"file", "what", "mode"}
    libretro: list | None = None  # "<repository>/<file name>" in libretro-thumbnails, for its card picture
    capture_after: float | None = None  # seconds from start to its title screen, for Capture title screens
    crt: dict | bool | None = None  # the CRT filter: {"dll", "lines"}; "beside_game": it goes in the game's own folder
    # The controller: {"modes": {mode: how}, best first; "handles", "also", "calibrate", "setup": [text],
    # "sources": [where from], "unverified": [what nobody checked]}
    control: dict | None = None

    @classmethod
    def from_dict(cls, d: dict) -> "Game":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})

    @property
    def modes(self) -> dict:
        return (self.control or {}).get("modes") or {}


@dataclass
class LaunchPlan:
    cmd: list | None
    cwd: Path | None
    problem: str | None
    url: str | None = None
    link: str | None = None  # what Windows opens, for a game another program starts
    folder: Path | None = None  # where that game's programs run from
    installed: bool = True  # False for a Steam game that isn't on this PC: starting it opens its Steam page
    warning: str = ""  # it starts, but something is missing or about to happen

    @property
    def ready(self) -> bool:
        return self.cmd is not None and self.problem is None


@dataclass
class Config:
    settings: dict
    systems: list
    emulators: dict
    helpers: dict
    games: list
    not_trains: set = field(default_factory=set)


def load_config(path: Path = CONFIG_PATH) -> Config:
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = {g["id"]: dict(g) for g in data.get("games", [])}
    local = path.parent / LOCAL_PATH.name
    not_trains: set = set()
    settings = dict(data.get("settings", {}))
    if local.is_file():
        try:
            mine = json.loads(local.read_text(encoding="utf-8"))
            not_trains = set(mine.get("not_trains", []))
            settings.update(mine.get("settings", {}))  # this PC's own, such as crt_beside_games
            for g in mine.get("games", []):
                entries[g["id"]] = {**entries.get(g["id"], {}), **g}
        except (OSError, ValueError, KeyError, TypeError) as e:
            log(f"{local.name}: {e!r}")
    games = []
    for e in entries.values():
        try:
            games.append(Game.from_dict({"system": "pc", **e}))
        except TypeError as err:  # a local entry for a game launcher.json no longer has
            log(f"{e.get('id')}: {err}")
    known = {s["id"] for s in data.get("systems", [])}
    systems = list(data.get("systems", []))
    for g in games:  # a game with an unlisted system still gets a tab
        if g.system not in known:
            systems.append({"id": g.system, "name": g.system, "color": "#777777"})
            known.add(g.system)
    return Config(settings, systems, data.get("emulators", {}), data.get("helpers", {}), games,
                  not_trains)


def log(msg: str) -> None:
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def resolve_path(p, base: Path) -> Path:
    q = Path(os.path.expandvars(os.path.expanduser(str(p))))
    return Path(os.path.normpath(q if q.is_absolute() else base / q))


def show_path(p: Path) -> str:
    """A folder as people should see it: from the launcher's folder when it's inside it."""
    try:
        return str(p.relative_to(APP_DIR)).replace("\\", "/")
    except ValueError:
        return str(p)


MAIN = "main"


def game_versions(game: Game) -> list:
    """[(id, label, game as that version runs)]: the entry itself, then its 'versions'."""
    out = [(MAIN, game.version_label or "Standard", game)]
    known = {f.name for f in fields(Game)} - {"id", "title", "system", "versions"}
    for v in game.versions or []:
        out.append((v["id"], v.get("label", v["id"]), replace(game, **{k: val for k, val in v.items() if k in known})))
    return out


def steam_id(link: str | None) -> str | None:
    m = re.match(r"steam://rungameid/(\d+)$", link or "")
    return m.group(1) if m else None


def find_rom(romdir: Path, rom: str, exts: list) -> Path | None:
    for e in exts:
        found = sorted(romdir.glob(rom + e))
        if found:
            return found[0]
    return None


def file_hint(name: str) -> str:
    return name.replace("*", " ...")


def not_there(path: Path) -> str | None:
    """Why a file can't be reached, when its whole drive is missing."""
    if path.drive and not Path(path.drive + "\\").exists():
        return f"Drive {path.drive} isn't connected"
    return None


def any_file(choices: str, base: Path) -> bool:
    for c in choices.split("|"):
        p = resolve_path(c, base)
        if "*" in p.name:
            try:
                if next(p.parent.glob(p.name), None):
                    return True
            except OSError:
                pass
        elif p.exists():
            return True
    return False


def missing_needs(game: Game, folder: Path) -> str:
    """What the game has nothing to do without, when that isn't there: "it has no routes"."""
    return "; ".join(n.get("say") or f"it has no {n['what']}" for n in game.needs or [] if not any_file(n["file"], folder))


def plan_launch(game: Game, config: Config, apps: dict) -> LaunchPlan:
    """What starting the game takes, or in words what is missing."""
    if app := steam_id(game.link):
        a = apps.get(app)
        if a is None or not a.installed:
            return LaunchPlan([game.link], APP_DIR, None, game.url, game.link, installed=False)
        warning = "Steam has an update waiting and installs it first" if a.update_waiting else ""
        return LaunchPlan([game.link], APP_DIR, None, game.url, game.link, a.folder, warning=warning)
    if game.shortcut:
        lnk = resolve_path(game.shortcut, APP_DIR)
        if not lnk.is_file():
            return LaunchPlan(None, None, not_there(lnk) or f"Shortcut not found: {show_path(lnk)}", game.url)
        if game.magician:
            target = steam.magician_target(game.magician)
            if target is None:
                return LaunchPlan(None, None, "DisplayMagician doesn't have this shortcut (any more)", game.url)
            if not target.is_file():
                return LaunchPlan(None, None, f"DisplayMagician looks for {target}, which isn't there: "
                                              "edit the shortcut there", game.url)
        folder = resolve_path(game.track, APP_DIR) if game.track else lnk.parent
        return LaunchPlan([str(lnk)], lnk.parent, None, game.url, str(lnk), folder)
    emu = {}
    if game.emulator:
        emu = config.emulators.get(game.emulator)
        if emu is None:
            return LaunchPlan(None, None, f"Unknown emulator '{game.emulator}' in launcher.json", game.url)
    exe = game.exe or emu.get("exe")
    if not exe:
        return LaunchPlan(None, None, f"Say where it is: \"id\": \"{game.id}\" and \"exe\" in local-games.json", game.url)
    exe_path = resolve_path(exe, APP_DIR)
    if not exe_path.is_file():
        return LaunchPlan(None, None, not_there(exe_path)
                          or f"{emu.get('name', exe_path.name)} not found: it should be in {show_path(exe_path.parent)}",
                          game.url)
    values = {"exe_dir": str(exe_path.parent), "rom_file": ""}
    if game.rom:
        romdir = resolve_path(emu.get("romdir", "."), exe_path.parent)
        rom = find_rom(romdir, game.rom, emu.get("rom_ext", [""]))
        if rom is None:
            return LaunchPlan(None, None, f"Missing {file_hint(game.rom)} ({', '.join(emu.get('rom_ext', []))}): "
                                          f"put it in {show_path(romdir)}", game.url)
        values["rom_file"] = str(rom)
    template = game.args if game.args is not None else emu.get("args", [])
    cmd = [str(exe_path), *(str(a).format(**values) for a in template)]
    lacks = missing_needs(game, exe_path.parent)
    return LaunchPlan(cmd, resolve_path(game.cwd or exe_path.parent, APP_DIR), None, game.url,
                      folder=exe_path.parent, warning=f"Starts, but {lacks}" if lacks else "")


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        proc.terminate()


# ---------------------------------------------------------------------------
# Which controller a game wants, and whether that is what's plugged in


@dataclass
class Advice:
    ok: bool
    short: str  # for the game's details
    lines: list = field(default_factory=list)  # for the question before it starts


def best_mode(game: Game) -> str | None:
    return next(iter(game.modes), None)


def how_to_switch(mode: str) -> str:
    hold = mascon.MODES[mode].hold if mode in mascon.MODES else ""
    return (f"On a modded Densha de Go! Plug & Play: unplug it, hold {hold}, and plug it in again until it shakes."
            if hold else "")


def advise(game: Game, controller) -> Advice:
    """The plugged-in train controller against what the game takes."""
    best = best_mode(game)
    if controller is None:
        return Advice(True, "no train controller")
    now = controller.mode_name
    if controller.mode_id in game.modes:
        return Advice(True, f"{SHORT_NAMES.get(controller.mode_id, now)}: works, {game.modes[controller.mode_id]}")
    also = (game.control or {}).get("also") or "keyboard"
    if not best:
        return Advice(False, f"{now}: this game can't read it",
                      [f"{game.title} can't read your train controller.", f"It is played with: {also}.",
                       "What else could be done: Menu > Controller help for this game."])
    names = " or ".join(f"{mascon.MODE_NAMES[m]}" for m in list(game.modes)[:2])
    return Advice(False, f"{now}: not the one this game takes",
                  [f"Your controller is plugged in as: {now}.", f"{game.title} works with: {names}.",
                   how_to_switch(best), f"Also: {also}."])


def control_rows(game: Game, controller) -> list:
    """The controller table in a game's details: [(label, text, colour)]."""
    c = game.control or {}
    best = best_mode(game)
    a = advise(game, controller)
    rows = [("Best with", f"{mascon.MODE_NAMES[best]}, {game.modes[best]}" if best else
             f"{c.get('also', 'keyboard')} (no train controller)", TEXT),
            ("Plugged in", a.short, (GREEN if a.ok else AMBER) if controller else DIM)]
    if c.get("handles"):
        rows.append(("Handles", c["handles"], TEXT))
    if best:
        rows.append(("Also", ", ".join([SHORT_NAMES.get(m, m) for m in list(game.modes)[1:3]]
                                       + [c.get("also", "keyboard")]), TEXT))
    return rows


SHORT_NAMES = {"zuiki": "ZUIKI", "dgoc44u": "DGOC-44U", "dgc255": "DGC-255", "generic": "Generic mode",
               "ps1": "PlayStation controller", "n64": "Nintendo 64 controller", "saturn": "Saturn controller",
               "dreamcast": "Dreamcast controller"}


def help_text(game: Game) -> list:
    """Controller help: the whole story for one game, with where it comes from."""
    c = game.control or {}
    out = []
    if game.modes:
        out.append("Works with: " + "; ".join(f"{mascon.MODE_NAMES[m]}: {how}" for m, how in game.modes.items()) + ".")
        if hold := how_to_switch(best_mode(game)):
            out.append(hold)
    out += c.get("setup") or []
    if c.get("unverified"):
        out.append("Not checked: " + " ".join(c["unverified"]))
    if c.get("sources"):
        out.append("From: " + "; ".join(c["sources"]))
    return out


# ---------------------------------------------------------------------------
# The menu's keys

REPEATING = {"left", "right", "up", "down", "prev_tab", "next_tab"}
KEY_SELECT, KEY_BACK, KEY_QUIT = "Enter", "Esc", "hold Esc"
VK_ESCAPE = 0x1B

# ---------------------------------------------------------------------------
# Drawing helpers

_fonts: dict = {}
_text_cache: dict = {}


def font(size: int, bold: bool = False, japanese: bool = False) -> pygame.font.Font:
    key = (size, bold, japanese)
    if key not in _fonts:
        names = "yugothicui,yugothic,meiryo,msgothic" if japanese else "segoeui,arial,helvetica,dejavusans"
        _fonts[key] = pygame.font.SysFont(names, size, bold=bold)
    return _fonts[key]


def text(s: str, size: int, color=TEXT, bold: bool = False) -> pygame.Surface:
    key = (s, size, color, bold)
    surf = _text_cache.get(key)
    if surf is None:
        if len(_text_cache) > 600:
            _text_cache.clear()
        surf = font(size, bold, any(ord(c) > 0x2E80 for c in s)).render(s, True, color)
        _text_cache[key] = surf
    return surf


def wrap(s: str, size: int, width: int, bold: bool = False) -> list:
    f = font(size, bold)
    lines, line = [], ""
    for word in s.split():
        trial = f"{line} {word}".strip()
        if f.size(trial)[0] <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def hex_color(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t: float):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def rounded(surf: pygame.Surface, radius: int) -> pygame.Surface:
    out = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    out.blit(surf, (0, 0))
    mask = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=radius)
    out.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    return out


def blit_center(dst, surf, cx, y):
    dst.blit(surf, (cx - surf.get_width() // 2, y))


# ---------------------------------------------------------------------------
# The launcher


class Job:
    """One background task (an install, an update, a picture download) with a status line."""

    def __init__(self, title: str, fn):
        self.title, self.fn = title, fn
        self.lock = threading.Lock()
        self.message, self.fraction = title, None
        self.installing = False
        self.result = None
        self.finished = False
        self.thread = threading.Thread(target=self.work, name="job", daemon=True)

    def start(self) -> "Job":
        self.thread.start()
        return self

    def status(self, msg: str, frac=None):
        with self.lock:
            self.message, self.fraction = msg, frac
            self.installing = msg.startswith(("Downloading", "Installing", "Updating"))

    def work(self):
        try:
            result = self.fn(self.status)
        except Exception as e:  # never take the launcher down
            log(f"{self.title}: {e!r}")
            result = f"{self.title}: {e}"
        with self.lock:
            self.result, self.finished, self.installing = result, True, False

    def wait(self, timeout: float = 300):
        if self.thread.is_alive():
            self.thread.join(timeout)


class App:
    def __init__(self, windowed: bool = False, headless: bool = False):
        self.headless = headless
        self.config = load_config()
        flags = 0 if headless else pygame.SCALED
        self.fullscreen = bool(self.config.settings.get("start_fullscreen", True)) and not windowed and not headless
        if self.fullscreen:
            flags |= pygame.FULLSCREEN
        if not headless:
            try:  # before the window opens, so its taskbar button has it from the start
                pygame.display.set_icon(pygame.transform.smoothscale(pygame.image.load(str(ICON_PATH)), (64, 64)))
            except (pygame.error, FileNotFoundError):
                pass
        self.screen = pygame.display.set_mode((W, H), flags)
        pygame.display.set_caption("ArcadeTrains")
        pygame.key.set_repeat(400, 110)
        pygame.mouse.set_visible(False)
        self.clock = pygame.time.Clock()

        self.devices = {} if headless else mascon.load_controls(CONTROLS_PATH)
        self.pads = mascon.Pads(self.devices)
        if not headless:
            self.pads.open_all()
        self.held_keys: set = set()
        self.esc_guard = False  # Esc closed a game and is still down: it mustn't open the Menu too

        self.state = "browse"
        self.alive = True
        self.art_style = "best"
        self.crt_on = bool(self.config.settings.get("crt", True))
        self.helpers_on = bool(self.config.settings.get("helpers", True))
        self.tab = 0
        self.sel: dict = {}
        self.first_row: dict = {}
        self.row_scroll = 0.0
        self.scroll = 0.0
        self.view = "grid"
        self.menu_index = 0
        self.menu_top = 0
        self.swing_from: tuple | None = None  # where the selection was before the handle left neutral
        self.learner: mascon.Learner | None = None
        self.proc: subprocess.Popen | None = None  # the game, when the launcher started it itself
        self.follow: steam.FolderRun | None = None  # the game, when Steam or a shortcut did
        self.watch: steam.FolderRun | None = None  # its folder, for a PC game that restarts itself as a new program
        self.bridge = None  # what hands the notches to an emulator that can't read the controller
        self.closing: threading.Thread | None = None
        self.running_game: Game | None = None
        self.run_time = 0.0
        self.run_pids: set = set()
        self.pids_age = 0.0
        self.combo_held = 0.0
        self.toast_msg, self.toast_time = "", 0.0
        self.key_actions: list = []
        self.cards: dict = {}
        self.bg_cache: dict = {}
        self.plans_age = 0.0
        self.builds: dict = {}  # game id -> chosen version id, when not the first
        self.notice: tuple | None = None  # (title, paragraphs) shown over everything
        self.notice_top = 0
        self.asking: Game | None = None  # something to say before it starts: the wrong controller, DenConv
        self.ask_kind = ""  # "mode" or "helper"
        self.ask_index = 0
        self.job: Job | None = None  # a picture download running in the background
        self.capture: dict | None = None  # Capture title screens, while it runs
        self.build_tabs()
        self.load_state()
        self.refresh_plans()

    # -- data

    def build_tabs(self):
        present = {g.system for g in self.config.games}
        self.tabs = [{"id": "all", "name": "All games", "color": "#5a6478"}]
        self.tabs += [s for s in self.config.systems if s["id"] in present]
        self.system_by_id = {s["id"]: s for s in self.config.systems}
        self.tab = min(self.tab, len(self.tabs) - 1)

    def tab_games(self) -> list:
        t = self.tabs[self.tab]["id"]
        return list(self.config.games) if t == "all" else [g for g in self.config.games if g.system == t]

    def current_game(self) -> Game | None:
        games = self.tab_games()
        if not games:
            return None
        i = self.sel.get(self.tab, 0) % len(games)
        return games[i]

    def version_of(self, g: Game) -> str:
        chosen = self.builds.get(g.id)
        return chosen if chosen in [v[0] for v in game_versions(g)] else MAIN

    def version_label(self, g: Game) -> str:
        vid = self.version_of(g)
        return next(label for i, label, _ in game_versions(g) if i == vid)

    def effective(self, g: Game) -> Game:
        vid = self.version_of(g)
        return next(eg for i, _, eg in game_versions(g) if i == vid)

    def cycle_version(self):
        g = self.current_game()
        ids = [v[0] for v in game_versions(g)]
        new = ids[(ids.index(self.version_of(g)) + 1) % len(ids)]
        self.builds[g.id] = new
        if new == MAIN:
            del self.builds[g.id]
        self.refresh_plans()
        self.save_state()

    def refresh_plans(self):
        apps = steam.installed_apps()
        self.plans = {g.id: plan_launch(self.effective(g), self.config, apps) for g in self.config.games}
        self.plans_age = 0.0

    def reload(self):
        try:
            self.config = load_config()
        except (OSError, ValueError) as e:
            self.toast(f"launcher.json has an error: {e}")
            return
        self.cards.clear()
        self.build_tabs()
        self.refresh_plans()
        self.toast(f"Reloaded: {len(self.config.games)} games")

    def load_state(self):
        try:
            st = json.loads(STATE_PATH.read_text(encoding="utf-8")) if not self.headless else {}
        except (OSError, ValueError):
            st = {}
        self.builds = dict(st.get("builds") or {})
        self.builds.pop("ddgo_arcade", None)  # network access is opt-in each session
        self.triple = bool(st.get("triple", False))
        self.touch = bool(st.get("touch", False))
        self.cabinet = None
        if st.get("pictures") in artwork.STYLES:
            self.art_style = st["pictures"]
        for key, attr in (("crt", "crt_on"), ("helpers", "helpers_on")):
            if isinstance(st.get(key), bool):
                setattr(self, attr, st[key])
        self.view = st.get("view") if st.get("view") in VIEWS else self.config.settings.get("view", "grid")
        if self.view not in VIEWS:
            self.view = "grid"
        tab_ids = [t["id"] for t in self.tabs]
        if st.get("tab") in tab_ids:
            self.tab = tab_ids.index(st["tab"])
            ids = [g.id for g in self.tab_games()]
            if st.get("game") in ids:
                self.sel[self.tab] = ids.index(st["game"])
        self.keep_selection_visible()
        self.row_scroll = float(self.first_row.get(self.tab, 0))
        self.scroll = float(self.sel.get(self.tab, 0))

    def save_state(self):
        if self.headless:
            return
        g = self.current_game()
        st = {"triple": self.triple, "touch": self.touch, "view": self.view, "tab": self.tabs[self.tab]["id"], "game": g.id if g else None, "builds": self.builds,
              "pictures": self.art_style, "crt": self.crt_on, "helpers": self.helpers_on}
        try:
            STATE_PATH.write_text(json.dumps(st, indent=2), encoding="utf-8")
        except OSError:
            pass

    def cycle_art_style(self):
        styles = artwork.STYLES
        self.art_style = styles[(styles.index(self.art_style) + 1) % len(styles)]
        self.cards.clear()
        self.save_state()

    def toggle_view(self):
        self.view = VIEWS[(VIEWS.index(self.view) + 1) % len(VIEWS)]
        self.scroll = float(self.sel.get(self.tab, 0))
        self.keep_selection_visible()
        self.row_scroll = float(self.first_row.get(self.tab, 0))
        self.save_state()

    def toast(self, msg: str):
        self.toast_msg, self.toast_time = msg, 4.0

    def color_of(self, system_id: str):
        return hex_color(self.system_by_id.get(system_id, {}).get("color", "#777777"))

    # -- learn your controls

    def start_learn(self):
        if not self.pads.all():
            self.toast("No controller found: plug it in first")
            return
        self.learner = mascon.Learner(self.pads)
        self.state = "learn"

    def learn_key(self, key):
        """The keyboard skips and cancels, so the controller is free to be learned."""
        if key == pygame.K_ESCAPE:
            self.finish_learn(cancelled=True)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            self.learner.skip()

    def finish_learn(self, cancelled: bool):
        if cancelled:
            self.toast("Nothing changed")
        else:
            key, entry = self.learner.result()
            self.devices[key] = entry
            self.pads.relearn(self.devices)
            self.save_devices()
            self.toast(f"Learned: {entry['name']}")
        self.learner = None
        self.pads.reset()
        self.state = "browse"

    def save_devices(self):
        if self.headless:
            return
        try:
            mascon.save_controls(CONTROLS_PATH, self.devices)
        except OSError as e:
            log(f"controls: {e}")

    def forget_learned(self):
        for c in self.pads.all():
            self.devices.pop(mascon.device_key(c.js), None)
        self.pads.relearn(self.devices)
        self.save_devices()
        self.toast("Back to the usual buttons")

    # -- starting and ending games

    def toggle_crt(self):
        self.crt_on = not self.crt_on
        self.save_state()

    def toggle_helpers(self):
        self.helpers_on = not self.helpers_on
        self.save_state()

    def set_crt(self, eg: Game, plan: LaunchPlan) -> bool:
        """Put the CRT filter in place, or take it away; whether it's on."""
        emu = self.config.emulators.get(eg.emulator or "", {})
        c = eg.crt if eg.crt is not None else emu.get("crt")
        if not isinstance(c, dict):
            return False
        if c.get("beside_game") and not self.config.settings.get("crt_beside_games"):
            return False  # it would put files in the game's own folder: only when you said so (local-games.json)
        if not c.get("dll"):  # the emulator has its own
            return self.crt_on
        try:
            return crt.apply(Path(plan.cmd[0]).parent, APP_DIR / "Emulators" / "ReShade", c, self.crt_on, screen.size()[1])
        except OSError as e:
            log(f"{eg.id}: CRT filter: {e!r}")
            return False

    def start_command(self, eg: Game, plan: LaunchPlan) -> tuple:
        """(command, environment) with the CRT filter and your controller; sets self.bridge."""
        on = self.set_crt(eg, plan)
        self.bridge = None
        emu = self.config.emulators.get(eg.emulator or "", {})
        if emu.get("input") not in emus.WRITERS:
            return plan.cmd, dict(os.environ)
        c = self.pads.main()
        if c and c.mode_id not in eg.modes:
            c = None  # it can't use this one: the keyboard then
        order = self.pads.order_index(c) if c else 0
        try:
            args, env, self.bridge = emus.prepare(emu["input"], Path(plan.cmd[0]), c, order, self.pads.all(),
                                                  {**(eg.opts or {}), "crt": on})
        except (OSError, ValueError, KeyError) as e:
            log(f"{eg.id}: couldn't hand over the controller: {e!r}")
            return plan.cmd, dict(os.environ)
        return [plan.cmd[0], *args, *plan.cmd[1:]], {**os.environ, **env}

    def helper_for(self, eg: Game) -> dict | None:
        """The helper that must run beside this game with the plugged-in controller."""
        h = self.config.helpers.get(eg.helper or "")
        c = self.pads.main()
        return h if h and self.helpers_on and c and c.mode_id in h.get("modes", []) else None

    def helper_missing(self, eg: Game) -> dict | None:
        """That helper, when it isn't running. DenConv asks Windows for administrator rights, so the launcher can
        open it but never close it: it stays until you close it."""
        h = self.helper_for(eg)
        if h and resolve_path(h["exe"], APP_DIR).name.lower() not in steam.process_names():
            return h
        return None

    def open_helper(self, h: dict):
        self.open_tool(resolve_path(h["exe"], APP_DIR), h.get("setup", ""))

    def game_in_front(self, dt: float) -> bool:
        """Whether the running game has the keyboard: its keys never go to another program."""
        self.pids_age -= dt
        if self.pids_age <= 0 and self.proc:
            self.run_pids, self.pids_age = artwork.process_tree(self.proc.pid), 1.0
        elif self.follow:
            self.run_pids = self.follow.pids
        pid = ctypes.c_ulong()
        u32 = ctypes.windll.user32
        u32.GetForegroundWindow.restype = ctypes.c_void_p
        u32.GetWindowThreadProcessId(ctypes.c_void_p(u32.GetForegroundWindow()), ctypes.byref(pid))
        return pid.value in self.run_pids

    def choose(self, game: Game):
        """The start button: says so first when the plugged-in controller isn't one this game takes."""
        plan = self.plans.get(game.id)
        if plan and plan.ready and plan.installed:
            eg = self.effective(game)
            kind = "mode" if not advise(eg, self.pads.main()).ok else "helper" if self.helper_missing(eg) else ""
            if kind:
                self.ask(game, kind)
                return
        self.launch(game)

    def finish_cabinet(self):
        session, self.cabinet = self.cabinet, None
        if session:
            try:
                session.close()
            except Exception as e:
                log(f"Arcade cleanup: {e}")
                self.notice = ("Check your display settings", [str(e)])

    def launch(self, game: Game):
        self.state = "browse"
        eg = self.effective(game)
        plan = self.plans[game.id] = plan_launch(eg, self.config, steam.installed_apps())
        if not plan.ready:
            self.toast(plan.problem or "Can't start this game")
            return
        self.follow = None
        if plan.link:
            try:
                if not plan.installed:  # its page in Steam: to install it, or to get it
                    os.startfile(plan.link.replace("rungameid", "store"))
                    self.toast(f"{game.title} isn't installed: its page opens in Steam")
                    return
                self.follow = steam.FolderRun(plan.folder)
                os.startfile(plan.link)
            except OSError as e:
                self.follow = None
                self.toast(f"Couldn't start {game.title}: {e}")
                return
            self.proc = None
            log(f"{game.id}: started through {'Steam' if steam_id(plan.link) else 'its shortcut'}, "
                f"following {show_path(plan.folder)}")
        else:
            cmd, env = self.start_command(eg, plan)
            self.watch = None if eg.emulator else steam.FolderRun(Path(cmd[0]).parent)
            try:
                if (eg.opts or {}).get("cabinet"):
                    self.cabinet = cabinet.Session()
                    cmd = [*cmd, *self.cabinet.prepare(cmd[0], eg.opts, self.triple, self.touch)]
                self.proc = subprocess.Popen(cmd, cwd=str(plan.cwd), env=env)
            except (OSError, ValueError, KeyError) as e:
                self.finish_cabinet()
                if getattr(e, "winerror", 0) == 740:
                    self.toast(f"{game.title} asks for administrator rights: run the launcher as administrator for it")
                else:
                    self.toast(f"Couldn't start {game.title}: {e}")
                log(f"{game.id}: {e}")
                return
            log(f"{game.id}: started {subprocess.list2cmdline(cmd)}")
        self.running_game = game
        self.run_pids, self.pids_age, self.run_time, self.combo_held = set(), 0.0, 0.0, 0.0
        self.state = "running"
        self.set_window_visible(False)

    def hand_over(self) -> bool:
        """The program the launcher started has ended: if the game goes on as another program from its folder
        (Densha de Go! Final starts itself again), follows that instead. Waits a few seconds for it."""
        w, self.watch = self.watch, None
        if not w:
            return False
        w.time, w.PATIENCE, w.handover = 0.0, 6.0, True
        self.proc, self.follow = None, w
        log(f"{self.running_game.id if self.running_game else 'game'}: its program ended; "
            f"following {show_path(w.folder)} for a while")
        return True

    def close_game(self):
        """Ends the running game: asks it first when the launcher only follows it. Never anything else."""
        if self.closing:
            return

        def work():
            if self.follow:
                self.follow.close()
            elif self.proc:
                kill_tree(self.proc)

        self.closing = threading.Thread(target=work, daemon=True)
        self.closing.start()

    def game_ended(self, killed: bool):
        self.finish_cabinet()
        title = self.running_game.title if self.running_game else "The game"
        never = bool(self.follow and self.follow.never_came and not getattr(self.follow, "handover", False))
        log(f"{title}: {'closed' if killed else 'never came up' if never else 'ended'} after {self.run_time:.0f} s")
        if self.bridge:
            self.bridge.release()
        self.proc = self.follow = self.watch = self.bridge = self.closing = self.running_game = None
        self.set_window_visible(True)
        self.state = "browse"
        self.esc_guard, self.held_keys, self.key_actions = True, set(), []
        self.pads.reset()
        self.refresh_plans()
        if killed:
            self.toast(f"Closed {title}")
        elif never:
            self.toast(f"{title} didn't come up: look at Steam, it may be updating it")

    def set_window_visible(self, visible: bool):
        if self.headless:
            return
        try:
            win = pygame.Window.from_display_module()
            if visible:
                win.show()
                win.restore()
                win.focus()
            else:
                win.hide()
        except (AttributeError, pygame.error):
            if not visible:
                pygame.display.iconify()

    def toggle_fullscreen(self):
        pygame.display.toggle_fullscreen()
        self.fullscreen = not self.fullscreen

    # -- events

    KEYMAP = {
        pygame.K_LEFT: "left", pygame.K_a: "left",
        pygame.K_RIGHT: "right", pygame.K_d: "right",
        pygame.K_UP: "up", pygame.K_w: "up",
        pygame.K_DOWN: "down", pygame.K_s: "down",
        pygame.K_PAGEUP: "prev_tab", pygame.K_q: "prev_tab",
        pygame.K_PAGEDOWN: "next_tab", pygame.K_e: "next_tab",
        pygame.K_RETURN: "select", pygame.K_KP_ENTER: "select", pygame.K_SPACE: "select",
        pygame.K_ESCAPE: "back", pygame.K_BACKSPACE: "back",
    }

    def handle_event(self, ev):
        if ev.type == pygame.QUIT:
            self.quit()
        elif ev.type == pygame.JOYDEVICEADDED:
            before = self.pads.main()
            self.pads.add(ev.device_index)
            c = self.pads.main()
            if c and c is not before and self.state in ("browse", "menu"):
                self.toast(f"Controller: {c.mode_name}")
        elif ev.type == pygame.JOYDEVICEREMOVED:
            self.pads.remove(ev.instance_id)
            if self.learner and self.learner.controller and self.learner.controller not in self.pads.all():
                self.finish_learn(cancelled=True)
        elif ev.type == pygame.KEYDOWN:
            if ev.key == pygame.K_F11:
                self.toggle_fullscreen()
            elif ev.key == pygame.K_F2 and self.state == "browse":
                self.start_learn()
            elif self.state == "learn":
                if ev.key not in self.held_keys:
                    self.learn_key(ev.key)
            elif ev.key in self.KEYMAP:
                a = self.KEYMAP[ev.key]
                if (a in REPEATING or ev.key not in self.held_keys) and not (ev.key == pygame.K_ESCAPE and self.esc_guard):
                    self.key_actions.append(a)
            self.held_keys.add(ev.key)
        elif ev.type == pygame.KEYUP:
            self.held_keys.discard(ev.key)

    def quit_held(self) -> bool:
        return artwork.key_down(VK_ESCAPE) or self.pads.quit_held()

    def update_running(self, dt: float):
        self.run_time += dt
        if self.closing:
            if not self.closing.is_alive():
                self.game_ended(killed=True)
            return
        if self.follow:
            if self.follow.update(dt) == "ended":
                self.game_ended(killed=False)
                return
        elif self.proc is None or self.proc.poll() is not None:
            if not self.hand_over():
                self.game_ended(killed=False)
                return
        if self.bridge:
            c = self.pads.main()
            if c:
                self.bridge.update(c.read(), dt, self.game_in_front(dt))
        if self.cabinet and self.run_time >= self.cabinet.next_check:
            self.cabinet.next_check = self.run_time + 0.6
            pids = {self.proc.pid} if self.proc else self.follow.pids
            try:
                self.cabinet.desktop.place(artwork.game_window(pids))
            except OSError as e:
                log(f"Arcade window: {e}")
                self.notice = ("Arcade display", [str(e)])
        if self.quit_held():
            self.combo_held += dt
            if self.combo_held >= float(self.config.settings.get("exit_hold_seconds", 1.5)):
                self.close_game()
        else:
            self.combo_held = 0.0

    def update(self, dt: float):
        if self.toast_time > 0:
            self.toast_time -= dt
        if self.esc_guard and not artwork.key_down(VK_ESCAPE):
            self.esc_guard = False
        if self.job and self.job.finished:
            self.toast(str(self.job.result))
            self.job = None
            self.cards.clear()
        if self.state == "running":
            self.update_running(dt)
            return
        if self.state == "learn":
            self.learner.update(dt)
            if self.learner.done:
                self.finish_learn(cancelled=False)
            return
        actions, self.key_actions = self.key_actions + self.pads.update(dt), []
        if self.state == "capture":
            self.update_capture(dt, actions)
            return
        for a in actions:
            self.action(a)
        self.plans_age += dt
        if self.plans_age > 5.0:
            self.refresh_plans()

    def action(self, a: str):
        """One step from the keyboard, the buttons or the handle, for whatever is on the screen."""
        if a == "swing":  # the handle leaves neutral: emergency brings the selection back here
            self.swing_from = (self.state, self.tab, self.sel.get(self.tab, 0), self.menu_index, self.notice_top)
            return
        if a == "park":
            if self.swing_from and self.swing_from[:2] == (self.state, self.tab):
                _, tab, self.sel[tab], self.menu_index, self.notice_top = self.swing_from
                self.keep_selection_visible()
            self.swing_from = None
            return
        if self.notice:
            self.notice_action(a)
        elif self.state == "browse":
            self.browse_action({"next": "right", "prev": "left"}.get(a, a))
        elif self.state == "ask":
            self.ask_action(a)
        elif self.state == "menu":
            self.menu_action({"next": "down", "prev": "up"}.get(a, a))

    def ask_options(self) -> list:
        """[(label, what it does)] of the question before a game."""
        game = self.asking
        back = ("Go back", lambda: None)
        if self.ask_kind == "helper":
            h = self.helper_missing(self.effective(game))
            if not h:  # it runs now
                return [("Start", lambda: self.launch(game)), back]
            return [(f"Open {h['name']}", lambda: (self.open_helper(h), self.ask(game, "helper"))),
                    ("Start without it", lambda: self.launch(game)), back]
        good = advise(self.effective(game), self.pads.main()).ok and self.pads.main()
        return [("Start" if good else "Start anyway", lambda: self.choose_again(game)), back]

    def ask(self, game: Game, kind: str):
        self.asking, self.ask_kind, self.ask_index, self.state = game, kind, 0, "ask"

    def choose_again(self, game: Game):
        """Past the controller question: DenConv may still be missing."""
        if self.helper_missing(self.effective(game)):
            self.ask(game, "helper")
        else:
            self.launch(game)

    def ask_action(self, a: str):
        options = self.ask_options()
        if a in ("right", "down", "next"):
            self.ask_index = min(len(options) - 1, self.ask_index + 1)
        elif a in ("left", "up", "prev"):
            self.ask_index = max(0, self.ask_index - 1)
        elif a == "back":
            self.asking, self.state = None, "browse"
        elif a == "select":
            _, do = options[min(self.ask_index, len(options) - 1)]
            self.asking, self.state = None, "browse"
            do()  # may ask again

    def notice_action(self, a: str):
        if a in ("select", "back"):
            self.notice, self.notice_top = None, 0
        elif a in ("down", "right", "next", "next_tab"):
            self.notice_top += 1  # draw_notice keeps it inside the text
        elif a in ("up", "left", "prev", "prev_tab"):
            self.notice_top = max(0, self.notice_top - 1)

    def browse_action(self, a: str):
        games = self.tab_games()
        n = len(games)
        i = self.sel.get(self.tab, 0)
        if self.view == "carousel" and a in ("up", "down"):
            a = "prev_tab" if a == "up" else "next_tab"
        if a in ("left", "right") and n:
            # Left and right run through the games in order (in the grid, reading order), wrapping at the ends.
            j = (i + (1 if a == "right" else -1)) % n
            if abs(j - i) > 1:  # wrapped: jump instead of sliding past every game
                self.scroll = float(j)
            self.sel[self.tab] = j
        elif a == "up" and n and i >= COLS:
            self.sel[self.tab] = i - COLS
        elif a == "down" and n:
            if i + COLS < n:
                self.sel[self.tab] = i + COLS
            elif i // COLS < (n - 1) // COLS:  # the row below is shorter
                self.sel[self.tab] = n - 1
        elif a in ("prev_tab", "next_tab"):
            self.tab = (self.tab + (1 if a == "next_tab" else -1)) % len(self.tabs)
            self.row_scroll = float(self.first_row.get(self.tab, 0))
            self.scroll = float(self.sel.get(self.tab, 0))
        elif a == "select":
            g = self.current_game()
            if g:
                self.save_state()
                self.choose(g)
        elif a == "back":
            self.state = "menu"
            self.menu_index = 0
        self.keep_selection_visible()

    def keep_selection_visible(self):
        n = len(self.tab_games())
        rows = max(1, math.ceil(n / COLS))
        sel_row = self.sel.get(self.tab, 0) // COLS
        first = self.first_row.get(self.tab, 0)
        if sel_row < first:
            first = sel_row
        elif sel_row >= first + ROWS_VISIBLE:
            first = sel_row - ROWS_VISIBLE + 1
        self.first_row[self.tab] = max(0, min(first, rows - ROWS_VISIBLE))

    def toggle_cabinet(self, field):
        setattr(self, field, not getattr(self, field))
        self.save_state()

    def card_info(self, folder):
        try:
            number = (folder / "card.txt").read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeError):
            number = ""
        self.notice = ("Private player card", [
            number or "No card yet. Start online and insert your card first.",
            "Press = or numpad + in the game. The server owner must allow your PC.",
            "After your first login, open the player page from this menu. Keep the ID private."])

    def menu_items(self) -> list:
        g = self.current_game()
        c = self.pads.main()
        items = [("Back to games", lambda: setattr(self, "state", "browse"))]
        if g:
            eg = self.effective(g)
            items.append(("Controller help for this game", lambda: self.show_help(g)))
            if (eg.opts or {}).get("cabinet"):
                items += [
                    (f"Play: {self.version_label(g)}", self.cycle_version),
                    ("Driving screens: " + ("Three" if self.triple else "One"), lambda: self.toggle_cabinet("triple")),
                    ("Touch panel: " + ("Auto-detect" if self.touch else "Off"), lambda: self.toggle_cabinet("touch")),
                    ("Start with these settings", lambda: self.choose(g)),
                    ("Show my private card ID", lambda: self.card_info(resolve_path(eg.exe, APP_DIR).parent)),
                ]
                if eg.opts.get("player_page"):
                    items.append(("Open player page", lambda: self.open_page(eg.opts["player_page"])))
            elif len(game_versions(g)) > 1:
                items.append((f"Version: {self.version_label(g)}", self.cycle_version))
            plan = self.plans.get(g.id)
            if plan and plan.folder and not plan.link:
                for t in eg.tools or []:
                    items.append((f"{t['label']} ({t['file']})", lambda t=t: self.open_tool(plan.folder / t["file"])))
            h = self.config.helpers.get(eg.helper or "")
            if h:
                items.append((f"Open {h['name']} to set it up",
                              lambda: self.open_tool(resolve_path(h["exe"], APP_DIR), h.get("setup", ""))))
            url = eg.url or self.config.emulators.get(eg.emulator or "", {}).get("url")
            if url:
                items.append(("Open its web page", lambda: self.open_page(url)))
        learned = any(mascon.device_key(x.js) in self.devices for x in self.pads.all())
        items += [
            (f"Learn your controls ({SHORT_NAMES.get(c.mode_id, c.name) if c else 'no train controller'})",
             self.start_learn),
            *([("Forget what was learned", self.forget_learned)] if learned else []),
            ("Controller modes of the Plug & Play", self.show_modes),
            ("Find installed Steam train games", self.find_games),
            (f"Remind me of DenConv with the old PC games: {'yes' if self.helpers_on else 'no'}", self.toggle_helpers),
            (f"CRT filter: {'on' if self.crt_on else 'off'}", self.toggle_crt),
            ("Download pictures (libretro)", self.download_pictures),
            ("Capture this game's title screen", lambda: self.start_capture([g] if g else [])),
            ("Capture missing title screens", self.capture_missing),
            (f"View: {self.view}", self.toggle_view),
            (f"Pictures: {artwork.STYLE_NAMES[self.art_style]}", self.cycle_art_style),
            ("Reload launcher.json", lambda: (self.reload(), setattr(self, "state", "browse"))),
            (f"Fullscreen: {'on' if self.fullscreen else 'off'}", self.toggle_fullscreen),
            ("Quit launcher", self.quit),
        ]
        return items

    def show_help(self, g: Game):
        self.notice, self.notice_top = (f"{g.title}: controller", help_text(self.effective(g))), 0

    def show_modes(self):
        lines = ["A Densha de Go! Plug & Play with Marc Riera's ddgo-pnp-controller chooses its mode by the buttons you "
                 "hold while you plug it in. Keep holding until it shakes."]
        lines += [f"{m.hold}: {m.name}" for m in mascon.MODES.values() if m.hold]
        lines.append("The PlayStation 2 modes (B, C and D) are not joysticks for Windows, so this launcher can't see them.")
        self.notice, self.notice_top = ("Controller modes", lines), 0

    def open_tool(self, exe: Path, hint: str = ""):
        """A game's own calibration tool, or DenConv: a separate window, which the mouse works."""
        if not exe.is_file():
            self.toast(f"{exe.name} isn't in {show_path(exe.parent)}")
            return
        try:
            os.startfile(str(exe), cwd=str(exe.parent))
        except OSError as e:
            self.toast(f"Couldn't open {exe.name}: {e}")
            return
        log(f"opened {exe}")
        if self.fullscreen and not self.headless:
            pygame.display.iconify()
        self.toast(hint or f"Opened {exe.name}: use the mouse there, then come back")

    def find_games(self):
        """Adds cards to local-games.json for installed Steam games that look like train games."""
        have = {steam_id(g.link) for g in self.config.games} | self.config.not_trains
        found = steam.find_trains(steam.installed_apps(), have)
        if not found:
            self.toast("No new train games found in your Steam libraries")
            return
        try:
            data = json.loads(LOCAL_PATH.read_text(encoding="utf-8")) if LOCAL_PATH.is_file() else {}
            data.setdefault("games", []).extend(
                {"id": f"steam_{a.id}", "title": a.name, "system": "pc", "link": f"steam://rungameid/{a.id}",
                 "url": f"https://store.steampowered.com/app/{a.id}/",
                 "control": {"also": "see its Steam page", "setup": ["Found in your Steam library by its name. Nobody has "
                             "looked up yet which controllers it takes: see its page in Steam."]}} for a in found)
            LOCAL_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except (OSError, ValueError) as e:
            self.toast(f"Couldn't write local-games.json: {e}")
            return
        self.reload()
        self.notice = ("New train games", [a.name for a in found] + [
            "They are under Modern PC. To take one out, put its Steam number under \"not_trains\" in local-games.json "
            "and remove its entry there."])

    # -- pictures

    def busy(self) -> bool:
        if self.job and not self.job.finished:
            self.toast(f"Wait: {self.job.title} is still running")
            return True
        return False

    def open_page(self, url: str):
        webbrowser.open(url)
        self.toast(f"Opened {url}")

    def download_pictures(self):
        if self.busy():
            return
        games = [g for g in self.config.games if g.libretro]

        def work(status):
            got = 0
            for i, g in enumerate(games):
                status(f"Pictures: {g.title}", i / max(1, len(games)))
                if artwork.download_libretro(ART_DIR, g.id, g.libretro):
                    got += 1
            return (f"Downloaded {got} pictures from libretro" +
                    (f" ({len(games) - got} not found)" if got < len(games) else "") +
                    ". Capture title screens for the rest")

        self.job = Job("Pictures", work).start()
        self.state = "browse"

    def find_picture(self, g: Game) -> Path | None:
        """Yours, captured or downloaded; else the one Steam keeps for a game in your library."""
        p = artwork.find_art(ART_DIR, g.id, self.art_style)
        if p is None and self.art_style == "best" and (app := steam_id(g.link)):
            p = steam.steam_picture(app)
        return p

    def capture_missing(self):
        self.start_capture([g for g in self.config.games if self.find_picture(g) is None])

    # Capture title screens: each game starts, waits for its title screen, has its window's picture taken and is
    # closed. Between games the launcher comes back for a few seconds. Esc (whichever window is in front), the Menu
    # button or the quit combo stops the whole run. Taking the picture and closing a game never hold up the
    # launcher: a game that stops answering is closed after a time limit and the run goes on.
    CAPTURE_GRAB_LIMIT = 20.0  # seconds a window may take to give its picture
    CAPTURE_CLOSE_LIMIT = 10.0  # seconds a game may take to close

    def start_capture(self, games: list):
        if self.headless or os.name != "nt" or self.busy():
            return
        ready = [g for g in games if self.plans.get(g.id) and self.plans[g.id].ready
                 and not (g.opts or {}).get("cabinet") and not self.plans[g.id].link]  # something else starts those
        if not ready:
            self.toast("Nothing to capture: none of these games is ready to start")
            return
        self.capture = {"queue": ready, "proc": None, "game": None, "phase": "gap", "t": 0.0, "wait": 0.0,
                        "tries": 0, "held": 0.0, "made": 0, "tried": 0, "total": len(ready), "stopped": False,
                        "gap": self.capture_gap(), "grab": None, "grab_t": 0.0, "esc": artwork.key_down(VK_ESCAPE)}
        self.state = "capture"

    def capture_gap(self) -> float:
        return float(self.config.settings.get("capture_gap_seconds", 3))

    def capture_stop_wanted(self, c: dict, actions: list, dt: float) -> bool:
        esc = artwork.key_down(0x1B)  # VK_ESCAPE
        pressed, c["esc"] = esc and not c["esc"], esc
        c["held"] = c["held"] + dt if self.pads.quit_held() else 0.0
        return (pressed or "back" in actions
                or c["held"] >= float(self.config.settings.get("exit_hold_seconds", 1.5)))

    def stop_capture(self):
        c = self.capture
        if not c or c["stopped"]:
            return
        c["stopped"] = True
        c["queue"].clear()
        log(f"capture: stopped after {c['tried']} of {c['total']}")
        self.set_window_visible(True)
        if c["proc"] is not None and c["phase"] != "closing":
            self.close_capture_game()

    def close_capture_game(self):
        c = self.capture
        try:
            artwork.kill_tree_async(c["proc"].pid)
        except OSError as e:
            log(f"capture {c['game'].id}: couldn't close it: {e}")
        c.update(phase="closing", t=0.0)

    def update_capture(self, dt: float, actions: list = ()):
        c = self.capture
        if not c["stopped"] and self.capture_stop_wanted(c, list(actions), dt):
            self.stop_capture()
        phase = c["phase"]
        if phase == "closing":
            c["t"] += dt
            if c["proc"].poll() is None and c["t"] < self.CAPTURE_CLOSE_LIMIT:
                return
            if c["proc"].poll() is None:
                log(f"capture {c['game'].id}: still running {self.CAPTURE_CLOSE_LIMIT:.0f} s after closing it")
            c.update(proc=None, phase="gap", gap=self.capture_gap())
            self.set_window_visible(True)
            return
        if phase == "gap":
            if c["stopped"] or not c["queue"]:
                self.finish_capture()
                return
            c["gap"] -= dt
            if c["gap"] > 0:
                return
            g = c["queue"].pop(0)
            plan = plan_launch(self.effective(g), self.config, steam.installed_apps())
            try:
                cmd, env = self.start_command(self.effective(g), plan)
                proc = subprocess.Popen(cmd, cwd=str(plan.cwd), env=env)
            except (OSError, ValueError) as e:
                log(f"capture {g.id}: couldn't start: {e}")
                return
            c.update(proc=proc, game=g, phase="game", t=0.0, tries=0,
                     wait=float(g.capture_after or self.config.settings.get("capture_seconds", 30)))
            c["tried"] += 1
            self.set_window_visible(False)
            return
        c["t"] += dt
        if phase == "grab":
            th, box = c["grab"]
            if th.is_alive():
                if c["t"] - c["grab_t"] > self.CAPTURE_GRAB_LIMIT:
                    log(f"capture {c['game'].id}: its window isn't answering; closed it")
                    self.close_capture_game()
                return
            shot = box.get("shot")
            if "error" in box:
                log(f"capture {c['game'].id}: {box['error']!r}")
            if shot and not artwork.mostly_black(shot[2]):
                self.save_capture(c["game"], shot)
                c["made"] += 1
            elif c["tries"] < 2:  # not up yet, or black: give it a little longer
                c["tries"] += 1
                c["wait"] = c["t"] + 8
                c["phase"] = "game"
                return
            else:
                log(f"capture {c['game'].id}: no picture (no window, or only black)")
            self.close_capture_game()
            return
        if c["proc"].poll() is not None:
            log(f"capture {c['game'].id}: the game closed by itself")
            c.update(proc=None, phase="gap", gap=self.capture_gap())
            self.set_window_visible(True)
            return
        if c["t"] < c["wait"]:
            return
        box: dict = {}
        pid = c["proc"].pid

        def grab():
            try:
                box["shot"] = artwork.capture_process(pid)
            except (OSError, AttributeError, ValueError) as e:
                box["error"] = e

        th = threading.Thread(target=grab, daemon=True)
        c.update(phase="grab", grab=(th, box), grab_t=c["t"])
        th.start()

    def save_capture(self, g: Game, shot: tuple):
        w, h, data = shot
        surf = pygame.image.frombuffer(data, (w, h), "BGRA").copy()
        if w > 960:
            surf = pygame.transform.smoothscale(surf, (960, max(1, round(h * 960 / w))))
        out = ART_DIR / "captured" / f"{g.id}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        pygame.image.save(surf, str(out))
        log(f"capture {g.id}: saved {out}")

    def finish_capture(self):
        c, self.capture = self.capture, None
        self.state = "browse"
        self.set_window_visible(True)
        self.cards.clear()
        self.esc_guard = True
        msg = f"Captured {c['made']} of {c['tried']} title screens"
        if c["stopped"]:
            msg = f"Stopped: captured {c['made']} of {c['total']} title screens"
        self.toast(msg + (" (see launcher.log)" if c["made"] < c["tried"] else ""))

    def quit(self):
        if self.capture and self.capture["proc"] is not None:
            self.close_capture_game()
        self.save_state()
        self.alive = False

    def menu_action(self, a: str):
        items = self.menu_items()
        self.menu_index = min(self.menu_index, len(items) - 1)
        if a in ("left", "up", "prev_tab"):
            self.menu_index = (self.menu_index - 1) % len(items)
        elif a in ("right", "down", "next_tab"):
            self.menu_index = (self.menu_index + 1) % len(items)
        elif a == "select":
            items[self.menu_index][1]()
        elif a == "back":
            self.state = "browse"

    # -- drawing

    def background(self, color) -> pygame.Surface:
        surf = self.bg_cache.get(color)
        if surf is None:
            surf = pygame.Surface((W, H))
            surf.fill(BG)
            glow = pygame.Surface((W, H), pygame.SRCALPHA)
            for r in range(520, 0, -20):
                a = int(34 * (1 - r / 520) ** 1.5)
                pygame.draw.circle(glow, (*color, a), (W // 2, 300), r)
            surf.blit(glow, (0, 0))
            for y in range(H - 200, H):  # floor fade
                t = (y - (H - 200)) / 200
                pygame.draw.line(surf, mix(surf.get_at((0, y))[:3], (4, 5, 8), t), (0, y), (W, y))
            self.bg_cache[color] = surf
        return surf

    def card(self, game: Game, w: int = TILE_W, h: int = TILE_H) -> pygame.Surface:
        key = (game.id, w, h, self.art_style)
        surf = self.cards.get(key)
        if surf is not None:
            return surf
        base = pygame.Surface((w, h))
        art = None
        p = self.find_picture(game)
        if p:
            try:
                art = pygame.image.load(str(p)).convert()
            except pygame.error:
                art = None
        color = self.color_of(game.system)
        if art:
            k = max(w / art.get_width(), h / art.get_height())
            art = pygame.transform.smoothscale(art, (math.ceil(art.get_width() * k), math.ceil(art.get_height() * k)))
            base.blit(art, ((w - art.get_width()) // 2, (h - art.get_height()) // 2))
        else:
            top, bottom = mix(color, (255, 255, 255), 0.08), mix(color, (0, 0, 0), 0.62)
            for y in range(h):
                pygame.draw.line(base, mix(top, bottom, y / h), (0, y), (w, y))
            stripes = pygame.Surface((w, h), pygame.SRCALPHA)
            sx = w / 460
            for k in range(3):  # speed stripes
                x0 = w - 150 * sx + k * 34 * sx
                pygame.draw.polygon(stripes, (255, 255, 255, 26 - k * 6),
                                    [(x0, 0), (x0 + 22 * sx, 0), (x0 - 90 * sx + 22 * sx, h), (x0 - 90 * sx, h)])
            base.blit(stripes, (0, 0))
            pad = max(10, int(w * 0.06))
            size = max(15, int(h * 0.155))
            y = pad - 2
            for line in wrap(game.title.upper(), size, w - 2 * pad, bold=True)[:3]:
                base.blit(text(line, size, (0, 0, 0), True), (pad + 1, y + 2))
                base.blit(text(line, size, TEXT, True), (pad, y))
                y += int(size * 1.2)
            meta_size = max(13, int(h * 0.105))
            if game.year:
                base.blit(text(str(game.year), meta_size, mix(TEXT, color, 0.25)), (pad, h - pad - meta_size - 2))
        surf = rounded(base, max(8, int(h * 0.09)))
        self.cards[key] = surf
        return surf

    def status(self, g: Game) -> tuple:
        """(what the details say about starting it, colour)."""
        plan = self.plans.get(g.id)
        if plan is None or not plan.ready:
            return (plan.problem if plan else "?"), RED
        if not plan.installed:
            return "Not installed in Steam: start it to open its Steam page", AMBER
        if plan.warning:
            return plan.warning, AMBER
        through = " (through Steam)" if steam_id(plan.link) else " (through DisplayMagician)" if plan.link else ""
        return f"Ready{through}", GREEN

    def draw_tabs(self):
        names = [t["name"] for t in self.tabs]
        widths = [text(n, 24, TEXT, True).get_width() for n in names]
        gap = 44
        total = sum(widths) + gap * (len(names) - 1)
        x = W // 2 - total // 2
        if total > W - 120:  # keep the current tab on screen
            left = sum(widths[: self.tab]) + gap * self.tab
            x = W // 2 - left - widths[self.tab] // 2
        for i, n in enumerate(names):
            cur = i == self.tab
            surf = text(n, 24, TEXT if cur else FAINT, cur)
            self.screen.blit(surf, (x, 26))
            if cur:
                c = hex_color(self.tabs[i]["color"])
                pygame.draw.rect(self.screen, c, (x, 62, surf.get_width(), 4), border_radius=2)
            x += widths[i] + gap

    def draw_browse(self, dt: float):
        games = self.tab_games()
        g = self.current_game()
        color = self.color_of(g.system) if g else (90, 100, 120)
        self.screen.blit(self.background(color), (0, 0))
        self.draw_tabs()
        if not g:
            blit_center(self.screen, text("No games in this tab", 30, DIM), W // 2, 260)
            return

        sel = self.sel.get(self.tab, 0) % len(games)
        if self.view == "carousel":
            self.draw_carousel(games, sel, dt)
        else:
            self.draw_grid(games, sel, dt)
        self.draw_details(g, sel, len(games))

    def draw_carousel(self, games: list, sel: int, dt: float):
        self.scroll += (sel - self.scroll) * min(1.0, dt * 12)
        if abs(sel - self.scroll) < 0.001:
            self.scroll = float(sel)
        order = sorted(((abs(i - self.scroll), i) for i in range(len(games)) if abs(i - self.scroll) < 3.6),
                       reverse=True)
        for dist, i in order:  # far cards first, so the centre one is on top
            d = i - self.scroll
            scale = max(0.42, 1 - 0.24 * dist)
            cx = W // 2 + int(math.copysign(min(dist, 1) * 405 + max(0, dist - 1) * 215, d))
            if dist < 0.5:
                surf = self.card(games[i], CARD_W, CARD_H)
            else:
                surf = pygame.transform.smoothscale(self.card(games[i], CARD_W, CARD_H),
                                                    (int(CARD_W * scale), int(CARD_H * scale)))
                surf.set_alpha(int(255 - min(1, (dist - 0.5) / 2.5) * 175))
            rect = surf.get_rect(center=(cx, 306))
            if dist < 0.5:
                pygame.draw.rect(self.screen, TEXT, rect.inflate(10, 10), 3, border_radius=22)
            self.screen.blit(surf, rect)
            self.draw_status_dot(games[i], rect, max(4, int(8 * scale)))

    def draw_grid(self, games: list, sel: int, dt: float):
        target = float(self.first_row.get(self.tab, 0))
        self.row_scroll += (target - self.row_scroll) * min(1.0, dt * 14)
        if abs(target - self.row_scroll) < 0.002:
            self.row_scroll = target

        clip = pygame.Rect(0, GRID_TOP - 14, W, ROWS_VISIBLE * ROW_STEP + 10)
        self.screen.set_clip(clip)
        selected_rect = None
        for i, game in enumerate(games):
            row, col = divmod(i, COLS)
            y = GRID_TOP + (row - self.row_scroll) * ROW_STEP
            if y < GRID_TOP - ROW_STEP or y > GRID_TOP + ROWS_VISIBLE * ROW_STEP:
                continue
            x = GRID_LEFT + col * (TILE_W + GAP_X)
            rect = pygame.Rect(x, int(y), TILE_W, TILE_H)
            if i == sel:
                selected_rect = rect
                continue
            tile = self.card(game)
            self.screen.blit(tile, rect)
            self.draw_status_dot(game, rect, 5)
        if selected_rect:  # drawn last, a little larger, so it sits on top
            big = selected_rect.inflate(int(TILE_W * 0.08), int(TILE_H * 0.08))
            pygame.draw.rect(self.screen, TEXT, big.inflate(8, 8), 3, border_radius=14)
            self.screen.blit(self.card(games[sel], big.width, big.height), big)
            self.draw_status_dot(games[sel], big, 6)
        self.screen.set_clip(None)

        rows = math.ceil(len(games) / COLS)
        if rows > ROWS_VISIBLE:  # scroll bar
            track = pygame.Rect(W - 24, GRID_TOP, 4, ROWS_VISIBLE * ROW_STEP - GAP_Y)
            pygame.draw.rect(self.screen, (40, 44, 56), track, border_radius=2)
            thumb_h = track.height * ROWS_VISIBLE / rows
            thumb_y = track.top + (track.height - thumb_h) * self.row_scroll / (rows - ROWS_VISIBLE)
            pygame.draw.rect(self.screen, DIM, (track.left, int(thumb_y), 4, int(thumb_h)), border_radius=2)

    def draw_details(self, g: Game, sel: int, n: int):
        label = self.version_label(g) if len(game_versions(g)) > 1 else ""
        g = self.effective(g)
        if (g.opts or {}).get("cabinet"):
            label += (" / 3 screens" if self.triple else " / 1 screen") + (" + touch" if self.touch else "")
        x0 = GRID_LEFT
        y = GRID_TOP + ROWS_VISIBLE * ROW_STEP + 14
        pygame.draw.line(self.screen, (44, 48, 62), (x0, y - 8), (W - x0, y - 8))
        title = text(g.title, 32, TEXT, True)
        self.screen.blit(title, (x0, y))
        if g.lang:
            lang = text(g.lang, 18, DIM)
            if x0 + title.get_width() + 18 + lang.get_width() < W - x0 - 90:
                self.screen.blit(lang, (x0 + title.get_width() + 18, y + 14))
        count = text(f"{sel + 1} / {n}", 18, FAINT)
        self.screen.blit(count, (W - x0 - count.get_width(), y + 12))
        y += 46
        emu = self.config.emulators.get(g.emulator or "", {}).get("name")
        parts = (g.year, self.system_by_id.get(g.system, {}).get("name", g.system), emu,
                 f"{label}, change in Menu" if label else None)
        if (g.opts or {}).get("cabinet"):
            parts = (g.year, label, "Menu to change")
        self.screen.blit(text(" · ".join(str(p) for p in parts if p), 20, DIM), (x0, y))
        self.draw_setup(g, y)
        y += 32
        status, color = self.status(g)
        room = SETUP_LEFT - 40 - x0
        lines = [(line, 19, color, 26) for line in wrap(status, 19, room)[:3]]
        c = self.pads.main()
        if h := self.helper_for(g):
            running = not self.helper_missing(g)
            lines += [(line, 17, DIM if running else AMBER, 22) for line in wrap(
                f"Your ZUIKI works through {h['name']}: " + ("it is running" if running else "it isn't running yet"),
                17, room)]
        plan = self.plans.get(g.id)
        if g.plugin and plan and plan.folder and (c is None or c.mode_id == g.plugin["mode"]) \
                and not any_file(g.plugin["file"], plan.folder):
            lines += [(line, 17, AMBER, 22) for line in wrap(f"No {g.plugin['what']} yet: Menu > Controller help", 17, room)]
        if cal := (g.control or {}).get("calibrate"):
            lines += [(line, 17, DIM, 22) for line in wrap(f"Calibrate: {cal}", 17, room)]
        if g.note:
            lines += [(line, 17, FAINT, 22) for line in wrap(g.note, 17, room)]
        for line, size, color, step in lines:
            if y > H - 52:
                break
            self.screen.blit(text(line, size, color), (x0, y))
            y += step

    def draw_setup(self, g: Game, y: int):
        """The controller table, in the right half of the details."""
        for label, value, c in control_rows(g, self.pads.main()):
            if y > H - 56:
                return
            self.screen.blit(text(label, 17, DIM), (SETUP_LEFT, y))
            left = SETUP_LEFT + 100
            for line in wrap(value, 17, W - GRID_LEFT - left)[:2]:
                if y > H - 56:
                    return
                self.screen.blit(text(line, 17, c), (left, y))
                y += 22

    def draw_status_dot(self, game: Game, rect: pygame.Rect, r: int):
        if game.id in self.plans:
            pygame.draw.circle(self.screen, (0, 0, 0), (rect.right - 13, rect.top + 13), r + 2)
            pygame.draw.circle(self.screen, self.status(game)[1], (rect.right - 13, rect.top + 13), r)

    def quit_hint(self) -> str:
        c = self.pads.main()
        return (" + ".join(n.upper() for n in c.quit[0]) + f" or {KEY_QUIT}") if c and c.quit else KEY_QUIT

    def hint_bar(self) -> str:
        c = self.pads.main()
        if not c:
            return (f"Arrows: browse   ·   Page Up / Page Down: group   ·   {KEY_SELECT}: start   ·   {KEY_BACK}: menu"
                    f"   ·   {KEY_QUIT}: end a game")
        key = lambda action: next((n.upper() for n, a in c.actions.items() if a == action), "-")
        menu = "START" if c.actions.get("start") == "back" else key("back")
        return (f"Power / brake a notch: next / previous   ·   {key('select')}: start   ·   {menu}: menu   ·   "
                f"{key('next_tab')}: next group   ·   {self.quit_hint()}: end a game")

    def draw_overlay_panel(self, w: int, h: int) -> pygame.Rect:
        shade = pygame.Surface((W, H), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 170))
        self.screen.blit(shade, (0, 0))
        rect = pygame.Rect(0, 0, w, h)
        rect.center = (W // 2, H // 2 - 10)
        pygame.draw.rect(self.screen, (24, 27, 36), rect, border_radius=20)
        pygame.draw.rect(self.screen, (60, 66, 82), rect, 2, border_radius=20)
        return rect

    MENU_ROWS = 10

    def draw_menu(self):
        items = self.menu_items()
        self.menu_index = min(self.menu_index, len(items) - 1)
        rows = min(len(items), self.MENU_ROWS)
        if self.menu_index < self.menu_top:
            self.menu_top = self.menu_index
        elif self.menu_index >= self.menu_top + rows:
            self.menu_top = self.menu_index - rows + 1
        self.menu_top = max(0, min(self.menu_top, len(items) - rows))
        rect = self.draw_overlay_panel(760, 120 + 52 * rows)
        blit_center(self.screen, text("Menu", 30, TEXT, True), W // 2, rect.top + 28)
        y = rect.top + 86
        for i in range(self.menu_top, self.menu_top + rows):
            label = items[i][0]
            cur = i == self.menu_index
            if cur:
                pygame.draw.rect(self.screen, (52, 58, 76), (rect.left + 36, y - 5, rect.width - 72, 44), border_radius=12)
            blit_center(self.screen, text(label, 24, TEXT if cur else DIM, cur), W // 2, y + 1)
            y += 52
        if self.menu_top > 0:
            blit_center(self.screen, text("▲", 16, FAINT), W // 2, rect.top + 64)
        if self.menu_top + rows < len(items):
            blit_center(self.screen, text("▼", 16, FAINT), W // 2, rect.bottom - 26)
        if self.notice:
            self.draw_notice()

    NOTICE_ROWS = 18

    def draw_notice(self):
        title, paras = self.notice
        width = 1000
        lines = []
        for p in paras:
            lines += wrap(p, 19, width - 80) + [""]
        lines = lines[:-1]
        rows = min(len(lines), self.NOTICE_ROWS)
        self.notice_top = max(0, min(self.notice_top, len(lines) - rows))
        rect = self.draw_overlay_panel(width, 140 + 25 * rows)
        blit_center(self.screen, text(title, 26, AMBER, True), W // 2, rect.top + 26)
        y = rect.top + 76
        for line in lines[self.notice_top:self.notice_top + rows]:
            self.screen.blit(text(line, 19, TEXT), (rect.left + 40, y))
            y += 25
        more = "Handle or arrows: more text   ·   " if len(lines) > rows else ""
        blit_center(self.screen, text(f"{more}{KEY_SELECT} or your start button: OK", 18, DIM), W // 2, rect.bottom - 38)

    def draw_ask(self):
        eg = self.effective(self.asking)
        c = self.pads.main()
        if self.ask_kind == "helper":
            h = self.helper_missing(eg)
            title, color = (f"{h['name']} isn't running", AMBER) if h else ("Ready to start", GREEN)
            paras = [f"With your {SHORT_NAMES.get(c.mode_id, 'controller') if c else 'controller'}, {eg.title} is "
                     f"played through {h['name']}." if h else "DenConv is running now.",
                     "Open it: Windows asks whether it may make changes, say Yes (Alt+Y on the keyboard). In it press "
                     "Load with the mouse (or set it up once: Menu > Controller help), then come back here and start "
                     "the game." if h else ""]
        else:
            a = advise(eg, c)  # asked again each time: the right one may have been plugged in by now
            good = a.ok and c
            title, color = ("That's the right one now", GREEN) if good else ("Check your controller", AMBER)
            paras = [p for p in a.lines if p] or [f"Plugged in: {a.short}."]
        lines = [line for p in paras if p for line in wrap(p, 21, 820)]
        rect = self.draw_overlay_panel(900, 200 + 30 * len(lines))
        blit_center(self.screen, text(title, 28, color, True), W // 2, rect.top + 28)
        y = rect.top + 84
        for line in lines:
            blit_center(self.screen, text(line, 21, TEXT), W // 2, y)
            y += 30
        options = self.ask_options()
        self.ask_index = min(self.ask_index, len(options) - 1)
        x = W // 2 - (len(options) * 220 - 20) // 2
        for i, (label, _) in enumerate(options):
            cur = i == self.ask_index
            box = pygame.Rect(x, rect.bottom - 74, 200, 46)
            if cur:
                pygame.draw.rect(self.screen, (52, 58, 76), box, border_radius=12)
            t = text(label, 23, TEXT if cur else DIM, cur)
            self.screen.blit(t, t.get_rect(center=box.center))
            x += 220

    def draw_learn(self):
        L = self.learner
        rect = self.draw_overlay_panel(1000, 380)
        key, prompt, sub = L.current
        who = L.controller.mode_name if L.controller else ", ".join(c.mode_name for c in self.pads.all())
        blit_center(self.screen, text(f"{who} · step {min(L.step + 1, len(L.steps))}"
                                      + (f" of {len(L.steps)}" if L.controller else ""), 20, DIM), W // 2, rect.top + 34)
        if L.waiting and L.last and not L.message:
            blit_center(self.screen, text(L.last, 30, GREEN, True), W // 2, rect.top + 110)
            blit_center(self.screen, text("Now let go.", 22, DIM), W // 2, rect.top + 166)
        else:
            y = rect.top + 92
            for line in wrap(prompt, 28, 900, True):
                blit_center(self.screen, text(line, 28, TEXT, True), W // 2, y)
                y += 40
            blit_center(self.screen, text(sub, 21, DIM), W // 2, y + 10)
            if L.message or L.combo:
                blit_center(self.screen, text(L.message or " + ".join(sorted(L.combo)), 23, AMBER, True), W // 2, y + 54)
        blit_center(self.screen, text("Keyboard: Enter skips a step · Esc cancels", 18, FAINT), W // 2, rect.bottom - 44)

    def draw_running(self):
        self.screen.fill(BG)
        if self.capture:
            c = self.capture
            title = c["game"].title if c["game"] else ""
            if c["stopped"]:
                head, line = "Stopping the capture", f"Closing {title}" if c["proc"] else ""
            elif c["phase"] == "gap" and c["queue"]:
                head = f"Capturing title screens: {c['tried']} of {c['total']} done"
                line = f"Next: {c['queue'][0].title} in {max(1, math.ceil(c['gap']))} s"
            elif c["phase"] == "closing":
                head, line = f"Capturing title screens: {c['tried']} of {c['total']}", f"Closing {title}"
            else:
                head = f"Capturing title screens: {c['tried']} of {c['total']}"
                line = f"{title}: waiting for its title screen"
            blit_center(self.screen, text(head, 34, TEXT, True), W // 2, 270)
            if line:
                blit_center(self.screen, text(line, 24, DIM), W // 2, 322)
            if not c["stopped"]:
                blit_center(self.screen, text("Press Esc to stop", 22, AMBER), W // 2, 372)
            return
        g = self.running_game
        title = g.title if g else ""
        waiting = self.follow and self.follow.state == "starting"
        blit_center(self.screen, text(f"Waiting for {title}" if waiting else f"Playing {title}", 40, TEXT, True),
                    W // 2, 280)
        how = self.quit_hint()
        line = "Closing it" if self.closing else f"{how[0].upper()}{how[1:]} to end the game, or end it as usual"
        blit_center(self.screen, text(line, 24, DIM), W // 2, 340)
        if self.combo_held > 0:
            t = self.combo_held / float(self.config.settings.get("exit_hold_seconds", 1.5))
            pygame.draw.rect(self.screen, AMBER, (W // 2 - 200, 390, int(400 * min(1, t)), 8), border_radius=4)

    def draw(self, dt: float):
        if self.state in ("running", "capture"):
            self.draw_running()
        else:
            self.draw_browse(dt)
            blit_center(self.screen, text(self.hint_bar(), 16, FAINT), W // 2, H - 28)
            if self.state == "menu":
                self.draw_menu()
            elif self.state == "learn":
                self.draw_learn()
            elif self.state == "ask":
                self.draw_ask()
            if self.notice:
                self.draw_notice()
        if self.job and not self.job.finished:
            with self.job.lock:
                msg = self.job.message
            surf = text(msg + "…", 15, FAINT)
            self.screen.blit(surf, (W - surf.get_width() - 16, 4))
        if self.toast_time > 0 and self.toast_msg:
            surf = text(self.toast_msg, 20, TEXT)
            box = surf.get_rect(center=(W // 2, H - 84)).inflate(36, 18)
            pygame.draw.rect(self.screen, (40, 44, 58), box, border_radius=12)
            self.screen.blit(surf, surf.get_rect(center=box.center))

    def run(self):
        while self.alive:
            dt = self.clock.tick(30 if self.state == "running" else 60) / 1000.0
            for ev in pygame.event.get():
                self.handle_event(ev)
            self.update(dt)
            self.draw(dt)
            pygame.display.flip()


# ---------------------------------------------------------------------------


def print_list():
    cfg, apps = load_config(), steam.installed_apps()
    for g in cfg.games:
        for vid, label, e in game_versions(g):
            p = plan_launch(e, cfg, apps)
            state = "MISSING" if not p.ready else "STORE" if not p.installed else "NOTE" if p.warning else "READY"
            name = g.title if vid == MAIN else f"  or {label}"
            detail = p.problem or " | ".join(x for x in (p.warning, subprocess.list2cmdline(p.cmd)) if x)
            print(f"{state:8} {g.system:8} {name[:46]:46} {detail}")


def screenshots(out_dir: Path):
    """Render each screen to PNG without a window, to check the layout, with simulated controllers."""
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    from simulated import FakeJoy, dgoc44u, zuiki
    pygame.init()
    app = App(headless=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    def shot(name, frames=40):
        app.toast_time = 0
        for _ in range(frames):
            app.draw(1 / 60)
        pygame.image.save(app.screen, str(out_dir / f"{name}.png"))

    def select(game_id):
        app.tab = 0
        app.sel[0] = next(i for i, g in enumerate(app.config.games) if g.id == game_id)
        app.keep_selection_visible()

    shot("browse_no_controller")
    app.pads.add_joystick(zuiki(iid=1))
    for gid in ("ddgo_final", "ps2_shinkansen", "ddgo_arcade", "traincrew", "derail", "jreast", "bve6"):
        select(gid)
        shot(f"game_{gid}")
    app.toggle_view()
    shot("carousel", 90)
    app.toggle_view()
    select("ddgo_final")
    app.state, app.menu_index = "menu", 1
    shot("menu", 2)
    app.show_help(app.current_game())
    shot("help", 2)
    app.show_modes()
    shot("modes", 2)
    app.notice, app.state = None, "browse"
    app.pads.remove(1)
    app.pads.add_joystick(dgoc44u(iid=2))
    select("jreast")
    app.asking, app.ask_kind, app.state = app.current_game(), "mode", "ask"
    shot("ask", 2)
    app.pads.remove(2)
    app.pads.add_joystick(zuiki(iid=4))
    select("ddgo_final")
    app.asking, app.ask_kind, app.ask_index = app.current_game(), "helper", 0
    shot("ask_denconv", 2)
    app.pads.remove(4)
    app.pads.add_joystick(dgoc44u(iid=2))
    app.state = "browse"
    app.pads.remove(2)
    app.pads.add_joystick(FakeJoy(iid=3, name="Home-made lever box", axes=2, buttons=6))
    app.start_learn()
    shot("learn_first", 2)
    learner = app.learner
    learner.controller = app.pads.all()[0]
    learner.steps = [learner.FIRST, *learner.HANDLES, *learner.REST]
    learner.step, learner.waiting = 1, False
    shot("learn_handle", 2)
    app.finish_learn(cancelled=True)
    app.running_game, app.state, app.combo_held = app.current_game(), "running", 0.8
    shot("running", 2)
    pygame.quit()
    print(f"Saved screenshots to {out_dir}")


def report_crash():
    msg = traceback.format_exc()
    try:
        LOG_PATH.write_text(msg, encoding="utf-8")
    except OSError:
        pass
    if os.name == "nt" and (sys.stderr is None or "pythonw" in Path(sys.executable).name.lower()):
        ctypes.windll.user32.MessageBoxW(0, msg[-1500:], "ArcadeTrains stopped", 0x10)
    else:
        print(msg, file=sys.stderr)


def main(argv=None):
    ap = argparse.ArgumentParser(description="A fullscreen launcher for train games, used from a train controller.")
    ap.add_argument("--windowed", action="store_true", help="start in a window")
    ap.add_argument("--list", action="store_true", help="print each game's status and command line, then exit")
    ap.add_argument("--screenshots", metavar="DIR", help="render each screen to PNG files without a window, then exit")
    args = ap.parse_args(argv)
    if args.list:
        if sys.stdout is None:  # the packaged exe has no console
            sys.stdout = open(APP_DIR / "launcher-output.txt", "w", encoding="utf-8")
        else:
            sys.stdout.reconfigure(errors="replace")
        print_list()
        return
    if args.screenshots:
        screenshots(Path(args.screenshots))
        return
    pygame.init()
    app = None
    try:
        app = App(windowed=args.windowed)
        app.run()
    finally:
        if app:
            app.finish_cabinet()
            if app.bridge:
                app.bridge.release()
        pygame.quit()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        report_crash()
        sys.exit(1)
