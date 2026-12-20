# Recording to delivery

## Guided workflow

`tiktok` prints help. Follow the [setup steps](../README.md#setup), then run
`tiktok init` in an interactive terminal. In the OpenCode TUI, `/howtorun`
opens a local quick reference without sending a prompt.
For a first transcription check, use the short speech clip test in the setup
guide. It verifies that `whisper-cli` can load the `WHISPER_MODEL` you downloaded.

1. Enter a project name using letters, numbers, hyphens or underscores,
   starting with a letter or number. For a new project, `tiktok init` shows the
   `projects/NAME/source/` path and opens OpenCode when a source file appears.
2. Drop in your screen recording, narration, or raw text (`.txt` or `.md`).
   The OpenCode chat handles editing. It inspects saved work, streams,
   timestamped frames where available,
   and local effect libraries. It may sample up to 60 seconds of raw speech
   with local Whisper in temporary storage. This does not create a production
   transcript. If several inputs fit, identify the intended one.
3. Review the proposed strategy in chat. Look for the hook, payoff, source
   timestamps, cuts, framing and effects. Recordings with audio and standalone
   narration default to cleanup plus silence removal unless preferences say
   otherwise. For silent footage, expect a narration proposal; for raw text,
   expect a video and narration proposal. Ask for revisions as needed.
4. Approve the current proposal in chat. Only the user can approve. Until then,
   the agent can inspect and prepare proposals only. A changed
   strategy or source input needs a new proposal and approval.
5. One approval covers all operations in that strategy through captioned review,
   including audio preparation, transcription, cuts, capture, effects, motion,
   rendering and captions. The same agent executes them without per-step prompts.
   Kinetic typography and saved tutorials pause for human playback approval of a short
   narrated pilot before full production. Native preview and export stay explicit.

To reopen, rerun `tiktok init` and enter the same name. Existing projects open
the chat immediately. Inspect saved work and `source/` (`record/` for legacy
projects), preserve the saved workflow, and give the exact intake path if input
is missing. Closing the chat returns to your shell.
Use `tiktok preview NAME` for the editable composition and `tiktok status NAME`
to check whether `output/review.mp4` is current. Play and approve the current
captioned review before explicitly running `tiktok export NAME`. For a native
Kdenlive project, review and render from Kdenlive.

## Command reference

Named initialization and stage commands remain callable by the chat and scripts.
For projects previously continued with `tiktok proceed`, run `tiktok init` and
enter the existing project name.
`tiktok init NAME [--workflow recording|kinetic-typography|kdenlive]` creates
`projects/NAME` noninteractively, with `recording` as the default. See
[Specialist tools](#specialist-tools) for stage-level control.

The editing chat uses the local stages directly. Never open another chat or spawn
an agent to write the EDL, author motion or run production.

`tiktok settings NAME` saves preferences without starting production, approving
a strategy or opening an editor. For example, before processing:

```sh
tiktok settings NAME --workflow recording --audio clean --editing preserve
```

Choose `--workflow recording|kinetic-typography|kdenlive` before work begins.
Other choices include `--audio preserve|clean|cut-silence`, `--editing preserve|cut`,
`--motion-style subtle|expressive|reference-led` and `--brief "Creative direction"`.
Keep the saved workflow for legacy tutorials.

`tiktok record` opens the Chrome Agent profile and a
WezTerm window, floats them on AeroSpace workspace 1, and requests centered
9:16 outer bounds. It leaves WezTerm focused. Start capture using your chosen
recorder afterward. This is window preparation, not a fixed-resolution encoder.

## Supplied narration

Agree on the spoken script and have the user place their recorded narration in
`source/`. For a fresh narration-led
timeline, bind the chosen file and follow the usual audio cleanup and
transcription steps, honoring saved audio preferences. For existing footage,
import it as a separate audio track and sync it to playback.

## Project layout

Persisted `tutorial` projects remain loadable and continue their native tutorial
behavior, without automatic conversion.
New projects have exactly these top-level entries:

```text
projects/NAME/
  source/          # single intake and original-media location
  output/           # user-facing editable work and latest videos
    edit/
      edl.json      # canonical cuts, created by editing
      captions.srt  # canonical corrected captions
    motion/         # active editable composition, including its assets
    review.mp4     # latest review convenience copy
    final.mp4      # latest final-export convenience copy
  project.json
  AGENTS.md       # project-local video authoring instructions
  .tiktok/         # internal numbered attempts, history, production artifacts, locks
```

This simplified routing applies only to schema-2 projects marked
`"layout": "simple"` in `project.json`. `init` creates `source/`, `output/`,
`.tiktok/`, `project.json`, and `AGENTS.md`;
generated subdirectories and files appear only when their stages run.
`project.json` remains coordination state. `.tiktok/` is not a disposable cache:
it retains locks, historical attempts, outputs, and imported saved work.
Scratch work belongs in system temporary storage, except destination-local
staging needed for atomic writes. Shared libraries/configuration remain outside
project output: `assets/audio/sfx/` is a shared input library, not a project render.

Existing projects retain their saved layout and output routing, including
`record/` intake and legacy editing paths. No real projects are migrated;
do not move originals or saved work to match this tree.
Changing workflow after work begins is not allowed.

## Use your own theme

New projects start neutral. Add your own logo, fonts, or references to
`source/` and specify the theme in the editing chat. If your theme brief is
a `.txt` or `.md` file, tell the chat which file is the brief and which clip
to edit. Copy linked styling assets into the editable composition or keep them
with the native timeline so the edit can be transferred. Check text and logos
in playback, including the [TikTok safe zone](EDITING.md#tiktok-safe-zone).
For HyperFrames, if the theme changes the primary font, declare the same family
in the composition's CSS (`--ms-font`, or `--font-ar` if it takes precedence)
and in `meta.json` under `production.typography.family`.

## Kdenlive

Describe the native editing work you need in the editing chat.
This workflow uses the installed macOS Kdenlive app. Only an explicit native
preview request opens it; strategy approval alone does not. `tiktok preview NAME`
opens the managed project's saved timeline. On first use, preview opens the
app and prints the save path:
`projects/NAME/output/edit/NAME.kdenlive`.

1. Keep original video, voiceover, and supplied assets in `source/`. Import as
   many as needed in Kdenlive. Keep the timeline and linked local assets together
   when transferring the project. For a vertical social promo, start with
   1080×1920 at 30 fps unless the user asks for another format.
2. Keep footage, callouts/captions, the end card, narration, and sound effects
   on separate tracks. Lock the narration before replacing shots; keep replacement
   durations aligned so later captions and cues do not drift.
3. Use FFmpeg locally for clip prep, retiming and overlays when needed. For Arabic
   graphics, use a font with Arabic support and verify right-to-left shaping
   in playback. Keep any effects baked into prepared clips documented and
   leave the original assets untouched.
   Use the [shared SFX library](SOUND_EFFECTS.md), not new paid generation.
4. Save the native timeline and review timing and audio in playback. On explicit export request, render
   the full project from Kdenlive as MP4 (H.264/AAC) to `output/final.mp4`.
   Use a new filename for versions you want to keep. `tiktok status NAME` reports
   the timeline and whether a native export exists; it does not verify that export.
   Use `ffprobe` to check size, frame rate, duration and audio/video streams, and
   play through the cut to check Arabic captions, transitions and cue levels.

There is no automatic generation, export, or publishing. Import
[supplied narration](#supplied-narration) as a separate track.

## Agent-led recording and motion

After approval, bind the chosen recording or narration on a fresh timeline with
`tiktok bind NAME FILE`. Reuse valid saved stages on resume. Prepare audio
before transcription and audition it before reporting an improvement. Complete
the approved edit through captions against the final timeline;
run `tiktok export NAME` explicitly after review. Use `tiktok preview NAME` to
open the editable composition, `output/review.mp4` for captioned playback, and
`tiktok status NAME` to inspect progress. Daily commands
`preview`, `export`, and `status` can omit `NAME` inside the project directory.

Run `tiktok transcribe` inside a project, or `tiktok transcribe NAME`, to
transcribe without cleanup or editing. With no source selected yet, it detects
supported media in `source/` (`record/` for legacy projects), preferring a
single audio file over video. Multiple audio files (or multiple videos without
audio files) require leaving only the intended file in that folder. Existing
projects with a selected source keep using their current prepared timeline.
Transcription uses local Whisper and saves `takes_packed.md` in a new
transcription attempt directory; the command prints its path.

Low-level commands and the old `tiktok NAME export` order remain available for
compatibility and internal use.

For projects with the new layout marker, numbered processing attempts,
transcripts, intermediate media, reports, history and production artifacts live
under `.tiktok/`, not user-facing `output/`. Stage attempts use
`.tiktok/attempts/<stage>-001`, `<stage>-002`, etc. `output/motion/` is the active
editable composition and includes its required supporting assets. Existing
projects keep their prior routing; saved media, editorial decisions and previous
outputs remain available.
If `output/motion/` already contains unbound or partial work, it is preserved;
a retry uses a hidden attempt instead. `tiktok preview NAME` opens the selected composition.

For new edits, use the cleanup approved on `googlemapsmcp` for both recordings
and standalone narration: the existing gate, 75 Hz high-pass filter, adaptive
noise reduction, and a −12 LUFS target. Run
`tiktok audio PROJECT` before transcription. Both input types default to
**cut-silence** (clean and remove detected silence). An explicit saved
preference wins over the default: **preserve** keeps audio and timing,
**clean** cleans without cuts. An explicit command override wins over the
saved choice. In Kdenlive, apply the approved choice to linked tracks in sync.

Silence removal uses `--threshold audio:threshold=0.006
--margin 0 --smooth 0`. No padding or minimum-gap
smoothing is applied. Use `--no-cut-silence` for cleanup without changing timing.
Audio-only input stays audio-only. Default cleanup is the existing −12 LUFS target;
`--lufs` changes it explicitly. After gating and normalization, cleanup applies
a 75 Hz high-pass filter and adaptive FFT noise reduction (12 dB, noise floor
−35 dB). This reduces rumble and steady background noise, not full speech isolation.
`--margin`, `--smooth` and `--threshold` remain overridable. Cuts use the detector's
timeline resolution, not sample-level removal of every zero crossing. Review for
clipped quiet speech; captions and saved motion must be retimed after cuts.
Changing settings does not undo previous audio or editorial cuts,
rebuild saved work, or retime an already-authored composition. Reconcile timeline
changes explicitly before continuing motion and captions.

For an already prepared audio-only timeline, use
`tiktok audio PROJECT --repair-filter 'FILTER'`. This explicitly filters the
valid current audio-stage media, never the original source. It does not run
default gating, normalization, noise reduction or silence detection. Output is a
new lossless 24-bit WAV at the same sample rate and channel count. The timing
contract is the current stream's `duration_ts × time_base × sample_rate`, rounded
to samples, with at most one sample difference. Decoded AAC trailing padding
beyond that declared playback endpoint is removed before applying your filter;
duration-changing filters fail rather than becoming selected media.

To repair from a separately reconstructed version of that exact timeline, add
`--repair-from FILE --repair-filter anull` (or an explicit additional filter).
`FILE` must be a regular project-local audio-only file, with the same sample rate,
channels and effective/decoded sample count. Relative paths are project-relative.
Both the current audio and reconstruction are fingerprinted as inputs. This
checks timeline length, not whether the reconstruction retained the right cuts;
verify that reconstruction and audition it yourself.

Repair requires a valid current audio stage and refuses any existing managed
edit stage, including a failed/outdated one. Previous attempts, settings and
originals remain preserved, with repair lineage recorded in the new attempt.
Downstream stages become outdated. Saved composition assets are not rewritten:
explicitly reconcile the audio reference, then run `tiktok motion PROJECT --rebind`
before rendering and reviewing again.

## Editing

Read the complete transcript, including the opening, and `EDITING.md`.
For approved editorial cuts, the editing chat writes or updates the EDL
against the prepared timeline and its transcript before running `tiktok edit`.
The command needs an existing EDL; it does not launch another agent.
Use `--edl FILE` to import an existing single-source EDL. Absolute or relative
source paths must resolve to the selected prepared media.

Do not automatically apply cuts to a source-preserving polish request.
After approved silence or EDL cuts, the resulting prepared video becomes the
motion stage's fixed timeline. Preserve its frames, dimensions, FPS and sound
while adding requested motion. Detect click/typing/transitions from the actual
recording; never reuse another video's cue times.

For requested sound effects, use **only** `assets/audio/sfx/`: `tiktok sfx list`, then
`tiktok sfx add PROJECT SOUND_ID --at SECONDS`. Marker sounds can also animate
a yellow highlight with `--target TEXT_ELEMENT_ID`. Read
[SOUND_EFFECTS.md](SOUND_EFFECTS.md) for keyboard mappings, timing and review.
Apply effects on demand, after cuts; preserve narration and source audio.
Do not browse external SFX libraries, download alternatives or generate effects.
If a suitable local sound or its catalog entry is missing, ask the user to
choose or add it; do not restore retired sounds or substitute a rejected effect.

`tiktok advanced render` retains multi-source EDL, grading, crop, overlay and
quality-mode options. These advanced invocations are explicit file tools;
their outputs are not automatically selected as the managed project's master.
Import a chosen output when bringing it into the managed flow.

## Kinetic typography

Ask for kinetic typography in the editing chat. After strategy approval, prepare
the voiceover using the approved audio preference.
Correct its transcript and check real word
and phrase timing against the recording before authoring. Do not fabricate timing.
Animated words and phrases drive the storytelling, synchronized to the voiceover;
shapes, SVG and other graphics support the text, not replace it. Keep text and
animation native and editable, not screenshot slides.
Use 1080×1920 at 30fps. Apply the project owner's approved theme, or keep the
neutral styling if none was supplied.
Preserve the supplied voiceover; no replacement voice, paid services or new music
unless requested.

Produce a short narrated pilot, then stop for actual human playback approval
before full production. Continue only through captioned review
(`output/review.mp4`), not final export; export requires an explicit request.
The initial draft marker must be replaced through actual authoring, never by
disabling production validation.

### Legacy tutorials

Existing projects persisted as `tutorial` retain native editable tutorial scenes
using text, shapes, SVG, diagrams and equations, supplied narration, and their
1080×1920, 30fps ManFath presentation. References guide artwork, not screenshot
slides. Continue their saved workflow, including checked narration timing and
actual human approval of a narrated pilot before full production; stop at captioned
review and export only when explicitly requested. Do not convert them to
`kinetic-typography` or offer `tutorial` for new projects.

## Continuing saved work

Run `tiktok init` and enter the same project name to reopen the editing chat.
The same primary agent checks saved work and the current strategy approval.
Resume approved operations without repeating approval for each stage. If approval
is missing or stale, present the current proposal before production.
`tiktok status PROJECT` reports complete, outdated, failed and running stages.
Keep the workflow already selected once work has begun.

The EDL is authoritative for cuts, HTML/GSAP for motion, and corrected SRT for
caption text. In new projects cuts and captions live at `output/edit/edl.json`
and `output/edit/captions.srt`; projects with the new layout marker keep the active
editable composition at `output/motion/` and internal attempts under `.tiktok/`.
Existing projects retain their saved paths and routing.
Project state records coordination and content fingerprints.
There is no automatic ripple editing of arbitrary GSAP timelines. When an
upstream cut changes duration, preserve the old composition, revise its timing
deliberately and rebind its media provenance only after checking the new edit.
After that reconciliation, run `tiktok motion PROJECT --rebind` to record the
current media binding without regenerating saved HTML.

Historical projects keep imports under `.tiktok/revisions/r001/imported`; existing legacy imports retain
their original bytes under `revisions/r001/imported`.
These archival preservation records are not routing instructions. Finema's existing
transcription attempts were copied intact to `output/transcribe-001` and
`output/transcribe-002`, and its manifest references were rebound; original
`.tiktok/revisions/r001/transcribe/a001` and `a002` directories remain preserved.
Reports remain historical. Check external/absolute references and bind the
chosen media before rendering. Never treat an old report as current approval.

Use `tiktok bind PROJECT MEDIA --edl EDL --edited-media MASTER --composition DIR`
to select existing work explicitly. Paths can be absolute or relative to the
project. The optional EDL must refer to the selected input media. The optional
edited master and composition must already be inside the imported project.
Binding copies the EDL into the active editing area with corrected source
paths; the imported original stays unchanged. Omit options that do not apply.

## Subtitles and export

After approved motion work, run `tiktok render PROJECT` for the unsubtitled master, then
transcribe that exact final timeline and prepare captioned review media.
This is not the explicit final export.
`tiktok subtitles PROJECT --srt corrected.srt` burns edited captions without
Whisper. It preserves text and timing and copies audio through the burn.
Each run gets a separate attempt directory, so prior SRT/ASS and exports stay.
Use a corrected SRT from a failed attempt to retry burning without ASR.
In new projects, subtitles also save `output/edit/captions.srt` and reuse it on later
runs without Whisper. If the underlying timeline changes, reconcile that file
and pass it explicitly with `--srt` before burning again.
Use `--font-scale 3` to triple subtitle text size for that burn. Subtitles use
system sans-serif, with automatic reading direction for mixed Arabic and Western
digits. Check the rendered font and shaping on the machine producing the video.

After reviewing the preview and captions, run `tiktok export PROJECT`
(or `tiktok export` inside the project). The old project-first order
`tiktok PROJECT export` remains supported. For a project named like a command
(for example `audio`), use `tiktok export audio` to avoid ambiguity.
Export uses the production pipeline for saved motion when needed.
It delivers a fresh MP4 and a machine-readable probe report. In new projects,
`output/review.mp4` and `output/final.mp4` are latest convenience copies;
numbered renders, export verification reports and stage attempts stay under
`.tiktok/` for projects with the new layout marker. Existing projects retain their
saved routing; historical outputs remain at their saved paths.
`tiktok status PROJECT` identifies outdated output copies after
upstream edits; their continued presence does not mean they are current. A probe is not
human playback approval, semantic caption verification, or an editorial score.

## Specialist tools

Normal help focuses on everyday commands. Use
`tiktok advanced audio|transcribe|edit|motion|subtitles|inspect|bind PROJECT`
for stage-level control; the direct forms remain compatible.
`tiktok render PROJECT` creates the managed unsubtitled review master.
Do not confuse it with `tiktok advanced render`, the retained standalone EDL renderer.

`tiktok advanced TOOL --help` exposes production, review, design, timing,
narration, cost, reference, grading, EDL rendering and timeline tools.
Use `tiktok inspect PROJECT` for selected-media stream metadata.

Retained engine documentation lives under `docs/engine`. Read relevant quality,
asset, narration and timing contracts when authoring or modifying those engines.
