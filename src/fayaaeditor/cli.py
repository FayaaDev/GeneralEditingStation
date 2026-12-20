"""The tiktok command: one project from recording preparation to delivery."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from fractions import Fraction
import html
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from fayaaeditor.projects import store

ROOT = store.ROOT
KDENLIVE_APP = "/Applications/kdenlive.app"


def run(*args, cwd=None):
    subprocess.run([str(arg) for arg in args], cwd=cwd, check=True)


def module(name, *args):
    run(sys.executable, "-m", f"fayaaeditor.{name}", *args)


def probe(path):
    result = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                             "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def model_path(value):
    config = ROOT / "config.local.json"
    local = json.loads(config.read_text()) if config.is_file() else {}
    value = value or os.environ.get("WHISPER_MODEL") or local.get("whisper_model")
    if not value or not Path(value).expanduser().is_file():
        raise ValueError("Set WHISPER_MODEL or pass --model with your local Whisper model file")
    return Path(value).expanduser().resolve()


@contextmanager
def stage(project, name, inputs, dependency=None):
    with store.locked(project):
        data = store.load(project)
        directory = store.begin(project, data, name, inputs, [dependency] if dependency else [])
        try:
            yield data, directory
        except (Exception, KeyboardInterrupt) as error:
            store.fail(project, data, name, str(error))
            raise


def media_for(args, before):
    project = store.resolve(args.project)
    media, dependency = store.selected_media(project, store.load(project), before)
    return project, media, dependency


def audio(args):
    if getattr(args, "repair_filter", None) is not None:
        return repair_audio(args)
    if getattr(args, "repair_from", None) is not None:
        raise ValueError("--repair-from requires --repair-filter")
    project, media, dependency = media_for(args, "audio")
    cut_silence = getattr(args, "cut_silence", None)
    if cut_silence is None:
        preference = store.load(project)["settings"].get("wizard", {}).get("audio")
        if preference == "preserve" and args.lufs is None:
            print(media)
            return
        cut_silence = preference in (None, "cut-silence")
    smooth = getattr(args, "smooth", "0")
    target = args.lufs if args.lufs is not None else store.load(project)["settings"]["loudness_lufs"]
    if not math.isfinite(target) or not -70 <= target <= -5:
        raise ValueError("LUFS target must be between -70 and -5")
    metadata = probe(media)
    has_video = any(stream["codec_type"] == "video" for stream in metadata["streams"])
    with stage(project, "audio", [media], dependency) as (data, directory):
        gate = "agate=threshold=0.007943282347:ratio=10:range=0.02:attack=5:release=120:detection=rms"
        measured = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(media),
            "-map", "0:a:0", "-af", f"{gate},loudnorm=I={target}:TP=-1:LRA=11:print_format=json",
            "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
        values, _ = json.JSONDecoder().raw_decode(measured[measured.rfind("{"):])
        keys = zip(("measured_I", "measured_TP", "measured_LRA", "measured_thresh", "offset"),
                   ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset"))
        normalizer = f"loudnorm=I={target}:TP=-1:LRA=11:" + ":".join(
            f"{out}={values[key]}" for out, key in keys) + ":linear=true"
        output = directory / ("clean.mp4" if has_video else "clean.m4a")
        run("ffmpeg", "-v", "error", "-nostdin", "-n", "-i", media, "-map", "0:v:0?", "-map", "0:a:0",
            "-c:v", "copy", "-af", f"{gate},{normalizer},highpass=f=75,afftdn=nr=12:nf=-35:tn=1",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", output)
        if cut_silence:
            cut = directory / ("tight.mp4" if has_video else "tight.m4a")
            run("auto-editor", output, "--edit", args.threshold, "--margin", args.margin,
                "--smooth", smooth, "--no-open", "--output", cut)
            output = cut
        data["stages"]["audio"]["settings"] = {"lufs": target, "cut_silence": cut_silence,
                                               "threshold": args.threshold, "margin": args.margin,
                                               "smooth": smooth}
        store.finish(project, data, "audio", [output], output)
        print(output)
        return output


def audio_timeline(media):
    streams = probe(media)["streams"]
    audio = [stream for stream in streams if stream["codec_type"] == "audio"]
    if len(audio) != 1 or any(stream["codec_type"] == "video" for stream in streams):
        raise ValueError("Audio repair requires audio-only media with exactly one audio stream")
    stream = audio[0]
    rate, channels = int(stream["sample_rate"]), int(stream["channels"])
    samples = round(Fraction(stream["duration_ts"]) * Fraction(stream["time_base"]) * rate)
    if rate <= 0 or channels <= 0 or samples <= 0:
        raise ValueError("Audio repair requires a positive sample rate, channel count and stream duration")
    return rate, channels, samples


def decoded_samples(media, channels):
    # Count actual decoded samples without buffering an entire narration in memory.
    with tempfile.TemporaryFile() as decoded:
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(media), "-map", "0:a:0",
                        "-c:a", "pcm_s32le", "-f", "s32le", "-"], stdout=decoded, check=True)
        size = decoded.tell()
    if size % (channels * 4):
        raise ValueError("Decoded audio contains a partial sample")
    return size // (channels * 4)


def repair_audio(args):
    if not args.repair_filter.strip():
        raise ValueError("Audio repair filter must not be empty")
    repair_from = getattr(args, "repair_from", None)
    project = store.resolve(args.project)
    with store.locked(project):
        data = store.load(project)
        if not store.stage_valid(project, data, "audio"):
            raise ValueError("Audio repair requires an existing valid current audio stage; no source fallback")
        if "edit" in data["stages"]:
            raise ValueError("Audio repair cannot replace audio beneath an existing managed edit stage")
        previous = data["stages"]["audio"]
        reference = store.local(project, previous["media"])
        rate, channels, samples = audio_timeline(reference)
        media = reference
        if repair_from is not None:
            candidate = Path(repair_from).expanduser()
            media = store.local(project, str(candidate))
            if not media.is_file():
                raise ValueError("--repair-from must be a regular file inside the project")
            other_rate, other_channels, other_samples = audio_timeline(media)
            if (other_rate, other_channels) != (rate, channels) or abs(other_samples - samples) > 1:
                raise ValueError("--repair-from must match the current audio sample rate, channels and timeline")
        count = decoded_samples(media, channels)
        if count < samples - 1 or (media != reference and abs(count - samples) > 1):
            raise ValueError("Repair input decoded sample count must match the current audio timeline")
        filters = args.repair_filter
        # AAC may decode trailing encoder padding beyond its declared playback endpoint.
        if count > samples + 1:
            filters = f"atrim=end_sample={samples},{filters}"
        inputs = list(dict.fromkeys([reference, media]))
        settings = {"repair_filter": args.repair_filter,
                    "previous_attempt": previous["attempt"],
                    "previous_settings": previous.get("settings", {}),
                    "timeline_samples": samples, "sample_rate": rate}
        if repair_from is not None:
            settings["repair_from"] = str(media.relative_to(project))
        directory = store.begin(project, data, "audio", inputs, persist=False)
        data["stages"]["audio"]["settings"] = settings
        store.save(project / "project.json", data)
        try:
            output = directory / "repaired.wav"
            run("ffmpeg", "-v", "error", "-nostdin", "-n", "-i", media, "-map", "0:a:0",
                "-af", filters, "-c:a", "pcm_s24le", "-ar", str(rate), output)
            output_rate, output_channels, output_samples = audio_timeline(output)
            if ((output_rate, output_channels) != (rate, channels)
                    or abs(output_samples - samples) > 1
                    or abs(decoded_samples(output, channels) - samples) > 1):
                raise ValueError("Repair filter changed the audio timeline or format; output has not been accepted")
            store.finish(project, data, "audio", [output], output)
        except (Exception, KeyboardInterrupt) as error:
            store.fail(project, data, "audio", str(error))
            raise
        print(output)
        print("Saved compositions still reference the old audio. Reconcile their media explicitly, then run "
              f"tiktok motion {project.name} --rebind before rendering.", file=sys.stderr)


def transcribe(args):
    project = store.resolve(args.project)
    with store.locked(project):
        data = store.load(project)
        if not data.get("selected_source"):
            intake = store.intake_dir(project, data)
            files = sorted(path for path in intake.glob("*")
                           if path.is_file() and path.suffix.lower() in store.MEDIA)
            audio = [path for path in files if path.suffix.lower() in
                     {".wav", ".mp3", ".m4a", ".aac", ".flac"}]
            candidates = audio or files
            if not candidates:
                raise ValueError(f"Place audio or video to transcribe in {intake} first")
            if len(candidates) > 1:
                raise ValueError(f"Multiple {'audio' if audio else 'media'} files in {intake.name}/; "
                                 "leave only the file you want to transcribe there: "
                                 + ", ".join(path.name for path in candidates))
            store.adopt_source(project, candidates[0], data)
            store.save(project / "project.json", data)
    project, media, dependency = media_for(args, "render")
    imported = Path(args.transcript).expanduser().resolve() if args.transcript else None
    model = None if imported else model_path(args.model)
    with stage(project, "transcribe", [media], dependency) as (data, directory):
        transcript = directory / "words.json"
        if imported:
            shutil.copyfile(imported, transcript)
        else:
            with tempfile.TemporaryDirectory(prefix="tiktok-transcribe-") as scratch:
                wav = Path(scratch) / "speech.wav"
                run("ffmpeg", "-v", "error", "-nostdin", "-n", "-i", media, "-vn", "-ar", "16000", "-ac", "1", wav)
                module("transcription.transcribe_chunks", media, wav, model, transcript)
        raw = json.loads(transcript.read_text())
        if raw.get("source") != media.name:
            raise ValueError("Transcript source must exactly match the selected media filename")
        previous_end = 0
        for segment in raw.get("segments", []):
            for word in segment.get("words", []):
                start, end, text = word.get("start_ms"), word.get("end_ms"), word.get("word")
                if (not isinstance(text, str) or not text.strip()
                        or type(start) not in (int, float) or type(end) not in (int, float)
                        or not math.isfinite(start) or not math.isfinite(end)
                        or not 0 <= previous_end <= start <= end):
                    raise ValueError("Word transcript contains invalid text or unordered/nonfinite timing")
                previous_end = end
        module("transcription.import_transcript", media, transcript, "--edit-dir", directory)
        module("transcription.pack_transcripts", "--edit-dir", directory)
        outputs = [transcript, directory / "transcripts" / f"{media.stem}.json", directory / "takes_packed.md"]
        data["stages"]["transcribe"]["media"] = str(media.relative_to(project))
        store.finish(project, data, "transcribe", outputs)
        print(outputs[-1])
        return outputs[-1]


def validate_edl(edl, media, value=None):
    value = json.loads(edl.read_text()) if value is None else value
    if not isinstance(value.get("sources"), dict) or len(value["sources"]) != 1:
        raise ValueError("Managed edits require exactly one source; use the advanced render command for multi-source EDLs")
    alias, filename = next(iter(value["sources"].items()))
    if (edl.parent / filename).resolve() != media.resolve():
        raise ValueError("EDL source must reference the current media")
    duration = float(probe(media)["format"]["duration"])
    ranges = value.get("ranges")
    if not isinstance(ranges, list) or not ranges:
        raise ValueError("EDL requires nonempty ranges")
    for item in ranges:
        start, end = item.get("start"), item.get("end")
        if (item.get("source") != alias or type(start) not in (int, float) or type(end) not in (int, float)
                or not math.isfinite(start) or not math.isfinite(end) or not 0 <= start < end <= duration):
            raise ValueError("EDL contains an invalid source or time range")
    return value


def edit(args):
    project, media, dependency = media_for(args, "edit")
    data = store.load(project)
    edl = store.saved_edit(project, data, "edl.json")
    if args.edl:
        supplied = Path(args.edl).expanduser().resolve()
        if edl.exists() and supplied != edl:
            raise ValueError(f"An EDL already exists; edit it directly: {edl}")
        if supplied != edl:
            value = json.loads(supplied.read_text())
            value["sources"] = {key: os.path.relpath((supplied.parent / path).resolve(), edl.parent)
                                for key, path in value["sources"].items()}
            validate_edl(edl, media, value)
            edl.parent.mkdir(parents=True, exist_ok=True)
            with edl.open("x") as handle:
                json.dump(value, handle, ensure_ascii=False, indent=2)
    if not edl.is_file():
        raise ValueError(f"Provide --edl FILE or save an EDL at {edl}")
    value = validate_edl(edl, media)
    with stage(project, "edit", [media, edl], dependency) as (data, directory):
        # A per-attempt EDL keeps renderer intermediates separate from saved editorial decisions.
        effective = directory / "edl.json"
        value["sources"] = {key: os.path.relpath(media, directory) for key in value["sources"]}
        stream = next((s for s in probe(media)["streams"] if s["codec_type"] == "video"), None)
        if stream:
            from fayaaeditor.subtitles.subtitle import video_dimensions
            from fayaaeditor.editing.render import source_fps
            width, height = video_dimensions(media)
            value.setdefault("output_fps", source_fps(media))
            value.setdefault("output_width", width)
            value.setdefault("output_height", height)
        store.save(effective, value)
        output = directory / "master.mp4"
        module("editing.render", effective, "-o", output, "--no-subtitles", "--no-loudnorm")
        store.finish(project, data, "edit", [output], output)
        print(output)
        return output


def motion(args):
    if store.load(store.resolve(args.project))["workflow"] == "kdenlive":
        raise ValueError("Author motion in the native Kdenlive timeline: tiktok preview PROJECT")
    project, media, dependency = media_for(args, "render")
    with store.locked(project):
        data = store.load(project)
        if data.get("composition"):
            if getattr(args, "rebind", False):
                directory = store.local(project, data["composition"])
                if not (directory / "index.html").is_file():
                    raise ValueError("Saved composition is missing")
                data["motion_input"] = store.record(project, media)
                data["motion_dependency"] = dependency
                data["motion_attempt"] = data["stages"][dependency]["attempt"] if dependency else None
                store.save(project / "project.json", data)
                print("Reconciled composition bound to current media; saved HTML was preserved.")
            print(store.local(project, data["composition"]) / "index.html")
            print(f"Existing editable composition preserved. To resume, run tiktok init and enter {project.name}.")
            return
        directory = store.next_output_dir(project, "motion")
        saved = store.saved_edit(project, data, "motion")
        if saved.exists():
            raise ValueError(f"Unbound saved composition exists; inspect and bind it instead of overwriting: {saved}")
        if data["workflow"] == "kinetic-typography":
            from fayaaeditor.rendering.native import initialize
            transcript = None
            if (store.stage_valid(project, data, "transcribe")
                    and data["stages"]["transcribe"].get("media") == str(media.relative_to(project))):
                transcript = store.local(project, data["stages"]["transcribe"]["attempt"]) / "words.json"
            initialize(directory, media, transcript=transcript, text_led=True)
        elif data["workflow"] == "tutorial":
            from fayaaeditor.rendering.native import initialize
            initialize(directory, media)
        else:
            recording_composition(directory, media, data["name"])
        data["composition"] = str(directory.relative_to(project))
        data["motion_input"] = store.record(project, media)
        data["motion_dependency"] = dependency
        data["motion_attempt"] = data["stages"][dependency]["attempt"] if dependency else None
        store.save(project / "project.json", data)
        print(directory / "index.html")
        print("Draft ready. Author the motion and review the preview before exporting.")


def recording_composition(directory, media, name):
    metadata = probe(media)
    from fayaaeditor.subtitles.subtitle import video_dimensions
    width, height = video_dimensions(media)
    from fayaaeditor.editing.render import source_fps
    fps = source_fps(media)
    duration = float(metadata["format"]["duration"])
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "assets").mkdir()
    source = directory / "assets" / media.name
    shutil.copyfile(media, source)
    has_audio = any(s["codec_type"] == "audio" for s in metadata["streams"])
    if has_audio:
        run("ffmpeg", "-v", "error", "-nostdin", "-n", "-i", media, "-vn", "-c:a", "pcm_s16le",
            directory / "assets" / "soundtrack.wav")
    audio_tag = (f'<audio id="soundtrack" class="clip" src="assets/soundtrack.wav" data-start="0" data-duration="{duration}" data-track-index="1" data-volume="1"></audio>'
                 if has_audio else "")
    (directory / "index.html").write_text(f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{html.escape(name)}</title>
<style>html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:#202124}}
#root{{position:relative;width:{width}px;height:{height}px}}video{{width:100%;height:100%}}</style></head>
<body><div id="root" data-composition-id="main" data-width="{width}" data-height="{height}" data-fps="{fps}" data-duration="{duration}">
<video id="footage" class="clip" src="assets/{html.escape(media.name, quote=True)}" muted playsinline data-start="0" data-duration="{duration}" data-track-index="0"></video>
{audio_tag}</div>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<script>window.__timelines={{main:gsap.timeline({{paused:true}})}};window.__timelines.main.to({{}},{{duration:{duration}}});</script>
</body></html>
""")
    for filename in ("package.json", "hyperframes.json"):
        shutil.copyfile(ROOT / "templates" / "neutral" / filename, directory / filename)
    store.save(directory / "meta.json", {
        "name": name, "format": "portrait" if height > width else "landscape",
        "narration": "off", "audio": {"requested": has_audio, "preserve_source_soundtrack": True},
        "production": {"objective": "Preserve the supplied recording; author requested motion enhancements",
                       "resolution": f"{width}x{height}", "fps": fps, "duration_s": duration,
                       "audio": "sfx" if has_audio else "none",
                       "delivery": {"file": "renders/master.mp4", "codec": "h264"}},
    })
    (directory / "BRIEF.md").write_text("# Recording\nPreserve this prepared timeline. Author only requested enhancements.\n")


def composition(project, data):
    if data["workflow"] == "kdenlive":
        raise ValueError("Open and render this native timeline in Kdenlive: tiktok preview PROJECT")
    if not data.get("composition"):
        raise ValueError("Initialize motion first: tiktok motion PROJECT")
    media, dependency = store.selected_media(project, data, "render")
    if data.get("motion_input"):
        if (not store.intact(project, data["motion_input"])
                or data["motion_input"]["path"] != str(media.relative_to(project))
                or data.get("motion_dependency") != dependency
                or (dependency and data.get("motion_attempt") != data["stages"][dependency]["attempt"])):
            raise ValueError("Motion belongs to an older edit. Reconcile the saved composition with the current media before rendering.")
    return store.local(project, data["composition"])


def render(project):
    data = store.load(project)
    directory = composition(project, data)
    media, dependency = store.selected_media(project, data, "render")
    inputs = store.composition_inputs(directory)
    with stage(project, "render", inputs + [media], dependency) as (data, attempt):
        meta_path = directory / "meta.json"
        meta = json.loads(meta_path.read_text())
        output = attempt / "master.mp4"
        meta.setdefault("production", {}).setdefault("delivery", {})["file"] = os.path.relpath(output, directory)
        store.save(meta_path, meta)
        # Delivery metadata is a stage input, captured after choosing a new output.
        data["stages"]["render"]["inputs"] = [store.record(project, path) for path in inputs + [media]]
        store.save(project / "project.json", data)
        module("rendering.cli", "production", directory, "--rerun", "--refresh-trace")
        if not output.is_file():
            raise ValueError(f"Production did not create the expected output: {output}")
        captured = {store.local(project, item["path"]) for item in data["stages"]["render"]["inputs"]}
        # Keep original hashes so finish still rejects edits to pre-production inputs.
        data["stages"]["render"]["inputs"].extend(
            store.record(project, path) for path in store.composition_inputs(directory)
            if path.resolve() not in captured)
        store.finish(project, data, "render", [output], output)
        return output


def render_preview(args):
    print(render(store.resolve(args.project)))


def subtitles(args):
    font_scale = getattr(args, "font_scale", 1)
    if not math.isfinite(font_scale) or font_scale <= 0:
        raise ValueError("subtitle font scale must be finite and positive")
    font_options = ["--font-scale", str(font_scale)] if font_scale != 1 else []
    project, media, dependency = media_for(args, "subtitles")
    data = store.load(project)
    if data.get("composition") and not store.stage_valid(project, data, "render"):
        raise ValueError("Render the saved motion first with tiktok render PROJECT, then generate final-timeline subtitles")
    captions = store.edit_dir(project, data) / "captions.srt"
    saved_captions = store.saved_edit(project, data, "captions.srt")
    source_srt = Path(args.srt).expanduser().resolve() if args.srt else None
    if source_srt is None and saved_captions.is_file():
        source_srt = saved_captions
    previous = data["stages"].get("subtitles")
    if previous and previous["status"] != "complete":
        previous = next((entry for entry in reversed(data.get("history", []))
                         if entry["stage"] == "subtitles" and entry["status"] == "complete"), None)
    if not args.srt and source_srt and previous and (
            previous["inputs"][0]["sha256"] != store.record(project, media)["sha256"]):
        raise ValueError("Saved captions belong to a different timeline. Reconcile output/edit/captions.srt, "
                         "then pass it explicitly with --srt.")
    model = None if source_srt else model_path(args.model)
    inputs = [media] + ([source_srt] if source_srt and source_srt.is_relative_to(project) else [])
    with stage(project, "subtitles", inputs, dependency) as (data, directory):
        copied = directory / "master.mp4"
        shutil.copyfile(media, copied)
        if source_srt:
            shutil.copyfile(source_srt, copied.with_suffix(".srt"))
            module("subtitles.subtitle", "--srt", copied, *font_options)
        else:
            with tempfile.TemporaryDirectory(prefix="tiktok-subtitles-") as scratch:
                wav = Path(scratch) / "speech.wav"
                run("ffmpeg", "-v", "error", "-nostdin", "-n", "-i", copied, "-vn", "-ar", "16000", "-ac", "1", wav)
                run("whisper-cli", "-m", model, "-f", wav, "-l", "auto", "-oj", "-of", directory / "captions", "-np")
            module("subtitles.subtitle", copied, directory / "captions.json", *font_options)
        output = copied.with_name("master-subtitled.mp4")
        outputs = [output, copied.with_suffix(".srt")]
        if copied.with_suffix(".ass").exists():
            outputs.append(copied.with_suffix(".ass"))
        captions.parent.mkdir(parents=True, exist_ok=True)
        if source_srt != captions:
            if captions.exists():
                backup = directory / "previous-captions.srt"
                shutil.copyfile(captions, backup)
            publish_file(copied.with_suffix(".srt"), captions)
        outputs.append(captions)
        data["stages"]["subtitles"]["settings"] = {"font_scale": font_scale}
        store.finish(project, data, "subtitles", outputs, output)
        if data["schema_version"] == 2:
            output = publish_file(output, project / "output/review.mp4")
        print(output)
        return output


def timeline_options(arguments):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("-o", "--output", type=Path)
    parsed, options = parser.parse_known_args(arguments)
    return parsed.output, options


def inspect(args):
    project = store.resolve(args.project)
    data = store.load(project)
    media, _ = store.selected_media(project, data)
    metadata = probe(media)
    print(json.dumps(metadata, indent=2))
    if args.timeline:
        requested, options = timeline_options(args.timeline)
        if requested is not None:
            requested = requested.expanduser().resolve()
            if (not any(requested.is_relative_to(root) for root in
                        (store.output_dir(project), store.work_dir(project))) or requested.exists()):
                raise ValueError("Timeline output must be a new file under the project output or work directory")
            requested.parent.mkdir(parents=True, exist_ok=True)
        else:
            with store.locked(project):
                directory = store.next_output_dir(project, "inspect")
                directory.mkdir()
            requested = directory / "timeline.png"
        module("editing.timeline_view", media, *options, "--output", requested)


def export(args):
    project = store.resolve(args.project)
    data = store.load(project)
    if data["workflow"] == "kdenlive":
        raise ValueError(f"Render in Kdenlive (MP4 H.264/AAC), then save to {project / 'output/final.mp4'}. "
                         f"Open the timeline with tiktok preview {project.name}.")
    if data.get("composition") and not store.stage_valid(project, data, "render"):
        render(project)
        data = store.load(project)
    media, dependency = store.selected_media(project, data, "export")
    with stage(project, "export", [media], dependency) as (data, directory):
        output = directory / f"{data['name']}-{data['revision']}.mp4"
        metadata = probe(media)
        if not any(s["codec_type"] == "video" for s in metadata["streams"]):
            raise ValueError("Video export requires a video stream")
        if media.suffix.lower() == ".mp4":
            shutil.copyfile(media, output)
        else:
            run("ffmpeg", "-v", "error", "-nostdin", "-n", "-i", media, "-c:v", "libx264", "-c:a", "aac", output)
        report = directory / "verification.json"
        store.save(report, {"media": store.record(project, output), "probe": probe(output),
                            "human_playback": "pending", "source_intact": all(store.intact(project, s) for s in data["sources"])})
        store.finish(project, data, "export", [output, report], output)
        if data["schema_version"] == 2:
            output = publish_file(output, project / "output/final.mp4")
        print(output)
        return output


def publish_file(source, destination):
    """Replace a convenience copy only after a complete copy succeeds."""
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".copy-", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def status(args):
    project = store.resolve(args.project)
    data = store.load(project)
    hashes = {}  # Shared only within this read-only status invocation.
    states = {}
    for name, entry in data["stages"].items():
        state = entry["status"]
        if state == "complete" and not store.stage_valid(project, data, name, hashes=hashes):
            state = "outdated"
        states[name] = state
    files = {}
    for name, stage_name in (("review", "subtitles"), ("final", "export")):
        entry = data["stages"].get(stage_name, {})
        path = (project / "output" / f"{name}.mp4" if data["schema_version"] == 2
                else store.local(project, entry["media"]) if entry.get("media") else None)
        files[name] = None
        if path and path.is_file():
            valid = store.stage_valid(project, data, stage_name, hashes=hashes)
            selected = next((item for item in entry.get("outputs", [])
                             if item["path"] == entry.get("media")), None)
            current = valid and selected is not None and store.intact(
                project, {"path": str(path.relative_to(project)), "sha256": selected["sha256"]}, hashes=hashes)
            files[name] = {"path": str(path), "current": current,
                           "sha256": selected["sha256"] if current else None}
    captions = store.saved_edit(project, data, "captions.srt")
    snapshot = {
        "name": data["name"], "workflow": data["workflow"], "project": str(project),
        "stages": states, "settings": data["settings"],
        "source": str(store.local(project, data["selected_source"])) if data.get("selected_source") else None,
        "composition": str(store.local(project, data["composition"])) if data.get("composition") else None,
        **({"kdenlive": str(kdenlive_path(project)) if kdenlive_path(project).is_file() else None}
           if data["workflow"] == "kdenlive" else {}),
        "captions": str(captions) if captions.is_file() else None,
        **files,
    }
    if getattr(args, "json", False):
        print(json.dumps(snapshot, ensure_ascii=False))
        return
    print(f"{data['name']} · {data['workflow']}\n{project}")
    if data["workflow"] == "kdenlive":
        print(f"  timeline: {kdenlive_path(project)} ({'saved' if snapshot['kdenlive'] else 'not yet saved'})")
        final = project / "output/final.mp4"
        if final.is_file():
            print(f"  native export: {final} (not verified by tiktok)")
        print(f"Resume editing: run tiktok init and enter {project.name}.")
        return
    for name, state in states.items():
        print(f"  {name}: {state}")
    if snapshot["composition"]:
        print(f"  composition: {Path(snapshot['composition']) / 'index.html'}")
    if snapshot["source"]:
        print(f"  source: {snapshot['source']}")
    for path in (store.saved_edit(project, data, "edl.json"),
                 store.saved_edit(project, data, "captions.srt")):
        if path.is_file():
            print(f"  edit: {path}")
    for name, file in files.items():
        if file:
            state = "current" if file["current"] else "outdated"
            print(f"  {name}: {file['path']} ({state})")
    print(f"Resume editing: run tiktok init and enter {project.name}.")


def kdenlive_path(project):
    return project / "output" / "edit" / f"{project.name}.kdenlive"


def open_kdenlive(project):
    timeline = kdenlive_path(project)
    if timeline.is_file():
        run("open", "-a", KDENLIVE_APP, timeline)
    else:
        timeline.parent.mkdir(parents=True, exist_ok=True)
        print(f"Create a new project in Kdenlive, import media from {project / 'source'}, "
              f"and save it as {timeline}.", flush=True)
        run("open", "-a", KDENLIVE_APP)


def settings(args):
    project = store.resolve(args.project)
    with store.locked(project):
        data = store.load(project)
        workflow = getattr(args, "workflow", None) or data["workflow"]
        if workflow != data["workflow"]:
            if data["workflow"] == "kdenlive":
                raise ValueError("Kdenlive workflow cannot be converted; initialize a new project")
            if workflow not in store.WORKFLOWS:
                raise ValueError("Invalid workflow")
            if (data["stages"] or data.get("composition") or data["workflow"] == "tutorial"
                    or any(store.saved_edit(project, data, name).exists() for name in ("edl.json", "captions.srt"))):
                raise ValueError("Cannot change workflow after processing has begun; initialize a new project")
        preferences = data["settings"].get("wizard", {}).copy()
        for option, choices in (
                ("audio", ("preserve", "clean", "cut-silence")),
                ("editing", ("preserve", "cut")),
                ("motion_style", ("subtle", "expressive", "reference-led"))):
            selected = getattr(args, option, None)
            if selected is not None:
                if selected not in choices:
                    raise ValueError(f"Invalid {option} preference")
                preferences["motion" if option == "motion_style" else option] = selected
        if getattr(args, "brief", None) is not None:
            preferences["brief"] = args.brief
        data["workflow"] = workflow
        if preferences:
            data["settings"]["wizard"] = preferences
        store.save(project / "project.json", data)
    print(project)


def bind(args):
    project = store.resolve(args.project)
    media = Path(args.media).expanduser()
    if not media.is_absolute():
        media = project / media
    media = media.resolve(strict=True)
    data = store.load(project)
    selected = store.source_dir(project, data) / media.name
    target = store.edit_dir(project, data) / "edl.json"
    saved = store.saved_edit(project, data, "edl.json")
    saved_bytes = None
    value = None
    edited = None
    directory = None
    if args.edl:
        original = Path(args.edl).expanduser()
        if not original.is_absolute():
            original = project / original
        original = original.resolve(strict=True)
        value = json.loads(original.read_text())
        if len(value.get("sources", {})) != 1:
            raise ValueError("Bind supports one source EDL; multi-source edits remain available through advanced render")
        for filename in value["sources"].values():
            old_source = (original.parent / filename).resolve(strict=True)
            if store.sha256_file(str(old_source)) != store.sha256_file(str(media)):
                raise ValueError("EDL refers to different media; bind the EDL's actual input")
        value["sources"] = {key: str(media) for key in value["sources"]}
        validate_edl(original, media, value)
        value["sources"] = {key: os.path.relpath(selected, target.parent) for key in value["sources"]}
        if saved != target and saved.exists():
            saved_bytes = saved.read_bytes()
            existing = json.loads(saved_bytes)
            existing["sources"] = {
                key: os.path.relpath((saved.parent / filename).resolve(), target.parent)
                for key, filename in existing["sources"].items()}
            if existing != value:
                raise ValueError(f"A different saved EDL is already active: {saved}")
        if target.exists() and json.loads(target.read_text()) != value:
            raise ValueError(f"A different saved EDL is already active: {target}")
        if args.edited_media:
            edited = Path(args.edited_media).expanduser()
            if not edited.is_absolute():
                edited = project / edited
            edited = edited.resolve(strict=True)
            if not edited.is_relative_to(project) or not edited.is_file():
                raise ValueError("Edited media must be inside the imported project")
            probe(edited)
    elif args.edited_media:
        raise ValueError("--edited-media requires --edl")
    if args.composition:
        directory = Path(args.composition).expanduser()
        if not directory.is_absolute():
            directory = project / directory
        directory = directory.resolve(strict=True)
        if not directory.is_relative_to(project) or not (directory / "index.html").is_file():
            raise ValueError("Composition must be an imported directory containing index.html")
    # Validate all supplied work before selecting media or adopting editorial decisions.
    with store.locked(project):
        data = store.load(project)
        if value is not None and "audio" in data["stages"]:
            raise ValueError("This project already has audio processing; use tiktok edit --edl with its prepared media, or bind the imported edit in a new project")
        data["selected_source"] = str(selected.relative_to(project))
        if data.get("composition") or directory:
            for name in ("audio", "edit"):
                if name in data["stages"] and not store.stage_valid(project, data, name) and not (name == "edit" and edited):
                    raise ValueError(f"Binding would leave the {name} stage outdated; use a new project or reconcile that stage first")
        selected = store.adopt_source(project, media, data)
        if value is not None:
            if saved_bytes is not None and saved.read_bytes() != saved_bytes:
                raise ValueError("The active EDL changed during binding; inspect it before retrying")
            if target.exists() and json.loads(target.read_text()) != value:
                raise ValueError("The active EDL changed during binding; inspect it before retrying")
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                store.save(target, value)
            if edited:
                store.begin(project, data, "edit", [selected, target], persist=False)
                data["stages"]["edit"]["origin"] = "imported; fresh playback verification pending"
                store.finish(project, data, "edit", [edited], edited, persist=False)
        if directory:
            data["composition"] = str(directory.relative_to(project))
        if data.get("composition"):
            current, dependency = store.selected_media(project, data, "render")
            data["motion_input"] = store.record(project, current)
            data["motion_dependency"] = dependency
            data["motion_attempt"] = data["stages"][dependency]["attempt"] if dependency else None
        store.save(project / "project.json", data)
    print(f"Bound existing work: {project}")


def interactive_init():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError(f"Interactive init needs a terminal; use tiktok init NAME --workflow {'|'.join(store.WORKFLOWS)}")
    if not shutil.which("bun"):
        raise ValueError("Interactive init requires Bun. Install Bun, then run bun install in the EditingStation workspace.")
    subprocess.run(
        ["bun", str(ROOT / "src/fayaaeditor/interactive/index.tsx")],
        env={**os.environ, "TIKTOK_PYTHON": sys.executable, "TIKTOK_ROOT": str(ROOT)},
        check=True,
    )


def build_parser():
    parser = argparse.ArgumentParser(
        prog="tiktok",
        description="Run tiktok init to create or reopen a project in the editing chat.",
        epilog="For scripted creation, use tiktok init NAME. See tiktok advanced --help for stage tools.",
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    commands.add_parser("record", help="Prepare Chrome and WezTerm as 9:16 windows (does not start capture)")
    listing = commands.add_parser("list", help="List projects in this workspace")
    listing.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    from fayaaeditor.sfx import command as sfx_command
    sfx = commands.add_parser("sfx", help="Use sound effects from the shared library")
    actions = sfx.add_subparsers(dest="sfx_command", required=True)
    sounds = actions.add_parser("list", help="List the shared sound library")
    sounds.add_argument("--category")
    sounds.set_defaults(function=sfx_command)
    cue = actions.add_parser("add", help="Insert a backed-up, editable audio cue")
    cue.add_argument("project")
    cue.add_argument("id")
    cue.add_argument("--at", type=float, required=True)
    cue.add_argument("--volume", type=float, default=1)
    cue.add_argument("--target", help="Marker only: single-line text element ID (uses its ::after)")
    cue.set_defaults(function=sfx_command)
    new = commands.add_parser("init", help="Start interactive editing, or create a named project")
    new.add_argument("name", nargs="?")
    new.add_argument("--workflow", choices=store.WORKFLOWS, default="recording")
    binding = commands.add_parser("bind", description="Bind imported media, EDL and saved composition for continuation")
    binding.add_argument("project")
    binding.add_argument("media", help="Media path, absolute or relative to the project")
    binding.add_argument("--edl")
    binding.add_argument("--edited-media")
    binding.add_argument("--composition")
    binding.set_defaults(function=bind)
    for name, function, help_text in [
        ("audio", audio, "Clean audio and cut detected silence"), ("transcribe", transcribe, "Transcribe or import word timings"),
        ("edit", edit, "Render a supplied or saved EDL"), ("motion", motion, "Initialize or locate saved motion"),
        ("subtitles", subtitles, "Generate or burn corrected subtitles"), ("inspect", inspect, "Inspect media and timeline"),
        ("export", export, "Deliver the reviewed video"),
        ("render", render_preview, "Render a review master without final export"),
        ("status", status, "Show project progress"), ("settings", settings, "Save workflow and editing preferences"),
    ]:
        child = commands.add_parser(name, **({"help": help_text} if name in ("export", "status")
                                             else {"description": help_text}))
        if name == "subtitles":
            child.add_argument("project", nargs="+", help="One or more project names")
        elif name == "settings":
            child.add_argument("project")
            child.add_argument("--workflow", choices=store.WORKFLOWS)
            child.add_argument("--audio", choices=["preserve", "clean", "cut-silence"])
            child.add_argument("--editing", choices=["preserve", "cut"])
            child.add_argument("--motion-style", choices=["subtle", "expressive", "reference-led"])
            child.add_argument("--brief", help="Creative direction or explicit review feedback")
        elif name in ("status", "export", "transcribe"):
            child.add_argument("project", nargs="?", default=str(Path.cwd()),
                               help="Defaults to the current project directory")
        else:
            child.add_argument("project")
        child.set_defaults(function=function)
        if name == "status":
            child.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
        if name in ("transcribe", "subtitles"):
            child.add_argument("--model", help="Local Whisper model (or set WHISPER_MODEL)")
        if name == "audio":
            child.add_argument("--repair-filter", help="Filter the valid current audio timeline without cleanup or cuts")
            child.add_argument("--repair-from", help="Project-local reconstructed audio matching that timeline; requires --repair-filter")
            child.add_argument("--cut-silence", action=argparse.BooleanOptionalAction, default=None,
                                help="Override saved audio preference (default: cut silence)")
            child.add_argument("--lufs", type=float)
            child.add_argument("--threshold", default="audio:threshold=0.006")
            child.add_argument("--margin", default="0", help="Padding around speech (default: 0)")
            child.add_argument("--smooth", default="0",
                               help="Auto-editor smoothing (default: 0, including short silence cuts)")
        elif name == "transcribe":
            child.add_argument("--transcript", help="Import a local word transcript instead of running Whisper")
        elif name == "edit":
            child.add_argument("--edl")
        elif name == "subtitles":
            child.add_argument("--srt", help="Burn corrected SRT without retranscription")
            child.add_argument("--font-scale", type=float, default=1,
                               help="Subtitle text size multiplier (default: 1)")
        elif name == "inspect":
            child.add_argument("--timeline", nargs=argparse.REMAINDER)
        elif name == "motion":
            child.add_argument("--rebind", action="store_true",
                               help="After reconciling saved motion, acknowledge binding it to the current edited media")
    preview = commands.add_parser("preview", help="Open the project's HyperFrames or Kdenlive timeline")
    preview.add_argument("project", nargs="?", default=str(Path.cwd()),
                         help="Defaults to the current project directory")
    advanced = commands.add_parser("advanced", help="Access retained production, review, grade, timing and reference tools")
    advanced.add_argument("tool", choices=["production", "review", "design", "timing", "narration", "cost", "reference", "grade", "render", "timeline",
                                          "audio", "transcribe", "edit", "motion", "subtitles", "inspect", "bind"])
    advanced.add_argument("arguments", nargs=argparse.REMAINDER)
    return parser


def main(argv=None):
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) > 1 and argv[0] == "advanced" and argv[1] in (
            "audio", "transcribe", "edit", "motion", "subtitles", "inspect", "bind"):
        argv = argv[1:]
    commands = next(action.choices for action in parser._actions
                    if isinstance(action, argparse._SubParsersAction))
    if len(argv) == 2 and argv[1] == "export":
        if argv[0] not in commands:
            argv = ["export", argv[0]]
        elif argv[0] != "export" and (ROOT / "projects" / argv[0] / "project.json").is_file():
            parser.error(f"Ambiguous command/project name {argv[0]!r}; use tiktok export {argv[0]} for export")
    args = parser.parse_args(argv)
    try:
        if not args.command:
            parser.print_help()
        elif args.command == "record":
            run("bun", ROOT / "src/fayaaeditor/recording/prepare.js")
        elif args.command == "init":
            if args.name:
                print(store.create(args.name, args.workflow))
            else:
                interactive_init()
        elif args.command == "list":
            projects = []
            for manifest in sorted((ROOT / "projects").glob("*/project.json")):
                data = store.load(manifest.parent)
                if args.json:
                    projects.append({"name": data["name"], "workflow": data["workflow"],
                                     "project": str(manifest.parent.resolve())})
                else:
                    print(f"{data['name']}\t{data['workflow']}\t{data['revision']}")
            if args.json:
                print(json.dumps(projects, ensure_ascii=False))
        elif args.command == "preview":
            project = store.resolve(args.project)
            data = store.load(project)
            if data["workflow"] == "kdenlive":
                open_kdenlive(project)
            else:
                directory = composition(project, data)
                run("bunx", "--bun", "hyperframes@0.8.35", "preview", cwd=directory)
        elif args.command == "advanced":
            names = {"production": "rendering.cli", "review": "review.cli", "design": "design.cli",
                     "timing": "timing.cli", "narration": "narration.cli", "cost": "costgate.cli",
                     "reference": "reference.cli", "grade": "editing.grade", "render": "editing.render",
                     "timeline": "editing.timeline_view"}
            module(names[args.tool], *args.arguments)
        elif args.command == "subtitles":
            if args.srt and len(args.project) > 1:
                raise ValueError("Use a separate --srt invocation for each project's corrected timeline")
            for name in args.project:
                subtitles(argparse.Namespace(project=name, srt=args.srt, model=args.model,
                                             font_scale=args.font_scale))
        else:
            args.function(args)
        return 0
    except (ValueError, OSError, KeyError, StopIteration, subprocess.CalledProcessError) as error:
        print(f"tiktok: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
