# Shared-library sound effects

Use **only the shared local library** at `assets/audio/sfx/` for sound effects.
The shipped clips are CC0. Do not search external libraries,
download alternatives, configure a provider, or generate new SFX while editing.
No service, API key or generation credits are needed to reuse local sounds.

Read `catalog.json` and inspect the actual files before choosing a sound.
Audition the available local choices and honor the user's selection; do not
silently fall back to a rejected or retired effect. If a suitable sound is
missing, ask the user to choose or add one to this library.

## Catalog and saved picks

The catalog records stable IDs, relative file paths, measured durations,
categories, sources, licenses and optional sync offsets. A file added to a folder
does not automatically become a `tiktok sfx` choice: it needs a matching catalog
entry. Catalog paths must resolve to existing files before listing or insertion.
Do not restore deleted sounds or change the catalog without authorization.

Preserve source and license metadata when the user adds a local pick.

## List and insert library sounds

```sh
tiktok sfx list
tiktok sfx list --category transition
tiktok sfx list --category keyboard
tiktok sfx add PROJECT SOUND_ID --at 4.0 --volume 0.4
tiktok sfx add PROJECT keyboard.KeyA --at 5.0
tiktok sfx add PROJECT keyboard.Enter --at 5.3
tiktok sfx add PROJECT keyboard.Backspace --at 5.7
tiktok sfx add PROJECT keyboard.Delete --at 6.0
```

Initialize or bind the project's motion composition first. Times are seconds
on the **final edited timeline**, not the original recording. `--at` is the
start of the sound file; when a sound has a catalog `sync` offset, subtract that
offset from the visual hit time to align its accent. Never use a negative start.
Volume is a linear multiplier from 0 to 1 (default 1), not decibels.

Each addition copies the requested sound into the composition and inserts an
editable HTML audio cue. It preserves the existing soundtrack. Previous HTML
and metadata are backed up under `.tiktok/attempts/sfx-001/`, `sfx-002/`, etc.
in new simple-layout projects. Existing projects retain their `output/sfx-001/`
backup routing.
Compositions already under the project's `output/` or internal work directory
are edited in place after backup. Other saved compositions are first copied
into managed work, leaving the original unchanged. New simple-layout copies use
`output/motion/` when vacant, otherwise a hidden motion attempt; existing projects
retain their numbered output routing.
Static parent-relative asset references are rebased. Check dynamically constructed
asset URLs in legacy compositions before rendering the copied version.
Repeated additions are separate
cues, allowing the same sound at different times. These commands do not render
or export a video.

## Yellow marker with pen sound

Give an existing, single-line text element a unique HTML ID, then:

```sh
tiktok sfx add PROJECT marker.highlighter --at 3.0 --target important-word
```

This pairs a yellow highlight sweep with the highlighter stroke. Use
`marker.pen` for the pen recording instead. Without `--target`, marker sounds
are ordinary audio-only cues.

The target must be authored directly in the root `index.html`, with its root
GSAP timeline registered inline. For text inside a separate sub-composition,
author the sweep in that scene and add the sound at the corresponding root
timeline time.

The sweep uses the existing paused GSAP timeline and the HyperFrames
`inline-highlight` component's CSS-variable technique. It grows from the
right for RTL text. The text element must not already use its `::after`
pseudo-element; wrap the desired words in a separate span when necessary.
It highlights authored text, not pixels baked into recorded footage.

## Keyboard

Use physical-key IDs (`keyboard.KeyA` through `keyboard.KeyZ`), with distinct
Enter, Backspace and Delete recordings. The original pack has 26 distinct letter
samples; some other physical keys share recordings. Consult the catalog and
`assets/audio/sfx/SOURCES.md` for the exact mappings.

Place one cue at each visible key event, using the same timestamps as the text
animation. For a recording, inspect its actual typing events first. Do not
invent key identities or use a typing loop in place of synchronized keypresses.
Arabic text uses physical-key mappings for its keyboard layout, not Latin
letter names inferred from the Arabic characters.

## Review

After authoring, run `tiktok render PROJECT` for the review master. Listen for
overlapping keys, clipped tails, excessive volume and competition with speech.
Then generate captions against that final timeline as described in
[WORKFLOW.md](WORKFLOW.md). Final export remains explicit.

The editable demonstration is in `templates/sfx-preview/`; its rendered review
is `templates/sfx-preview/renders/review.mp4` (generated, not tracked).
Source and license records are in `assets/audio/sfx/SOURCES.md`.
