# Sound library sources

## Current library

Use only local files in `assets/audio/sfx/`. Do not fetch these upstream links or generate replacements
as part of editing; links below are provenance, not sourcing instructions.
Current inventory is the actual files plus matching entries in `catalog.json`,
not the historical counts below. New picks need catalog metadata before
`tiktok sfx list` / `add` can use them.

The public copy ships only the CC0 keyboard and Wyzowl clips listed below.
Preserve user files and retired project-local copies.
See `docs/SOUND_EFFECTS.md` from the workspace root for the current workflow.

## Historical library snapshot

The following records describe the original library, not the current curated
inventory. Listed source-evidence paths and retired sounds may no longer exist;
do not recreate them automatically. Verification statements below apply only
to that historical snapshot.

All paths below are relative to `assets/audio/sfx`. Catalog version 1 contained
42 sounds. `file` is relative to this directory; `duration` is in seconds,
measured from WAV frames, rounded to nine decimals. Categories and ID prefixes
were `keyboard`, `transition`, `popup`, and `marker`. Those original assets were
recorded as CC0-1.0; this is not a license claim about later additions.

## SFX Kit by Wyzowl

- Upstream: https://github.com/wyzowl/sfx-kit
- Exact Git revision: `92780e7ab0cdfb557497a988089c47f46e8c7412`.
- License: https://github.com/wyzowl/sfx-kit/blob/92780e7ab0cdfb557497a988089c47f46e8c7412/LICENSE
- Byte-preserved upstream license, README and complete sound metadata are in
  `source/wyzowl/LICENSE`, `source/wyzowl/README.md`, and `source/wyzowl/sounds.json`.
- Website: https://wyzowl.com/sfx-kit/ . Its FAQ says: “It's released under CC0
  1.0, which means no rights reserved: use the sounds for anything, commercial
  or not, change them and share them, with no need to ask or credit us.”
- Website evidence retrieved on 2026-11-14 through
  https://r.jina.ai/https://wyzowl.com/sfx-kit/ and saved in
  `source/wyzowl/website-license.md`; direct website access returned HTTP 403.
- These eight WAVs are unchanged upstream bytes, renamed locally. They retain
  48 kHz / PCM24 and their original mono/stereo channels and levels.
- Each Wyzowl catalog entry includes numeric `sync`, copied from upstream
  `sync.at`: seconds from the file's start to its intended alignment point.
  `--at` still specifies the file onset, with no automatic sync subtraction.
  To align an accent at time T at normal playback rate, set onset to T minus
  `sync`. Zero aligns the start of a gesture; it need not be the loudest peak.

| Local ID | Upstream path |
|---|---|
| `transition.whoosh-soft` | `sounds/whooshes/whoosh-fast-soft.wav` |
| `transition.whoosh-medium` | `sounds/whooshes/whoosh-medium-soft.wav` |
| `transition.swipe` | `sounds/swipes/swipe-fast-soft.wav` |
| `popup.soft` | `sounds/pops/pop-small-bubble.wav` |
| `popup.medium` | `sounds/pops/pop-medium-in.wav` |
| `popup.bright` | `sounds/pops/pop-small-in.wav` |
| `marker.highlighter` | `sounds/writing-and-drawing/writing-highlighter.wav` |
| `marker.pen` | `sounds/writing-and-drawing/writing-pen-draw.wav` |

## Nqdv — Thocky Keyboard

- Existing 33 prepared WAVs copied byte-for-byte from
  `projects/openbot-simpleedit/revisions/r001/imported/assets/audio/keyboard/keys/`.
- Exact upstream revision: **1**, pack `mv-775b90994d9f403e8c9ba263c5595f13`.
- Exact archive:
  https://downloads.mechvibes.com/sound-packs/mv-775b90994d9f403e8c9ba263c5595f13/r1-ab27680c.zip
- Pack page: https://mechvibes.com/sound-packs/thocky-keyboard
- Preserved provenance: `source/keyboard/KEYBOARD_SOURCES.md`, copied unchanged
  from the imported project. Its historical paths remain relative to that
  imported project, not this library.
- Preserved source archive, config, audio, asset-specific license page and CC0
  deed are in `source/keyboard/`. The original provenance lists their SHA-256
  hashes. License permission comes from the saved pack page, not the Mechvibes
  software license.
- Existing IDs: `keyboard.KeyA` through `keyboard.KeyZ`, `keyboard.Space`,
  `keyboard.Backspace`, `keyboard.Enter`, `keyboard.Comma`, `keyboard.Period`,
  `keyboard.Digit2`, `keyboard.ShiftLeft`.
- Source aliases remain: Comma = KeyM, Space = AltLeft. No invented `@` sample;
  the US-layout gesture is ShiftLeft + Digit2.

### Added Delete extraction

`keyboard.Delete` is from the original config's Delete interval
**14575.510204081633–14869.002267573696 ms**, distinct from Backspace.
The pack aliases this interval to MetaRight, arrow/navigation keys and others;
this is the actual configured Delete sound, not a unique physical-key recording.

FFmpeg decoded the source OGG to 48 kHz stereo float32. Start/end boundaries
were rounded to sample frames, then 473 leading frames below −50 dBFS on both
channels were removed. No tail was trimmed. Linear fades span 96 frames
(2 ms) and 240 frames (5 ms), inclusive zero endpoints, with gain
`0.052171858509` shared with the existing prepared keys. Samples were multiplied
by 32767, rounded, clamped to signed PCM16 and written at 48 kHz stereo.
The output has 13615 frames, duration 0.283645833 seconds, SHA-256
`ef75d44686992450109a9f95827492aec46d217c71e010aa93682a5fae1214b1`.

## Verification and limits

All 42 WAVs passed complete FFmpeg decoding and frame/payload validation.
The catalog covers each prepared WAV exactly once. Existing keyboard WAVs and
source evidence were byte-compared to their imported originals.
No listening approval or final-mix loudness balance is claimed. Wyzowl effects
retain upstream levels; keyboard clips retain their quieter prepared gain.
