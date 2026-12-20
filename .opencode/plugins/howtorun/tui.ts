import { Plugin } from "@opencode/plugin/tui"

export default Plugin.define({
  id: "editingstation.howtorun",
  setup(context) {
    context.keymap.layer(() => ({
      mode: "global",
      commands: [{
        id: "editingstation.howtorun",
        title: "How to run EditingStation",
        slash: { name: "howtorun" },
        run: () => context.ui.dialog.alert({
          title: "How to run EditingStation",
          message: `Setup (from the repository root): uv sync --locked && bun install --frozen-lockfile
See README.md → Setup for the macOS install commands, the local whisper.cpp model download, and adding tiktok to PATH.
Requires OpenCode V2 with a connected model, FFmpeg/ffprobe with libass and H.264/AAC, auto-editor, and whisper-cli. Set WHISPER_MODEL to the downloaded model. For motion, run bunx --bun hyperframes@0.8.35 browser ensure.

1. Run tiktok init. Enter an existing name to resume, or drop a recording, narration, or .txt/.md brief into the new project's source/ folder.
2. OpenCode inspects the input and proposes a strategy. Revise or approve it in chat. One approval covers the planned edit through captioned review, including cleanup and silence removal by default.
3. Check tiktok status NAME and play the current output/review.mp4. Use tiktok preview NAME to open the editable timeline.
4. After playback review, run tiktok export NAME explicitly. For Kdenlive, review and render in Kdenlive.

Keep pauses: tiktok settings NAME --audio clean
List projects: tiktok list
Supply recorded narration in source/; transcription runs locally.
Kinetic typography and saved tutorials need separate narrated-pilot playback approval.

See docs/WORKFLOW.md for details.`,
        }),
      }],
    }))
  },
})
