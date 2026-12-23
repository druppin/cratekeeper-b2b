# B2B tab: feedback for the next plan

Notes from the first dev-profile run, 2026-12-23. Nothing built yet. Turn these into a plan.

## Your notes

1. **Choosing the USB stick is clunky.** Right now it's one text field that defaults to the first folder
   in `/run/media/<you>`, plus a Browse… button that opens a folder picker.
2. **More than one guest stick at once.** You should be able to pick several guest sticks.
3. **Separate Import and Export tabs.** Today one page holds export ("Take your library to another
   DJ"), load/eject ("Host a guest") and the rules ("Prefer the guest's copy").
4. **Import rules for each stick.** Each guest stick should have its own rules: the hot-cue
   dropdown and the "always use the guest's copy of tracks in" crate/playlist ticks.
5. **The preview is hard to read.** One example run (pasted output, 14 swaps):
   - Hot-cue swaps (6) and crate-tick swaps (8) are mixed in one alphabetical list.
   - Long artist strings ("Braxe + Falcon, Alan Braxe, DJ Falcon, A-Trak – …") push the reason far right.
   - The reason is plain text spaced out with blanks, not a column.
   - It only lists swaps. It doesn't show what's added new (the 9 "guest edit" hardstyle tracks) or
     what keeps your copy.

6. **Choose a mode for export: maintenance or performance.** Cratekeeper's modes (Cratekeeper tab,
   `<state_dir>/mode.json`): performance takes the crates you hid, and the crates and playlists mods ask
   to hide, out of Mixxx; maintenance shows everything. Export today copies whatever crates are in
   Mixxx's database when it runs, so the result depends on the mode the library is in at that
   moment. The test export brought over working crates like `_holes: …`, `_redownloaded`, `unmarked`
   and `~Suggested next`. Performance export would leave those out. Hidden crates are parked outside
   Mixxx's database (`<state_dir>/hidden.json`), so a maintenance export while in performance mode
   needs to read them from there.
7. **Waveforms aren't exported; replay gain is.** See "Dev run findings" below. Option: copy the
   guest's waveform analysis too, so waveforms show up immediately instead of after Mixxx analyses
   each track.
8. **Load on a stick that's already loaded only says "… is loaded already".** That's what the
   second Load click got. If you changed the rules after loading, there's no way to apply them except
   Eject then Load. Maybe a "Reload with these rules" action. Related: the first Load ran before the
   rules were set (see below), and nothing on the tab showed which rules a load used.

## Working crates in a performance export (2026-12-23)

Your rule: **the mods that make working crates should say they're hidden in performance mode**
(`performance_hide(con)`), so B2B's performance export leaves them out without you hiding them by hand.
Who makes the crates the test export brought along:
- **cratesync** (`~/Projects/cratesync/laptop/mod.py`, mod `cratesync`): `_holes: …`, `_redownloaded`,
  `unmarked…`, `_needs marked`, `_reanalyze`, `_bad rips`. It has **no `performance_hide`** yet; that's
  the fix (in cratesync, not B2B).
- **cue-guess:** `Cues: review` already has one (that's why it was the only one missing from the DEV
  performance list).
- **suggest-next:** `~Suggested next` is a live crate you use while playing, so it stays shown in
  performance mode, but it should never be exported. See "Cratekeeper changes B2B needs", item 1.
- `_check cues`, `_dupes/delete`, `_auto crate`: no code makes them; probably yours by hand.

## Cratekeeper changes B2B needs (2026-12-23)

1. **A third crate designation: "performance only".** Some crates are for playing and nowhere else,
   like suggest-next's live `~Suggested next`. Exporting counts as "somewhere else", so B2B should
   never export them, in either mode. Today a mod can only say "hidden in performance mode"
   (`performance_hide`), which is the opposite. Cratekeeper needs a way for a mod to mark its
   crates as performance only, and B2B's export leaves those out. suggest-next then uses it.
2. **Guest playlists should arrive as playlists, not crates.** B2B makes
   `B2B · <guest>: <playlist>` *crates* for the guest's playlists today, so their order is lost and
   they look like crates. That's not the intent. Mods can't make playlists today (`mods.Session` has no
   playlist methods, and `Owns` has no playlist claim). Cratekeeper needs something like a playlist
   prefix claim plus create / add-in-order / delete-own-playlist, logged like crates, so Eject can
   delete them. The export already keeps playlist order.

## Idea to check: hand guest tracks to Mixxx as Serato tags (2026-12-23)

The idea: for a guest who uses Mixxx or just has loose files:
1. Read a copy of the guest's `mixxxdb.sqlite`, taken with their Mixxx closed.
2. Skip songs you already have.
3. Copy the rest to a temporary folder on your drive, and write their hot cues and beatgrids into
   those copies as Serato tags (the `serato-tools` Python package can do that).
4. Move the folder into your library, e.g. `Music/_Guests/<name>/`.
5. Rescan the library; Mixxx imports the cues and grids.

**Checked against sources:**
- **Mixxx reads Serato tags:** confirmed for 2.3 (news post, 2021-02-08). It imports hot cues
  (positions, labels, colors), saved loops (as hot cues in 2.3), track color, BPM lock and beatgrid,
  but not key and not waveforms. The Mixxx 2.5 manual doesn't mention Serato, so 2.5 behaviour is
  untested.
- **It reads them when a track is first loaded to a deck, not on rescan.** So step 5's "as they're
  added" is wrong, or at least unconfirmed. Until each track is loaded, the guest's crates would show
  tracks with no cues or grid.
- Re-importing from the track menu clears Mixxx's own cues if the file has Serato hot cues.
- **MP3 and M4A cues can be off by a few milliseconds** (decoders disagree on start time). Mixxx has a
  way to shift a track's cues.
- **`serato-tools`:** on PyPI, MIT licence, v7.1.0 (2026-12-03), one maintainer. It can write
  cue points, track color and beatgrid tags. Which formats it writes cues and grids to isn't stated
  (only ID3 is mentioned, for another feature); check its repo before relying on it.

**Compared with what B2B does now** (copies Mixxx's own library rows: cues, grid, key, BPM, replay gain,
exact, no conversion):
- Would also work without the `guest_tracks` permission (no database writes, just files and a rescan),
  and the guest's tracks stay after the stick leaves.
- Loses key, crates and playlists (unless written separately), and needs Mixxx beatgrids converted to
  Serato's format (variable-tempo grids are harder).
- Copies into your music folder, so Eject can't clean up; you'd delete `_Guests/<name>/` yourself.
- **The real opening is a guest who uses Serato:** their files may already carry Serato tags, so copying
  their files could bring cues and grids with no guest-side mod at all.

**To check it for real:** on the DEV profile, write Serato tags into a scratch copy of one MP3 and one
FLAC, add them, rescan, and load each to a deck in Mixxx 2.5.6: do cues and grid arrive, and when?

## Dev run findings (2026-12-23)

- **Load 1 (11:12):** 9 tracks added (the hardstyle "guest edit" tracks), 14 of your copies used. That's
  what the default rule with nothing ticked gives, so Load was almost certainly queued before the
  dropdown was changed and french house ticked. Not confirmed.
- **Eject (11:27:17), then Load 2 (11:27:58)** with "more hot cues" and french house ticked: all 23
  added from the stick, exactly the 14 Preview listed plus the 9. The 9 came back as the same library
  rows (23 rows for the stick, not 32), with their cues.
- **In DEV Mixxx:** the hardstyle tracks played from the stick. After Eject and mounting again, things
  still looked right.
- **Replay gain:** exported. It's a library column (`replaygain`, `replaygain_peak`), so it travels
  with the row.
- **Waveforms:** not exported. Mixxx keeps them in `track_analysis` rows plus files under the
  profile's `analysis/` folder. The `wavesummaryhex` column that is copied is empty in 2.5.6. Mixxx
  made them itself: the 9 tracks you played have 2 `track_analysis` rows each, and the 14 not yet
  played have none. They're kept when a track is hidden on Eject and reused when it comes back.
  Analysis files from guests do pile up in `analysis/`.
- **BPM, beatgrid, key and cues are exported**, so Mixxx doesn't re-analyse those.
- **Pulled stick (11:44):** DEV Mixxx closed (that pass changed nothing), then the stick unmounted and
  detached without Eject, then DEV Mixxx launched. The pass before Mixxx opened logged "ejected testguest"
  (48 changes): all 23 guest tracks hidden, all 24 `B2B · testguest` crates deleted, the stick removed
  from `loaded`, and no unmount attempted.

## What the code already allows (for planning)

- **Several sticks loaded is already possible.** `loaded` in `b2b.json` is `{stick root: guest}`, and the
  queue holds any number of loads. Two guests with the same name are refused (`load()` shortcut comment).
  The tab just works on one stick field at a time.
- **Rules are global today.** `ignore_crates`, `ignore_playlists` and `prefer_cued` sit at the top level of
  `b2b.json`, and `pick(con, lib, s, added)` reads them from `s`. Rules for each stick means storing them
  under each stick (or guest) and passing that stick's set to `pick()`.
- **A dashboard can only show a mod as one tab.** `page()` returns one widget. Import and Export as
  separate tabs means either tabs inside the B2B page (`QTabWidget`), or Cratekeeper letting a mod add
  more than one tab (a change in Cratekeeper).
- **Detecting sticks:** `_default_stick()` lists `/run/media/<you>`. A list of mounted removable drives,
  marked when one has a `B2B/library.json` (a guest stick), would replace typing a path.

## Open questions

- Rules for each **stick** or each **guest** (by name)? A guest who comes back with a new stick
  would keep their rules only if they're stored by guest.
- Should new sticks start from the last-used rules, or a default you set?
- Preview layout: a table (artist, title, which copy, reason) sortable or grouped by reason, and also
  showing "added new" and "keeps yours"?
- Should Export also be able to write to more than one stick at once, or is that one stick only?
- With several guests loaded, should a song that two guests both have be added once or twice?

## Status of the test run when these notes were taken

- The stick image is attached and mounted at `/run/media/druppin/B2BTEST`, and the export is on it.
- Preview matched what we expected: 6 future bass swaps for hot cues, 8 french house swaps for crate ticks.
- Load, the Mixxx check, Eject, Load again, and a stick pulled without Eject: all done and passed (see "Dev run findings").
