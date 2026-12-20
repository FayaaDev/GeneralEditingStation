"""Local, supplied-media shot plans. No generation, downloads, or rendering."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from fayaaeditor.timing.schema import validate as validate_word_timing


class FacelessError(ValueError):
    """Invalid supplied media, plan, or unavailable local tooling."""


def _number(value, label, minimum=0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FacelessError(f"{label} must be a finite number")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or value < minimum:
        raise FacelessError(f"Invalid {label}")
    return value


def _file(path):
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_file():
        raise FacelessError(f"Expected a regular file without symlinks: {path}")
    return path


def _inside(project, src):
    if not isinstance(src, str) or not src or "\\" in src:
        raise FacelessError("Invalid project asset path")
    relative = Path(src)
    if relative.is_absolute() or ".." in relative.parts:
        raise FacelessError("Asset path escapes project")
    return _file(Path(project) / relative)


def sha256(path):
    digest = hashlib.sha256()
    with _file(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run(args):
    try:
        result = subprocess.run(args, check=True, capture_output=True, text=True,
                                timeout=300)
        return result.stdout + result.stderr if "--help" in args else result.stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise FacelessError(f"Local tool failed: {args[0]} ({exc})") from exc


def _json(text):
    try:
        return json.loads(text)
    except (ValueError, TypeError) as exc:
        raise FacelessError("Invalid JSON") from exc


def inspect_audio(path):
    data = _json(_run(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                       "-of", "json", str(_file(path))]))
    if not isinstance(data, dict) or not isinstance(data.get("streams"), list):
        raise FacelessError("Invalid audio probe result")
    if not any(isinstance(s, dict) and s.get("codec_type") == "audio" for s in data["streams"]):
        raise FacelessError("Narration must contain an audio stream")
    try:
        duration = float(data["format"]["duration"])
    except (KeyError, ValueError, TypeError) as exc:
        raise FacelessError("Cannot measure narration duration") from exc
    if _number(duration, "audio duration") <= 0:
        raise FacelessError("Narration is empty")
    return duration


def inspect_image(path):
    path = _file(path)
    if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
        raise FacelessError("Images must be JPG, PNG, or WebP")
    data = _json(_run(["ffprobe", "-v", "error", "-count_frames", "-show_streams",
                       "-of", "json", str(path)]))
    if not isinstance(data, dict) or not isinstance(data.get("streams"), list):
        raise FacelessError("Invalid image probe result")
    streams = data.get("streams", [])
    if len(streams) != 1 or not isinstance(streams[0], dict) or streams[0].get("codec_name") not in ("mjpeg", "png", "webp"):
        raise FacelessError("Unsupported image content")
    stream = streams[0]
    try:
        width, height = int(stream["width"]), int(stream["height"])
        frames = int(stream.get("nb_read_frames", 1))
    except (KeyError, ValueError, TypeError) as exc:
        raise FacelessError("Cannot inspect image") from exc
    if min(width, height) <= 0 or frames != 1:
        raise FacelessError("Images must be non-animated and have positive dimensions")
    # FFprobe versions differ in APNG/WebP animation support; inspect container flags too.
    content = path.read_bytes()
    if (content.startswith(b"\x89PNG") and b"acTL" in content) or (
        content.startswith(b"RIFF") and b"ANIM" in content
    ):
        raise FacelessError("Animated images are not supported")
    return width, height


def _segments(data, duration):
    if not isinstance(data, dict) or not isinstance(data.get("segments"), list):
        raise FacelessError("Transcript needs segments")
    result = []
    previous = 0
    for segment in data["segments"]:
        if not isinstance(segment, dict):
            raise FacelessError("Invalid transcript segment")
        start = _number(segment.get("start_s"), "segment start")
        end = _number(segment.get("end_s"), "segment end")
        text = segment.get("text")
        if start < previous or end <= start or end > duration + 0.001:
            raise FacelessError("Transcript timing is overlapping or outside narration")
        if not isinstance(text, str) or not text.strip():
            raise FacelessError("Transcript segment text is empty")
        result.append({"start_s": start, "end_s": end, "text": text.strip()})
        previous = end
    if not result:
        raise FacelessError("Transcript has no timed segments")
    return result


def normalize_transcript(path, duration):
    path = _file(path)
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".srt":
        segments = []
        def seconds(stamp):
            h, m, s, ms = map(int, re.split(r"[:,.]", stamp))
            if m >= 60 or s >= 60:
                raise FacelessError("Invalid SRT timestamp")
            return h * 3600 + m * 60 + s + ms / 1000
        for block in re.split(r"\n\s*\n", text.strip()):
            lines = block.splitlines()
            if lines and lines[0].strip().isdigit():
                lines.pop(0)
            match = re.fullmatch(r"(\d{2}:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,.]\d{3})", lines[0] if lines else "")
            if not match:
                raise FacelessError("Invalid SRT timing")
            segments.append({"start_s": seconds(match[1]), "end_s": seconds(match[2]),
                             "text": " ".join(lines[1:])})
        data = {"segments": segments}
    elif path.suffix.lower() == ".json":
        data = _json(text)
        if isinstance(data, dict) and "words" in data:
            try:
                _number(data.get("audio_duration_ms"), "transcript audio duration")
                canonical = validate_word_timing(data)
            except (ValueError, OverflowError) as exc:
                raise FacelessError(f"Invalid canonical word timing: {exc}") from exc
            data = {"timing_level": "word", "segments": [
                {"start_s": word["start_ms"] / 1000, "end_s": word["end_ms"] / 1000,
                 "text": word["word"]} for word in canonical["words"]]}
        elif isinstance(data, dict) and "transcription" in data:
            try:
                data = {"segments": [{"start_s": _number(row["offsets"]["from"], "whisper start") / 1000,
                                      "end_s": _number(row["offsets"]["to"], "whisper end") / 1000,
                                      "text": row["text"]} for row in data["transcription"]]}
            except (KeyError, TypeError) as exc:
                raise FacelessError("Invalid whisper.cpp transcript") from exc
    else:
        raise FacelessError("Supply timed SRT or JSON, not unaligned text")
    level = data.get("timing_level", "segment") if isinstance(data, dict) else "segment"
    if level not in ("segment", "word"):
        raise FacelessError("Invalid transcript timing level")
    return {"segments": _segments(data, duration), "source": str(path), "timing_level": level}


def _write_json(path, value):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".faceless-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def authoring_destination(project):
    """Route new managed drafts to output without relocating saved compositions."""
    project = Path(project).absolute()
    from fayaaeditor.projects.store import output_dir, work_dir
    destination = work_dir(project.parent)
    if ((destination.parent / "project.json").is_file()
            and not project.is_relative_to(destination)
            and not project.is_relative_to(output_dir(project.parent))
            and not project.exists() and not project.is_symlink()):
        return destination / project.name
    return project


def initialize(project, audio, images, format="portrait", transcript=None):
    project = authoring_destination(project)
    if project.exists() or project.is_symlink():
        raise FacelessError("Project already exists; choose a new directory")
    if any(p.is_symlink() for p in project.parents):
        raise FacelessError("Project parents cannot be symlinks")
    if format not in ("portrait", "landscape"):
        raise FacelessError("Format must be portrait or landscape")
    audio = _file(audio)
    duration = inspect_audio(audio)
    pictures = []
    seen = set()
    for image in images:
        image = _file(image)
        width, height = inspect_image(image)
        digest = sha256(image)
        if digest in seen:
            continue
        seen.add(digest)
        pictures.append((image, width, height, digest))
    if not pictures:
        raise FacelessError("Supply at least one unique image")
    normalized = normalize_transcript(transcript, duration) if transcript is not None else None
    plan = {"schema_version": 1, "format": format, "fps": 30,
            "duration_s": math.ceil(duration * 30) / 30,
            "audio": {"src": "assets/audio/voice" + audio.suffix.lower(),
                      "sha256": sha256(audio), "original_path": str(audio), "duration_s": duration},
            "images": [], "transcript": None, "shots": []}
    project.mkdir(parents=True, exist_ok=False)
    (project / "assets/audio").mkdir(parents=True)
    (project / "assets/images").mkdir(parents=True)
    shutil.copyfile(audio, project / plan["audio"]["src"])
    for index, (image, width, height, digest) in enumerate(pictures, 1):
        ident = f"image-{index:03d}"
        src = f"assets/images/{ident}{image.suffix.lower()}"
        shutil.copyfile(image, project / src)
        plan["images"].append({"id": ident, "src": src, "sha256": digest,
                               "width": width, "height": height,
                               "description": "", "source_note": ""})
    if normalized is not None:
        _write_json(project / "transcript.json", normalized)
        plan["transcript"] = {"src": "transcript.json", "sha256": sha256(project / "transcript.json")}
    _write_json(project / "shot-plan.json", plan)
    return plan


def _asset(record, project, prefix):
    if not isinstance(record, dict) or not isinstance(record.get("src"), str):
        raise FacelessError("Invalid media record")
    if not record["src"].startswith(prefix):
        raise FacelessError(f"Asset must be under {prefix}")
    path = _inside(project, record["src"])
    if sha256(path) != record.get("sha256"):
        raise FacelessError(f"Media hash mismatch: {record['src']}")
    return path


def _ident(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", value):
        raise FacelessError("IDs must be safe, nonempty identifiers")
    return value


def validate_plan(plan, project, require_shots=True):
    if not isinstance(plan, dict):
        raise FacelessError("Plan must be an object")
    if type(plan.get("schema_version")) is not int or plan["schema_version"] != 1:
        raise FacelessError("Unsupported schema version")
    if plan.get("format") not in ("portrait", "landscape") or type(plan.get("fps")) is not int or plan["fps"] != 30:
        raise FacelessError("Expected portrait/landscape at 30 fps")
    duration = _number(plan.get("duration_s"), "plan duration")
    audio = plan.get("audio")
    actual = inspect_audio(_asset(audio, project, "assets/audio/"))
    if abs(_number(audio.get("duration_s"), "audio duration") - actual) > 0.001:
        raise FacelessError("Audio duration mismatch")
    if abs(duration - math.ceil(actual * 30) / 30) > 0.000001:
        raise FacelessError("Plan duration must cover narration, rounded up to a frame")
    if not isinstance(plan.get("images"), list) or not plan["images"]:
        raise FacelessError("Plan needs images")
    images = {}
    hashes = set()
    for image in plan["images"]:
        if not isinstance(image, dict):
            raise FacelessError("Invalid image")
        ident = _ident(image.get("id"))
        width, height = inspect_image(_asset(image, project, "assets/images/"))
        if ident in images or image["sha256"] in hashes:
            raise FacelessError("Duplicate image ID or content")
        if type(image.get("width")) is not int or type(image.get("height")) is not int or (image["width"], image["height"]) != (width, height):
            raise FacelessError("Image dimensions mismatch")
        if not all(isinstance(image.get(key), str) for key in ("description", "source_note")):
            raise FacelessError("Image description/source_note must be strings")
        images[ident] = image
        hashes.add(image["sha256"])
    segments = None
    if plan.get("transcript") is not None:
        path = _asset(plan["transcript"], project, "transcript.json")
        if plan["transcript"]["src"] != "transcript.json":
            raise FacelessError("Transcript must use transcript.json")
        data = _json(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("timing_level") not in ("segment", "word"):
            raise FacelessError("Invalid transcript timing level")
        segments = _segments(data, actual)
    shots = plan.get("shots")
    if not isinstance(shots, list) or (require_shots and not shots):
        raise FacelessError("Add editorial shots covering the narration")
    previous = 0
    ids = {"root", "narration", "manfath-brand", "manfath-logo", "manfath-accent"}
    warnings = []
    target_w, target_h = (1080, 1920) if plan["format"] == "portrait" else (1920, 1080)
    for shot in shots:
        if not isinstance(shot, dict) or set(shot) - {"id", "start_s", "end_s", "image_id", "speech", "purpose", "camera"}:
            raise FacelessError("Invalid shot; overlays/captions are not supported")
        ident = _ident(shot.get("id"))
        generated_ids = {ident, ident + "-image"}
        if generated_ids & ids:
            raise FacelessError("Shot ID collides with a generated DOM ID")
        ids.update(generated_ids)
        start = _number(shot.get("start_s"), "shot start")
        end = _number(shot.get("end_s"), "shot end")
        if any(abs(v * 30 - round(v * 30)) > 0.000001 for v in (start, end)):
            raise FacelessError("Shot times must fall on frame boundaries")
        if abs(start - previous) > 0.000001 or end <= start or end > duration + 0.000001:
            raise FacelessError("Shots must be contiguous without gaps/overlaps")
        previous = end
        if not isinstance(shot.get("image_id"), str) or shot["image_id"] not in images:
            raise FacelessError("Unknown shot image")
        image = images[shot["image_id"]]
        if require_shots and any(not image[key].strip() for key in ("description", "source_note")):
            raise FacelessError("Used images need a nonempty description and source_note")
        for key in ("speech", "purpose"):
            if not isinstance(shot.get(key), str) or not shot[key].strip():
                raise FacelessError(f"Shot {key} is empty")
        if shot["speech"].strip() == "[silence]":
            if segments is None or any(s["start_s"] < end and s["end_s"] > start for s in segments):
                raise FacelessError("[silence] requires a transcript with no overlapping segments")
        elif segments is not None:
            spoken = " ".join(s["text"] for s in segments if s["start_s"] < end and s["end_s"] > start)
            if " ".join(shot["speech"].split()) not in " ".join(spoken.split()):
                raise FacelessError("Shot speech does not match its timed transcript span")
        camera = shot.get("camera")
        if not isinstance(camera, dict) or set(camera) != {"from", "to"}:
            raise FacelessError("Camera needs from/to focal points")
        max_scale = 1
        for point in camera.values():
            if not isinstance(point, dict) or set(point) != {"x", "y", "scale"}:
                raise FacelessError("Camera point needs x, y, scale")
            if any(_number(point[k], f"camera {k}") > 1 for k in ("x", "y")):
                raise FacelessError("Camera focal points must be within 0..1")
            scale = _number(point["scale"], "camera scale", 1)
            if scale > 2:
                raise FacelessError("Camera scale must be within 1..2")
            max_scale = max(max_scale, scale)
        if max(target_w / image["width"], target_h / image["height"]) * max_scale > 1:
            warnings.append(f"{ident}: crop/zoom requires image upscaling")
    if shots and abs(previous - duration) > 0.000001:
        raise FacelessError("Shots do not cover the full narration")
    return warnings


def load_plan(project, require_shots=False):
    plan = _json(_inside(project, "shot-plan.json").read_text(encoding="utf-8"))
    validate_plan(plan, project, require_shots=require_shots)
    return plan


def transcribe(project, model, language="ar"):
    """Explicitly run installed whisper.cpp against a local model, never fetch one."""
    plan = load_plan(project)
    project = Path(project).absolute()
    model = _file(model)
    if not isinstance(language, str) or not re.fullmatch(r"[a-z]{2,3}|auto", language):
        raise FacelessError("Invalid transcription language")
    if plan.get("transcript") is not None or (project / "transcript.json").exists() or (project / "transcript.json").is_symlink():
        raise FacelessError("Transcript already exists; refusing to overwrite")
    help_text = _run(["whisper-cli", "--help"])
    if "--output-json-full" not in help_text:
        raise FacelessError("Installed whisper-cli must support --output-json-full")
    # Keep derivatives isolated; originals and existing project outputs are never overwritten.
    with tempfile.TemporaryDirectory(prefix="transcribe-") as temporary:
        wav = Path(temporary).resolve() / "voice-16k.wav"
        output = Path(temporary).resolve() / "whisper"
        _run(["ffmpeg", "-nostdin", "-v", "error", "-n", "-i",
              str(_inside(project, plan["audio"]["src"])), "-vn", "-ar", "16000",
              "-ac", "1", "-c:a", "pcm_s16le", str(wav)])
        _run(["whisper-cli", "-m", str(model), "-f", str(wav), "-l", language,
              "--output-json-full", "-of", str(output)])
        normalized = normalize_transcript(output.with_suffix(".json"), plan["audio"]["duration_s"])
        normalized["source"] = "local whisper-cli; model=" + str(model)
        _write_json(project / "transcript.json", normalized)
    plan["transcript"] = {"src": "transcript.json", "sha256": sha256(project / "transcript.json")}
    _write_json(project / "shot-plan.json", plan)
    return plan
