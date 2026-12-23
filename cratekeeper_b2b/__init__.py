"""B2B: take your Mixxx library on a USB stick and load it into another DJ's, through Cratekeeper.

On the guest's computer, the dashboard tab exports the library to <stick>/B2B (stick.py). On the
host's, Load and Eject are queued in <state_dir>/b2b.json and done at the next pass, when Mixxx is
closed (Cratekeeper never writes while it runs): right away if it's closed, else when it closes.

Loading adds the guest's tracks (playing from the stick) with their cues and beatgrids, and puts
them in crates "B2B · <guest>" (all of them) and "B2B · <guest>: <crate or playlist>". A guest track
the host has too (same artist and title, length within 2 s) isn't added: the host's is used, unless
it's in a crate or playlist the host ticked under "Prefer the guest's copy of", or the hot cue rule
(prefer_cued: "never", "none" = yours has none and theirs has some, "more" = theirs has more) says so.
Ejecting hides the guest's tracks again, deletes those crates and unmounts the stick. A stick pulled without Eject is
cleaned up the same way at the next pass.
"""
import getpass
import logging
import subprocess
from pathlib import Path

from cratekeeper import db, lists
from cratekeeper.mods import Owns, Refused

from cratekeeper_b2b import stick

log = logging.getLogger("cratekeeper_b2b")
PREFIX = "B2B · "


def settings_path() -> Path:
    from cratekeeper import host
    return host.load_config().state_dir / "b2b.json"


def settings(path=None) -> dict:
    s = lists.read_json(path or settings_path(), {})
    return {"ignore_crates": [], "ignore_playlists": [], "prefer_cued": "none", "queue": [], "loaded": {}, **s}


def save(s: dict, path=None) -> None:
    lists.write_json(path or settings_path(), s)


def queue(op: str, root: str, path=None) -> None:
    """op "load" or "eject"; root is the stick's B2B folder."""
    s = settings(path)
    s["queue"].append({"op": op, "root": str(root)})
    save(s, path)


def _ignored(con, s) -> set[int]:
    """Host tracks in the crates and playlists the host ticked: the guest's copy wins."""
    out = set()
    for sql, names in (("SELECT ct.track_id FROM crate_tracks ct JOIN crates c ON c.id = ct.crate_id WHERE c.name = ?",
                        s["ignore_crates"]),
                       ("SELECT pt.track_id FROM PlaylistTracks pt JOIN Playlists p ON p.id = pt.playlist_id "
                        "WHERE p.name = ? AND p.hidden = 0", s["ignore_playlists"])):
        for n in names:
            out |= {r[0] for r in con.execute(sql, (n,))}
    return out


def _host_songs(con, added) -> dict[str, list[tuple[int, float | None]]]:
    out = {}
    for tid, artist, title, duration in con.execute(
            "SELECT id, artist, title, duration FROM library WHERE mixxx_deleted = 0"):
        if tid not in added:  # another guest's track is never "the host's"
            out.setdefault(stick.key(artist, title), []).append((tid, duration))
    return out


def _hot(cues) -> int:
    return sum(c.get("hotcue") is not None and c["hotcue"] >= 0 for c in cues)


def pick(con, lib: dict, s: dict, added) -> dict[str, tuple[int | None, str]]:
    """{guest file: (host track to use, or None to add the guest's copy; why the guest's copy, or "")}.
    Read-only: load() acts on it and the dashboard previews it."""
    songs, ignored, cued = _host_songs(con, added), _ignored(con, s), db.hot_cue_counts(con)
    out = {}
    for t in lib["tracks"]:
        found = songs.get(stick.key(t["row"].get("artist"), t["row"].get("title")), [])
        duration, theirs = t["row"].get("duration"), _hot(t["cues"])
        mine, why = stick.same_song([h for h in found if h[0] not in ignored], duration), ""
        if mine is None and stick.same_song(found, duration) is not None:
            why = "yours is in a ticked crate or playlist"
        elif mine is not None and theirs and (s["prefer_cued"] == "none" and not cued.get(mine)
                                              or s["prefer_cued"] == "more" and theirs > cued.get(mine, 0)):
            mine, why = None, f"hot cues: yours {cued.get(mine, 0)}, theirs {theirs}"
        out[t["file"]] = (mine, why)
    return out


def load(ctx, root: str, s: dict) -> str:
    lib = stick.read(root)
    guest = lib["guest"]
    other = next((r for r, g in s["loaded"].items() if g == guest and r != root), None)
    if other:  # shortcut: two guests with one name share crates; refused, rename on export
        return f"not loaded: a guest named {guest!r} is loaded from {other}"
    choice = pick(ctx.con, lib, s, ctx.added_tracks())
    tids, used_host, for_cues = {}, 0, 0
    with ctx.write():
        for t in lib["tracks"]:
            path = str(Path(root) / t["file"])
            if not Path(path).is_file():
                continue
            mine, why = choice[t["file"]]
            there = db.track_id(ctx.con, path)  # in the library already: Mixxx scanned it, or loaded before
            if mine is not None or (there is not None and there not in ctx.added_tracks()):
                mine, used_host = mine or there, used_host + 1
            else:
                mine = there or ctx.add_track(path, t["row"], t["cues"])
                for_cues += why.startswith("hot cues")
            tids[t["file"]] = mine
        for tid in tids.values():
            ctx.add_to_crate(PREFIX + guest, tid)
        for name, files in {**lib["playlists"], **lib["crates"]}.items():
            for f in files:
                if f in tids:
                    ctx.add_to_crate(f"{PREFIX}{guest}: {name}", tids[f])
    s["loaded"][root] = guest
    return (f"loaded {guest}: {len(tids) - used_host} track(s) added{f' ({for_cues} for their hot cues)' if for_cues else ''}, "
            f"{used_host} already yours")


def eject(ctx, root: str, s: dict) -> str:
    guest = s["loaded"].get(root)
    with ctx.write():
        for t in db.rows_under(ctx.con, root).keys() & ctx.added_tracks():
            ctx.hide_added_track(t, f"{guest}'s stick ejected")
        crates = [n for _, n, *_ in db.crates(ctx.con) if guest and (n == PREFIX + guest or n.startswith(f"{PREFIX}{guest}: "))]
        for n in crates:
            try:
                ctx.delete_crate(n, f"{guest}'s stick ejected")
            except Refused as e:  # you protected it: it stays, nothing else is lost
                log.warning("b2b: %s", e)
    s["loaded"].pop(root, None)
    return f"ejected {guest or root}"


def unmount(root: str) -> str:
    """Unmount the stick holding `root` (udisks, as the desktop's eject). Returns a problem, or ""."""
    mount = Path(root).parent  # root is <stick>/B2B
    if mount.parent not in (Path("/run/media", getpass.getuser()), Path("/media", getpass.getuser()), Path("/media")):
        return f"left {mount} mounted: not a removable drive's folder"  # never the disk a plain folder is on
    try:
        dev = subprocess.run(["findmnt", "-no", "SOURCE", "--mountpoint", str(mount)], capture_output=True, text=True,
                             check=True).stdout.strip()
        subprocess.run(["udisksctl", "unmount", "-b", dev], capture_output=True, text=True, check=True, timeout=30)
        subprocess.run(["udisksctl", "power-off", "-b", dev], capture_output=True, timeout=30)  # best effort
        return ""
    except (OSError, subprocess.SubprocessError) as e:
        return f"couldn't unmount it ({e}); eject it from your file manager"


class B2B:
    name, version = "b2b", "0.1.0"
    owns = Owns(crate_prefixes=frozenset({PREFIX}), guest_tracks=True)

    def __init__(self, path=None):
        self._path = path  # tests; else <state_dir>/b2b.json

    def session(self, ctx):
        s = settings(self._path)
        todo = list(s["queue"])
        for root in [r for r in s["loaded"] if not Path(r).is_dir()]:  # pulled without Eject
            todo.append({"op": "eject", "root": root, "pulled": True})
        to_unmount = []
        for item in todo:
            try:
                if item["op"] == "load":
                    line = load(ctx, item["root"], s) if item["root"] not in s["loaded"] else f"{item['root']} is loaded already"
                else:
                    line = eject(ctx, item["root"], s)
                    to_unmount += [] if item.get("pulled") else [item["root"]]
            except Exception as e:  # one bad stick mustn't block the queue
                line = f"{item['op']} {item['root']} failed: {e!r}"
            ctx.done.append(line)
            log.info("b2b: %s", line)
        if ctx.dry_run:
            return
        now = settings(self._path)  # the dashboard may have queued more meanwhile
        now["queue"] = [q for q in now["queue"] if q not in todo]
        now["loaded"] = s["loaded"]
        save(now, self._path)
        for root in to_unmount:
            if problem := unmount(root):
                log.warning("b2b: %s", problem)

    def page(self):
        from cratekeeper.host import load_config
        from cratekeeper_b2b.page import Page  # PySide6 only when the dashboard opens
        return Page(load_config())


mod = B2B()
