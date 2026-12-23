# cratekeeper-b2b

Back-to-back sets in [Mixxx](https://mixxx.org): carry your library on a USB stick, plug it into
another DJ's computer, and your tracks, cues, beatgrids, crates and playlists show up in their Mixxx.
A [Cratekeeper](https://github.com/druppin/cratekeeper) mod; both computers need it.

## Use

On the dashboard's **B2B** tab:

- **Guest — Export my library:** pick the stick, type your name, export. Copies every track's audio
  to `<stick>/B2B/music/` and the library to `<stick>/B2B/library.json`. Works while Mixxx is open;
  exporting again copies only new audio. Use an exFAT stick for files over 4 GB.
- **Host — Load guest's library:** the guest's tracks are added, playing from the stick, in crates
  `B2B · <guest>` (everything) and `B2B · <guest>: <their crate or playlist>`.
- **Host — Eject selected:** hides the guest's tracks again, deletes those crates and unmounts the
  stick. Do this before pulling it out. A stick pulled without Eject is cleaned up at the next pass.

Cratekeeper writes only while Mixxx is closed, so Load and Eject wait for it: with Mixxx closed they
happen right away; with it open, when it closes. After a load, open Mixxx (again) to see the guest.

**Duplicates:** a guest track you have too (same artist and title, ignoring case and punctuation,
length within 2 s) isn't added: your copy goes in the guest's crates instead. Mix names count as part
of the title, so a guest's "(Extended Mix)" is added next to your plain version. Under **Prefer the
guest's copy**, set when their copy wins anyway:

- **When you both have a song, use the guest's copy:** never; if yours has no hot cues and theirs has
  some (the default); or if theirs has more hot cues.
- **Always use the guest's copy of tracks in:** tick crates or playlists (your bad rips, say).

**Preview stick** lists which of your tracks Load would swap for the guest's, and why, without changing
anything; it updates as you change the settings.

Settings and the queue are in `<state_dir>/b2b.json`.

## Owns

Crates starting with `B2B · ` and `guest_tracks` (adds tracks; hides only the ones it added).
Needs a Cratekeeper with `guest_tracks` (not released yet).

## Tests

`uv run --with pyside6 python -m unittest discover tests`

## License

GPL-2.0-or-later, like Cratekeeper.
