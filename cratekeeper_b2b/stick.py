"""The stick: <stick>/B2B/library.json and the audio under <stick>/B2B/music/.

library.json: {"guest": name, "tracks": [{"file": path under B2B/, "row": {library column: value},
"cues": [{cue column: value}]}], "crates": {name: [file]}, "playlists": {name: [file]}}. Bytes (the
beatgrid, keys, waveform summary) are {"b64": "..."}. Paths are relative: the stick mounts
somewhere else on the other computer.
"""
import base64
import json
import os
import re
import shutil
from pathlib import Path

from cratekeeper import db

FOLDER = "B2B"
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')  # not allowed in FAT32/exFAT names


def _safe(name, fallback: str) -> str:
    return _BAD.sub("_", str(name or "").strip()).rstrip(". ")[:120] or fallback


def _enc(v):
    return {"b64": base64.b64encode(v).decode()} if isinstance(v, bytes) else v


def _dec(v):
    return base64.b64decode(v["b64"]) if isinstance(v, dict) else v


def export(con, stick: str | Path, guest: str, progress=lambda done, total: None) -> tuple[int, list[str]]:
    """Copy every visible track (audio, library row, cues), crate and playlist onto the stick.
    Audio already there with the same size isn't copied again. Returns (tracks, warnings)."""
    root = Path(stick) / FOLDER
    cols = db.track_columns(con)
    rows = con.execute(f"SELECT l.id, t.location, {', '.join('l.' + c for c in cols)} FROM library l "
                       "JOIN track_locations t ON t.id = l.location WHERE l.mixxx_deleted = 0").fetchall()
    tracks, files, warnings, taken = [], {}, [], set()
    for i, r in enumerate(rows, 1):
        src = Path(r[1])
        if not src.is_file():
            warnings.append(f"left out, file missing: {src}")
            continue
        folder = f"music/{_safe(r['artist'], 'Unknown artist')}"
        rel = f"{folder}/{_safe(src.stem, str(r[0]))}{src.suffix.lower()}"
        if rel.lower() in taken:  # FAT is case-insensitive
            rel = f"{folder}/{_safe(src.stem, '')}_{r[0]}{src.suffix.lower()}"
        taken.add(rel.lower())
        dest = root / rel
        if not (dest.is_file() and dest.stat().st_size == src.stat().st_size):
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest.with_name(dest.name + ".part"))
            os.replace(dest.with_name(dest.name + ".part"), dest)
        cues = [dict(zip(db.CUE_COLUMNS, c)) for c in con.execute(
            f"SELECT {', '.join(db.CUE_COLUMNS)} FROM cues WHERE track_id = ?", (r[0],))]
        tracks.append({"file": rel, "row": {c: _enc(r[c]) for c in cols}, "cues": cues})
        files[r[0]] = rel
        progress(i, len(rows))

    def lists(sql):
        out = {}
        for name, tid in con.execute(sql):
            if tid in files:
                out.setdefault(name, []).append(files[tid])
        return out
    lib = {"guest": guest, "tracks": tracks,
           "crates": lists("SELECT c.name, ct.track_id FROM crates c JOIN crate_tracks ct ON ct.crate_id = c.id"),
           "playlists": lists("SELECT p.name, pt.track_id FROM Playlists p JOIN PlaylistTracks pt ON pt.playlist_id = p.id "
                              "WHERE p.hidden = 0 ORDER BY p.id, pt.position")}
    tmp = root / "library.json.part"
    tmp.write_text(json.dumps(lib))
    os.replace(tmp, root / "library.json")
    return len(tracks), warnings


def read(root: str | Path) -> dict:
    """A stick's library.json, its rows decoded. `root` is the stick's B2B folder."""
    lib = json.loads((Path(root) / "library.json").read_text())
    for t in lib["tracks"]:
        t["row"] = {k: _dec(v) for k, v in t["row"].items()}
    return lib


def key(artist, title) -> str:
    """What makes two tracks the same song: artist and title, case, punctuation and spacing aside."""
    return re.sub(r"\W+", " ", f"{artist or ''} - {title or ''}".casefold()).strip()


def same_song(host: list[tuple[int, float | None]], duration) -> int | None:
    """The first of the host's tracks with the guest's key whose length is within 2 s (or unknown)."""
    return next((tid for tid, d in host if not (d and duration) or abs(d - duration) <= 2), None)
