# TikTok layout for screen recordings

Compose at 1080×1920. Use the [TikTok safe-zone rules](EDITING.md#tiktok-safe-zone)
to position subtitles and key details inside **x = 72–900, y = 252–1400**.
The guide marks likely interface overlap; it is not a frame for the footage.

1. Start with the unsubtitled edit. Let the recording fill the width. Design
   the crop and framing for the content; don't shrink the whole page into the
   safe-zone rectangle or surround it with a large matte. Reframe individual
   shots if an important control or headline crosses into the interface area.
2. Burn the corrected subtitles after reframing so they retain their phone-size
   typography. Place them over the footage where they don't hide the featured
   action. For a managed Kdenlive edit, import the corrected SRT into the native
   timeline and render there. For a managed recording or motion edit, use
   `tiktok subtitles PROJECT --srt captions.srt` against the reframed review
   master. Reuse the existing SRT if the timeline hasn't changed. Carry over the
   approved audio mix.
3. Overlay the [full-frame guide](tiktok-safe-zone.svg) on a temporary preview.
   Check the opening, the busiest screen, the longest two-line caption, and the
   payoff. Also check motion that can move content into the interface area.
   Review on a phone for readability. Deliver the review without the guide.

If a revision only needs to clear the search bar, move the logo instead of
reframing the entire video. For NewPage, the original 1072×1744 composition
was retained, and the ManFath logo moved below the search area. Keep the
edit's frame rate, duration, cuts, and approved audio.
