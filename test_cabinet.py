import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import cabinet
import cabinet_display as cd


def output(x, name="main"):
    return cd.Output(name, x, 0, 1920, 1080, [bytes(72)])


class DisplayTests(unittest.TestCase):
    panels = {"panel": [1920, 720]}

    def test_combinations(self):
        for triple in (False, True):
            for touch in (False, True):
                screens = [output(0), output(-1920), output(1920), output(0, "panel")]
                layout, (w, h, y) = cd.arrange(screens, triple, touch, self.panels)
                self.assertEqual(len(layout), 1 + 2 * triple + touch)
                self.assertEqual((w, h, y), (1920, 1080, -1080 if touch else 0))
                if touch:
                    self.assertEqual(layout[0][1:], (0, 0, 1920, 720))

    def test_missing(self):
        for args in [(True, False), (False, True)]:
            with self.assertRaises(OSError):
                cd.arrange([output(0)], *args, self.panels)

    def test_no_switch_when_matched(self):
        with patch.object(cd, "connected", return_value=[output(0)]), patch.object(cd, "send") as send:
            d = cd.Desktop()
            self.assertIn("-WinY=0", d.start(False, False, {}))
            d.close()
            send.assert_not_called()

    def test_no_apply_if_invalid(self):
        with patch.object(cd, "connected", return_value=[output(0), output(-1920)]), \
                patch.object(cd, "send", return_value=87) as send:
            with self.assertRaises(OSError):
                cd.Desktop().start(False, False, {})
            self.assertEqual(send.call_args.args[1], 0x440)
            self.assertEqual(send.call_args.args[0][0][56:60], bytes(4))

    def test_watchdog(self):
        pipe = Mock()
        pipe.recv_bytes.side_effect = EOFError()
        with patch.object(cd, "restore") as restore:
            cd._watch(pipe, "saved")
            restore.assert_called_once_with("saved")


class CabinetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        cfg = self.root / "TG4AC/Config"
        cfg.mkdir(parents=True)
        self.ini = cfg / "DefaultGame.ini"
        self.ini.write_bytes(b"SaveGamePath=old\r\nDisableNESYS=True\r\nUseKeyboardDeviceWithCardReader=False\r\n"
                             b"EnableMonitorHandling=True\r\nSplitScreens=4\r\nkeep=\x81\r\n")
        (cfg / "DefaultEngine.ini").write_bytes(b"dgo.Festivals=1\r\n")
        self.exe = self.root / "TG4AC/Binaries/Win64/test.exe"
        (self.exe.parent / "dll").mkdir(parents=True)
        (self.exe.parent / "dll/ArrowheadUSBIO.dll").touch()
        (self.root / "NesysSvcApp.exe").touch()
        (self.root / "config.json").write_text("{}")
        self.s = cabinet.Session()
        self.s.desktop = Mock()

    def test_offline(self):
        with patch.object(cabinet.steam, "process_names", return_value=set()), patch("subprocess.Popen") as popen:
            self.s.prepare(self.exe, {}, False, False)
            popen.assert_not_called()
        self.assertIn(b"DisableNESYS=True", self.ini.read_bytes())
        self.assertIn(b"keep=\x81\r\n", self.ini.read_bytes())
        self.assertIn(str(self.root / "Save").replace("\\", "\\\\").encode(), self.ini.read_bytes())

    def test_online(self):
        with patch.object(cabinet.steam, "process_names", return_value=set()), patch("subprocess.Popen") as popen:
            proc = popen.return_value
            proc.wait.side_effect = [cabinet.subprocess.TimeoutExpired("service", 1), 0]
            proc.poll.return_value = None
            self.s.prepare(self.exe, {"online": True}, False, True)
            self.assertIn(b"DisableNESYS=False", self.ini.read_bytes())
            self.s.close()
            proc.terminate.assert_called_once()
            self.s.desktop.close.assert_called_once()
            self.assertIn(b"DisableNESYS=True", self.ini.read_bytes())

    def test_existing_service(self):
        with patch.object(cabinet.steam, "process_names", return_value={"nesyssvcapp.exe"}):
            with self.assertRaises(OSError):
                self.s.prepare(self.exe, {"online": True}, False, False)
        self.s.desktop.start.assert_not_called()
