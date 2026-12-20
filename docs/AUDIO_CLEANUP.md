# Reduce steady room noise without changing timing

Use this pass when a review has a steady fan or air-conditioner sound under
the narration and needs only a small loudness boost. Start from the original
mix before any cleanup. If the subtitles are already burned in, copy the video
stream so the captions and frame timing stay intact.

## Settings approved on NewPage

- **High-pass filter:** 75 Hz to reduce low rumble.
- **FFT noise reduction:** 10 dB, with a −48 dB initial noise floor and gain
  smoothing set to 8. Capture a short noise profile from a quiet section and
  keep tracking off so the filter doesn't adapt to the narration.
- **Gain:** +1.5 dB. No gate, loudness normalization, or silence cuts.

```sh
ffmpeg -n -i review-subtitled.mp4 \
  -map 0:v:0 -map 0:a:0 -c:v copy \
  -af 'highpass=f=75,asendcmd=c=1.9\ afftdn\ sn\ start,asendcmd=c=2.23\ afftdn\ sn\ stop,afftdn=nr=10:nf=-48:tn=0:gs=8,volume=1.5dB' \
  -c:a aac -b:a 256k -movflags +faststart review-subtitled-reduced-hum.mp4
```

The `1.9` and `2.23` timestamps are specific to NewPage. On another video,
choose a pause with audible room tone and no speech, sound effects, music,
or inserted silence. If the only clean sample is later in the recording,
check that the opening also sounds right: the filter applies its sampled
profile only after the capture ends.

Listen to the original and the processed copy across pauses, quiet speech, and
sound-effect cues. On NewPage, integrated loudness went from −24.5 to
−23.6 LUFS, true peak was −6.6 dBTP, and the background level fell by about 8 dB
in two measured speech pauses. These are reference measurements, not targets.
