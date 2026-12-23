"""The B2B dashboard tab, with two tabs of its own. Export: your library onto a stick. Import: guests'
sticks, each guest's rules, a preview of what Load would do, and Load / Reload / Eject.
Commands run in a separate process (`python -m cratekeeper_b2b ...`) so the dashboard stays
responsive; this page only reads Mixxx's database, and holds no connection open."""
import getpass
import sys
from contextlib import closing
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QProcess, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
                               QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
                               QWidget)

from cratekeeper import db, mods

import cratekeeper_b2b as b2b
from cratekeeper_b2b import stick

CUE_RULES = {"never": "never (keep yours)", "none": "if yours has no hot cues and theirs has some",
             "more": "if theirs has more hot cues"}
MODE_HINTS = {"performance": "The crates and playlists Mixxx shows in performance mode: not the ones you hid "
                             "on the Cratekeeper tab, nor the ones mods hide. Every track either way.",
              "maintenance": "Every crate and playlist, hidden ones included. Every track either way."}
DEFAULT = "Default rules (new guests start from these)"


def _hint(text: str) -> QLabel:
    label = QLabel(text, wordWrap=True)
    label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
    return label


def _row(*widgets) -> QWidget:
    w = QWidget()
    row = QHBoxLayout(w)
    row.setContentsMargins(0, 0, 0, 0)
    for x in widgets:
        row.addStretch() if x is None else row.addWidget(x, 1 if isinstance(x, (QLineEdit, QComboBox)) else 0)
    return w


def _tick_list(names, label) -> QListWidget:
    w = QListWidget()
    w.setAccessibleName(label)
    for name in names:
        item = QListWidgetItem(name, w)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Unchecked)
    return w


def _ticked(w: QListWidget) -> list[str]:
    return [w.item(i).text() for i in range(w.count()) if w.item(i).checkState() == Qt.CheckState.Checked]


def _table(columns, label, stretch) -> QTableWidget:
    """Columns in `stretch` share the spare width; the others fit their contents."""
    t = QTableWidget(0, len(columns))
    t.setHorizontalHeaderLabels(columns)
    t.setAccessibleName(label)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.verticalHeader().setVisible(False)
    for c in range(len(columns)):
        t.horizontalHeader().setSectionResizeMode(
            c, QHeaderView.ResizeMode.Stretch if c in stretch else QHeaderView.ResizeMode.ResizeToContents)
    return t


def _fill(t: QTableWidget, rows, data=None) -> None:
    t.setSortingEnabled(False)
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            item = QTableWidgetItem(str(text))
            if data is not None:
                item.setData(Qt.ItemDataRole.UserRole, data[r])
            t.setItem(r, c, item)


class Page(QWidget):
    def __init__(self, cfg, settings_path=None, media=None):
        super().__init__()
        self._cfg, self._path, self._proc, self._partial = cfg, settings_path, None, ""
        self._media = media or stick.media_dirs()  # tests: a temporary folder
        self._extra: list[Path] = []  # folders added by hand ("Add folder…")
        self.error = QLabel(visible=False, wordWrap=True)
        try:
            with closing(db.connect(cfg.mixxx_db)) as con:
                crates = [n for _, n, *_ in db.crates(con) if not n.startswith(b2b.PREFIX)]
                playlists = [r[0] for r in con.execute("SELECT name FROM Playlists WHERE hidden = 0 ORDER BY name COLLATE NOCASE")]
        except Exception as e:  # locked or missing database: say so, show empty lists
            self.error.setText(f"Can't read the database: {e}")
            self.error.setVisible(True)
            crates, playlists = [], []

        self.tabs = QTabWidget()
        self.tabs.addTab(self._export_tab(), "Export")
        self.tabs.addTab(self._import_tab(crates, playlists), "Import")
        self.progress = QProgressBar(visible=False, format="%v of %m tracks (%p%)")
        self.progress.setAccessibleName("Export progress")
        self.output = QPlainTextEdit(readOnly=True)
        self.output.setAccessibleName("Output")
        self.output.setMaximumHeight(140)

        layout = QVBoxLayout(self)
        layout.addWidget(self.error)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.progress)
        layout.addWidget(self.output)

        self._watcher = QFileSystemWatcher([str(d) for d in self._media if d.is_dir()], self)
        self._watcher.directoryChanged.connect(lambda _d: self.refresh())  # a stick plugged in or out
        self.refresh()

    # --- Export -----------------------------------------------------------------------------------
    def _export_tab(self) -> QWidget:
        self.export_drive = QComboBox()
        self.export_drive.setAccessibleName("Drive to export to")
        browse = QPushButton("Other folder…")
        browse.clicked.connect(lambda: self._add_folder(select_in=self.export_drive))
        self.name = QLineEdit(getpass.getuser())
        self.name.setAccessibleName("Your name, as the host sees it")
        self.mode = QComboBox()
        self.mode.setAccessibleName("Which crates and playlists to export")
        for m in stick.MODES:
            self.mode.addItem(m, m)
        self.mode_hint = _hint(MODE_HINTS["performance"])
        self.mode.currentIndexChanged.connect(lambda: self.mode_hint.setText(MODE_HINTS[self.mode.currentData()]))
        ticked = b2b.settings(self._path)["export_formats"]
        self.formats = {"b2b": QCheckBox("B2B: the host Loads it, with their rules"),
                        "serato": QCheckBox("Serato: the host plugs it in, even with Mixxx open, "
                                            "and plays it from Mixxx's Serato sidebar (no cues yet)")}
        for k, box in self.formats.items():
            box.setChecked(k in ticked)
            box.toggled.connect(self._set_formats)
        self.export_button = QPushButton("Export my library")
        self.export_button.clicked.connect(self.export)

        w = QWidget()
        f = QFormLayout(w)
        f.addRow(_hint("Copies your tracks, cues, beatgrids, crates and playlists to <drive>/B2B. "
                       "Works while Mixxx is open. Exporting again copies only new audio."))
        f.addRow("Drive:", _row(self.export_drive, browse))
        f.addRow("Your name:", self.name)
        mode = QWidget()
        m = QVBoxLayout(mode)
        m.setContentsMargins(0, 0, 0, 0)
        m.addWidget(_row(self.mode, None))
        m.addWidget(self.mode_hint)
        f.addRow("Crates from:", mode)
        fmt = QWidget()
        v = QVBoxLayout(fmt)
        v.setContentsMargins(0, 0, 0, 0)
        for box in self.formats.values():
            v.addWidget(box)
        f.addRow("Formats:", fmt)
        f.addRow(_row(None, self.export_button))
        return w

    def _set_formats(self):
        s = b2b.settings(self._path)
        s["export_formats"] = [k for k, box in self.formats.items() if box.isChecked()]
        b2b.save(s, self._path)

    def export(self):
        d = self.export_drive.currentData()
        formats = [k for k, box in self.formats.items() if box.isChecked()]
        if not d or not Path(d).is_dir():
            self.output.setPlainText("Plug in a drive, or pick a folder with Other folder…")
        elif not formats:
            self.output.setPlainText("Tick a format: B2B, Serato or both.")
        elif self.name.text().strip():
            self._start(["export", d, "--name", self.name.text().strip(), "--mode", self.mode.currentData(),
                         "--format", ",".join(formats)], progress=True)

    # --- Import -----------------------------------------------------------------------------------
    def _import_tab(self, crates, playlists) -> QWidget:
        self.sticks = _table(["Guest", "Tracks", "Drive", "Status"], "Guest sticks", stretch={2})
        self.sticks.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.sticks.itemSelectionChanged.connect(self._stick_selected)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        add = QPushButton("Add folder…")
        add.clicked.connect(lambda: self._add_folder())
        self.load_button = QPushButton("Load")
        self.load_button.clicked.connect(lambda: self._queue("load"))
        self.reload_button = QPushButton("Reload with current rules")
        self.reload_button.clicked.connect(lambda: self._queue("reload"))
        self.eject_button = QPushButton("Eject")
        self.eject_button.clicked.connect(lambda: self._queue("eject"))

        self.rules_for = QComboBox()
        self.rules_for.setAccessibleName("Whose rules")
        self.rules_for.currentIndexChanged.connect(self._show_rules)
        self.cue_rule = QComboBox()
        self.cue_rule.setAccessibleName("When you both have a song, use the guest's copy")
        for key, label in CUE_RULES.items():
            self.cue_rule.addItem(label, key)
        self.cue_rule.currentIndexChanged.connect(lambda: self._set_rule("prefer_cued", self.cue_rule.currentData()))
        self.ignore_crates = _tick_list(crates, "Always use the guest's copy of tracks in these crates")
        self.ignore_playlists = _tick_list(playlists, "Always use the guest's copy of tracks in these playlists")
        for key, lw in (("ignore_crates", self.ignore_crates), ("ignore_playlists", self.ignore_playlists)):
            lw.itemChanged.connect(lambda _i, key=key, lw=lw: self._set_rule(key, _ticked(lw)))

        self.preview_summary = QLabel(wordWrap=True)
        self.preview = _table(["Artist", "Title", "Uses", "Why"], "What Load would do", stretch={0, 1})
        self.preview.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)

        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(_hint("Guests' sticks plugged in here. Load adds a guest's tracks (playing from the stick) "
                          f"and crates named '{b2b.PREFIX}<guest>: {b2b.FULL}' and '{b2b.PREFIX}<guest>: <crate>'. Changes are made only while Mixxx is closed: "
                          "with Mixxx open, they happen when it closes. Eject before pulling a stick out."))
        v.addWidget(self.sticks, 1)
        v.addWidget(_row(refresh, add, None, self.load_button, self.reload_button, self.eject_button))

        rules = QGroupBox("Rules")
        r = QVBoxLayout(rules)
        r.addWidget(_row(QLabel("For:"), self.rules_for))
        r.addWidget(QLabel("When you both have a song, use the guest's copy:"))
        r.addWidget(self.cue_rule)
        r.addWidget(QLabel("Always use the guest's copy of tracks in:"))
        cols = QHBoxLayout()
        for title, lw in (("Crates", self.ignore_crates), ("Playlists", self.ignore_playlists)):
            col = QVBoxLayout()
            col.addWidget(QLabel(f"<b>{title}</b>"))
            col.addWidget(lw)
            cols.addLayout(col)
        r.addLayout(cols)

        preview = QGroupBox("What Load would do (selected stick)")
        p = QVBoxLayout(preview)
        p.addWidget(self.preview_summary)
        p.addWidget(self.preview)

        below = QHBoxLayout()
        below.addWidget(rules, 1)
        below.addWidget(preview, 2)
        v.addLayout(below, 2)
        return w

    def _guest(self) -> str | None:
        """The guest whose rules are showing; None for the defaults."""
        return self.rules_for.currentData()

    def _show_rules(self):
        s = b2b.settings(self._path)
        rules = s["defaults"] if self._guest() is None else b2b.rules_for(s, self._guest())
        for w in (self.cue_rule, self.ignore_crates, self.ignore_playlists):
            w.blockSignals(True)
        self.cue_rule.setCurrentIndex(max(0, self.cue_rule.findData(rules["prefer_cued"])))
        for key, lw in (("ignore_crates", self.ignore_crates), ("ignore_playlists", self.ignore_playlists)):
            for i in range(lw.count()):
                lw.item(i).setCheckState(Qt.CheckState.Checked if lw.item(i).text() in rules[key] else Qt.CheckState.Unchecked)
        for w in (self.cue_rule, self.ignore_crates, self.ignore_playlists):
            w.blockSignals(False)

    def _set_rule(self, key, value):
        s = b2b.settings(self._path)
        g = self._guest()
        (s["defaults"] if g is None else s["guests"].setdefault(g, b2b.rules_for(s, g)))[key] = value
        b2b.save(s, self._path)
        self._show_sticks(s)  # "rules changed" may have come or gone
        self.show_preview()

    def _selected(self) -> list[tuple[str, str]]:
        """[(stick's B2B folder, guest)] of the selected rows."""
        rows = sorted({i.row() for i in self.sticks.selectedItems()})
        return [self.sticks.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows]

    def _stick_selected(self):
        sel = self._selected()
        if sel:
            i = self.rules_for.findData(sel[0][1])
            if i >= 0 and i != self.rules_for.currentIndex():
                self.rules_for.setCurrentIndex(i)  # shows that guest's rules
        self.show_preview()

    def show_preview(self):
        """What Load would do with the first selected stick, under its guest's rules. Only reads."""
        sel = self._selected()
        if not sel:
            self.preview_summary.setText("Select a stick to see what Load would do.")
            self.preview.setRowCount(0)
            return
        root, guest = sel[0]
        try:
            lib = stick.read(root)
            added = {t for t, m in mods.track_records(self._cfg.actions_log).items() if m == b2b.mod.name}
            with closing(db.connect(self._cfg.mixxx_db)) as con:
                choice = b2b.pick(con, lib, b2b.rules_for(b2b.settings(self._path), guest), added)
        except Exception as e:  # stick pulled, locked database, damaged export: say so
            self.preview_summary.setText(f"Can't preview {guest}'s stick: {e}")
            self.preview.setRowCount(0)
            return
        rows = []
        for t in lib["tracks"]:
            mine, why = choice[t["file"]]
            uses = "yours" if mine is not None else "guest's copy" if why else "new"
            rows.append((t["row"].get("artist") or "", t["row"].get("title") or "", uses, why))
        new, theirs, yours = (sum(r[2] == u for r in rows) for u in ("new", "guest's copy", "yours"))
        self.preview_summary.setText(f"{guest}: {len(rows)} tracks. {new} new · {theirs} guest's copy instead of yours "
                                     f"· {yours} yours")
        _fill(self.preview, rows)
        self.preview.setSortingEnabled(True)
        self.preview.sortItems(2)

    def _show_sticks(self, s):
        found = {str(Path(d["path"]) / stick.FOLDER): d for d in stick.drives(self._media) if d["guest"]}
        for f in self._extra:
            try:
                lib = stick.read(f / stick.FOLDER)
                found[str(f / stick.FOLDER)] = {"path": f, "guest": lib["guest"], "tracks": len(lib["tracks"])}
            except (OSError, ValueError, KeyError):
                pass
        waiting = {q["root"]: q["op"] for q in s["queue"]}
        rows, data = [], []
        for root in sorted(set(found) | set(s["loaded"])):
            d = found.get(root)
            guest = d["guest"] if d else s["loaded"][root]
            if root in waiting:
                status = f"{waiting[root]}: waiting for Mixxx to close"
            elif root in s["loaded"] and not d:
                status = "pulled out: cleaned up at the next pass"
            elif root in s["loaded"]:
                changed = s["loaded_rules"].get(root, b2b.rules_for(s, guest)) != b2b.rules_for(s, guest)
                status = "loaded; rules changed since: Reload to apply" if changed else "loaded"
            else:
                status = "not loaded"
            rows.append((guest, d["tracks"] if d else "", str(Path(root).parent), status))
            data.append((root, guest))
        keep = {r for r, _ in self._selected()}
        self.sticks.blockSignals(True)
        _fill(self.sticks, rows, data)
        for r, (root, _) in enumerate(data):
            if root in keep:
                self.sticks.selectRow(r)
        self.sticks.blockSignals(False)
        return found

    def refresh(self):
        s = b2b.settings(self._path)
        found = self._show_sticks(s)
        # Export: every drive, B2B or not
        current = self.export_drive.currentData()
        self.export_drive.clear()
        for d in stick.drives(self._media) + [{"path": f, "guest": None} for f in self._extra]:
            self.export_drive.addItem(f"{d['path']}" + (f"  (holds {d['guest']}'s export)" if d["guest"] else ""),
                                      str(d["path"]))
        self.export_drive.setCurrentIndex(max(0, self.export_drive.findData(current)))
        # whose rules: the defaults, guests with saved rules, and guests plugged in
        g = self._guest()
        names = sorted(set(s["guests"]) | {d["guest"] for d in found.values()} | set(s["loaded"].values()), key=str.casefold)
        self.rules_for.blockSignals(True)
        self.rules_for.clear()
        self.rules_for.addItem(DEFAULT, None)
        for name in names:
            self.rules_for.addItem(name + ("" if name in s["guests"] else "  (default rules so far)"), name)
        self.rules_for.setCurrentIndex(max(0, self.rules_for.findData(g)))
        self.rules_for.blockSignals(False)
        self._show_rules()
        self.show_preview()

    def _add_folder(self, select_in=None):
        d = QFileDialog.getExistingDirectory(self, "A drive or folder", str(Path.home()))
        if d:
            self._extra.append(Path(d))
            self.refresh()
            if select_in is not None:
                select_in.setCurrentIndex(select_in.findData(d))

    def _queue(self, op):
        s = b2b.settings(self._path)
        todo, skipped = [], [] if self._selected() else ["Select one or more sticks first."]
        for root, guest in self._selected():
            loaded = root in s["loaded"]
            if op == "load" and loaded:
                skipped.append(f"{guest} is loaded already: Reload applies changed rules")
            elif op in ("reload", "eject") and not loaded:
                skipped.append(f"{guest} isn't loaded")
            elif op in ("load", "reload") and not Path(root, "library.json").is_file():
                skipped.append(f"{guest}'s stick isn't plugged in")
            else:
                todo.append(root)
        for root in todo:
            b2b.queue(op, root, self._path)
        if todo:
            self._start(["apply"])  # clears the output
        else:
            self.output.clear()
        for line in skipped:
            self.output.appendPlainText(line)

    # --- running commands -------------------------------------------------------------------------
    def _buttons(self):
        return (self.export_button, self.load_button, self.reload_button, self.eject_button)

    def _start(self, args, progress=False):
        self.output.clear()
        self._partial = ""
        self.progress.setVisible(progress)
        self.progress.setRange(0, 0)
        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._proc.readyReadStandardOutput.connect(
            lambda: self.show_output(bytes(self._proc.readAllStandardOutput()).decode(errors="replace")))
        self._proc.finished.connect(self._done)
        for b in self._buttons():
            b.setEnabled(False)
        self.refresh()
        self._proc.start(sys.executable, ["-u", "-m", "cratekeeper_b2b", *args])

    def show_output(self, text: str):
        *lines, self._partial = (self._partial + text).split("\n")
        for line in lines:
            if line.startswith("progress "):
                done, total = map(int, line.split()[1].split("/"))
                self.progress.setRange(0, total)
                self.progress.setValue(done)
            elif line.strip():
                self.output.appendPlainText(line.rstrip())

    def _done(self, code, _status):
        self.show_output("\n")
        for b in self._buttons():
            b.setEnabled(True)
        if self.progress.maximum() == 0:
            self.progress.setRange(0, 1)
        self.refresh()
        self.output.appendPlainText("Done." if code == 0 else f"Stopped with exit code {code}.")
