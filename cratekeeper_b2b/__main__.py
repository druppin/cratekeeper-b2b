"""python -m cratekeeper_b2b export STICK --name NAME [--mode performance|maintenance] [--format b2b,serato]
python -m cratekeeper_b2b apply                        # do queued loads and ejects now, if Mixxx is closed
"""
import argparse
import getpass
import logging
import sys
from contextlib import closing
from pathlib import Path

from cratekeeper import db, host, mods

import cratekeeper_b2b
from cratekeeper_b2b import stick


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="cratekeeper_b2b")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("stick")
    e.add_argument("--name", default=getpass.getuser(), help="what the host sees: crates 'B2B · NAME'")
    e.add_argument("--db", help="default: Cratekeeper's mixxx_db")
    e.add_argument("--mode", choices=stick.MODES, default="performance",
                   help="the crates and playlists Mixxx shows in this Cratekeeper mode (your mixxx_db only)")
    e.add_argument("--format", default="b2b", type=lambda v: tuple(dict.fromkeys(v.split(","))),
                   help="b2b (Load with rules), serato (plug in live: Mixxx's Serato sidebar), or both: b2b,serato")
    sub.add_parser("apply")
    a = p.parse_args(argv)
    cfg = host.load_config()
    if a.cmd == "export":
        if not a.format or set(a.format) - set(stick.FORMATS):
            p.error(f"--format: one or more of {', '.join(stick.FORMATS)}, comma-separated")
        mine = a.db is None or Path(a.db).expanduser().resolve() == Path(cfg.mixxx_db).expanduser().resolve()
        with closing(db.connect(a.db or cfg.mixxx_db)) as con:  # read-only: fine while Mixxx runs
            # another library (--db) has no hidden crates here: exported as it is
            crates, playlists = stick.lists_for(con, a.mode, host.hidden(cfg), host.performance_only(cfg)) if mine else (None, None)
            n, warnings = stick.export(con, a.stick, a.name, lambda i, total: print(f"progress {i}/{total}", flush=True),
                                       crates, playlists, a.format)
        print(*warnings, sep="\n")
        print(f"exported {n} tracks to {a.stick}/{stick.FOLDER}" + (f" ({a.mode} mode)" if mine else "") + f": {', '.join(a.format)}")
        return 0
    if db.mixxx_running():
        print("Mixxx is open: this happens when it closes.")
        return 0
    with host.launch_lock(cfg.state_dir / "launch.lock") as got:
        if not got:
            print("A launch is running: this happens at its next step.")
            return 0
        host.guard_lists(cfg, "sync")  # what a pass does first, so the snapshot below hides no deletion of yours
        logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)  # the mod's summary lines
        _, warnings = mods.run(cfg.mixxx_db, [cratekeeper_b2b.mod], cfg.backup_dir, cfg.actions_log, dry_run=False,
                                  when="sync", keep=cfg.backups_kept, protected=host.protected(cfg),
                                  hidden=host.mod_hidden(cfg))
        host.take_snapshot(cfg)  # B2B's own crates coming and going aren't deletions of yours
    print(*warnings, sep="\n")
    return 1 if warnings else 0


if __name__ == "__main__":
    sys.exit(main())
