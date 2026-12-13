"""The train controllers and the menu steps they make, with simulated devices (simulated.py)."""
import tempfile
import unittest
from pathlib import Path

import mascon
from mascon import EMERGENCY, Controller, Learner, Pads
from simulated import FakeJoy, console, dgoc44u, generic, zuiki

DT = 1 / 60


class Driver:
    """Plugs one controller into Pads and moves it as a hand would."""

    def __init__(self, js):
        self.js, self.pads = js, Pads()
        self.pads.add_joystick(js)
        self.wait()

    def wait(self, seconds=0.2):
        out = []
        for _ in range(round(seconds / DT)):
            out += self.pads.update(DT)
        return out

    def set(self, power=0, brake=0, seconds=0.2):
        self.js.set(power=power, brake=brake)
        return self.wait(seconds)

    def tap(self, *buttons):
        self.js.press(*buttons)
        out = self.wait(0.1)
        self.js.release()
        return out + self.wait(0.1)


class Modes(unittest.TestCase):
    def test_every_mode_is_recognised(self):
        self.assertEqual(mascon.identify(zuiki()), "zuiki")
        self.assertEqual(mascon.identify(zuiki(vid=0x33DD, pid=0x0002)), "zuiki")
        self.assertEqual(mascon.identify(dgoc44u()), "dgoc44u")
        self.assertEqual(mascon.identify(generic()), "generic")
        for kind, mode in (("PS1", "ps1"), ("N64", "n64"), ("SAT", "saturn"), ("DC", "dreamcast")):
            js = console(kind=kind)
            if kind == "DC":
                js.name = "Densha de Go! Plug & Play (DC Two Handle mode)"
            self.assertEqual(mascon.identify(js), mode)
        self.assertIsNone(mascon.identify(FakeJoy(vid=0x045E, pid=0x028E)))

    def test_five_modes_share_an_id_and_the_checksum_tells_them_apart(self):
        for crc, mode in mascon.CRC.items():
            js = console(crc=crc)
            js.name = "USB Gamepad"
            self.assertEqual(mascon.identify(js), mode)

    def test_every_notch_reads_back(self):
        for make in (zuiki, dgoc44u, generic, console):
            js = make()
            c = Controller(js)
            for p in range(6):
                js.set(power=p)
                self.assertEqual(c.read().notch, p, (make.__name__, "power", p))
            for b in range(10):
                js.set(brake=b)
                self.assertEqual(c.read().notch, -b, (make.__name__, "brake", b))

    def test_two_handles_can_both_be_away_from_neutral(self):
        for make in (dgoc44u, generic, console):
            js = make()
            js.set(power=3, brake=2)
            r = Controller(js).read()
            self.assertEqual((r.power, r.brake), (3, 2), make.__name__)

    def test_between_two_notches_is_no_notch(self):
        js = dgoc44u()
        js.set(power=None)
        self.assertIsNone(Controller(js).read().notch)

    def test_the_zuiki_comes_first(self):
        pads = Pads()
        for js in (FakeJoy(iid=1), console(iid=2), dgoc44u(iid=3), zuiki(iid=4)):
            pads.add_joystick(js)
        self.assertEqual(pads.main().mode_id, "zuiki")
        self.assertEqual(pads.order_index(pads.main()), 3)
        pads.remove(4)
        self.assertEqual(pads.main().mode_id, "dgoc44u")

    def test_a_gamepad_is_no_train_controller_but_works_the_menu(self):
        d = Driver(FakeJoy())
        self.assertIsNone(d.pads.main())
        self.assertEqual(d.tap(0), ["select"])


class Browsing(unittest.TestCase):
    MAKERS = (zuiki, dgoc44u, generic, console)

    def test_one_notch_is_one_step(self):
        for make in self.MAKERS:
            d = Driver(make())
            self.assertEqual(d.set(power=1), ["swing", "next"], make.__name__)
            self.assertEqual(d.set(power=2), ["next"])
            self.assertEqual(d.set(power=1), [])
            self.assertEqual(d.set(), [])
            self.assertEqual(d.set(brake=1), ["swing", "prev"])
            self.assertEqual(d.set(brake=2), ["prev"])
            self.assertEqual(d.set(), [])

    def test_a_handle_left_in_a_notch_does_not_scroll(self):
        for make in self.MAKERS:
            d = Driver(make())
            d.set(power=4)
            self.assertEqual(d.wait(30), [], make.__name__)

    def test_a_fast_throw_counts_every_notch(self):
        d = Driver(zuiki())
        self.assertEqual(d.set(power=5), ["swing"] + ["next"] * 5)

    def test_notches_passed_in_a_moment_are_not_steps_of_their_own(self):
        d = Driver(zuiki())
        d.set(power=1, seconds=0.02)
        d.set(power=2, seconds=0.02)
        self.assertEqual(d.set(power=0), [])

    def test_emergency_parks(self):
        d = Driver(zuiki())
        steps = sum((d.set(brake=b, seconds=0.1) for b in range(1, 9)), [])
        self.assertEqual(steps.count("prev"), 8)
        self.assertEqual(d.set(brake=EMERGENCY), ["park"])
        self.assertEqual(sum((d.set(brake=b, seconds=0.1) for b in range(8, -1, -1)), []), [])

    def test_plugged_in_away_from_neutral_moves_nothing(self):
        for make in self.MAKERS:
            js = make()
            js.set(brake=EMERGENCY)
            d = Driver(js)
            self.assertEqual(d.set(), [], make.__name__)
            self.assertEqual(d.set(power=1), ["swing", "next"])

    def test_the_button_held_to_choose_the_mode_does_nothing(self):
        js = generic()
        js.press(0)
        d = Driver(js)
        js.release()
        self.assertEqual(d.wait(), [])
        self.assertEqual(d.tap(0), ["select"])

    def test_the_playstation_pads_held_directions_do_nothing(self):
        d = Driver(console())
        self.assertEqual(d.wait(5), [])

    def test_buttons(self):
        d = Driver(zuiki())
        self.assertEqual(d.tap(2), ["select"])
        self.assertEqual(d.tap(0), ["select"])  # a Plug & Play's own A
        self.assertEqual(d.tap(9), ["back"])
        self.assertEqual(d.tap(3), ["next_tab"])
        d = Driver(dgoc44u())
        self.assertEqual(d.tap(1), ["select"])
        self.assertEqual(d.tap(5), ["back"])

    def test_dpad_repeats_slowly(self):
        d = Driver(zuiki())
        d.js.hats[0] = (0, -1)
        out = d.wait(1.0)
        self.assertEqual(set(out), {"down"})
        self.assertTrue(5 <= len(out) <= 8, len(out))

    def test_select_chords_are_the_dgocs_directions(self):
        d = Driver(dgoc44u())
        d.js.press(4)
        d.wait()
        d.js.press(3)
        self.assertEqual(d.wait(0.1), ["up"])

    def test_after_a_game_nothing_moves_until_the_hand_does(self):
        d = Driver(zuiki())
        d.js.set(brake=EMERGENCY)
        d.js.press(8, 9)
        d.pads.reset()
        self.assertEqual(d.wait(), [])


class QuitButtons(unittest.TestCase):
    def test_two_together(self):
        for make, start, select in ((zuiki, 9, 8), (dgoc44u, 5, 4), (generic, 9, 8), (console, 9, 8)):
            js = make()
            pads = Pads()
            pads.add_joystick(js)
            js.press(start)
            self.assertFalse(pads.quit_held(), make.__name__)
            js.press(select)
            self.assertTrue(pads.quit_held(), make.__name__)

    def test_home_is_what_a_plug_and_play_sends_for_both(self):
        js = zuiki()
        pads = Pads()
        pads.add_joystick(js)
        js.press(12)
        self.assertTrue(pads.quit_held())


class Learning(unittest.TestCase):
    def learner(self, js):
        self.pads = Pads()
        self.pads.add_joystick(js)
        self.l = Learner(self.pads)
        self.js = js
        self.tick()

    def tick(self, n=4):
        for _ in range(n):
            self.l.update(DT)

    def tap(self, *b):
        self.js.press(*b)
        self.tick()
        self.js.press(*b, down=False)
        self.tick()

    def test_a_known_controller_only_learns_buttons(self):
        self.learner(zuiki())
        self.tap(1)
        self.tap(9)
        self.tap(3)
        self.l.skip()
        self.tick()
        self.tap(4, 5)
        self.assertTrue(self.l.done)
        key, e = self.l.result()
        self.assertEqual(e["actions"], {"b": "select", "start": "back", "x": "next_tab"})
        self.assertEqual(e["quit"], [["l", "r"]])
        self.assertNotIn("handles", e)

    def test_an_unknown_lever_on_an_axis(self):
        js = FakeJoy(name="Lever box", axes=2, buttons=6)
        self.learner(js)
        self.tap(0)
        js.axes[1] = 1.0
        self.tap(0)
        js.axes[1] = -0.9
        self.tap(0)
        js.axes[1] = 0.0
        self.tap(1)
        for _ in range(3):
            self.l.skip()
            self.tick()
        key, e = self.l.result()
        c = Controller(js, e)
        self.assertEqual(c.mode_id, "learned")
        for v, notch in ((0, 0), (0.2, 1), (0.6, 3), (1.0, 5), (-0.9, -8)):
            js.axes[1] = v
            self.assertEqual(c.read().notch, notch, v)

    def test_an_unknown_lever_on_a_hat_or_buttons(self):
        js = FakeJoy(name="Button lever", axes=0, buttons=6, hats=1)
        self.learner(js)
        self.tap(0)
        js.press(4)
        self.tap(0)
        js.press(4, down=False)
        js.hats[0] = (0, -1)
        self.tap(0)
        js.hats[0] = (0, 0)
        self.tap(1)
        for _ in range(3):
            self.l.skip()
            self.tick()
        _, e = self.l.result()
        c = Controller(js, e)
        self.assertEqual(c.read().notch, 0)
        js.press(4)
        self.assertEqual(c.read().notch, 1)
        js.press(4, down=False)
        js.hats[0] = (0, -1)
        self.assertEqual(c.read().notch, -1)

    def test_nothing_moved_and_used_twice_are_said(self):
        js = FakeJoy(axes=2, buttons=6)
        self.learner(js)
        self.tap(0)
        self.tap(0)
        self.assertIn("Nothing moved", self.l.message)
        self.l.skip()
        self.l.skip()
        self.tick()
        self.tap(0)
        self.assertIn("already used", self.l.message)

    def test_saved_and_loaded(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "controls.json"
            self.assertEqual(mascon.load_controls(p), {})
            mascon.save_controls(p, {"x": {"name": "電車", "actions": {"a": "select"}}})
            self.assertEqual(mascon.load_controls(p)["x"]["actions"], {"a": "select"})
            p.write_text("broken", encoding="utf-8")
            self.assertEqual(mascon.load_controls(p), {})


if __name__ == "__main__":
    unittest.main()
