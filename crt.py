"""CRT-Royale on the games made for CRT screens, kept flat.

RetroArch has the shader itself (emus.retroarch). The other programs get it from ReShade: its DLL goes beside the program under the name of the graphics library the program
loads, with settings pointing at the one shared copy of the shader in Emulators/ReShade. Turning the filter off takes
the DLL away again; a DLL that isn't ours is never touched.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

PRESET = "ArcadeTrainsCRT.ini"


def thickness(screen_height: int, lines: int) -> int:
    """How many screen pixels one of the game's picture lines takes."""
    return max(1, round(screen_height / max(1, lines)))


def apply(exe_dir: Path, reshade: Path, opts: dict | None, on: bool, screen_height: int) -> bool:
    """opts: {"dll": "dxgi.dll", "lines": 240, "bits": 32 for an old program}. Returns whether the filter will be there."""
    dll_name = (opts or {}).get("dll")
    if not dll_name:
        return False
    dll, ours = exe_dir / dll_name, reshade / f"ReShade{(opts or {}).get('bits', 64)}.dll"
    try:
        shaders = os.path.relpath(reshade / "Shaders", exe_dir)
    except ValueError:  # another drive
        shaders = str(reshade / "Shaders")
    config = (
        f"[GENERAL]\nEffectSearchPaths={shaders}\nTextureSearchPaths={shaders}\nPresetPath=.\\{PRESET}\n"
        "PerformanceMode=1\n\n[OVERLAY]\nTutorialProgress=4\nShowClock=0\nShowFPS=0\n")
    level = thickness(screen_height, opts.get("lines") or 1)
    template = (
        "Techniques=CRT_Royale@crt-royale.fx\nTechniqueSorting=CRT_Royale@crt-royale.fx\n\n[crt-royale.fx]\n"
        f"geom_mode_runtime=0\nborder_size=0.000000\nscanline_thickness={level}\n")
    ini, preset = exe_dir / "ReShade.ini", exe_dir / PRESET
    if dll_name.lower() != "dxgi.dll" or not ours.is_file():
        return False
    for path in (dll, ini, preset):
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            return False
    # ReShade expands the INI on first use. Preserve those settings and all logs.
    existing = ini.exists() or preset.exists()
    if existing:
        if not (ini.exists() and preset.exists()):
            return False
        lines = ini.read_bytes().splitlines()
        for key in ("EffectSearchPaths", "TextureSearchPaths", "PresetPath"):
            prefix = key + "="
            expected = next(x for x in config.splitlines() if x.startswith(prefix))
            if [x for x in lines if x.startswith(prefix.encode())] != [expected.encode()]:
                return False
        old = preset.read_bytes().replace(b"\r\n", b"\n")
        prefix = template.rsplit("=", 1)[0].encode() + b"="
        if not old.startswith(prefix) or not old[len(prefix):].removesuffix(b"\n").isdigit():
            return False
    if dll.exists():
        if not existing or dll.read_bytes() != ours.read_bytes():
            return False
        if not on:
            dll.unlink()
            return False
    if not on or not opts.get("lines"):
        return False
    if not existing:
        with ini.open("x", encoding="utf-8") as f:
            f.write(config)
        with preset.open("x", encoding="utf-8") as f:
            f.write(template)
    elif old != template.encode():
        preset.write_text(template, encoding="utf-8")
    if not dll.exists():
        with ours.open("rb") as src, dll.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    return True
