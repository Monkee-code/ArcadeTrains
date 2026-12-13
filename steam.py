"""Steam's games, and following a game somebody else started.

Steam starts its games itself, so the launcher never gets their process. What is installed is read from Steam's own
files (steamapps/libraryfolders.vdf and appmanifest_<id>.acf, never written), and a running game is found by its
folder: every process whose program lies in it. DisplayMagician shortcuts are followed the same way.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path


def parse_vdf(text: str) -> dict:
    """Valve's "key" "value" and "key" { ... } text."""
    tokens = re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])', text)
    root: dict = {}
    stack, key = [root], None
    for word, brace in tokens:
        if brace == "{":
            new: dict = {}
            stack[-1][key or ""] = new
            stack.append(new)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        elif key is None:
            key = word.replace("\\\\", "\\")
        else:
            stack[-1][key] = word.replace("\\\\", "\\")
            key = None
    return root


@dataclass
class SteamApp:
    id: str
    name: str
    folder: Path
    flags: int

    @property
    def installed(self) -> bool:
        return bool(self.flags & 4) and self.folder.is_dir()

    @property
    def update_waiting(self) -> bool:
        return bool(self.flags & 2)


def steam_dir() -> Path | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            p = Path(str(winreg.QueryValueEx(k, "SteamPath")[0]))
            return p if p.is_dir() else None
    except (ImportError, OSError):
        return None


def library_dirs(steam: Path | None) -> list:
    """Every Steam library on this PC, Steam's own folder first."""
    if not steam:
        return []
    out = [steam]
    try:
        data = parse_vdf((steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace"))
        for entry in next(iter(data.values()), {}).values():
            p = Path(entry["path"] if isinstance(entry, dict) else entry)
            if str(p).lower() not in {str(o).lower() for o in out}:
                out.append(p)
    except (OSError, KeyError, TypeError, AttributeError):
        pass
    return out


def installed_apps(steam: Path | None = None) -> dict:
    """{app id: SteamApp} of every manifest in every library that is there."""
    out = {}
    for lib in library_dirs(steam or steam_dir()):
        try:
            manifests = list((lib / "steamapps").glob("appmanifest_*.acf"))
        except OSError:
            continue
        for m in manifests:
            try:
                a = parse_vdf(m.read_text(encoding="utf-8", errors="replace"))["AppState"]
                out[a["appid"]] = SteamApp(a["appid"], a.get("name", a["appid"]),
                                           lib / "steamapps" / "common" / a["installdir"],
                                           int(a.get("StateFlags", 0)))
            except (OSError, KeyError, ValueError, TypeError):
                continue
    return out


TRAIN_WORDS = re.compile(r"\b(trains?|rail\w*|metro|subway|tram\w*|locomotive\w*|densha|railroads?|derail\w*)\b|電車|鉄道",
                         re.I)


def find_trains(apps: dict, have: set) -> list:
    """Installed Steam games that sound like trains and have no card yet. A guess from the name."""
    return sorted((a for a in apps.values() if a.installed and a.id not in have and TRAIN_WORDS.search(a.name)),
                  key=lambda a: a.name.lower())


def steam_picture(app_id: str, steam: Path | None = None) -> Path | None:
    """The wide picture Steam already keeps for a game in your library."""
    steam = steam or steam_dir()
    if not steam:
        return None
    folder = steam / "appcache" / "librarycache" / app_id
    for p in (folder / "header.jpg", *sorted(folder.glob("*/header.jpg"))):
        if p.is_file():
            return p
    return None


# ---------------------------------------------------------------------------
# DisplayMagician shortcuts


def magician_target(uuid: str, path: Path | None = None) -> Path | None:
    """The program a DisplayMagician shortcut starts. None if its file or the shortcut can't be read."""
    path = path or Path(os.environ.get("LOCALAPPDATA", "")) / "DisplayMagician" / "Shortcuts" / "Shortcuts.json"
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
        shortcuts = json.loads(text)
    except (OSError, ValueError):
        return None
    if isinstance(shortcuts, dict):
        shortcuts = shortcuts.get("Shortcuts") or shortcuts.get("$values") or []
    for s in shortcuts:
        if isinstance(s, dict) and str(s.get("UUID", "")).lower() == uuid.lower():
            exe = s.get("ExecutableNameAndPath")
            return Path(exe) if exe else None
    return None


# ---------------------------------------------------------------------------
# Processes by folder

HELPERS = re.compile(r"crash|handler|reporter|redist|vc_redist|dxsetup|unins", re.I)  # not the game


def _snapshot(names: bool = False) -> list:
    from artwork import _PROCESSENTRY32
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    snap = ctypes.c_void_p(k32.CreateToolhelp32Snapshot(2, 0))
    out = []
    try:
        e = _PROCESSENTRY32()
        e.dwSize = ctypes.sizeof(e)
        ok = k32.Process32First(snap, ctypes.byref(e))
        while ok:
            out.append(e.szExeFile.decode("mbcs", "replace") if names else e.th32ProcessID)
            ok = k32.Process32Next(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return out


def process_names() -> set:
    """The program names (lower case) of everything running, also programs started as administrator."""
    return {n.lower() for n in _snapshot(names=True)}


def program_of(pid: int) -> str:
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = ctypes.c_void_p
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = k32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(size))
        return buf.value if ok else ""
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


def processes_in(folder: Path) -> set:
    """The process numbers of every program that runs from folder, helpers like crash reporters left out."""
    top = str(folder).replace("/", "\\").rstrip("\\").lower() + "\\"
    out = set()
    for pid in _snapshot():
        p = program_of(pid).lower()
        if p.startswith(top) and not HELPERS.search(os.path.basename(p)):
            out.add(pid)
    return out


def close_windows(pids: set) -> int:
    """Ask the windows of those processes to close, as their X does, so a game can save."""
    u32, n = ctypes.windll.user32, [0]

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd, _):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        if pid.value in pids and u32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            u32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, None, None)  # WM_CLOSE
            n[0] += 1
        return True

    u32.EnumWindows(each, None)
    return n[0]


def kill(pids: set) -> None:
    if pids:
        args = [a for p in sorted(pids) for a in ("/PID", str(p))]
        subprocess.run(["taskkill", *args, "/T", "/F"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class FolderRun:
    """A game that Steam or a shortcut starts: waits for it, sees it end, and closes it.

    state: "starting" until a program runs from its folder, "running", then "ended". Programs that were already
    running from that folder before the start are somebody else's and are never closed.
    """
    GRACE = 4.0  # seconds without a process before it counts as ended: some games restart themselves once
    PATIENCE = 180.0  # Steam may be starting up, or updating the game first
    CLOSE_WAIT = 4.0  # seconds a game gets to close by itself

    def __init__(self, folder: Path, find=processes_in):
        self.folder, self.find = folder, find
        self.before = set(find(folder))
        self.pids: set = set()
        self.state, self.time, self.gone, self.age = "starting", 0.0, 0.0, 0.0
        self.never_came = False

    def update(self, dt: float) -> str:
        self.time += dt
        self.age += dt
        if self.state == "ended" or self.age < 1.0:  # once a second is enough
            return self.state
        since, self.age = self.age, 0.0
        self.pids = set(self.find(self.folder)) - self.before
        if self.pids:
            self.state, self.gone = "running", 0.0
        elif self.state == "running":
            self.gone += since
            if self.gone >= self.GRACE:
                self.state = "ended"
        elif self.time >= self.PATIENCE:
            self.state, self.never_came = "ended", True
        return self.state

    def close(self, ask=close_windows, end=kill, sleep=None) -> None:
        import time
        sleep = sleep or time.sleep
        pids = set(self.find(self.folder)) - self.before
        if pids and ask(pids):
            waited = 0.0
            while waited < self.CLOSE_WAIT and set(self.find(self.folder)) & pids:
                sleep(0.25)
                waited += 0.25
        end(set(self.find(self.folder)) - self.before)
        self.state = "ended"
