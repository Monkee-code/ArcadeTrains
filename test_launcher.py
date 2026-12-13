"""Tests for the launcher: the game cards, which controller a game wants, starting and following games, pictures.
The controllers have test_mascon.py, Steam test_steam.py, the emulators test_emus.py. Run all:
    .venv\\Scripts\\python -m unittest
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["SDL_VIDEODRIVER"] = "dummy"
import artwork  # noqa: E402
import emus  # noqa: E402
import steam  # noqa: E402
import trains_launcher as wl  # noqa: E402
from simulated import FakeJoy, console, dgoc44u, zuiki  # noqa: E402


class BrowseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wl.pygame.init()
        cls.app = wl.App(headless=True)

    def setUp(self):
        self.app.state, self.app.tab, self.app.sel, self.app.first_row = "browse", 0, {}, {}
        self.app.view = "grid"

    def test_grid_moves_by_rows_and_scrolls(self):
        app = self.app
        n = len(app.tab_games())
        app.browse_action("down")
        self.assertEqual(app.sel[0], wl.COLS)
        for _ in range(3):
            app.browse_action("down")
        self.assertEqual(app.sel[0], 4 * wl.COLS)
        self.assertEqual(app.first_row[0], 4 - wl.ROWS_VISIBLE + 1)  # scrolled to keep it in view
        app.browse_action("up")
        self.assertEqual(app.sel[0], 3 * wl.COLS)
        app.sel[0] = n - 2
        app.browse_action("right")
        app.browse_action("right")  # steering wraps from the last game to the first
        self.assertEqual(app.sel[0], 0)
        self.assertEqual(app.first_row[0], 0)

    def test_down_into_a_shorter_last_row_goes_to_the_last_game(self):
        app = self.app
        games = list(app.config.games)
        n = 2 * wl.COLS + 2  # a last row of 2 under two full rows
        app.config.games = games[:n]
        try:
            app.sel[0] = 2 * wl.COLS - 1  # end of the row above the last
            app.browse_action("down")
            self.assertEqual(app.sel[0], n - 1)
        finally:
            app.config.games = games

    def test_carousel_uses_up_down_for_systems(self):
        app = self.app
        app.toggle_view()
        self.assertEqual(app.view, "carousel")
        app.browse_action("down")
        self.assertEqual(app.tab, 1)
        app.browse_action("up")
        self.assertEqual(app.tab, 0)
        app.toggle_view()
        self.assertEqual(app.view, "grid")


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "roms").mkdir()
        self.exe = self.tmp / "duck.exe"
        self.exe.write_bytes(b"")
        self.cfg = wl.Config({}, [], {"duck": {"name": "DuckStation", "exe": str(self.exe), "romdir": "roms",
                                               "rom_ext": [".chd"], "args": ["--", "{rom_file}"]}}, {}, [])

    def test_ready_when_exe_and_rom_exist(self):
        (self.tmp / "roms" / "Densha de Go! (Japan).chd").write_bytes(b"")
        g = wl.Game(id="d", title="D", system="console", emulator="duck", rom="Densha de Go!*")
        p = wl.plan_launch(g, self.cfg, {})
        self.assertTrue(p.ready, p.problem)
        self.assertEqual(p.cmd, [str(self.exe), "--", str(self.tmp / "roms" / "Densha de Go! (Japan).chd")])

    def test_missing_rom_exe_and_drive(self):
        g = wl.Game(id="d", title="D", system="console", emulator="duck", rom="Densha*")
        self.assertIn("Missing Densha ... (.chd): put it in", wl.plan_launch(g, self.cfg, {}).problem)
        g = wl.Game(id="x", title="X", system="ddgo_pc", exe=str(self.tmp / "nope.exe"))
        self.assertIn("not found", wl.plan_launch(g, self.cfg, {}).problem)
        free = next(d for d in "QRSTUVWXYZ" if not Path(f"{d}:/").exists())
        g = wl.Game(id="x", title="X", system="ddgo_pc", exe=f"{free}:/Games/x.exe")
        self.assertEqual(wl.plan_launch(g, self.cfg, {}).problem, f"Drive {free}: isn't connected")
        g = wl.Game(id="x", title="X", system="ddgo_pc")
        self.assertIn("local-games.json", wl.plan_launch(g, self.cfg, {}).problem)

    def test_what_a_game_needs_is_said_but_it_still_starts(self):
        g = wl.Game(id="b", title="BVE", system="sim", exe=str(self.exe),
                    needs=[{"file": "Scenarios/*|Other", "what": "routes"}])
        p = wl.plan_launch(g, self.cfg, {})
        self.assertTrue(p.ready)
        self.assertEqual(p.warning, "Starts, but it has no routes")
        (self.tmp / "Scenarios").mkdir()
        (self.tmp / "Scenarios" / "a.txt").write_text("x")
        self.assertEqual(wl.plan_launch(g, self.cfg, {}).warning, "")

    def test_steam_games(self):
        g = wl.Game(id="s", title="S", system="pc", link="steam://rungameid/42")
        p = wl.plan_launch(g, self.cfg, {})
        self.assertTrue(p.ready)
        self.assertFalse(p.installed)
        apps = {"42": steam.SteamApp("42", "S", self.tmp, 6)}
        p = wl.plan_launch(g, self.cfg, apps)
        self.assertTrue(p.installed)
        self.assertEqual(p.folder, self.tmp)
        self.assertIn("update", p.warning)

    def test_displaymagician_shortcut_says_where_it_points(self):
        lnk = self.tmp / "Game.lnk"
        lnk.write_bytes(b"")
        g = wl.Game(id="a", title="A", system="pc", shortcut=str(lnk), magician="u1", track=str(self.tmp))
        with mock.patch.object(steam, "magician_target", lambda u: Path("E:/old/game.exe")):
            self.assertIn("looks for E:", wl.plan_launch(g, self.cfg, {}).problem)
        with mock.patch.object(steam, "magician_target", lambda u: self.exe):
            p = wl.plan_launch(g, self.cfg, {})
        self.assertTrue(p.ready)
        self.assertEqual((p.link, p.folder), (str(lnk), self.tmp))
        with mock.patch.object(steam, "magician_target", lambda u: None):
            self.assertIn("doesn't have", wl.plan_launch(g, self.cfg, {}).problem)

    def test_relative_copy_before_external_installation(self):
        game = wl.Game("a", "Game", "pc", exe="Games/Standalone/Port/start.exe")
        with mock.patch.object(wl, "APP_DIR", self.tmp):
            path = self.tmp / game.exe
            path.parent.mkdir(parents=True)
            path.touch()
            plan = wl.plan_launch(game, self.cfg, {})
            self.assertEqual(plan.cmd, [str(path)])
            self.assertEqual(plan.cwd, path.parent)
            self.assertIsNone(plan.link)
            path.unlink()
            self.assertFalse(wl.plan_launch(game, self.cfg, {}).ready)

    def test_local_games_add_to_the_cards(self):
        (self.tmp / "launcher.json").write_text(json.dumps({"settings": {"crt": True, "crt_beside_games": False},
                                                            "systems": [{"id": "pc", "name": "PC"}], "games": [
            {"id": "a", "title": "A", "system": "pc", "control": {"modes": {"zuiki": "directly"}}}]}), encoding="utf-8")
        (self.tmp / "local-games.json").write_text(json.dumps({"not_trains": ["9"], "settings": {"crt_beside_games": True},
                                                               "games": [
            {"id": "a", "exe": "D:/a.exe"}, {"id": "b", "title": "B", "system": "new"}]}), encoding="utf-8")
        cfg = wl.load_config(self.tmp / "launcher.json")
        a, b = cfg.games
        self.assertEqual((a.exe, a.modes), ("D:/a.exe", {"zuiki": "directly"}))
        self.assertEqual((b.title, cfg.systems[-1]["id"], cfg.not_trains), ("B", "new", {"9"}))
        self.assertEqual(cfg.settings, {"crt": True, "crt_beside_games": True})

    def test_shipped_cards(self):
        cfg = wl.load_config(Path(wl.__file__).parent / "launcher.json")
        ids = [g.id for g in cfg.games]
        self.assertEqual(len(ids), len(set(ids)))
        import mascon
        for g in cfg.games:
            self.assertTrue(set(g.modes) <= set(mascon.MODE_NAMES), g.id)
            self.assertTrue((g.control or {}).get("sources"), g.id)
            self.assertTrue(g.year, g.id)
        public = (Path(wl.__file__).parent / "launcher.json").read_text(encoding="utf-8")
        import re
        self.assertIsNone(re.search(r"(?<![a-z])[A-Za-z]:[/\\\\]", public))  # no paths of one PC


class AdviceTests(unittest.TestCase):
    def setUp(self):
        self.g = wl.Game(id="j", title="JR EAST", system="pc", control={"modes": {"zuiki": "directly"},
                                                                           "also": "gamepad"})

    def test_no_controller_is_fine(self):
        self.assertTrue(wl.advise(self.g, None).ok)

    def test_the_right_mode(self):
        import mascon
        a = wl.advise(self.g, mascon.Controller(zuiki()))
        self.assertTrue(a.ok)
        self.assertEqual(a.short, "ZUIKI: works, directly")

    def test_the_wrong_mode_says_how_to_switch(self):
        import mascon
        a = wl.advise(self.g, mascon.Controller(dgoc44u()))
        self.assertFalse(a.ok)
        text = " ".join(a.lines)
        self.assertIn("hold UP", text)
        self.assertIn("gamepad", text)

    def test_a_game_without_train_controllers(self):
        import mascon
        g = wl.Game(id="d", title="Derail", system="pc", control={"also": "keyboard"})
        a = wl.advise(g, mascon.Controller(zuiki()))
        self.assertFalse(a.ok)
        self.assertIn("can't read", a.lines[0])
        self.assertIn("Controller help", " ".join(wl.help_text(g)) + a.lines[-1])


class AppTests(unittest.TestCase):
    """The launcher with simulated controllers: the handle browses, the question before a game, starting games."""

    @classmethod
    def setUpClass(cls):
        wl.pygame.init()

    def setUp(self):
        self.app = wl.App(headless=True)
        self.app.save_state = lambda: None
        self.app.set_window_visible = lambda v: None
        self.ids = [g.id for g in self.app.config.games]

    def step(self, seconds=0.2):
        for _ in range(round(seconds * 60)):
            self.app.update(1 / 60)

    def select(self, game_id):
        self.app.tab, self.app.sel = 0, {0: self.ids.index(game_id)}

    def test_the_handle_browses_and_emergency_comes_back(self):
        js = zuiki()
        self.app.pads.add_joystick(js)
        self.step()
        self.select(self.ids[4])
        for p in (1, 2, 0):
            js.set(power=p)
            self.step()
        self.assertEqual(self.app.sel[0], 6)
        for b in range(1, 10):
            js.set(brake=b)
            self.step(0.1)
        self.assertEqual(self.app.sel[0], 6)  # the swing through the brake was undone
        js.set()
        self.step()
        js.press(9)
        self.step(0.1)
        self.assertEqual(self.app.state, "menu")
        js.release()
        self.step()
        js.set(power=1)
        self.step()
        self.assertEqual(self.app.menu_index, 1)

    def test_a_game_that_wants_another_mode_asks_first(self):
        js = dgoc44u()
        self.app.pads.add_joystick(js)
        self.step()
        self.select("hakodate")
        launched = []
        self.app.launch = lambda g: launched.append(g.id)
        self.app.plans["hakodate"] = wl.LaunchPlan(["x"], None, None)
        with mock.patch.object(steam, "process_names", lambda: set()):
            self.app.action("select")
        self.assertEqual(self.app.state, "ask")
        self.app.action("right")
        self.app.action("select")
        self.assertEqual((self.app.state, launched), ("browse", []))
        self.app.action("select")
        self.app.action("select")
        self.assertEqual(launched, ["hakodate"])

    def test_the_right_mode_starts_at_once(self):
        self.app.pads.add_joystick(zuiki())
        self.select("hakodate")
        launched = []
        self.app.launch = lambda g: launched.append(g.id)
        self.app.plans["hakodate"] = wl.LaunchPlan(["x"], None, None)
        self.app.action("select")
        self.assertEqual(launched, ["hakodate"])

    def test_a_steam_game_is_followed_and_closed(self):
        folder = Path(tempfile.mkdtemp())
        now = {1}
        opened = []
        apps = {"2614000": steam.SteamApp("2614000", "T", folder, 4)}
        with mock.patch.object(steam, "installed_apps", lambda: apps), \
                mock.patch.object(wl.os, "startfile", opened.append, create=True), \
                mock.patch.object(steam, "processes_in", lambda f: set(now)), \
                mock.patch.object(steam, "FolderRun", lambda f, real=steam.FolderRun: real(f, lambda _: set(now))):
            self.app.launch(next(g for g in self.app.config.games if g.id == "hakodate"))
            self.assertEqual((self.app.state, opened), ("running", ["steam://rungameid/2614000"]))
            now.add(7)
            self.step(2)
            self.assertEqual(self.app.follow.state, "running")
            closed = []
            self.app.follow.close = lambda: closed.append(True)
            with mock.patch.object(wl.artwork, "key_down", lambda vk: True):
                self.step(2)
            for _ in range(50):
                self.step(0.1)
                if self.app.state == "browse":
                    break
        self.assertEqual((closed, self.app.state), ([True], "browse"))

    def test_a_game_that_starts_itself_again_is_still_followed(self):
        folder = Path(tempfile.mkdtemp())
        exe = folder / "perfect.exe"
        exe.write_bytes(b"")
        game = wl.Game(id="restarts", title="R", system="ddgo_pc", exe=str(exe))
        now = {1}

        class Ended:
            pid = 99

            def poll(self):
                return 0

        with mock.patch.object(wl.subprocess, "Popen", lambda *a, **k: Ended()), \
                mock.patch.object(steam, "FolderRun", lambda f, real=steam.FolderRun: real(f, lambda _: set(now))):
            self.app.launch(game)
            self.assertEqual(self.app.state, "running")
            now.add(8)  # its second program, from the same folder; then the first one ends
            self.step(2)
            self.assertEqual((self.app.state, self.app.follow.state), ("running", "running"))
            now.discard(8)
            self.step(6)
        self.assertEqual(self.app.state, "browse")

    def test_a_game_that_simply_ends_is_not_waited_for_long(self):
        folder = Path(tempfile.mkdtemp())
        exe = folder / "game.exe"
        exe.write_bytes(b"")
        game = wl.Game(id="ends", title="E", system="ddgo_pc", exe=str(exe))

        class Ended:
            pid = 99

            def poll(self):
                return 0

        with mock.patch.object(wl.subprocess, "Popen", lambda *a, **k: Ended()), \
                mock.patch.object(steam, "FolderRun", lambda f, real=steam.FolderRun: real(f, lambda _: set())):
            self.app.launch(game)
            self.step(8)
        self.assertEqual((self.app.state, self.app.toast_msg), ("browse", ""))

    def test_a_game_not_installed_opens_its_steam_page(self):
        opened = []
        with mock.patch.object(steam, "installed_apps", lambda: {}), \
                mock.patch.object(wl.os, "startfile", opened.append, create=True):
            self.app.launch(next(g for g in self.app.config.games if g.id == "jreast"))
        self.assertEqual((opened, self.app.state), (["steam://store/2111630"], "browse"))

    def test_denconv_is_wanted_only_with_a_zuiki(self):
        g = next(g for g in self.app.config.games if g.id == "ddgo_final")
        self.assertIsNone(self.app.helper_for(g))
        self.app.pads.add_joystick(dgoc44u(iid=5))
        self.assertIsNone(self.app.helper_for(g))
        self.app.pads.add_joystick(zuiki(iid=6))
        self.assertEqual(self.app.helper_for(g)["name"], "DenConv")
        self.app.toggle_helpers()
        self.assertIsNone(self.app.helper_for(g))

    def test_denconv_not_running_is_said_before_the_game(self):
        self.app.pads.add_joystick(zuiki())
        self.select("ddgo_final")
        self.app.plans["ddgo_final"] = wl.LaunchPlan(["x"], None, None)
        launched, opened, running = [], [], set()
        self.app.launch = lambda g: launched.append(g.id)
        self.app.open_tool = lambda exe, hint="": (opened.append(exe.name), running.add(exe.name.lower()))
        with mock.patch.object(steam, "process_names", lambda: set(running)):
            self.app.action("select")
            self.assertEqual((self.app.state, self.app.ask_kind), ("ask", "helper"))
            self.app.action("select")  # Open DenConv
            self.assertEqual((opened, self.app.state), (["denconv418-481.exe"], "ask"))
            self.assertEqual([l for l, _ in self.app.ask_options()], ["Start", "Go back"])
            self.app.action("select")
        self.assertEqual(launched, ["ddgo_final"])
        with mock.patch.object(steam, "process_names", lambda: {"denconv418-481.exe"}):
            self.app.action("select")
        self.assertEqual(launched, ["ddgo_final"] * 2)

    def test_a_dgoc_needs_no_denconv(self):
        self.app.pads.add_joystick(dgoc44u())
        self.app.pads.add_joystick(console(iid=7))
        self.select("ddgo_final")
        self.app.plans["ddgo_final"] = wl.LaunchPlan(["x"], None, None)
        launched = []
        self.app.launch = lambda g: launched.append(g.id)
        self.app.action("select")
        self.assertEqual(launched, ["ddgo_final"])  # the DGOC-44U works directly

    def test_an_emulator_is_told_about_the_controller(self):
        tmp = Path(tempfile.mkdtemp())
        exe = tmp / "pcsx2.exe"
        self.app.pads.add_joystick(FakeJoy(iid=1))
        self.app.pads.add_joystick(zuiki(iid=2))
        g = next(g for g in self.app.config.games if g.id == "ps2_shinkansen")
        cmd, env = self.app.start_command(g, wl.LaunchPlan([str(exe), "--", "game.chd"], tmp, None))
        self.assertEqual(cmd, [str(exe), "--", "game.chd"])
        ini = (tmp / "inis" / "PCSX2.ini").read_text(encoding="utf-8")
        self.assertIn("TrainController_Power = SDL-1/+JoyAxis1", ini)
        self.assertIn("TrainController_subtype = 1", ini)
        self.assertEqual(env["SDL_JOYSTICK_HIDAPI_SWITCH"], "0")
        g = next(g for g in self.app.config.games if g.id == "ps2_tokyu")
        self.app.start_command(g, wl.LaunchPlan([str(exe)], tmp, None))
        self.assertIsInstance(self.app.bridge, emus.StepKeys)

    def test_a_controller_the_game_cant_use_is_left_out(self):
        tmp = Path(tempfile.mkdtemp())
        self.app.pads.add_joystick(console(kind="N64"))
        g = next(g for g in self.app.config.games if g.id == "ps2_final")
        self.app.start_command(g, wl.LaunchPlan([str(tmp / "pcsx2.exe")], tmp, None))
        self.assertIn("Type = None", (tmp / "inis" / "PCSX2.ini").read_text(encoding="utf-8"))

    def test_every_screen_draws(self):
        self.app.pads.add_joystick(zuiki())
        for gid in self.ids:
            self.select(gid)
            self.app.draw(1 / 60)
        self.app.state = "menu"
        self.app.draw(1 / 60)
        items = [label for label, _ in self.app.menu_items()]
        self.assertIn("Controller help for this game", items)


class FakeProc:
    def __init__(self):
        self.pid, self.code = 4242, None

    def poll(self):
        return self.code


class CrtTests(unittest.TestCase):
    """ReShade beside a game: put there with its settings, only the matching DLL taken away again, a DLL not ours left alone."""

    def test_in_and_out_again(self):
        import crt
        tmp = Path(tempfile.mkdtemp())
        game, rs = tmp / "game", tmp / "ReShade"
        game.mkdir()
        rs.mkdir()
        (rs / "ReShade32.dll").write_bytes(b"crosire 32")
        (game / "D3D8.dll").write_bytes(b"dgVoodoo")
        opts = {"dll": "dxgi.dll", "lines": 480, "bits": 32}
        self.assertTrue(crt.apply(game, rs, opts, True, 1080))
        (game / "ReShade.log").write_text("log")
        self.assertEqual(sorted(f.name for f in game.iterdir()),
                         ["ArcadeTrainsCRT.ini", "D3D8.dll", "ReShade.ini", "ReShade.log", "dxgi.dll"])
        self.assertFalse(crt.apply(game, rs, opts, False, 1080))
        self.assertFalse((game / "dxgi.dll").exists())
        self.assertEqual((game / "ReShade.log").read_text(), "log")
        self.assertTrue(crt.apply(game, rs, opts, True, 1440))
        (game / "dxgi.dll").write_bytes(b"somebody else's")
        self.assertFalse(crt.apply(game, rs, opts, True, 1080))
        self.assertEqual((game / "dxgi.dll").read_bytes(), b"somebody else's")


    def test_existing_files_preserved(self):
        import crt
        for name in ("dxgi.dll", "ReShade.ini", crt.PRESET):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "ReShade64.dll").write_bytes(b"crosire")
                (root / name).write_bytes(b"crosire")
                for on in (True, False):
                    self.assertFalse(crt.apply(root, root, dict(dll="dxgi.dll", lines=480), on, 1080))
                    self.assertEqual((root / name).read_bytes(), b"crosire")
                    self.assertEqual(len(list(root.iterdir())), 2)

    def test_changed_installation_preserved(self):
        import crt
        for name in ("dxgi.dll", "ReShade.ini", crt.PRESET):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "ReShade64.dll").write_bytes(b"crosire")
                opts = dict(dll="dxgi.dll", lines=480)
                self.assertTrue(crt.apply(root, root, opts, True, 1080))
                (root / name).write_bytes(b"crosire custom")
                for on in (False, True):
                    self.assertFalse(crt.apply(root, root, opts, on, 1440))
                    self.assertTrue((root / "dxgi.dll").exists())
                    self.assertEqual((root / name).read_bytes(), b"crosire custom")


class CaptureStopTests(unittest.TestCase):
    """Capture title screens with a pretend game: it can always be stopped, and nothing waits on the game."""

    @classmethod
    def setUpClass(cls):
        wl.pygame.init()

    def setUp(self):
        self.app = wl.App(headless=True)
        self.app.headless = False  # as on the real screen, but no window is touched
        self.app.set_window_visible = lambda v: None
        self.games = self.app.config.games[:2]
        for g in self.games:  # as if installed
            self.app.plans[g.id] = mock.Mock(ready=True, link=None, installed=True)
        self.esc, self.killed, self.procs, self.shot = False, [], [], None
        self.grab_waits = None
        test = self

        def popen(cmd, cwd=None, env=None):
            p = FakeProc()
            test.procs.append(p)
            return p

        def grab(pid):
            if test.grab_waits:
                test.grab_waits.wait(5)
            return test.shot

        def kill(pid):
            test.killed.append(pid)
            for p in test.procs:
                p.code = 1

        patches = [mock.patch.object(wl.artwork, "key_down", lambda vk: test.esc),
                   mock.patch.object(wl.artwork, "kill_tree_async", kill),
                   mock.patch.object(wl.artwork, "capture_process", grab),
                   mock.patch.object(wl.subprocess, "Popen", popen),
                   mock.patch.object(wl.App, "start_command", lambda s, eg, plan: (["game.exe"], {})),
                   mock.patch.object(wl.os, "name", "nt")]
        for pt in patches:
            pt.start()
            self.addCleanup(pt.stop)
        self.app.config.settings["capture_seconds"] = 5
        self.app.start_capture(self.games)
        self.assertEqual(self.app.state, "capture")

    def run_for(self, seconds, actions=()):
        for _ in range(int(seconds * 10)):
            if self.app.state != "capture":
                return
            self.app.update_capture(0.1, list(actions))

    def test_esc_stops_while_a_game_is_in_front(self):
        self.run_for(4)  # the gap, then the first game starts
        self.assertEqual(len(self.procs), 1)
        self.esc = True
        self.run_for(1)
        self.assertEqual(self.killed, [4242])
        self.assertEqual(self.app.state, "browse")
        self.assertEqual(len(self.procs), 1)  # the second game never started

    def test_esc_held_from_before_does_not_stop_it(self):
        self.esc = True
        self.app.capture["esc"] = True
        self.run_for(4)
        self.assertEqual(self.app.state, "capture")

    def test_the_menu_button_stops_it_between_games(self):
        self.run_for(1, ["back"])
        self.assertEqual((self.app.state, self.procs), ("browse", []))

    def test_a_window_that_does_not_answer_is_closed_and_the_run_goes_on(self):
        import threading as th
        self.grab_waits = th.Event()  # the grab hangs
        self.run_for(3 + 5 + 1)
        self.assertEqual(self.app.capture["phase"], "grab")
        self.run_for(wl.App.CAPTURE_GRAB_LIMIT + 1)
        self.assertEqual(self.killed, [4242])  # closed, and the launcher kept going meanwhile
        self.run_for(4)
        self.assertEqual(len(self.procs), 2)  # on to the next game
        self.grab_waits.set()

    def test_a_picture_is_saved(self):
        self.shot = (64, 64, bytes([200]) * (64 * 64 * 4))
        saved = []
        self.app.save_capture = lambda g, shot: saved.append(g.id)
        self.run_for(30)
        self.assertEqual(saved, [g.id for g in self.games])
        self.assertEqual(self.app.state, "browse")

class ArtworkTests(unittest.TestCase):
    def setUp(self):
        self.art = Path(tempfile.mkdtemp())

    def test_your_own_picture_then_captured_then_libretro(self):
        self.assertIsNone(artwork.find_art(self.art, "scud"))
        (self.art / "libretro").mkdir()
        (self.art / "libretro" / "scud.png").write_bytes(b"x")
        self.assertEqual(artwork.find_art(self.art, "scud").parent.name, "libretro")
        (self.art / "captured").mkdir()
        (self.art / "captured" / "scud.png").write_bytes(b"x")
        self.assertEqual(artwork.find_art(self.art, "scud").parent.name, "captured")
        (self.art / "scud.jpg").write_bytes(b"x")
        self.assertEqual(artwork.find_art(self.art, "scud"), self.art / "scud.jpg")
        # the Menu's Pictures choice
        self.assertIsNone(artwork.find_art(self.art, "scud", "titles"))
        self.assertEqual(artwork.find_art(self.art, "scud", "downloaded").parent.name, "libretro")
        self.assertEqual(artwork.find_art(self.art, "scud", "captured").parent.name, "captured")
        self.assertIsNone(artwork.find_art(self.art, "daytona", "captured"))  # none of that kind: its title card

    def test_libretro_tries_titles_then_snaps_then_flyers(self):
        asked = []

        def fetch(url):
            asked.append(url)
            return artwork.PNG + b"snap" if "Named_Snaps" in url else None

        out = artwork.download_libretro(self.art, "cruisn", ["MAME/Cruis'n USA (rev L4.1)"], fetch)
        self.assertEqual(out.read_bytes(), artwork.PNG + b"snap")
        self.assertEqual(asked[0], "https://raw.githubusercontent.com/libretro-thumbnails/MAME/master/Named_Titles/"
                                   "Cruis%27n%20USA%20%28rev%20L4.1%29.png")
        self.assertEqual(len(asked), 2)
        self.assertIsNone(artwork.download_libretro(self.art, "x", ["MAME/Nothing"], lambda url: None))

    def test_black_screens_are_not_kept(self):
        self.assertTrue(artwork.mostly_black(bytes(4 * 640 * 480)))
        self.assertFalse(artwork.mostly_black(bytes([200, 120, 40, 255]) * (640 * 480)))



if __name__ == "__main__":
    sys.exit(unittest.main())
