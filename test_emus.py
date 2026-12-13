"""What the emulators are told, against the numbers in their own sources."""
import struct
import tempfile
import unittest
from pathlib import Path

import emus
import mascon
from mascon import Controller, Reading
from simulated import console, dgoc44u, generic, zuiki


def read_ini(path: Path) -> dict:
    out, sec = {}, {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            sec = out.setdefault(line.strip("[]"), {})
        elif "=" in line:
            k, v = (x.strip() for x in line.split("=", 1))
            sec.setdefault(k, []).append(v)
    return out


def half(v):  # SDL's axis as an emulator's half axis
    return max(0.0, v)


class Notches(unittest.TestCase):
    def test_the_zuiki_fits_duckstations_notches(self):
        # ddgo_controller.cpp: int(value * 5) for power, int(value * 9) for brake, nothing under the dead zone
        js = zuiki()
        for p in range(6):
            js.set(power=p)
            self.assertEqual(min(5, int(half(js.get_axis(1)) * 5 + 0.01)), p)
        for b in range(10):
            js.set(brake=b)
            v = half(-js.get_axis(1))
            self.assertEqual(min(9, int(v * 9)) if v >= 0.05 else 0, b)

    def test_the_zuiki_and_generic_fit_pcsx2s_notches(self):
        # usb-train.cpp: the value's byte is at or under the next limit
        power, brake = [0xF8, 0xC8, 0x98, 0x58, 0x28], [0xF8, 0xE6, 0xCA, 0xAE, 0x92, 0x76, 0x5A, 0x3E, 0x22]

        def level(v, limits):
            b = round(half(v) * 255)
            return next((len(limits) - i for i, lim in enumerate(limits) if b >= lim), 0)
        for make, axis, sign in ((zuiki, 1, -1), (generic, 0, 1)):
            js = make()
            for p in range(6):
                js.set(power=p)
                self.assertEqual(level(js.get_axis(1), power), p, (make.__name__, p))
            for b in range(10):
                js.set(brake=b)
                self.assertEqual(level(sign * js.get_axis(axis), brake), b, (make.__name__, b))


class Settings(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def test_ini_keeps_everything_else(self):
        p = self.dir / "a.ini"
        p.write_text("[One]\na = 1\nb = 2\n\n[Two]\na = 3\n", encoding="utf-8")
        emus.set_ini(p, "One", {"a": ["x", "y"]})
        self.assertEqual(read_ini(p), {"One": {"b": ["2"], "a": ["x", "y"]}, "Two": {"a": ["3"]}})
        emus.set_ini(p, "One", {"a": []})
        self.assertEqual(read_ini(p)["One"], {"b": ["2"]})

    def test_duckstation(self):
        _, bridge = emus.duckstation(self.dir, Controller(zuiki()), 2, {})
        pad = read_ini(self.dir / "settings.ini")["Pad1"]
        self.assertIsNone(bridge)
        self.assertEqual(pad["Type"], ["DDGoController"])
        self.assertEqual(pad["Power"], ["SDL-2/+Axis1"])
        self.assertIn("SDL-2/Button0", pad["A"])  # a Plug & Play's A is the Switch's Y
        _, bridge = emus.duckstation(self.dir, Controller(dgoc44u()), 0, {})
        pad = read_ini(self.dir / "settings.ini")["Pad1"]
        self.assertIsInstance(bridge, emus.NotchKeys)
        self.assertNotIn("Power", pad)
        self.assertEqual(pad["VirtualBrakeEmergency"], ["Keyboard/P"])
        _, bridge = emus.duckstation(self.dir, Controller(console()), 0, {})
        pad = read_ini(self.dir / "settings.ini")["Pad1"]
        self.assertEqual((pad["Type"], pad["Cross"]), (["DigitalController"], ["SDL-0/Button1"]))
        emus.duckstation(self.dir, None, 0, {})
        self.assertEqual(read_ini(self.dir / "settings.ini")["Pad1"]["Cross"], ["Keyboard/Z"])

    def test_pcsx2(self):
        ini = self.dir / "inis" / "PCSX2.ini"
        emus.pcsx2(self.dir, Controller(zuiki()), 1, {"usb": "shinkansen"})
        usb = read_ini(ini)["USB1"]
        self.assertEqual(usb["Type"], ["TrainController"])
        self.assertEqual(usb["TrainController_subtype"], ["1"])
        self.assertEqual(usb["TrainController_Brake"], ["SDL-1/-JoyAxis1"])
        emus.pcsx2(self.dir, Controller(dgoc44u()), 0, {"usb": "ryojouhen"})
        usb = read_ini(ini)["USB1"]
        self.assertEqual((usb["TrainController_subtype"], usb["TrainController_Passthrough"]), (["0"], ["true"]))
        self.assertIn("SDL-0/JoyButton4 & SDL-0/JoyButton3", usb["TrainController_Up"])
        emus.pcsx2(self.dir, None, 0, {"usb": "type2"})
        cfg = read_ini(ini)
        self.assertEqual(cfg["USB1"]["Type"], ["None"])
        self.assertNotIn("TrainController_Power", cfg["USB1"])

    def test_the_emulators_leave_a_train_controller_alone(self):
        env = emus.plain_joystick_env([Controller(zuiki()), Controller(console())])
        self.assertEqual(env["SDL_GAMECONTROLLER_IGNORE_DEVICES"], "0x0f0d/0x00c1,0x1209/0xd500")


class Bridges(unittest.TestCase):
    def run_(self, bridge, r, seconds, front=True):
        for _ in range(round(seconds * 60)):
            bridge.update(r, 1 / 60, front)

    def test_notch_keys(self):
        sent = []
        b = emus.NotchKeys(lambda s, d: sent.append(s) if d else None)
        self.run_(b, Reading(0, 9), 1)
        self.run_(b, Reading(3, 0), 1)
        self.run_(b, Reading(None, None), 1)
        S = emus.SCAN
        self.assertEqual(sent, [S["1"], S["P"], S["4"], S["Q"]])

    def test_no_key_goes_to_another_program(self):
        sent = []
        for b in (emus.NotchKeys(lambda *a: sent.append(a)), emus.StepKeys(lambda *a: sent.append(a))):
            self.run_(b, Reading(4, 0), 2, front=False)
        self.assertEqual(sent, [])

    def test_step_keys_reach_the_notch(self):
        sent = []
        b = emus.StepKeys(lambda s, d: sent.append(s) if d else None)
        at = [0]

        def play(r):
            sent.clear()
            self.run_(b, r, 5)
            for s in sent:
                at[0] = max(0, min(12, at[0] + (1 if s == emus.SCAN["2"] else -1)))
            return at[0]
        self.assertEqual(play(Reading(0, 0)), 7)
        self.assertEqual(play(Reading(5, 0)), 12)
        self.assertEqual(play(Reading(0, 2)), 5)
        self.assertEqual(play(Reading(0, 8)), 1)  # it has six brake notches
        at[0] = 2  # the game missed one
        self.assertEqual(play(Reading(0, 9)), 0)

    def test_network_pad(self):
        sent = []
        b = emus.NetworkPad({"y": "a"}, send=lambda data, to: sent.append((struct.unpack("<iiiiHxx", data), to[1])))
        b.update(Reading(2, 0, frozenset({"y"})), 0.01)
        three = {m[3] for m, port in sent if port == 55402 and m[4]}
        self.assertEqual(three, {emus.L2, emus.L, emus.A, emus.X, emus.Y})
        self.assertEqual({m[3] for m, port in sent if port == 55400 and m[4]}, {emus.B})
        self.assertTrue(all(m[0] == port - 55400 and m[1] == 1 for m, port in sent))
        sent.clear()
        b.update(Reading(None, None, frozenset({"y"})), 0.01)  # between two notches nothing changes
        self.assertEqual(sent, [])
        self.assertEqual(set(mascon.POWER_BITS.values()), set(range(6)))


if __name__ == "__main__":
    unittest.main()
