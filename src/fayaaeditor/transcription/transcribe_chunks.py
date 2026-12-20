#!/usr/bin/env python3
"""Transcribe between long pauses without shifting words into the pauses."""

import json
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from fayaaeditor.transcription.import_transcript import convert, normalize_whisper


def split_points(log: str) -> list[int]:
    pauses = [(round(float(start) * 1000), round(float(end) * 1000))
              for start, end in re.findall(
                  r"silence_start: ([0-9.]+).*?silence_end: ([0-9.]+)", log, re.S)]
    merged = []
    for start, end in pauses:
        if merged and start - merged[-1][1] < 1000:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return [(start + end) // 2 for start, end in merged if end - start >= 5000]


def main(video: Path, wav: Path, model: Path, output: Path) -> None:
    if output.exists():
        sys.exit(f"refusing to replace existing transcript: {output}")
    with wave.open(str(wav)) as audio:
        duration_ms = round(audio.getnframes() * 1000 / audio.getframerate())
    detection = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav), "-af",
         "silencedetect=noise=-35dB:d=5", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    boundaries = [0, *split_points(detection.stderr), duration_ms]
    segments = []
    language = None
    with tempfile.TemporaryDirectory(prefix="tiktok-transcribe-") as tmp:
        chunk = Path(tmp) / "chunk.wav"
        result = Path(tmp) / "chunk.json"
        for start, end in zip(boundaries, boundaries[1:]):
            print(f"transcribing {start / 1000:.3f}s–{end / 1000:.3f}s", flush=True)
            subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-y", "-ss", str(start / 1000),
                 "-to", str(end / 1000), "-i", str(wav), "-ar", "16000", "-ac", "1",
                 str(chunk)], check=True,
            )
            subprocess.run(
                ["whisper-cli", "-m", str(model), "-f", str(chunk), "-l", language or "auto",
                 "-mc", "0", "-ojf", "-of", str(result.with_suffix("")), "-np"],
                check=True,
            )
            raw = json.loads(result.read_text())
            normalized = normalize_whisper(raw, video.name)
            detected = normalized["language"]
            language = detected
            for segment in normalized["segments"]:
                for word in segment["words"]:
                    word["start_ms"] += start
                    word["end_ms"] += start
                segments.append({"words": [{"word": word["word"],
                                             "start_ms": word["start_ms"],
                                             "end_ms": word["end_ms"]}
                                            for word in segment["words"]]})
            result.unlink()

    data = {"source": video.name, "language": language, "timestamp_offset_ms": 0,
            "segments": segments}
    convert(data, video)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    try:
        main(*(Path(arg) for arg in sys.argv[1:]))
    except (ValueError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(f"invalid chunked transcript: {exc}")
