#!/usr/bin/env python3
"""Import a local word-level transcript into video-use's transcript cache."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path


def media_duration(video: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(result.stdout.strip())


def normalize_whisper(data: dict, source_name: str, timestamp_offset_ms: int = 0) -> dict:
    segments = []
    for segment in data["transcription"]:
        words = []
        current = None
        for token in segment["tokens"]:
            raw = re.sub(r"\[_[A-Z]+(?:_\d+)?_?\]", "", token["text"])
            starts_word = bool(re.match(r"\s", raw))
            value = raw.strip()
            if not value:
                continue

            if starts_word or current is None:
                current = {
                    "word": value,
                    "start": token["timestamps"]["from"],
                    "end": token["timestamps"]["to"],
                    "start_ms": token["offsets"]["from"],
                    "end_ms": token["offsets"]["to"],
                }
                words.append(current)
            else:
                current["word"] += value
                current["end"] = token["timestamps"]["to"]
                current["end_ms"] = token["offsets"]["to"]

        segments.append(
            {
                "text": segment["text"],
                "start": segment["timestamps"]["from"],
                "end": segment["timestamps"]["to"],
                "start_ms": segment["offsets"]["from"],
                "end_ms": segment["offsets"]["to"],
                "words": words,
            }
        )

    normalized = {
        "language": data["result"]["language"],
        "source": source_name,
        "segments": segments,
    }
    if timestamp_offset_ms:
        normalized["timestamp_offset_ms"] = timestamp_offset_ms
    return normalized


def timestamp_offset_ms(data: dict, override: int | None = None) -> int | float:
    offset = data.get("timestamp_offset_ms", 0) if override is None else override
    if not isinstance(offset, (int, float)) or isinstance(offset, bool) or not math.isfinite(offset):
        raise ValueError("timestamp_offset_ms must be a finite number")
    return offset


def convert(data: dict, video: Path, offset_override_ms: int | None = None) -> list[dict]:
    declared_source = Path(str(data.get("source", ""))).name
    if not declared_source:
        raise ValueError("transcript has no source filename")
    if declared_source != video.name:
        raise ValueError(
            f"transcript source {declared_source!r} does not match video {video.name!r}"
        )

    offset_ms = timestamp_offset_ms(data, offset_override_ms)
    words: list[dict] = []
    previous_start = -1
    for segment_index, segment in enumerate(data.get("segments", [])):
        for word_index, item in enumerate(segment.get("words", [])):
            text = str(item.get("word", "")).strip()
            start_ms = item.get("start_ms")
            end_ms = item.get("end_ms")
            where = f"segment {segment_index}, word {word_index}"
            if not text or not isinstance(start_ms, (int, float)) or not isinstance(end_ms, (int, float)):
                raise ValueError(f"{where} is missing word/start_ms/end_ms")
            start_ms += offset_ms
            end_ms += offset_ms
            if start_ms < 0 or end_ms < 0:
                raise ValueError(f"{where} has a negative timestamp after offset")
            if start_ms < previous_start:
                raise ValueError(f"{where} starts before the previous word")
            if end_ms < start_ms:
                raise ValueError(f"{where} has a negative duration: {text!r}")
            words.append(
                {
                    "type": "word",
                    "text": text,
                    "start": round(start_ms / 1000, 3),
                    "end": round(end_ms / 1000, 3),
                }
            )
            previous_start = start_ms

    if not words:
        raise ValueError("transcript contains no words")
    duration = media_duration(video)
    if words[-1]["end"] > duration + 0.2:
        raise ValueError(
            f"last word ends at {words[-1]['end']:.3f}s, beyond video duration {duration:.3f}s"
        )
    return words


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Convert a local word-level transcript into video-use's cached schema"
    )
    parser.add_argument("video", type=Path, help="Exact source video named by the transcript")
    parser.add_argument("transcript", type=Path, help="Local segments/words JSON")
    parser.add_argument(
        "--edit-dir",
        type=Path,
        help="Output directory (default: owning project/output, or <video_parent>/output)",
    )
    parser.add_argument(
        "--whisper-json-output",
        type=Path,
        help="Normalize raw whisper-cli JSON to this path before importing",
    )
    parser.add_argument(
        "--timestamp-offset-ms",
        type=int,
        help="Shift every imported word onto the source timeline",
    )
    args = parser.parse_args()

    video = args.video.resolve()
    transcript = args.transcript.resolve()
    if not video.is_file():
        sys.exit(f"video not found: {video}")
    if not transcript.is_file():
        sys.exit(f"transcript not found: {transcript}")
    from fayaaeditor.projects.store import work_dir
    destination = work_dir(video.parent)
    edit_dir = (args.edit_dir or destination).resolve()
    if (destination.parent / "project.json").is_file():
        for target in (edit_dir, args.whisper_json_output):
            if target is not None and not target.resolve().is_relative_to(destination):
                parser.error(f"managed project outputs must be under {destination}")

    normalized = None
    try:
        raw = transcript.read_bytes()
        data = json.loads(raw)
        if args.whisper_json_output:
            normalized = args.whisper_json_output.resolve()
            data = normalize_whisper(data, video.name, args.timestamp_offset_ms or 0)
            raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
        offset_ms = timestamp_offset_ms(data, args.timestamp_offset_ms)
        words = convert(data, video, args.timestamp_offset_ms)
    except (json.JSONDecodeError, KeyError, TypeError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"invalid transcript: {exc}")

    if normalized:
        normalized.write_bytes(raw)
        print(f"normalized transcript -> {normalized}")

    output = edit_dir / "transcripts" / f"{video.stem}.json"
    local_import = {
        "source_name": video.name,
        "source_size": video.stat().st_size,
        "source_mtime_ns": video.stat().st_mtime_ns,
        "transcript_sha256": hashlib.sha256(raw).hexdigest(),
    }
    if offset_ms:
        local_import["timestamp_offset_ms"] = offset_ms
    payload = {
        "language_code": data.get("language"),
        "words": words,
        "local_import": local_import,
    }

    if output.exists():
        try:
            existing = json.loads(output.read_text())
        except json.JSONDecodeError:
            sys.exit(f"refusing to replace invalid existing cache: {output}")
        if existing.get("local_import") == payload["local_import"]:
            print(f"cached: {output}")
            return
        sys.exit(f"refusing to replace existing transcript cache: {output}")

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"imported {len(words)} words -> {output}")


if __name__ == "__main__":
    main()
