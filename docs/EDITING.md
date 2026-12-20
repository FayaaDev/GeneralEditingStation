# Recorded-video editing

TikTok Editing Strategy Prompt

Edit my TikTok video for maximum retention, clarity, and shareability. The channel teaches employees practical AI, Excel automation, productivity, and privacy-conscious AI workflows.

Editing Strategy

* Follow the [guided workflow](WORKFLOW.md#guided-workflow). Propose cuts using source timestamps. After the user approves the strategy in chat, work from the actual prepared video: cleanup and silence removal are the default, but explicit saved preferences or user instructions may change that. Transcribe from its beginning and align word timestamps to that input.
* Start immediately with the strongest hook. No greeting, intro, logo animation, or setup.
* Leave subtitle burn-in to `tiktok subtitles PROJECT` after cuts and motion are final. It uses system sans-serif, white text, and a black outline.
* Structure the video as: Hook → Proof/Payoff → Explanation → Demonstration → Result → CTA.
* Show the result early whenever possible. Give viewers a reason to keep watching before explaining the process.
* When the approved strategy includes editorial cuts, remove filler words, repetition, loading, unnecessary typing, mouse movement, and anything that does not advance the video. Otherwise preserve the prepared footage.
* Optimize for information density, not editing density. Fast pacing must never reduce comprehension.
* Use jump cuts, punch-ins, screen recordings, highlights, and pattern interrupts when they reinforce a new idea.
* For Excel/AI screen recordings, crop and zoom aggressively so the relevant content is readable on a phone.
* Add large, concise captions. Emphasize keywords and ideas rather than displaying dense transcripts.
* Keep audio hierarchy: Voice → useful SFX → background music. Voice clarity always wins.
* Use effects sparingly. Use sound effects only from `assets/audio/sfx/`. No external SFX searches, downloads or generation; ask the user if the needed local sound or catalog entry is missing.
* Create curiosity with open loops, but always deliver the promised payoff. Never use misleading clickbait.
* End with the result and one relevant CTA: save, share, follow, or comment—not all of them.
* When possible, make the ending flow naturally back into the opening to encourage a seamless loop.
* Maintain a visual style that feels clean, technical, fast, credible, and practical rather than overly cinematic or meme-heavy.

Final Quality Check

Before export, ask:

“At what moment would the viewer swipe away?”

Fix or remove that moment.

Core principle: Every second must either create curiosity, deliver information, demonstrate proof, or provide payoff.

## TikTok safe zone

- For new vertical TikTok edits, keep the full bounds of logos, burned-in
  captions, titles, and key footage inside **x = 72–900, y = 252–1400** on
  a 1080 × 1920 frame (origin at top left). Scale the bounds proportionally
  for other 9:16 sizes. Backgrounds and decorative elements may bleed.
- Keep the supplied logo inside the safe zone and preserve its aspect ratio.
  Reframe or punch in on essential
  screen content such as chat replies and spreadsheet results so it stays
  above the post caption and hashtags and left of the action buttons.
  Check the entire visible text or object, including during motion.
- Overlay [`tiktok-safe-zone.svg`](tiktok-safe-zone.svg) on the preview at full-frame
  size. Check the opening, the most crowded frame, and the payoff.
  Hide or remove the guide before rendering. The bounds are a conservative
  editing default, not a guarantee: if a real TikTok view with the intended
  post text covers more, use the tighter bounds. No posting is required.

# Editing rules

- Follow the strategy above for TikTok pacing, structure, and the final quality check. Tailor the hook, payoff, demonstrations, and CTA to this video's content; do not invent speech or claims.
- Read the exact `takes_packed.md` path supplied by the command for the narrative, then the adjacent `transcripts/<video_stem>.json` for exact word boundaries. New simple-layout transcription attempts use `.tiktok/attempts/transcribe-001`, `transcribe-002`, etc.; existing projects retain their saved routing. Inspect the footage when the spoken text alone cannot establish a good cut.
- Write the exact EDL destination supplied by the command (`output/edit/edl.json` for new projects). Use its supplied `sources` mapping to the selected prepared media; do not assume the original video is one folder above. Paths must resolve relative to the EDL. Include a nonempty ordered `ranges` array. Each range uses that source alias and numeric `start`/`end` seconds within the video, with `0 <= start < end`. Reorder ranges only when the result stays coherent.
- Check the actual input and `settings.wizard` before editing; audio may be preserved, cleaned without cuts, or silence-trimmed. Only make approved editorial cuts, without clipping necessary words or the payoff. Do not discard a fixed opening duration. Preserve continuity and comprehension over an arbitrary target duration.
- Render without subtitles or additional audio gating/normalization. `tiktok subtitles PROJECT` transcribes the finished timeline or reuses new projects' canonical `output/edit/captions.srt`. Use `tiktok subtitles PROJECT --srt FILE` for corrected captions; reconcile their timing after timeline changes. Do not set subtitles, subtitle images, or subtitle style in the EDL.
- Keep the source video unchanged. Never replace an existing EDL automatically. If no valid EDL can be created, stop rather than render a guessed edit.
- In schema-2 projects marked `"layout": "simple"`, keep numbered processing attempts under `.tiktok/attempts/` and other internal artifacts under `.tiktok/`. Public `output/` holds current `edit/`, the selected `motion/` composition and latest review/final videos. Use the exact paths selected by the commands, including hidden motion attempts when an occupied folder must be preserved. Existing projects keep their routing unchanged. Use system temporary storage for scratch work unless atomic writes require destination-local staging. Preserve `project.json` and all `.tiktok/` state. Shared assets/configuration, including `assets/audio/sfx/`, stay in place.
