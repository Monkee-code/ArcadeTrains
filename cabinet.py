"""Start the local arcade cabinet. Connection details live only with the private copy."""
import json
import re
import subprocess
from pathlib import Path

import cabinet_display
import steam


def patch(path, values):
    data = path.read_bytes()
    for key, value in values.items():
        pattern = rb"(?m)^" + re.escape(key.encode()) + rb"=[^\r\n]*"
        data, n = re.subn(pattern, lambda _: f"{key}={value}".encode(), data)
        if n != 1:
            raise OSError(f"Check {key} in {path.name}")
    if data != path.read_bytes():
        tmp = path.with_suffix(".arcadetrains.tmp")
        with tmp.open("xb") as f:
            f.write(data)
        tmp.replace(path)


def configure(root, online):
    cfg = root / "TG4AC/Config"
    saves = root / "Save"
    saves.mkdir(exist_ok=True)
    if saves.resolve().parent != root.resolve():
        raise OSError("The game needs a local Save directory.")
    path = (str(saves) + "\\").replace("\\", "\\\\")
    patch(cfg / "DefaultEngine.ini", {"dgo.Festivals": 0})
    patch(cfg / "DefaultGame.ini", {"SaveGamePath": f'"{path}"', "UseKeyboardDeviceWithCardReader": True,
                                    "DisableNESYS": not online, "EnableMonitorHandling": False, "SplitScreens": 4})


class Session:
    def __init__(self):
        self.desktop = cabinet_display.Desktop()
        self.helper = None
        self.online_root = None
        self.next_check = 0

    def prepare(self, exe, options, triple, touch):
        exe = Path(exe).resolve()
        root = exe.parents[3]
        if exe.parent != root / "TG4AC/Binaries/Win64":
            raise OSError("Check the local arcade game path.")
        names = steam.process_names()
        if exe.name.lower() in names or "nesyssvcapp.exe" in names:
            raise OSError("Close the existing game and network helper before starting.")
        online = bool(options.get("online"))
        service = root / "NesysSvcApp.exe"
        if online:
            if not service.is_file() or not (exe.parent / "dll/ArrowheadUSBIO.dll").is_file():
                raise OSError("Missing online helper or card reader.")
            json.loads((root / "config.json").read_bytes())
        args = self.desktop.start(triple, touch, options.get("panels", {}))
        configure(root, online)
        if online:
            self.online_root = root
            self.helper = subprocess.Popen([str(service)], cwd=root, creationflags=0x08000000)
            try:
                self.helper.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
            else:
                raise OSError("The network helper exited before the game started.")
        return args

    def close(self):
        try:
            if self.helper and self.helper.poll() is None:
                self.helper.terminate()
                self.helper.wait(timeout=3)
        finally:
            try:
                self.desktop.close()
            finally:
                if self.online_root:
                    configure(self.online_root, False)
                    self.online_root = None
