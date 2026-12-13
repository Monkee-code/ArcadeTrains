"""Steam's files and following a game by its folder, with made-up libraries and processes."""
import json
import tempfile
import unittest
from pathlib import Path

import steam


def library(root: Path, apps: list) -> Path:
    for app, name, folder, flags, there in apps:
        (root / "steamapps" / "common").mkdir(parents=True, exist_ok=True)
        (root / "steamapps" / f"appmanifest_{app}.acf").write_text(
            f'"AppState"\n{{\n\t"appid"\t\t"{app}"\n\t"name"\t\t"{name}"\n\t"StateFlags"\t\t"{flags}"\n'
            f'\t"installdir"\t\t"{folder}"\n\t"UserConfig"\n\t{{\n\t\t"language"\t\t"english"\n\t}}\n}}\n', encoding="utf-8")
        if there:
            (root / "steamapps" / "common" / folder).mkdir()
    return root


class Files(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.main = library(Path(t.name) / "Steam", [(1, "Some Shooter", "Shooter", 4, True)])
        self.second = library(Path(t.name) / "Library", [
            (2, "JR EAST Train Simulator", "JRE", 4, True), (3, "TRAM CITY", "Tram", 6, True),
            (4, "Metro Sim", "Metro", 4, False), (5, "Half Rail", "Half", 1026, True), (6, "Training Day", "T", 4, True)])
        esc = str(self.second).replace("\\", "\\\\")
        (self.main / "steamapps" / "libraryfolders.vdf").write_text(
            f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{str(self.main)}"\n\t}}\n\t"1"\n\t{{\n\t\t"path"\t\t"{esc}"\n'
            '\t\t"apps"\n\t\t{\n\t\t\t"2"\t\t"123"\n\t\t}\n\t}\n\t"2"\n\t{\n\t\t"path"\t\t"Q:\\\\Gone"\n\t}\n}\n', encoding="utf-8")

    def test_every_library_is_read_and_a_missing_one_is_no_problem(self):
        apps = steam.installed_apps(self.main)
        self.assertEqual(set(apps), {"1", "2", "3", "4", "5", "6"})
        self.assertEqual([a for a in sorted(apps) if apps[a].installed], ["1", "2", "3", "6"])
        self.assertTrue(apps["3"].update_waiting)
        self.assertFalse(apps["2"].update_waiting)

    def test_train_games_are_found_by_name(self):
        found = steam.find_trains(steam.installed_apps(self.main), {"3"})
        self.assertEqual([a.id for a in found], ["2"])

    def test_no_steam(self):
        self.assertEqual(steam.library_dirs(None), [])

    def test_picture(self):
        p = self.main / "appcache" / "librarycache" / "2" / "abc"
        p.mkdir(parents=True)
        (p / "header.jpg").write_bytes(b"x")
        self.assertEqual(steam.steam_picture("2", self.main), p / "header.jpg")
        self.assertIsNone(steam.steam_picture("3", self.main))

    def test_displaymagician(self):
        for enc in ("utf-8", "utf-16"):
            p = self.main / "Shortcuts.json"
            p.write_text(json.dumps([{"UUID": "AB-1", "ExecutableNameAndPath": "E:\\x\\game.exe"}]), encoding=enc)
            self.assertEqual(steam.magician_target("ab-1", p), Path("E:/x/game.exe"))
            self.assertIsNone(steam.magician_target("nope", p))


class Following(unittest.TestCase):
    def setUp(self):
        self.now = {1}
        self.run_ = steam.FolderRun(Path("X:/Game"), lambda folder: set(self.now))

    def tick(self, seconds):
        for _ in range(round(seconds / 0.1)):
            self.run_.update(0.1)
        return self.run_.state

    def test_waits_runs_and_ends(self):
        self.assertEqual(self.tick(20), "starting")
        self.now = {1, 7}
        self.assertEqual(self.tick(2), "running")
        self.now = {1}
        self.assertEqual(self.tick(2), "running")  # it may be starting itself again
        self.now = {1, 8}
        self.assertEqual(self.tick(10), "running")
        self.now = {1}
        self.assertEqual(self.tick(8), "ended")
        self.assertFalse(self.run_.never_came)

    def test_gives_up_when_nothing_comes(self):
        self.assertEqual(self.tick(170), "starting")
        self.assertEqual(self.tick(15), "ended")
        self.assertTrue(self.run_.never_came)

    def test_asks_before_it_kills_and_never_touches_what_ran_before(self):
        self.now = {1, 7, 8}
        self.tick(2)
        asked, killed = [], []

        def ask(pids):
            asked.append(set(pids))
            self.now = {1, 8}  # one of them closes by itself
            return 1

        self.run_.close(ask=ask, end=lambda pids: killed.append(set(pids)), sleep=lambda s: None)
        self.assertEqual(asked, [{7, 8}])
        self.assertEqual(killed, [{8}])
        self.assertEqual(self.run_.state, "ended")

    def test_real_processes_are_found_by_folder(self):
        import sys
        import os
        # in a venv the running program is the base Python
        mine = Path(steam.program_of(os.getpid())).parent
        self.assertIn(os.getpid(), steam.processes_in(mine))
        self.assertNotIn(os.getpid(), steam.processes_in(Path(sys.prefix) / "nowhere"))


if __name__ == "__main__":
    unittest.main()
