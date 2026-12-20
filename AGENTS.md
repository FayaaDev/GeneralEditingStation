# EditingStation

One workspace, one public command: `tiktok`. Read `docs/WORKFLOW.md` before
authoring. Initialize from this root. Daily commands accept an explicit project
or infer it from the current project directory.

## Project context

- Use `tiktok list` and `tiktok status NAME` to discover and inspect projects.
  Reopen the editing chat with `tiktok init` and the same project name.
- The former `ArabicMotionStudio` and `scribe-free` directories were deleted
  after migration verification. Complete, byte-verified recovery archives,
  including Git history and uncommitted/ignored files, remain under
  `archives/source-repositories/`. Do not delete or recreate these archives
  without a new request. Tutorial historical evidence is in
  `archives/tutorial-history/`.
- The installed launcher is `~/.local/bin/tiktok`. See `docs/MIGRATION.md`,
  `docs/VERIFICATION.md`, and `migration-report.json` for historical evidence
  and verification limitations. Synthetic tests do not establish real ASR
  accuracy, provider-driven editing, or human playback approval.

## Working rules

- Bare `tiktok` shows help. `tiktok record` only prepares Chrome and WezTerm
  for 9:16 recording; it does not start capture.
- Guided entry: `tiktok init` asks for a project name. For a new project it
  shows the `source/` path and opens OpenCode when footage, narration, or a
  `.txt`/`.md` brief arrives. Existing projects open immediately. Use this
  same entry point for projects previously continued with `tiktok proceed`.
  Set up from the repository root with `uv sync && bun install` and OpenCode V2.
  Use `./bin/tiktok` if `tiktok` is not on PATH. Named `tiktok init NAME`
  stays noninteractive for scripts; closing the chat returns to the shell.
- `/howtorun` in the OpenCode TUI opens a local quick reference without a model
  call. Keep `.opencode/plugins/howtorun/tui.ts`, `README.md`, and
  `docs/WORKFLOW.md` in sync when setup or daily commands change.
- The OpenCode chat is the sole editor in new and resumed `tiktok init`
  sessions. Never delegate, spawn nested agents or start
  another chat. Follow `docs/WORKFLOW.md`: inspect saved work, source media and
  libraries, then propose a strategy with real timestamps where available.
  Suggest narration for silent recordings and video plus narration for raw text.
  Before approval, limit work to inspection and proposal preparation. A
  temporary local Whisper sample of up to 60 seconds is inspection; it does
  not create or replace the production transcript.
- Only the user can approve the current strategy in chat.
  This preapproves all operations in that strategy through review. Execute them
  without per-step prompts. If the strategy or its source inputs change, present
  the revised strategy for approval. Keep pilot playback approval,
  explicit native preview and final export separate.
  Ask the user to supply recorded narration. This distribution has no voice
  generation command.
  If the edit needs a different workflow, select it before work begins with
  `tiktok settings NAME --workflow WORKFLOW`. This only saves settings. Saved audio
  preferences still apply absent an explicit override. Preference changes do
  not undo old cuts or retime authored work.
- Give narrated-pilot and captioned-review feedback in chat. Use
  `tiktok status NAME` to confirm `output/review.mp4` is current before playback.
  `tiktok preview NAME` opens the editable timeline.
- For managed native editing, use `tiktok preview NAME` to open the Kdenlive
  project and save the native `.kdenlive` file under
  `output/edit/`. Use separate tracks and the local clip preparation and verification
  steps in `docs/WORKFLOW.md#kdenlive`. Render explicitly from Kdenlive, not HyperFrames.
- Every video lives in `projects/<name>`. Inspect `project.json`, saved HTML,
  EDL, corrected subtitles, and previous exports before continuing.
- New projects have exactly `source/`, `output/`, `project.json`,
  `AGENTS.md`, and `.tiktok/` at the top level. `source/` is the single intake/original-media
  location. Simplified routing applies only to the new manifest layout marker.
  Canonical cuts and corrected captions use `output/edit/edl.json` and
  `output/edit/captions.srt`; the active editable composition uses `output/motion/`
  and retains required supporting assets.
  `output/review.mp4` and `output/final.mp4` are latest convenience copies;
  `project.json` remains coordination state; `.tiktok/` retains numbered processing
  attempts, history, production artifacts, reports, locks and imports, and is not
  disposable. Internal artifacts do not belong in user-visible `output/`.
  Create generated files as stages run.
  Use system temporary storage for scratch work, except destination-local staging
  needed for atomic writes. Shared libraries/configuration, including
  `assets/audio/sfx/`, are not generated project output.
- Existing saved paths remain readable and preserved, including `record/` and
  legacy editing paths; existing projects retain their routing unchanged.
  Do not migrate real projects or move originals or saved work.
- Keep project files and audio/video media out of Git; respect `.gitignore`
  and do not force-add them.
- The chat and scripts can call named initialization and stage commands; see
  `docs/WORKFLOW.md#command-reference`. Continue through captioned review, not
  final export. Only export when explicitly requested: `tiktok export NAME`.
  Use `tiktok status NAME` for progress. Daily commands
  `preview`, `export`, and `status` can omit `NAME` inside the project.
  The old `tiktok NAME export` and existing stage commands remain compatible tools.
- Use `tiktok render PROJECT` for the unsubtitled review master before final-timeline
  captions; it does not create a final export.
- New workflow types are `recording` (unchanged default), `kinetic-typography`,
  and `kdenlive`. New projects use neutral styling by default;
  a recording retains its source geometry/FPS.
  Kinetic typography uses 1080×1920, 30fps and native editable text animation.
  Persisted `tutorial` projects remain loadable and continue native tutorial
  behavior with text/shapes/SVG, supplied narration and 1080×1920 at 30fps.
  Never automatically convert them or select `tutorial` for a new project.
- Never include generic on-screen labels in generated videos, such as
  "رسم توضيحي" or "مثال". Use genuine, subject-specific examples rather than
  generic or AI-sounding statements. Any on-screen text must convey actual video content.
- Kinetic Typography is explicitly text-led: animated words and phrases drive
  the storytelling, synchronized to voiceover; graphics support the text.
  Use supplied voiceover, a corrected transcript, and real word/phrase timing
  checked against that recording before authoring; never fabricate timing.
- Use `tiktok` for preparation, transcription, editing, motion, captions,
  inspection and exports. `tiktok advanced` exposes retained specialist tools.
- Sound effects come only from `assets/audio/sfx/`.
  Check actual files and `catalog.json`; audition local choices
  and respect the user's selection. Do not browse, download or generate external
  SFX. If a sound or catalog entry is missing, ask the user rather than restoring
  retired sounds or substituting a rejected effect. See `docs/SOUND_EFFECTS.md`.
- Preserve source media, existing EDLs, latest saved HTML, corrected captions,
  and previous exports. Never regenerate over saved creative work.
- Make cuts before motion authoring. If media changes afterward, reconcile the
  composition explicitly; do not silently reuse timing or old production evidence.
- Generate/burn captions against the final timeline. Burn corrected SRT with
  `tiktok subtitles PROJECT --srt FILE`; no retranscription is needed.
  New projects reuse `output/edit/captions.srt`; after a timeline change, reconcile it
  and pass it explicitly. Failed burns do not rebind old captions to a new timeline.
- Local Whisper handles transcription. The editing chat handles editorial
  decisions and scene authoring. Do not claim these are deterministic automation.
- Audition processed narration, including cuts and representative sections,
  before claiming the audio is clean or improved; report if playback was not checked.
- For future recordings and standalone narration, use the audio cleanup
  approved on `googlemapsmcp`: the existing gate, 75 Hz high-pass filter,
  adaptive noise reduction, and a −12 LUFS target. Before transcription, run
  `tiktok audio PROJECT` after strategy approval. Default to cleanup plus silence
  cuts for both input types. Honor explicit saved `preserve`, `clean` or
  `cut-silence` unless the user overrides it. Keep linked footage in sync
  when applying the approved audio choice in Kdenlive.
  Preserve the original and reuse valid processed audio.
- Use the neutral motion starter and system sans-serif subtitle font unless the
  user requests another style. Confirm the installed font supports the language
  and check its appearance in rendered playback.
- For new TikTok edits, keep logos, captions, and key footage clear of the
  native search bar, right-side controls, and post text. Use the fixed bounds
  and preview-only overlay in [the TikTok safe-zone guide](docs/EDITING.md#tiktok-safe-zone).
- Kinetic typography and legacy tutorials require a short narrated pilot and
  actual human playback approval before full production. Preserve
  existing quality/provenance/cost checks; do not fabricate approvals or timing.
  Opening the editor or returning to the menu is not approval.
- No replacement voice, paid generation, publishing, new music, or extra
  services unless requested.
- Python uses UV; JavaScript uses Bun. HyperFrames remains pinned to 0.8.35.
- Keep recovery archives and imported historical records as preservation
  references. Old repository paths are provenance, not runtime dependencies.
- Tests use synthetic media. Run `uv run python tools/check.py`,
  `bun run test:wizard`, `bun run test:recording`, and
  `uv run python tools/smoke_render.py`. Ask about staging for future major changes.
