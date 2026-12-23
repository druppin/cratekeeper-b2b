import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from cratekeeper import db, mods
from cratekeeper.testing import make_db

import cratekeeper_b2b as b2b
REAL_UNMOUNT = b2b.unmount  # setUp mocks it
from cratekeeper_b2b import stick


class B2BTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for who in ("guest", "host"):
            (self.tmp / who).mkdir()
        # guest: a (also the host's), c (also the host's, but the host prefers the guest's copy), x (only theirs)
        g = [str(self.tmp / "guest" / f"{n}.mp3") for n in ("a", "c", "x")]
        for p in g:
            Path(p).write_bytes(b"audio" + p.encode())
        make_db(self.tmp / "guest.sqlite", [(g[0], 0), (g[1], 0), (g[2], 2)], str(self.tmp / "guest"))
        with closing(sqlite3.connect(self.tmp / "guest.sqlite")) as con, con:
            con.execute("UPDATE library SET bpm = 174, beats = x'0102' WHERE id = 3")
            con.execute("INSERT INTO crates (id, name) VALUES (1, 'Jungle')")
            con.execute("INSERT INTO crate_tracks VALUES (1, 3), (1, 1)")
            con.execute("INSERT INTO Playlists (id, name, position, hidden) VALUES (1, 'Opener', 1, 0)")
            con.execute("INSERT INTO PlaylistTracks (playlist_id, track_id, position) VALUES (1, 2, 1)")
        h = [str(self.tmp / "host" / f"{n}.mp3") for n in ("a", "c", "b")]
        make_db(self.tmp / "host.sqlite", [(p, 1) for p in h], str(self.tmp / "host"))
        with closing(sqlite3.connect(self.tmp / "host.sqlite")) as con, con:
            con.execute("INSERT INTO crates (id, name) VALUES (1, 'Old rips')")
            con.execute("INSERT INTO crate_tracks VALUES (1, 2)")
        self.stick = self.tmp / "stick"
        self.stick.mkdir()
        self.settings = self.tmp / "b2b.json"
        self.log = self.tmp / "actions.log"
        for p in (mock.patch.object(db, "mixxx_running", return_value=False),
                  mock.patch.object(b2b, "unmount", return_value="")):
            p.start()
            self.addCleanup(p.stop)

    def run_pass(self, dry_run=False):
        return mods.run(self.tmp / "host.sqlite", [b2b.B2B(self.settings)], self.tmp / "bk", self.log,
                        dry_run=dry_run, when="sync")

    def host(self):
        return db.connect(self.tmp / "host.sqlite")

    def test_export_load_eject(self):
        with closing(db.connect(self.tmp / "guest.sqlite")) as con:
            n, warnings = stick.export(con, self.stick, "Sam")
        self.assertEqual((n, warnings), (3, []))
        root = str(self.stick / stick.FOLDER)
        lib = stick.read(root)
        self.assertEqual(lib["crates"], {"Jungle": ["music/A/x.mp3", "music/A/a.mp3"]})
        self.assertEqual(lib["playlists"], {"Opener": ["music/A/c.mp3"]})

        b2b.save({"ignore_crates": ["Old rips"]}, self.settings)
        b2b.queue("load", root, self.settings)
        _, warnings = self.run_pass(dry_run=True)
        self.assertEqual(warnings, [])
        with closing(self.host()) as con:
            self.assertEqual(db.crate_members(con, "B2B · Sam"), {})  # dry run wrote nothing
        _, warnings = self.run_pass()
        self.assertEqual(warnings, [])
        with closing(self.host()) as con:
            everything = db.crate_members(con, "B2B · Sam")
            x, c = db.track_id(con, f"{root}/music/A/x.mp3"), db.track_id(con, f"{root}/music/A/c.mp3")
            self.assertEqual(set(everything), {1, c, x})  # the host's a; the guest's c (preferred) and x
            self.assertIsNone(db.track_id(con, f"{root}/music/A/a.mp3"))
            self.assertEqual(set(db.crate_members(con, "B2B · Sam: Jungle")), {1, x})
            self.assertEqual(set(db.crate_members(con, "B2B · Sam: Opener")), {c})
            self.assertEqual(tuple(con.execute("SELECT bpm, beats FROM library WHERE id = ?", (x,)).fetchone()), (174, b"\x01\x02"))
            self.assertEqual(len(db.hot_cues(con, x)), 2)
        s = b2b.settings(self.settings)
        self.assertEqual((s["queue"], s["loaded"]), ([], {root: "Sam"}))

        b2b.queue("eject", root, self.settings)
        _, warnings = self.run_pass()
        self.assertEqual(warnings, [])
        with closing(self.host()) as con:
            self.assertEqual(len(db.library_paths(con)), 3)  # the host's own, untouched
            self.assertEqual([n for _, n, *_ in db.crates(con)], ["Old rips"])
        b2b.unmount.assert_called_once_with(root)
        self.assertEqual(b2b.settings(self.settings)["loaded"], {})

        b2b.queue("load", root, self.settings)  # the same stick again: the same rows come back
        self.run_pass()
        with closing(self.host()) as con:
            self.assertEqual(db.track_id(con, f"{root}/music/A/x.mp3"), x)

    def test_a_pulled_stick_is_cleaned_up_at_the_next_pass(self):
        with closing(db.connect(self.tmp / "guest.sqlite")) as con:
            stick.export(con, self.stick, "Sam")
        root = str(self.stick / stick.FOLDER)
        b2b.queue("load", root, self.settings)
        self.run_pass()
        self.stick.rename(self.tmp / "elsewhere")
        self.run_pass()
        with closing(self.host()) as con:
            self.assertEqual(len(db.library_paths(con)), 3)
            self.assertNotIn("B2B · Sam", [n for _, n, *_ in db.crates(con)])
        b2b.unmount.assert_not_called()

    def cue_stick(self, host_a_cues: int):
        """Guest's a gets 2 hot cues; host's a gets `host_a_cues` (its non-hot cue row stays)."""
        with closing(sqlite3.connect(self.tmp / "guest.sqlite")) as con, con:
            con.executemany("INSERT INTO cues (track_id, type, position, hotcue) VALUES (1, 1, ?, ?)", [(10.0, 0), (20.0, 1)])
        with closing(sqlite3.connect(self.tmp / "host.sqlite")) as con, con:
            con.execute("DELETE FROM cues WHERE track_id = 1 AND hotcue >= 0")
            con.executemany("INSERT INTO cues (track_id, type, position, hotcue) VALUES (1, 1, 0, ?)",
                            [(h,) for h in range(host_a_cues)])
        with closing(db.connect(self.tmp / "guest.sqlite")) as con:
            stick.export(con, self.stick, "Sam")
        return stick.read(self.stick / stick.FOLDER)

    def test_hot_cue_rule(self):
        for host_a_cues, rule, a_swapped in ((0, "never", False), (0, "none", True), (0, "more", True),
                                             (1, "none", False), (1, "more", True), (2, "more", False)):
            with self.subTest(host_a_cues=host_a_cues, rule=rule):
                self.setUp()
                lib = self.cue_stick(host_a_cues)
                s = {**b2b.settings(self.settings), "prefer_cued": rule, "ignore_crates": ["Old rips"]}
                with closing(self.host()) as con:
                    got = b2b.pick(con, lib, s, set())
                self.assertEqual(got["music/A/a.mp3"],
                                 (None, f"hot cues: yours {host_a_cues}, theirs 2") if a_swapped else (1, ""))
                self.assertEqual(got["music/A/c.mp3"], (None, "yours is in a ticked crate or playlist"))
                self.assertEqual(got["music/A/x.mp3"], (None, ""))  # only theirs: added, no swap

    def test_load_uses_the_guests_copy_for_its_hot_cues(self):
        self.cue_stick(0)
        root = str(self.stick / stick.FOLDER)
        b2b.queue("load", root, self.settings)
        done, _ = self.run_pass()
        with closing(self.host()) as con:
            a = db.track_id(con, f"{root}/music/A/a.mp3")
            self.assertIsNotNone(a)
            self.assertIn(a, db.crate_members(con, "B2B · Sam"))
            self.assertEqual(len(db.hot_cues(con, a)), 2)
        self.assertIn("loaded Sam: 2 track(s) added (1 for their hot cues), 1 already yours", done["b2b"])

    def test_a_plain_folder_is_never_unmounted(self):
        with mock.patch("subprocess.run") as run:
            self.assertIn("not a removable drive", REAL_UNMOUNT("/home/me/B2B"))
            self.assertIn("not a removable drive", REAL_UNMOUNT("/B2B"))
            run.assert_not_called()

    def test_same_song(self):
        self.assertEqual(stick.key("Noisia ", "Diplodocus!"), stick.key("noisia", "diplodocus"))
        self.assertEqual(stick.same_song([(1, 300.0), (2, 200.5)], 199), 2)
        self.assertIsNone(stick.same_song([(1, 300.0)], 200))
        self.assertEqual(stick.same_song([(1, None)], 200), 1)



class PageTest(unittest.TestCase):
    def test_ticks_are_saved_and_load_is_queued(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QApplication
            from cratekeeper_b2b.page import Page
        except ImportError:
            self.skipTest("needs PySide6")
        QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp())
        make_db(tmp / "m.sqlite", [(str(tmp / "a.mp3"), 0)], str(tmp))
        (tmp / "stick" / stick.FOLDER).mkdir(parents=True)
        (tmp / "stick" / stick.FOLDER / "library.json").write_text("{}")
        cfg = mock.Mock(mixxx_db=tmp / "m.sqlite")
        with mock.patch.object(Page, "_start") as start:  # never runs `apply` on the real library
            page = Page(cfg, tmp / "b2b.json")
            page.stick.setText(str(tmp / "stick"))
            page.load()
            start.assert_called_once_with(["apply"])
        self.assertEqual(b2b.settings(tmp / "b2b.json")["queue"], [{"op": "load", "root": str(tmp / "stick" / stick.FOLDER)}])
        page.refresh()
        self.assertIn("Waiting for Mixxx to close", page.status.text())

    def test_cue_rule_is_saved_and_preview_lists_swaps(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
            from cratekeeper_b2b.page import Page
        except ImportError:
            self.skipTest("needs PySide6")
        QApplication.instance() or QApplication([])
        tmp = Path(tempfile.mkdtemp())
        make_db(tmp / "host.sqlite", [(str(tmp / "a.mp3"), 0)], str(tmp))
        (tmp / "guest").mkdir()
        make_db(tmp / "guest.sqlite", [(str(tmp / "guest" / "a.mp3"), 3)], str(tmp / "guest"))
        (tmp / "guest" / "a.mp3").write_bytes(b"audio")
        with closing(db.connect(tmp / "guest.sqlite")) as con:
            stick.export(con, tmp / "stick", "Sam")
        cfg = mock.Mock(mixxx_db=tmp / "host.sqlite", actions_log=tmp / "actions.log")
        with mock.patch.object(Page, "_start") as start:
            page = Page(cfg, tmp / "b2b.json")
            page.stick.setText(str(tmp / "stick"))
            page.preview()
            self.assertIn("Load would use the guest's copy of 1", page.output.toPlainText())
            self.assertIn("A – a    hot cues: yours 0, theirs 3", page.output.toPlainText())
            page.cue_rule.setCurrentIndex(page.cue_rule.findData("never"))  # an open preview follows the rule
            self.assertEqual(b2b.settings(tmp / "b2b.json")["prefer_cued"], "never")
            self.assertIn("Nothing you have would be swapped", page.output.toPlainText())
            start.assert_not_called()

