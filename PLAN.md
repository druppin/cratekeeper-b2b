# What's next for B2B (2026-12-23)

Where things stand, and the order to finish in, before Cratekeeper v0.16.0 and cratekeeper-b2b
v0.1.0 are released. Findings and reasoning are in `NOTES.md`.

## Done, not yet committed (cratekeeper-b2b)

- Export and Import tabs inside the B2B tab. Import lists plugged-in guest sticks with their status;
  you can select several and Load, Reload or Eject them.
- Rules for each guest name, plus default rules that new guests start from. Older settings were
  moved into the defaults.
- A preview table (Artist / Title / Uses / Why) with counts above it.
- Reload with current rules.
- Export mode: performance (the default) or maintenance.
- The full-library crate is now `B2B · <guest>: Full library`. Eject also removes the old bare-name crate.
- README updated; 13 tests pass.
- Checked on the DEV profile with two sticks: separate rules for each guest, Load, Reload, Eject, and
  a pulled stick.

**Next step:** commit this.

## 1. Cratekeeper changes (another session; prompt below)

1. **Performance-only crates and playlists:** a mod can mark crates and playlists as only for
   playing, never exported. suggest-next's `~Suggested next` is the first one.
2. **Mods can make playlists:** a playlist prefix claim, plus create, add tracks in order, and delete
   the mod's own playlists. Logged and protected like crates.

Both are needed before Cratekeeper v0.16.0 is released, because B2B depends on them.

## 2. B2B, once Cratekeeper has those (code and tests done 2026-12-23; DEV check left)

Cratekeeper's side is on its branch `mod-playlists-performance-only` (24ec2da), not merged or pushed.

- **Export:** leave out performance-only crates and playlists in both modes.
- **Import:** turn the guest's playlists into playlists named `B2B · <guest>: <playlist>`, in order,
  instead of crates. Eject, Reload and a pulled stick delete them too. Crates stay crates.
- Tests for both, then a DEV Mixxx check: the playlist shows up as a playlist with the guest's order,
  and Eject removes it.

## 3. Other mods (other repos)

- **cratesync:** add `performance_hide(con)` for its working crates (`_holes: …`, `_redownloaded`,
  `unmarked…`, `_needs marked`, `_reanalyze`, `_bad rips`). That repo has other work in progress
  with other work; start from its main branch.
- **suggest-next:** mark `~Suggested next` as performance only, once Cratekeeper supports it.

## 4. Small B2B fixes

- The export progress count skips a number when a file is missing (the `continue` comes before
  `progress()`).
- Undecided: should a song that two loaded guests both have be added once or twice? Today each guest
  adds their own copy.

## 5. Release (each outward step waits for your go-ahead)

1. **Cratekeeper v0.16.0:**
   - `guest_tracks` (already merged), performance-only, mod playlists.
   - Bump the version, move "Unreleased" in the changelog under the version heading, tag, push,
     and create a GitHub Release.
2. **cratekeeper-b2b v0.1.0:**
   - Pin `cratekeeper @ git+https://github.com/druppin/cratekeeper@v0.16.0`, drop the local path, and
     run `uv lock`.
   - Create the GitHub repo `druppin/cratekeeper-b2b` with the `cratekeeper-mod` topic.
   - Push `master` as `main`, tag `v0.1.0`, and create a GitHub Release.
3. **Cratekeeper `MODS.md`:** a row for cratekeeper-b2b. It owns `guest_tracks`, the crate prefix
   `B2B · ` and (new) the playlist prefix `B2B · `.
4. **Check the install:**
   `uv run --with "cratekeeper-b2b @ git+https://github.com/druppin/cratekeeper-b2b@v0.1.0" python -c "import cratekeeper_b2b"`.

## Later (not before the release)

- **Waveforms on the stick,** so they show up right away. Needs a Cratekeeper write permission for
  `track_analysis` and the analysis files.
- **Serato export, as the live backup** (database and crates done 2026-12-23, tested in code; DEV check
  and cue/beatgrid tags left). Export also writes what Mixxx's Serato sidebar reads, so the
  host can plug the stick in with Mixxx already open (even mid-set) and play from it without a B2B
  Load. Mixxx does that import itself, so no Cratekeeper write is needed during the set.
  - **Opt in, per export:** the Export tab gets a tick box for each format, "B2B (Load with rules)" and
    "Serato (plug in live)". The user picks one or both, and the last choice is remembered. B2B stays
    ticked by default and Serato starts unticked. Export refuses to run with neither ticked. On the
    command line: `--format b2b,serato`.
  - **On the stick:** a `_Serato_` folder (`database V2` plus a `Subcrates/<crate>.crate` for each crate and
    playlist), and Serato tags (cues, loops, colors, beatgrid) in the copied files only, never in your
    originals.
  - **Test by hand on DEV first:** with DEV Mixxx open, plug in a stick with a hand-made `_Serato_`
    folder and tagged files. Does the Serato sidebar show the crates, and do the cues and grid
    arrive? Check the exact files Mixxx 2.5.6 needs in its source before writing any.
  - **What it doesn't do:** no rules and no "yours instead" for songs you already have. Tracks you
    play stay in your library after the stick is pulled. B2B's next pass could hide them (it would
    need a claim on rows Mixxx added).
  - **Also helps:** guests on Serato, or with loose files, get their cues too (see `NOTES.md`).

---

## Prompt for the Cratekeeper session

Paste this into a new Claude Code session opened in `~/Projects/cratekeeper`:

```text
Add two features to Cratekeeper (~/Projects/cratekeeper, branch off main; don't push or tag without asking me).
They're for the cratekeeper-b2b mod (~/Projects/cratekeeper-b2b), which carries a DJ's Mixxx library to another
computer on a USB stick. Follow AGENTS.md / CLAUDE.md, keep the existing style (mods.Owns claims, ctx methods
checked against claims, everything logged to actions.log), and update README ("Writing a mod"), AGENTS.md and
CHANGELOG "Unreleased" (it already has the guest_tracks entry for v0.16.0).

1. Performance-only crates and playlists.
   Today a mod can say some of its crates/playlists are hidden in performance mode (optional
   performance_hide(con) -> (crate names, playlist names); host.mod_hides records them per pass in
   hidden.json "by_mods"). We need the opposite designation too: crates and playlists that are for playing
   only and must never leave this computer, e.g. suggest-next's live "~Suggested next". Exporting (B2B's
   export, rekordbox-export) counts as "anywhere else", so exports must leave them out in both modes.
   - Add an optional mod method, e.g. performance_only(con) -> (crate names, playlist names), limited to
     crates/playlists the mod owns, like performance_hide.
   - Give other mods a way to read the current set at export time while Mixxx may be running (read-only):
     e.g. recorded per pass like by_mods, plus a helper such as host.performance_only(cfg) ->
     {"crates": {id: mod}, "playlists": {id: mod}}. Pick the shape that fits the code; say what you chose.
   - Ask me whether performance-only crates should also be hidden in maintenance mode; don't assume.
   - Tests in tests/ like the existing performance_hide ones.

2. Mods can make playlists.
   Mods can create, fill and delete their own crates (Owns.crates / crate_prefixes, ctx.add_to_crate,
   ctx.delete_crate, creation logged as "create crate '<name>' (id N)" so only the creating mod may delete
   it). Add the same for playlists, so B2B can import a guest's playlists as playlists, in order:
   - A claim, e.g. Owns(playlist_prefixes=frozenset({"B2B · "})), vetted for conflicts like crate prefixes.
   - ctx methods such as add_to_playlist(name, tid) that appends in order (creates the playlist, hidden=0,
     on first use, logged), and delete_playlist(name, why) for playlists the log shows this mod created.
     Respect playlist protection levels and the hidden/parked playlist machinery that already exists.
   - Schema 39 (Mixxx 2.5.6): Playlists(id INTEGER PRIMARY KEY, name, position, hidden, date_created,
     date_modified, locked), PlaylistTracks(id, playlist_id, track_id, position, pl_datetime_added).
     Playlists.id has no AUTOINCREMENT, so ids get reused: tell playlists apart by id + date_created, as
     README's Verified facts already note. hidden=1 is Auto DJ, hidden=2 history; never touch those.
   - Tests, and a Verified-facts entry once checked on the DEV profile (~/.config/cratekeeper/dev.toml,
     Mixxx copy ~/mixxx-dev): a mod-made playlist shows in Mixxx's sidebar with the right order and
     survives Mixxx starting and closing.

Run the whole test suite (uv run python -m unittest discover tests). When done, tell me the new API in a few
lines so I can use it from cratekeeper-b2b.
```
