"""The stick: <stick>/B2B/library.json and the audio under <stick>/B2B/music/.

library.json: {"guest": name, "tracks": [{"file": path under B2B/, "row": {library column: value},
"cues": [{cue column: value}]}], "crates": {name: [file]}, "playlists": {name: [file]}}. Bytes (the
beatgrid, keys, waveform summary) are {"b64": "..."}. Paths are relative: the stick mounts
somewhere else on the other computer.

Optionally also <stick>/_Serato_/ (write_serato), which Mixxx's own Serato sidebar reads while it runs.
"""
import base64
import getpass
import json
import os
import re
import shutil
import struct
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


MODES = ("performance", "maintenance")
FORMATS = ("b2b", "serato")
SERATO = "_Serato_"
SERATO_MARK = "made by B2B"  # so a real Serato library on the stick is never overwritten


def _field(tag: str, data: bytes) -> bytes:
    return tag.encode() + struct.pack(">I", len(data)) + data


def _text(tag: str, value) -> bytes:
    return _field(tag, str(value).encode("utf-16-be"))


def _put(path: Path, data: bytes) -> None:
    path.with_name(path.name + ".part").write_bytes(data)
    os.replace(path.with_name(path.name + ".part"), path)


def write_serato(stick, lib: dict) -> list[str]:
    """<stick>/_Serato_/database V2 with every track, and Subcrates/<name>.crate for each crate and
    playlist (in order), as Mixxx 2.5's Serato feature reads them (src/library/serato/seratofeature.cpp):
    fields are 4-byte tag, 4-byte big-endian length, UTF-16BE text; paths are relative to the stick.
    Returns warnings. shortcut: no cue/beatgrid tags in the audio, so Mixxx analyses on load; add
    Serato Markers2/BeatGrid tags if the live route is used for real."""
    base = Path(stick) / SERATO
    if (base / "database V2").exists() and not (base / SERATO_MARK).exists():
        return [f"Serato: left alone, {base} holds a real Serato library"]
    subs = base / "Subcrates"
    subs.mkdir(parents=True, exist_ok=True)
    (base / SERATO_MARK).touch()
    tags = {"tsng": "title", "tart": "artist", "talb": "album", "tgen": "genre", "tcom": "comment",
            "tgrp": "grouping", "tkey": "key"}
    out = _text("vrsn", "2.0/Serato Scratch LIVE Database")
    for t in lib["tracks"]:
        r = t["row"]
        f = _text("pfil", f"{FOLDER}/{t['file']}")
        f += b"".join(_text(tag, r[c]) for tag, c in tags.items() if isinstance(r.get(c), str) and r[c])
        if isinstance(r.get("bpm"), (int, float)) and r["bpm"] > 0:
            f += _text("tbpm", f"{r['bpm']:.2f}")
        if isinstance(r.get("duration"), (int, float)) and r["duration"] > 0:
            f += _text("tlen", int(r["duration"]))
        if str(r.get("year") or "")[:4].isdigit():
            f += _text("ttyr", str(r["year"])[:4])
        out += _field("otrk", f)
    _put(base / "database V2", out)
    for old in subs.glob("*.crate"):  # ours (the mark says so): the last export's lists
        old.unlink()
    taken = set()
    for kind, lists in (("crate", lib["crates"]), ("playlist", lib["playlists"])):
        for name, files in lists.items():
            stem = _safe(name.replace(".", "_"), "unnamed")  # Mixxx names a crate up to the first "."
            if stem.lower() in taken:  # FAT is case-insensitive; a crate and a playlist may share a name
                stem = f"{stem} ({kind})"
            n = 2
            while stem.lower() in taken:
                stem, n = f"{stem} {n}", n + 1
            taken.add(stem.lower())
            _put(subs / f"{stem}.crate", _text("vrsn", "1.0/Serato ScratchLive Crate") +
                 b"".join(_field("otrk", _text("ptrk", f"{FOLDER}/{file}")) for file in files))
    return []


def lists_for(con, mode: str, hidden: dict, only: dict | None = None) -> tuple[dict, dict]:
    """({crate: [track ids]}, {playlist: [track ids]}) as Mixxx shows them in Cratekeeper's `mode`,
    whichever mode the library is in now. `hidden` is cratekeeper.host.hidden(cfg).
    performance: without the crates you hid and the crates and playlists mods hide.
    maintenance: everything, parked ones included.
    `only` is cratekeeper.host.performance_only(cfg): left out in both modes."""
    crates, playlists = {}, {}
    for cid, name, tid in con.execute("SELECT c.id, c.name, ct.track_id FROM crates c "
                                      "JOIN crate_tracks ct ON ct.crate_id = c.id ORDER BY c.id, ct.track_id"):
        crates.setdefault((cid, name), []).append(tid)
    for pid, name, tid in con.execute("SELECT p.id, p.name, pt.track_id FROM Playlists p JOIN PlaylistTracks pt "
                                      "ON pt.playlist_id = p.id WHERE p.hidden = 0 ORDER BY p.id, pt.position"):
        playlists.setdefault((pid, name), []).append(tid)
    only = only or {"crates": {}, "playlists": {}}
    crates = {k: v for k, v in crates.items() if k[0] not in only["crates"]}
    playlists = {k: v for k, v in playlists.items() if k[0] not in only["playlists"]}
    if mode == "performance":
        out = hidden["want"] | set(hidden["by_mods"]["crates"])
        crates = {k: v for k, v in crates.items() if k[0] not in out}
        playlists = {k: v for k, v in playlists.items() if k[0] not in hidden["by_mods"]["playlists"]}
    elif mode == "maintenance":
        crates |= {(i, d["name"]): d["tracks"] for i, d in hidden["parked"].items()}
        playlists |= {(i, d["name"]): [t[0] for t in d["tracks"]] for i, d in hidden["playlists_parked"].items()}
    else:
        raise ValueError(f"no mode {mode!r}")
    return ({n: t for (_, n), t in crates.items() if t}, {n: t for (_, n), t in playlists.items() if t})


def export(con, stick: str | Path, guest: str, progress=lambda done, total: None,
           crates: dict | None = None, playlists: dict | None = None, formats=("b2b",)) -> tuple[int, list[str]]:
    """Copy every visible track (audio, library row, cues), crate and playlist onto the stick.
    Audio already there with the same size isn't copied again. Returns (tracks, warnings).
    `crates`, `playlists`: {name: [track ids]} to export instead of what the database holds (lists_for).
    `formats`: "b2b" (library.json, for Load) and/or "serato" (write_serato, for plugging in live)."""
    if not formats or set(formats) - set(FORMATS):
        raise ValueError(f"formats: one or more of {FORMATS}")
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

    def lists(sql, given):
        out = {}
        for name, tid in (con.execute(sql) if given is None else ((n, t) for n, ids in given.items() for t in ids)):
            if tid in files:
                out.setdefault(name, []).append(files[tid])
        return out
    lib = {"guest": guest, "tracks": tracks,
           "crates": lists("SELECT c.name, ct.track_id FROM crates c JOIN crate_tracks ct ON ct.crate_id = c.id", crates),
           "playlists": lists("SELECT p.name, pt.track_id FROM Playlists p JOIN PlaylistTracks pt ON pt.playlist_id = p.id "
                              "WHERE p.hidden = 0 ORDER BY p.id, pt.position", playlists)}
    if "b2b" in formats:
        _put(root / "library.json", json.dumps(lib).encode())
    if "serato" in formats:
        warnings += write_serato(stick, lib)
    return len(tracks), warnings


def media_dirs() -> list[Path]:
    """Where the desktop mounts removable drives."""
    return [Path("/run/media", getpass.getuser()), Path("/media", getpass.getuser()), Path("/media")]


def drives(bases=None) -> list[dict]:
    """Mounted drives: [{"path": Path, "guest": name or None, "tracks": n}]; guest is set when the
    drive holds a B2B export."""
    bases = bases or media_dirs()
    out = []
    for base in bases:
        for p in sorted(base.iterdir()) if base.is_dir() else []:
            if p.is_dir() and p not in bases:  # /media/<you> is a folder of drives, not one
                try:
                    lib = json.loads((p / FOLDER / "library.json").read_text())
                    out.append({"path": p, "guest": lib["guest"], "tracks": len(lib["tracks"])})
                except (OSError, ValueError, KeyError, TypeError):  # no export, or a damaged one
                    out.append({"path": p, "guest": None, "tracks": 0})
    return out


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
