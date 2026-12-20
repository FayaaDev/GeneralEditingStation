#!/usr/bin/env python3
"""Burn subtitles from whisper-cli timestamps or an existing SRT."""

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from fayaaeditor.transcription.import_transcript import media_duration
from fayaaeditor.projects.store import work_dir


TEXT_FONT = "sans-serif"
DIGIT_FONT = "sans-serif"


def timestamp(milliseconds: int, ass: bool = False) -> str:
    # ASS stores centiseconds; SRT preserves Whisper's millisecond precision.
    total = milliseconds // 10 if ass else milliseconds
    seconds, fraction = divmod(total, 100 if ass else 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if ass:
        return f"{hours}:{minutes:02d}:{seconds:02d}.{fraction:02d}"
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{fraction:03d}"


def ass_text(text: str) -> str:
    # A zero-width word joiner keeps literal backslashes from becoming ASS escapes.
    text = text.replace("\\", "\\\u2060").replace("{", r"\{").replace("}", r"\}")
    return re.sub(r"[0-9]+", lambda match: r"{\fn" + DIGIT_FONT + r"\b1}"
                  + match[0] + r"{\r}", text).replace("\n", r"\N")


def destination_video(video: Path) -> Path:
    destination = work_dir(video.parent)
    if (destination.parent / "project.json").is_file():
        if video.resolve().is_relative_to(destination):
            return video
        destination.mkdir(parents=True, exist_ok=True)
        return destination / video.name
    return video


def main(video: Path, transcript: Path, font_scale=1) -> None:
    video = video.resolve()
    destination = destination_video(video)
    rendered = destination.with_name(f"{video.stem}-subtitled.mp4")
    outputs = [destination.with_suffix(".srt"), destination.with_suffix(".ass")]
    for output in [*outputs, rendered]:
        if output.exists():
            raise ValueError(f"output already exists: {output}")
    duration_ms = round(media_duration(video) * 1000)
    data = json.loads(transcript.read_text(encoding="utf-8"))
    cues = []
    previous_end = 0
    for index, segment in enumerate(data["transcription"]):
        text = segment["text"]
        start, end = segment["offsets"]["from"], segment["offsets"]["to"]
        if (not isinstance(text, str) or not text.strip()
                or type(start) is not int or type(end) is not int
                or not previous_end <= start < end <= duration_ms + 200):
            raise ValueError(f"segment {index} has invalid text or timestamps")
        if end // 10 <= start // 10:
            raise ValueError(f"segment {index} is too short for ASS centisecond timing")
        cues.append((start, end, " ".join(text.split())))
        previous_end = end
    if not cues:
        raise ValueError("transcript contains no subtitles")

    srt = "\n\n".join(f"{index}\n{timestamp(start)} --> {timestamp(end)}\n{text}"
                        for index, (start, end, text) in enumerate(cues, 1)) + "\n"
    ass = make_ass(cues, *video_dimensions(video), font_scale=font_scale)
    for output, content in zip(outputs, (srt, ass)):
        with output.open("x", encoding="utf-8") as handle:
            handle.write(content)
        print(f"Done: {output}")
    burn(video, ass)


def video_dimensions(video: Path) -> tuple[int, int]:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height:stream_side_data=rotation", "-of", "json", str(video)],
        capture_output=True, text=True, check=True,
    )
    stream = json.loads(result.stdout)["streams"][0]
    width, height = int(stream["width"]), int(stream["height"])
    rotation = next((item["rotation"] for item in stream.get("side_data_list", [])
                     if "rotation" in item), 0)
    if abs(int(rotation)) % 180 == 90:
        width, height = height, width
    if width <= 0 or height <= 0:
        raise ValueError("video dimensions must be positive")
    return width, height


def make_ass(cues, width=1920, height=1080, font_scale=1) -> str:
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise ValueError("subtitle dimensions must be positive integers")
    if not math.isfinite(font_scale) or font_scale <= 0:
        raise ValueError("subtitle font scale must be finite and positive")
    scale = min(width, height) / 1080
    font_size, outline, margin = 67.2 * scale * font_scale, 5 * scale * font_scale, round(80 * scale)
    # Portrait captions reserve room for TikTok's post text and right action rail.
    right_margin = max(margin, round(width / 6)) if height > width else margin
    bottom = round(height * 0.28) if height > width else round(60 * height / 1080)
    # Encoding -1 lets libass resolve bidi across Arabic/digit font switches.
    ass = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{TEXT_FONT},{font_size:g},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,{outline:g},0,2,{margin},{right_margin},{bottom},-1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ass += "".join(f"Dialogue: 0,{timestamp(start, True)},{timestamp(end, True)},Default,,0,0,0,,{ass_text(text)}\n"
                   for start, end, text in cues)
    return ass


def burn(video: Path, ass: str) -> None:
    destination = destination_video(video)
    rendered = destination.with_name(f"{video.stem}-subtitled.mp4")
    if rendered.exists():
        raise ValueError(f"output already exists: {rendered}")
    # Fixed relative filter paths also handle quotes/colons in source filenames.
    with tempfile.TemporaryDirectory(prefix=".subtitle-", dir=rendered.parent) as directory:
        staging = Path(directory)
        (staging / "subtitles.ass").write_text(ass, encoding="utf-8")
        subprocess.run([
            "ffmpeg", "-hide_banner", "-nostdin", "-n", "-i", str(video),
            "-map", "0:v:0", "-map", "0:a?",
            "-vf", "ass=filename=subtitles.ass",
            "-c:v", "libx264", "-crf", "18", "-preset", "medium",
            "-c:a", "copy", "-movflags", "+faststart", str(staging / "final.mp4"),
        ], cwd=staging, check=True)
        os.link(staging / "final.mp4", rendered)
    print(f"Done: {rendered}")


def burn_srt(video: Path, font_scale=1) -> None:
    video = video.resolve()
    destination = destination_video(video)
    rendered = destination.with_name(f"{video.stem}-subtitled.mp4")
    if rendered.exists():
        raise ValueError(f"output already exists: {rendered}")
    srt = video.with_suffix(".srt")
    if not srt.exists():
        srt = destination.with_suffix(".srt")
    cues = read_srt(srt, round(media_duration(video) * 1000))
    burn(video, make_ass(cues, *video_dimensions(video), font_scale=font_scale))


def read_srt(srt: Path, duration_ms: int) -> list[tuple[int, int, str]]:
    cues = []
    previous_end = 0
    content = srt.read_text(encoding="utf-8-sig").strip("\n")
    for block in re.split(r"\n(?:[ \t]*\n)+", content):
        lines = block.split("\n")
        if len(lines) < 2 or not lines[0].strip().isdigit():
            raise ValueError("invalid SRT cue number or missing timing")
        index = lines[0].strip()
        text = "\n".join(lines[2:])
        if not text.strip():
            print(f"Skipping empty SRT cue {index}", file=sys.stderr)
            continue
        timing = re.fullmatch(
            r"(\d{2,}):([0-5]\d):([0-5]\d),(\d{3}) --> "
            r"(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})", lines[1].strip())
        if not timing:
            raise ValueError(f"SRT cue {index} has invalid timestamps")
        h, m, s, ms, eh, em, es, ems = map(int, timing.groups())
        start = ((h * 60 + m) * 60 + s) * 1000 + ms
        end = ((eh * 60 + em) * 60 + es) * 1000 + ems
        if not previous_end <= start < end <= duration_ms + 200:
            raise ValueError(f"SRT cue {index} has invalid timestamps")
        if end // 10 <= start // 10:
            raise ValueError(f"SRT cue {index} is too short for ASS centisecond timing")
        cues.append((start, end, text))
        previous_end = end
    if not cues:
        raise ValueError("SRT contains no subtitles")
    return cues


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--srt", action="store_true")
    parser.add_argument("--font-scale", type=float, default=1)
    parser.add_argument("video", type=Path)
    parser.add_argument("transcript", type=Path, nargs="?")
    args = parser.parse_args()
    try:
        if args.srt:
            burn_srt(args.video, args.font_scale)
        else:
            if args.transcript is None:
                parser.error("transcript is required unless --srt is used")
            main(args.video, args.transcript, args.font_scale)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"invalid subtitles: {exc}")
