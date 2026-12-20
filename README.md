# GeneralEditingStation

> **Tester release:** Start with a short recording and your own theme.
> See [the release scope](docs/TESTER-RELEASE.md) before distributing.

One local, agent-led workspace for recording preparation, audio cleanup,
transcript editing, Arabic motion graphics, subtitles and delivery.

The project/distribution name is EditingStation; the public command remains
`tiktok` and the internal Python package remains `fayaaeditor` for compatibility.

## Start

After [setup](#setup), run `tiktok init`. The chat handles the editing stages:

1. Enter a project name. For a new project, `tiktok init` shows its `projects/NAME/source/` folder.
2. Drop in a screen recording, narration, or text file (`.txt` or `.md`). The editing chat opens automatically.
3. The OpenCode chat inspects the input and proposes a strategy before production. Ask for revisions in chat.
4. Approve the strategy in chat. That one approval covers all planned editing operations through captioned review. The same chat handles the edit without launching other agents or asking about each step.
5. Review playback and request changes in chat. Kinetic typography and saved tutorials pause for human playback approval of a narrated pilot.
   Export explicitly with `tiktok export NAME` after review. For native editing, open `tiktok preview NAME` explicitly and render from Kdenlive.

To resume, rerun `tiktok init` and enter the same name to open the chat.
In the OpenCode TUI, type `/howtorun` for the setup and editing commands.
See the [interactive editing workflow](docs/WORKFLOW.md#guided-workflow).
New motion drafts use a neutral starter. Subtitles use a system sans-serif font;
install an appropriate font for your language and verify rendered playback.
To test your own theme, put your logo, fonts, and a short theme brief in the
project's `source/` folder alongside the clip. Tell the editing chat which
assets to use, the colors and typography you want, and which parts of the
video they should affect. The chat applies the theme to the editable
composition; there is no theme importer.

### Command reference

`tiktok` prints help. Named initialization (`tiktok init NAME`) is
noninteractive, and [managed-project commands](docs/WORKFLOW.md#command-reference)
and [stage tools](docs/WORKFLOW.md#specialist-tools) remain available to the chat
and scripts.

Supply your recorded voiceover in `source/`. EditingStation transcribes locally
and does not generate voices or sound effects.

## Project layout

```text
projects/NAME/
├── source/       # original footage or narration; put input here
├── output/
│   ├── edit/     # canonical edl.json and captions.srt
│   ├── motion/   # active editable composition, including its assets
│   ├── review.mp4 # latest captioned review
│   └── final.mp4 # explicit export only
├── AGENTS.md     # project-local authoring instructions
├── project.json  # selected files and processing state
└── .tiktok/      # internal attempts, history, production artifacts and locks
```

These are the only top-level entries created for new projects. This simplified
layout applies only to schema-2 projects marked `"layout": "simple"` in `project.json`.
Numbered processing attempts, history, reports and production artifacts stay
under `.tiktok/` (stage attempts use `.tiktok/attempts/<stage>-001`), not in
user-facing `output/`. The editable composition retains
its supporting assets. Generated files appear as their stages run.
`output/review.mp4` is the latest captioned review; `output/final.mp4` is created
only by explicit export. `project.json` remains coordination state, and
`.tiktok/` is not disposable.
Existing projects keep their saved layout and routing; no real projects are
migrated. Earlier layout changes and migration records are historical references,
not instructions to move saved work.
Scratch work uses system temporary storage, except destination-local staging for
atomic writes. Shared assets and configuration are not project-generated output.

For text-led motion graphics, ask for kinetic typography in the editing chat.
Supplied voiceover, a corrected transcript, and checked word/phrase
timing drive native editable text animation; graphics support the text.
These projects use 1080×1920 at 30fps with neutral styling.
New projects select `recording` (the unchanged default), `kinetic-typography`, or `kdenlive`.
Managed [Kdenlive projects](docs/WORKFLOW.md#kdenlive) use a native `.kdenlive`
timeline, separate tracks and local editing. Open them with `tiktok preview NAME`.
Persisted `tutorial` projects remain loadable and continue their native tutorial
behavior; they are not automatically converted. Workflow changes are not allowed
after work begins.
For recording and motion, the chat reuses saved work and works through captioned
review. The managed intake uses one source file (`source/` in new projects or
`record/` in legacy projects); Kdenlive can use multiple clips. Kinetic typography and
legacy tutorials require actual human playback approval of a short narrated pilot
before full production. Stop at captioned review; export only when explicitly
requested. Do not replace the voice or add paid services or music unless requested.
Recordings and standalone narration default to cleanup **and silence removal**.
An explicit saved audio choice takes precedence unless overridden. To keep pauses
while cleaning audio, use `tiktok settings NAME --audio clean` before approval.
Changing preferences does not undo old cuts or retime already-authored work;
timeline changes require deliberate reconciliation.
For daily commands (`preview`, `export`, `status`), omit `NAME` when
running inside the project directory.

Low-level commands remain available for compatibility and internal use, including
the old project-first export form `tiktok NAME export`. Select a workflow before
processing with `tiktok settings NAME --workflow WORKFLOW`. This saves preferences
only. Resume saved tutorials through `tiktok init` with their existing workflow.
For corrected captions use `tiktok subtitles NAME --srt /path/to/corrected.srt`.
New projects reuse `output/edit/captions.srt` without retranscription. After changing the
underlying timeline, reconcile its timing and pass it explicitly with `--srt`.
For batch transcription and burning use `tiktok subtitles NAME1 NAME2`.
Stage tools are grouped under `tiktok advanced`; see [the workflow](docs/WORKFLOW.md#specialist-tools).

For requested transitions, marker strokes and per-key typing,
use the shared `assets/audio/sfx/` library:
`tiktok sfx list` and `tiktok sfx add NAME SOUND_ID --at SECONDS`.
Do not search, download or generate alternative SFX. See
[sound effects](docs/SOUND_EFFECTS.md) for local selection, catalog requirements,
yellow-marker animation and usage.
The shared library stays in place; it is not a project render or scratch directory.

## Setup

### 1. Install the tools

On macOS with [Homebrew](https://brew.sh/):

```sh
brew install uv bun ffmpeg-full auto-editor whisper-cpp anomalyco/tap/opencode-v2
export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"
```

EditingStation needs Bash and Python 3.10+ (managed by uv). FFmpeg and ffprobe
must be on `PATH`, with libass, the `libx264` encoder, and AAC support. On macOS,
keep `ffmpeg-full/bin` ahead of other FFmpeg installations in your shell startup
file. `auto-editor` removes silence in the default audio workflow. For the
guided chat, open [OpenCode V2](https://opencode.ai/docs/) and use `/connect`
to set up your own model provider.

### 2. Download a local Whisper model

Homebrew installs **whisper.cpp**, which provides `whisper-cli`. EditingStation
calls this executable; it does not use the Python `openai-whisper` package or
an API key for transcription. Download the multilingual `base` model
(about 148 MB) as a starting point:

```sh
export WHISPER_MODEL="$HOME/.cache/whisper.cpp/ggml-base.bin"
mkdir -p "$(dirname "$WHISPER_MODEL")"
curl -fL https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin \
  -o "$WHISPER_MODEL.download" && mv "$WHISPER_MODEL.download" "$WHISPER_MODEL"
```

Save the `WHISPER_MODEL` export in your shell startup file for future sessions.
You can also use `tiktok transcribe NAME --model /absolute/path/to/model.bin` or
set `whisper_model` in a repository-local `config.local.json` (ignored by Git).
Transcription runs locally after the model is downloaded.

### 3. Set up this checkout

Run from the repository root:

```sh
uv sync --locked
bun install --frozen-lockfile
mkdir -p "$HOME/.local/bin"
ln -s "$PWD/bin/tiktok" "$HOME/.local/bin/tiktok"
export PATH="$HOME/.local/bin:$PATH"
tiktok --help
```

Keep `~/.local/bin` on `PATH` so the OpenCode chat can run `tiktok` from inside a
project. If that link already exists, make sure it points to this checkout before
using it. `./bin/tiktok` also works from the repository root.

For motion preview and rendering, prepare the Chrome browser used by the pinned
HyperFrames version:

```sh
bunx --bun hyperframes@0.8.35 browser ensure
```

This finds or downloads Chrome. Motion setup and the starter templates need
internet access for HyperFrames packages and GSAP. See the
[browser trace setup](docs/engine/PRODUCTION.md) if the production checker
reports that its separate tracer is unavailable.

Optional tools: install Kdenlive for the native editing workflow. `tiktok record`
specifically needs macOS, Google Chrome with an Agent profile, WezTerm, AeroSpace,
and Automation/Accessibility permissions. It prepares windows; start capture
with your own recorder.

For a first transcription check, run `tiktok init setup-check`, put a short
clip with clear speech in `projects/setup-check/source/`, and run
`tiktok transcribe setup-check`. It prints the path to `takes_packed.md`.

See [the workflow](docs/WORKFLOW.md) and `tiktok --help`.

## Verification

```sh
uv run python tools/check.py
bun run test:wizard
bun run test:recording
uv run python tools/smoke_render.py
```

Media tests use synthetic inputs. Real speech accuracy, creative review, and
desktop window placement need their corresponding live checks.
See [the tester release notes](docs/TESTER-RELEASE.md).
