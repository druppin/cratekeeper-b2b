"""The B2B dashboard tab: export your library to a stick; load a guest's stick and eject it.
Commands run in a separate process (`python -m cratekeeper_b2b ...`) so the dashboard stays
responsive; this page only reads Mixxx's database, and holds no connection open."""
import getpass
import sys
from contextlib import closing
from pathlib import Path

from PySide6.QtCore import QProcess, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget)

from cratekeeper import db, mods

import cratekeeper_b2b as b2b
from cratekeeper_b2b import stick


def _hint(text: str) -> QLabel:
    label = QLabel(text, wordWrap=True)
    label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
    return label


def _row(*widgets) -> QWidget:
    w = QWidget()
    row = QHBoxLayout(w)
    row.setContentsMargins(0, 0, 0, 0)
    for x in widgets:
        row.addStretch() if x is None else row.addWidget(x, 1 if isinstance(x, QLineEdit) else 0)
    return w


def _tick_list(names, label, ticked) -> QListWidget:
    w = QListWidget()
    w.setAccessibleName(label)
    for name in names:
        item = QListWidgetItem(name, w)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if name in ticked else Qt.CheckState.Unchecked)
    return w


def _ticked(w: QListWidget) -> list[str]:
    return [w.item(i).text() for i in range(w.count()) if w.item(i).checkState() == Qt.CheckState.Checked]


CUE_RULES = {"never": "never (keep yours)", "none": "if yours has no hot cues and theirs has some",
             "more": "if theirs has more hot cues"}


def _default_stick() -> str:
    media = Path("/run/media") / getpass.getuser()
    sticks = sorted(p for p in media.iterdir() if p.is_dir()) if media.is_dir() else []
    return str(sticks[0]) if sticks else ""


class Page(QWidget):
    def __init__(self, cfg, settings_path=None):
        super().__init__()
        self._cfg, self._path, self._proc, self._partial = cfg, settings_path, None, ""
        s = b2b.settings(settings_path)
        self.error = QLabel(visible=False, wordWrap=True)
        try:
            with closing(db.connect(cfg.mixxx_db)) as con:
                crates = [n for _, n, *_ in db.crates(con) if not n.startswith(b2b.PREFIX)]
                playlists = [r[0] for r in con.execute("SELECT name FROM Playlists WHERE hidden = 0 ORDER BY name COLLATE NOCASE")]
        except Exception as e:  # locked or missing database: say so, show empty lists
            self.error.setText(f"Can't read the database: {e}")
            self.error.setVisible(True)
            crates, playlists = [], []

        self.stick = QLineEdit(_default_stick())
        self.stick.setPlaceholderText("The stick's folder, e.g. /run/media/you/STICK")
        self.stick.setAccessibleName("USB stick folder")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        self.name = QLineEdit(getpass.getuser())
        self.name.setAccessibleName("Your name, as the host sees it")
        self.export_button = QPushButton("Export my library")
        self.export_button.clicked.connect(self.export)
        self.load_button = QPushButton("Load guest's library")
        self.load_button.clicked.connect(self.load)
        self.loaded = QListWidget()
        self.loaded.setAccessibleName("Loaded guest sticks")
        self.eject_button = QPushButton("Eject selected")
        self.eject_button.clicked.connect(self.eject)
        self.status = _hint("")

        mine = QGroupBox("Take your library to another DJ")
        f = QFormLayout(mine)
        f.addRow(_hint("Copies your tracks, cues, beatgrids, crates and playlists to <stick>/B2B. "
                       "Works while Mixxx is open. Re-exporting copies only new audio."))
        f.addRow("Stick:", _row(self.stick, browse))
        f.addRow("Your name:", self.name)
        f.addRow(_row(None, self.export_button))

        guest = QGroupBox("Host a guest")
        g = QVBoxLayout(guest)
        g.addWidget(_hint("Load adds the guest's tracks (they play from the stick) and crates named "
                          f"'{b2b.PREFIX}<guest>'. Changes are made only while Mixxx is closed: with Mixxx open, "
                          "they happen when it closes. Eject here before pulling the stick out."))
        g.addWidget(_row(None, self.load_button))
        g.addWidget(self.loaded)
        g.addWidget(_row(self.status, None, self.eject_button))

        self.ignore_crates = _tick_list(crates, "Crates", s["ignore_crates"])
        self.ignore_playlists = _tick_list(playlists, "Playlists", s["ignore_playlists"])
        for key, w in (("ignore_crates", self.ignore_crates), ("ignore_playlists", self.ignore_playlists)):
            w.itemChanged.connect(lambda _i, key=key, w=w: self._set(key, _ticked(w)))
        self.cue_rule = QComboBox()
        self.cue_rule.setAccessibleName("When you both have a song, use the guest's copy")
        for key, label in CUE_RULES.items():
            self.cue_rule.addItem(label, key)
        self.cue_rule.setCurrentIndex(max(0, self.cue_rule.findData(s["prefer_cued"])))
        self.cue_rule.currentIndexChanged.connect(lambda: self._set("prefer_cued", self.cue_rule.currentData()))
        self.preview_button = QPushButton("Preview stick")
        self.preview_button.clicked.connect(self.preview)
        self._previewing = False
        prefer = QGroupBox("Prefer the guest's copy")
        p = QVBoxLayout(prefer)
        p.addWidget(QLabel("When you both have a song, use the guest's copy:"))
        p.addWidget(_row(self.cue_rule, None, self.preview_button))
        p.addWidget(QLabel("Always use the guest's copy of tracks in:"))
        cols = QHBoxLayout()
        p.addLayout(cols)
        for title, w in (("Crates", self.ignore_crates), ("Playlists", self.ignore_playlists)):
            col = QVBoxLayout()
            col.addWidget(QLabel(f"<b>{title}</b>"))
            col.addWidget(w)
            cols.addLayout(col)

        self.progress = QProgressBar(visible=False, format="%v of %m tracks (%p%)")
        self.progress.setAccessibleName("Export progress")
        self.output = QPlainTextEdit(readOnly=True)
        self.output.setAccessibleName("Output")

        layout = QVBoxLayout(self)
        layout.addWidget(self.error)
        layout.addWidget(mine)
        layout.addWidget(guest, 2)
        layout.addWidget(prefer, 2)
        layout.addWidget(self.progress)
        layout.addWidget(self.output, 1)
        self.refresh()

    def _set(self, key, value):
        s = b2b.settings(self._path)
        s[key] = value
        b2b.save(s, self._path)
        if self._previewing:  # what Load would swap just changed
            self.preview()


    def preview(self):
        """Which of your tracks Load would swap for the guest's copy, and why. Only reads."""
        if not (s := self._stick()):
            return
        root = Path(s) / stick.FOLDER
        try:
            lib = stick.read(root)
            added = {t for t, m in mods.track_records(self._cfg.actions_log).items() if m == b2b.mod.name}
            with closing(db.connect(self._cfg.mixxx_db)) as con:
                choice = b2b.pick(con, lib, b2b.settings(self._path), added)
        except FileNotFoundError:
            self.output.setPlainText(f"No B2B export on {s}: export a library onto it first.")
            return
        except Exception as e:  # locked database, damaged export: say so
            self.output.setPlainText(f"Can't preview: {e}")
            return
        rows = {t["file"]: t["row"] for t in lib["tracks"]}
        swaps = [f"{rows[f].get('artist') or '?'} – {rows[f].get('title') or '?'}    {why}"
                 for f, (_, why) in choice.items() if why]
        self._previewing = True
        self.output.setPlainText("\n".join(
            [f"{lib['guest']}'s stick: {len(lib['tracks'])} tracks. Load would use the guest's copy of "
             f"{len(swaps)} you have too:" if swaps else
             f"{lib['guest']}'s stick: {len(lib['tracks'])} tracks. Nothing you have would be swapped."] + sorted(swaps)))

    def refresh(self):
        s = b2b.settings(self._path)
        self.loaded.clear()
        for root, guest in s["loaded"].items():
            item = QListWidgetItem(f"{guest} — {root}", self.loaded)
            item.setData(Qt.ItemDataRole.UserRole, root)
        waiting = [f"{q['op']} {q['root']}" for q in s["queue"]]
        self.status.setText("Waiting for Mixxx to close: " + "; ".join(waiting) if waiting else "")

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "The USB stick", self.stick.text() or str(Path.home()))
        if d:
            self.stick.setText(d)

    def _stick(self) -> str:
        s = self.stick.text().strip()
        if not s or not Path(s).is_dir():
            self.output.setPlainText(f"No such folder: {s!r}. Plug in the stick and pick its folder.")
            return ""
        return s

    def export(self):
        if (s := self._stick()) and self.name.text().strip():
            self._start(["export", s, "--name", self.name.text().strip(), "--db", str(self._cfg.mixxx_db)], progress=True)

    def load(self):
        if not (s := self._stick()):
            return
        root = str(Path(s) / stick.FOLDER)
        if not Path(root, "library.json").is_file():
            self.output.setPlainText(f"No B2B export on {s}: export a library onto it first.")
            return
        b2b.queue("load", root, self._path)
        self._start(["apply"])

    def eject(self):
        for item in self.loaded.selectedItems():
            b2b.queue("eject", item.data(Qt.ItemDataRole.UserRole), self._path)
        if self.loaded.selectedItems():
            self._start(["apply"])

    def _start(self, args, progress=False):
        self._previewing = False
        self.output.clear()
        self._partial = ""
        self.progress.setVisible(progress)
        self.progress.setRange(0, 0)
        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._proc.readyReadStandardOutput.connect(
            lambda: self.show_output(bytes(self._proc.readAllStandardOutput()).decode(errors="replace")))
        self._proc.finished.connect(self._done)
        for b in (self.export_button, self.load_button, self.eject_button):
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
        for b in (self.export_button, self.load_button, self.eject_button):
            b.setEnabled(True)
        if self.progress.maximum() == 0:
            self.progress.setRange(0, 1)
        self.refresh()
        self.output.appendPlainText("Done." if code == 0 else f"Stopped with exit code {code}.")
