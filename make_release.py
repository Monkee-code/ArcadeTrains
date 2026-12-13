"""Makes the download for a GitHub release: the launcher and nothing else.

    .venv\\Scripts\\python make_release.py v0.9.0

Builds the exe, adds launcher.json, the licences and empty folders for your own emulators and games, and writes
release/ArcadeTrains-<version>-win64.zip with its SHA-256. It stops if a file holds a path or name from this PC.
"""
import getpass
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EMPTY = ["Tools"]


def folders(config: dict) -> list:
    """The emulator and ROM folders launcher.json names, to be there (empty) from the start."""
    out = list(EMPTY)
    for e in config["emulators"].values():
        exe_dir = Path(e["exe"]).parent
        out.append(exe_dir.as_posix())
        dirs = e.get("romdir") or []
        for d in dirs if isinstance(dirs, list) else [dirs]:
            if d.startswith(".."):
                out.append(os.path.normpath(exe_dir / d).replace("\\", "/"))
    return sorted(set(out))


def personal(data: bytes, words: list) -> str | None:
    low = data.lower()
    for w in words:
        if w.encode() in low or w.encode("utf-16-le") in low:
            return w
    return None


def packed_code(exe: Path) -> list:
    """[(name, bytes)] of the Python code inside the exe, which is compressed there."""
    from PyInstaller.archive.readers import CArchiveReader
    arc, out = CArchiveReader(str(exe)), []
    for name in arc.toc:
        if name.endswith(".pyz"):
            pyz = arc.open_embedded_archive(name)
            out += [(m, d) for m in pyz.toc if (d := pyz.extract(m, raw=True))]
        else:
            out.append((name, arc.extract(name)))
    with zipfile.ZipFile(exe.parent / "_internal" / "base_library.zip") as z:
        out += [(n, z.read(n)) for n in z.namelist()]
    return out


def main(version: str):
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "ArcadeTrains.spec"], cwd=HERE, check=True)
    built = HERE / "dist" / "ArcadeTrains"
    top = HERE / "release" / "ArcadeTrains"
    shutil.rmtree(top.parent, ignore_errors=True)
    shutil.copytree(built, top)
    for name in ("launcher.json", "START-HERE.txt"):
        shutil.copy2(HERE / name, top / name)
    licence = next(p for p in (HERE / "LICENSE", HERE.parent / "LICENSE") if p.is_file())
    shutil.copy2(licence, top / "LICENSE.txt")
    shutil.copytree(HERE / "licenses", top / "licenses")
    (top / "version.txt").write_text(version + "\n", encoding="utf-8")

    words = [getpass.getuser().lower(), *[w.lower() for w in sys.argv[2:]]]
    found = [(str(p.relative_to(top)), p.read_bytes()) for p in top.rglob("*") if p.is_file()]
    for name, data in found + packed_code(top / "ArcadeTrains.exe"):
        if hit := personal(data, words):
            sys.exit(f"{name} contains '{hit}': not packed")

    out = top.parent / f"ArcadeTrains-{version}-win64.zip"
    config = json.loads((HERE / "launcher.json").read_text(encoding="utf-8"))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for d in folders(config):
            z.writestr(f"ArcadeTrains/{d}/", "")
        for p in sorted(top.rglob("*")):
            if p.is_file():
                z.write(p, f"ArcadeTrains/{p.relative_to(top).as_posix()}")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    (top.parent / "SHA256SUMS.txt").write_text(f"{digest}  {out.name}\n", encoding="utf-8", newline="\n")
    print(f"{out.name}  {out.stat().st_size / 1e6:.1f} MB  {digest}")


if __name__ == "__main__":
    main(sys.argv[1])
