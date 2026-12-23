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
            con.execute("INSERT INTO PlaylistTracks (playlist_id, track_id, position) VALUES (1, 3, 2), (1, 2, 1)")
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
        self.assertEqual(lib["playlists"], {"Opener": ["music/A/c.mp3", "music/A/x.mp3"]})

        b2b.save({"ignore_crates": ["Old rips"]}, self.settings)
        b2b.queue("load", root, self.settings)
        _, warnings = self.run_pass(dry_run=True)
        self.assertEqual(warnings, [])
        with closing(self.host()) as con:
            self.assertEqual(db.crate_members(con, "B2B · Sam: Full library"), {})  # dry run wrote nothing
        _, warnings = self.run_pass()
        self.assertEqual(warnings, [])
        with closing(self.host()) as con:
            everything = db.crate_members(con, "B2B · Sam: Full library")
            x, c = db.track_id(con, f"{root}/music/A/x.mp3"), db.track_id(con, f"{root}/music/A/c.mp3")
            self.assertEqual(set(everything), {1, c, x})  # the host's a; the guest's c (preferred) and x
            self.assertIsNone(db.track_id(con, f"{root}/music/A/a.mp3"))
            self.assertEqual(set(db.crate_members(con, "B2B · Sam: Jungle")), {1, x})
            self.assertEqual(db.crate_members(con, "B2B · Sam: Opener"), {})  # a playlist now, in their order
            self.assertEqual([t for (t,) in con.execute("SELECT pt.track_id FROM PlaylistTracks pt JOIN Playlists p "
                              "ON p.id = pt.playlist_id WHERE p.name = 'B2B · Sam: Opener' ORDER BY pt.position")], [c, x])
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
            self.assertEqual(con.execute("SELECT count(*) FROM Playlists WHERE name LIKE 'B2B%'").fetchone()[0], 0)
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
            self.assertFalse([n for _, n, *_ in db.crates(con) if n.startswith("B2B · Sam")])
            self.assertEqual(con.execute("SELECT count(*) FROM Playlists WHERE name LIKE 'B2B%'").fetchone()[0], 0)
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
                s = {**b2b.DEFAULT_RULES, "prefer_cued": rule, "ignore_crates": ["Old rips"]}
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
            self.assertIn(a, db.crate_members(con, "B2B · Sam: Full library"))
            self.assertEqual(len(db.hot_cues(con, a)), 2)
        self.assertIn("loaded Sam: 2 track(s) added (1 for their hot cues), 1 already yours", done["b2b"])

    def test_a_plain_folder_is_never_unmounted(self):
        with mock.patch("subprocess.run") as run:
            self.assertIn("not a removable drive", REAL_UNMOUNT("/home/me/B2B"))
            self.assertIn("not a removable drive", REAL_UNMOUNT("/B2B"))
            run.assert_not_called()

    def test_old_settings_become_the_defaults(self):
        b2b.save({"ignore_crates": ["Old rips"], "prefer_cued": "more", "queue": [], "loaded": {}}, self.settings)
        s = b2b.settings(self.settings)
        self.assertEqual(s["defaults"], {"prefer_cued": "more", "ignore_crates": ["Old rips"], "ignore_playlists": []})
        self.assertNotIn("prefer_cued", s)
        new = b2b.rules_for(s, "Kim")  # a new guest: a copy of the defaults
        new["prefer_cued"] = "never"
        self.assertEqual(s["defaults"]["prefer_cued"], "more")

    def test_each_guest_has_own_rules_and_reload_applies_changes(self):
        self.cue_stick(0)  # guest's a has 2 hot cues, the host's none
        sam = str(self.stick / stick.FOLDER)
        with closing(db.connect(self.tmp / "guest.sqlite")) as con:
            stick.export(con, self.tmp / "stick2", "Kim")
        kim = str(self.tmp / "stick2" / stick.FOLDER)
        b2b.save({"defaults": {"prefer_cued": "never"}, "guests": {"Sam": {"prefer_cued": "none"}}}, self.settings)
        b2b.queue("load", sam, self.settings)
        b2b.queue("load", kim, self.settings)
        self.run_pass()
        with closing(self.host()) as con:
            self.assertIsNotNone(db.track_id(con, f"{sam}/music/A/a.mp3"))  # Sam's rule: the guest's, for its cues
            self.assertIsNone(db.track_id(con, f"{kim}/music/A/a.mp3"))  # Kim got the defaults: never
            self.assertIn(1, db.crate_members(con, "B2B · Kim: Full library"))
            kim_x = db.track_id(con, f"{kim}/music/A/x.mp3")
        s = b2b.settings(self.settings)
        self.assertEqual(s["guests"]["Kim"]["prefer_cued"], "never")  # kept, whatever the defaults become
        self.assertEqual(s["loaded_rules"][kim]["prefer_cued"], "never")

        s["guests"]["Kim"]["prefer_cued"] = "none"
        b2b.save(s, self.settings)
        b2b.queue("reload", kim, self.settings)
        done, warnings = self.run_pass()
        self.assertEqual(warnings, [])
        self.assertTrue(done["b2b"][-1].startswith("reloaded Kim: "), done)
        with closing(self.host()) as con:
            self.assertIsNotNone(db.track_id(con, f"{kim}/music/A/a.mp3"))
            self.assertEqual(db.track_id(con, f"{kim}/music/A/x.mp3"), kim_x)  # the same row came back
            self.assertIsNotNone(db.track_id(con, f"{sam}/music/A/a.mp3"))  # Sam untouched
        s = b2b.settings(self.settings)
        self.assertEqual(s["loaded_rules"][kim]["prefer_cued"], "none")
        self.assertEqual(set(s["loaded"]), {sam, kim})
        b2b.unmount.assert_not_called()  # the stick stays: it was loaded again

    def test_export_modes(self):
        with closing(sqlite3.connect(self.tmp / "host.sqlite")) as con, con:
            con.execute("INSERT INTO crates (id, name) VALUES (2, '_holes'), (3, 'mine, hidden')")
            con.execute("INSERT INTO crate_tracks VALUES (2, 1), (3, 3)")
            con.execute("INSERT INTO Playlists (id, name, position, hidden) VALUES (1, 'Set', 1, 0)")
            con.execute("INSERT INTO PlaylistTracks (playlist_id, track_id, position) VALUES (1, 1, 1)")
        hidden = {"want": {3}, "parked": {9: {"name": "parked", "tracks": [3]}},
                  "playlists_parked": {8: {"name": "old set", "tracks": [[2, 1, None]]}},
                  "by_mods": {"crates": {2: "cue-guess"}, "playlists": {1: "x"}}}
        with closing(self.host()) as con:
            self.assertEqual(stick.lists_for(con, "performance", hidden), ({"Old rips": [2]}, {}))
            self.assertEqual(stick.lists_for(con, "maintenance", hidden),
                             ({"Old rips": [2], "_holes": [1], "mine, hidden": [3], "parked": [3]},
                              {"Set": [1], "old set": [2]}))
            only = {"crates": {1: "suggest-next"}, "playlists": {1: "suggest-next"}}  # never exported, either mode
            for mode in stick.MODES:
                crates, playlists = stick.lists_for(con, mode, hidden, only)
                self.assertNotIn("Old rips", crates)
                self.assertNotIn("Set", playlists)
        with closing(db.connect(self.tmp / "guest.sqlite")) as con:  # what export writes: the lists given
            stick.export(con, self.stick, "Sam", crates={"Picked": [3]}, playlists={})
        lib = stick.read(self.stick / stick.FOLDER)
        self.assertEqual((lib["crates"], lib["playlists"]), ({"Picked": ["music/A/x.mp3"]}, {}))

    def test_serato_export(self):
        def fields(data):  # as Mixxx's seratofeature.cpp reads them
            out, i = [], 0
            while i < len(data):
                tag, n = data[i:i + 4].decode(), int.from_bytes(data[i + 4:i + 8], "big")
                out.append((tag, data[i + 8:i + 8 + n]))
                i += 8 + n
            self.assertEqual(i, len(data))
            return out
        text = lambda b: b.decode("utf-16-be")
        with closing(db.connect(self.tmp / "guest.sqlite")) as con:
            stick.export(con, self.stick, "Sam", formats=("serato",))
        self.assertFalse((self.stick / stick.FOLDER / "library.json").exists())  # B2B not ticked
        base = self.stick / "_Serato_"
        tracks = [dict((t, text(v)) for t, v in fields(v)) for t, v in fields((base / "database V2").read_bytes()) if t == "otrk"]
        self.assertEqual(sorted(t["pfil"] for t in tracks), ["B2B/music/A/a.mp3", "B2B/music/A/c.mp3", "B2B/music/A/x.mp3"])
        self.assertTrue(all((self.stick / t["pfil"]).is_file() for t in tracks))  # relative to the stick, as Mixxx resolves them
        self.assertEqual(next(t for t in tracks if t["pfil"].endswith("x.mp3"))["tbpm"], "174.00")
        crate = lambda name: [text(fields(v)[0][1]) for t, v in fields((base / "Subcrates" / f"{name}.crate").read_bytes()) if t == "otrk"]
        self.assertEqual(crate("Opener"), ["B2B/music/A/c.mp3", "B2B/music/A/x.mp3"])  # a playlist keeps its order
        self.assertEqual(sorted(crate("Jungle")), ["B2B/music/A/a.mp3", "B2B/music/A/x.mp3"])

        (base / stick.SERATO_MARK).unlink()  # a real Serato library: never overwritten
        before = (base / "database V2").read_bytes()
        with closing(db.connect(self.tmp / "guest.sqlite")) as con:
            n, warnings = stick.export(con, self.stick, "Sam", formats=("b2b", "serato"))
        self.assertEqual((base / "database V2").read_bytes(), before)
        self.assertIn("holds a real Serato library", warnings[-1])
        self.assertTrue((self.stick / stick.FOLDER / "library.json").exists())

    def test_drives(self):
        media = self.tmp / "media"
        (media / "EMPTY").mkdir(parents=True)
        with closing(db.connect(self.tmp / "guest.sqlite")) as con:
            stick.export(con, media / "STICK", "Sam")
        self.assertEqual(stick.drives([media]), [{"path": media / "EMPTY", "guest": None, "tracks": 0},
                                                 {"path": media / "STICK", "guest": "Sam", "tracks": 3}])
        self.assertEqual(stick.drives([self.tmp / "nothing here"]), [])

    def test_same_song(self):
        self.assertEqual(stick.key("Noisia ", "Diplodocus!"), stick.key("noisia", "diplodocus"))
        self.assertEqual(stick.same_song([(1, 300.0), (2, 200.5)], 199), 2)
        self.assertIsNone(stick.same_song([(1, 300.0)], 200))
        self.assertEqual(stick.same_song([(1, None)], 200), 1)


class PageTest(unittest.TestCase):
    def setUp(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
            from cratekeeper_b2b.page import Page
        except ImportError:
            self.skipTest("needs PySide6")
        QApplication.instance() or QApplication([])
        self.tmp = tmp = Path(tempfile.mkdtemp())
        make_db(tmp / "host.sqlite", [(str(tmp / "a.mp3"), 0)], str(tmp))
        (tmp / "g").mkdir()
        make_db(tmp / "guest.sqlite", [(str(tmp / "g" / "a.mp3"), 3)], str(tmp / "g"))
        (tmp / "g" / "a.mp3").write_bytes(b"audio")
        self.media = tmp / "media"
        with closing(db.connect(tmp / "guest.sqlite")) as con:
            for drive, guest in (("STICK1", "Sam"), ("STICK2", "Kim")):
                stick.export(con, self.media / drive, guest)
        (self.media / "PLAIN").mkdir()
        self.sam = str(self.media / "STICK1" / stick.FOLDER)
        self.settings = tmp / "b2b.json"
        cfg = mock.Mock(mixxx_db=tmp / "host.sqlite", actions_log=tmp / "actions.log")
        patcher = mock.patch.object(Page, "_start")  # never runs `apply` or `export` for real
        self.start = patcher.start()
        self.addCleanup(patcher.stop)
        self.page = Page(cfg, self.settings, media=[self.media])

    def select(self, guest):
        t = self.page.sticks
        t.clearSelection()
        t.selectRow(next(r for r in range(t.rowCount()) if t.item(r, 0).text() == guest))

    def column(self, table, c):
        return [table.item(r, c).text() for r in range(table.rowCount())]

    def test_sticks_rules_and_preview(self):
        p = self.page
        self.assertEqual(sorted(self.column(p.sticks, 0)), ["Kim", "Sam"])  # PLAIN holds no export
        self.assertEqual(self.column(p.sticks, 3), ["not loaded"] * 2)
        self.select("Sam")
        self.assertEqual(p.rules_for.currentData(), "Sam")
        self.assertIn("0 new · 1 guest's copy instead of yours · 0 yours", p.preview_summary.text())
        self.assertEqual(self.column(p.preview, 2), ["guest's copy"])
        self.assertEqual(self.column(p.preview, 3), ["hot cues: yours 0, theirs 3"])

        p.cue_rule.setCurrentIndex(p.cue_rule.findData("never"))  # Sam's rules only
        s = b2b.settings(self.settings)
        self.assertEqual((s["guests"]["Sam"]["prefer_cued"], s["defaults"]["prefer_cued"]), ("never", "none"))
        self.assertIn("1 yours", p.preview_summary.text())
        self.select("Kim")
        self.assertEqual(p.cue_rule.currentData(), "none")  # Kim: still the defaults
        self.assertIn("1 guest's copy", p.preview_summary.text())

    def test_load_reload_eject(self):
        p = self.page
        self.select("Sam")
        p.reload_button.click()
        self.start.assert_not_called()
        self.assertIn("Sam isn't loaded", p.output.toPlainText())
        p.load_button.click()
        self.start.assert_called_once_with(["apply"])
        self.assertEqual(b2b.settings(self.settings)["queue"], [{"op": "load", "root": self.sam}])

        s = b2b.settings(self.settings)  # as if the pass ran, and Sam's rules changed since
        s["queue"], s["loaded"] = [], {self.sam: "Sam"}
        s["loaded_rules"] = {self.sam: {**s["defaults"], "prefer_cued": "more"}}
        b2b.save(s, self.settings)
        p.refresh()
        self.assertIn("loaded; rules changed since", self.column(p.sticks, 3)[self.column(p.sticks, 0).index("Sam")])
        self.select("Sam")
        p.reload_button.click()
        p.eject_button.click()
        self.assertEqual(b2b.settings(self.settings)["queue"],
                         [{"op": "reload", "root": self.sam}, {"op": "eject", "root": self.sam}])

    def test_export_tab(self):
        p = self.page
        drives = [p.export_drive.itemData(i) for i in range(p.export_drive.count())]
        self.assertEqual(drives, [str(self.media / d) for d in ("PLAIN", "STICK1", "STICK2")])
        self.assertEqual(p.mode.currentData(), "performance")
        p.export_drive.setCurrentIndex(0)
        p.mode.setCurrentIndex(p.mode.findData("maintenance"))
        p.export_button.click()
        self.start.assert_called_once_with(["export", str(self.media / "PLAIN"), "--name", p.name.text(),
                                            "--mode", "maintenance", "--format", "b2b"], progress=True)
        self.start.reset_mock()
        p.formats["b2b"].setChecked(False)
        p.export_button.click()
        self.start.assert_not_called()  # nothing ticked: says so
        p.formats["serato"].setChecked(True)
        self.assertEqual(b2b.settings(self.settings)["export_formats"], ["serato"])  # remembered
        p.export_button.click()
        self.assertEqual(self.start.call_args.args[0][-2:], ["--format", "serato"])
