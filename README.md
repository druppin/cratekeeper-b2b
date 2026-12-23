# cratekeeper-b2b

Back-to-back sets in [Mixxx](https://mixxx.org): carry your library on a USB stick, plug it into
another DJ's computer, and your tracks, cues, beatgrids, crates and playlists show up in their Mixxx.
A [Cratekeeper](https://github.com/druppin/cratekeeper) mod; both computers need it.

## Use

The dashboard's **B2B** tab has two tabs of its own.

**Export** (the guest, on their computer): pick the drive (plugged-in drives are listed), type your
name, choose which crates and playlists go along, and export. Copies every track's audio to
`<drive>/B2B/music/` and the library to `<drive>/B2B/library.json`. Works while Mixxx is open;
exporting again copies only new audio. Use an exFAT stick for files over 4 GB.

- **performance** (the default): the crates and playlists Mixxx shows in Cratekeeper's performance
  mode, so not the ones you hid on the Cratekeeper tab nor the ones mods hide.
- **maintenance:** every crate and playlist, hidden ones included.

Every track goes along either way. Crates and playlists a mod marks performance only (like
suggest-next's `~Suggested next`) never go along, in either mode.

**Formats** (tick one or both; remembered):

- **B2B** (ticked at first): `B2B/library.json`, for the host's Import tab (Load, with their rules).
- **Serato:** `_Serato_/database V2` and a `_Serato_/Subcrates/<name>.crate` for each crate and
  playlist, which Mixxx's own **Serato** sidebar reads, even while Mixxx is open: the live backup,
  no Load needed. Export to the drive itself (Mixxx looks for `_Serato_` only at the top of drives
  under `/media` and `/run/media/<you>`). No cues or beatgrids yet: Mixxx analyses tracks as they
  load. A stick holding a real Serato library is left alone. Played tracks stay in the host's
  library after the stick is pulled.

**Import** (the host): every plugged-in guest stick is listed with its status. Select one or more and:

- **Load:** the guest's tracks are added, playing from the stick, in the crate
  `B2B · <guest>: Full library` (everything), their crates as crates `B2B · <guest>: <crate>` and
  their playlists as playlists `B2B · <guest>: <playlist>`, in their order.
- **Reload with current rules:** for a loaded guest whose rules you changed (the list says so).
- **Eject:** hides the guest's tracks again, deletes those crates and unmounts the stick. Do this
  before pulling it out. A stick pulled without Eject is cleaned up at the next pass.

Cratekeeper writes only while Mixxx is closed, so Load, Reload and Eject wait for it: with Mixxx closed
they happen right away; with it open, when it closes. After a load, open Mixxx (again) to see the guest.

**Duplicates:** a guest track you have too (same artist and title, ignoring case and punctuation,
length within 2 s) isn't added: your copy goes in the guest's crates instead. Mix names count as part
of the title, so a guest's "(Extended Mix)" is added next to your plain version. Each guest has their
own **Rules** for when their copy wins anyway; a new guest starts from the **Default rules**:

- **When you both have a song, use the guest's copy:** never; if yours has no hot cues and theirs has
  some (the default); or if theirs has more hot cues.
- **Always use the guest's copy of tracks in:** tick crates or playlists (your bad rips, say).

**What Load would do** lists the selected stick's tracks: new, the guest's copy instead of yours (and
why), or yours. It changes nothing, and follows the rules as you change them.

Settings and the queue are in `<state_dir>/b2b.json`.

## Owns

Crates and playlists starting with `B2B · `, and `guest_tracks` (adds tracks; hides only the ones it
added). Needs a Cratekeeper with `guest_tracks`, mod playlists and `performance_only` (not released
yet: branch `mod-playlists-performance-only`).

## Tests

`uv run --with pyside6 python -m unittest discover tests`

## License

GPL-2.0-or-later, like Cratekeeper.
