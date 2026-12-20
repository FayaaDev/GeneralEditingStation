"""Supplied media tests: no installed tools, models, or local videos needed."""

import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fayaaeditor.rendering import faceless as f
from fayaaeditor.timing.schema import make as make_word_timing


class FacelessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.project = self.root / "project"
        self.audio = self.root / "narration.wav"
        self.audio.write_bytes(b"supplied audio bytes")
        self.image = self.root / "photo.png"
        self.image.write_bytes(b"supplied image bytes")
        self.model = self.root / "model.bin"
        self.model.write_bytes(b"local model")
        self.tool = mock.patch.object(f, "_run", side_effect=self.run_tool).start()
        self.addCleanup(mock.patch.stopall)

    def run_tool(self, args):
        if args[0] == "ffprobe":
            if "-show_format" in args:
                return json.dumps({"streams": [{"codec_type": "audio"}],
                                   "format": {"duration": "2.01"}})
            return json.dumps({"streams": [{"codec_name": "png", "width": 1000,
                                            "height": 800, "nb_read_frames": "1"}]})
        if "--help" in args:
            return "--output-json-full"
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"wav derivative")
        elif args[0] == "whisper-cli":
            Path(args[-1] + ".json").write_text(json.dumps({"transcription": [
                {"offsets": {"from": 0, "to": 2000}, "text": "مرحبا بالعالم"}]}))
        return ""

    def init(self, transcript=None):
        return f.initialize(self.project, self.audio, [self.image], transcript=transcript)

    def edited(self):
        plan = self.init()
        plan["images"][0].update(description="Supplied picture meaning", source_note="User-owned photograph")
        plan["shots"] = [{"id": "shot-001", "start_s": 0,
                          "end_s": plan["duration_s"], "image_id": "image-001",
                          "speech": "مرحبا بالعالم", "purpose": "A clear takeaway",
                          "camera": {"from": {"x": 0.5, "y": 0.5, "scale": 1},
                                     "to": {"x": 0.5, "y": 0.6, "scale": 1.05}}}]
        return plan

    def transcript(self, suffix, content):
        path = self.root / ("input" + suffix)
        path.write_text(content, encoding="utf-8")
        return path

    def test_initialize_preserves_bytes_deduplicates_and_rounds_duration(self):
        duplicate = self.root / "copy.png"
        duplicate.write_bytes(self.image.read_bytes())
        plan = f.initialize(self.project, self.audio, [self.image, duplicate])
        self.assertEqual(plan["duration_s"], 61 / 30)
        self.assertEqual(plan["audio"]["duration_s"], 2.01)
        self.assertEqual(len(plan["images"]), 1)
        self.assertEqual((self.project / plan["audio"]["src"]).read_bytes(), self.audio.read_bytes())
        self.assertEqual((self.project / plan["images"][0]["src"]).read_bytes(), self.image.read_bytes())
        self.assertEqual(f.load_plan(self.project), plan)
        with self.assertRaises(f.FacelessError):
            f.validate_plan(plan, self.project)

    def test_rejects_existing_project_without_writing(self):
        self.project.mkdir()
        sentinel = self.project / "keep"
        sentinel.write_text("unchanged")
        with self.assertRaises(f.FacelessError):
            self.init()
        self.assertEqual(list(self.project.iterdir()), [sentinel])

    def test_load_plan_can_require_render_ready_shots(self):
        plan = self.init()
        self.assertEqual(f.load_plan(self.project), plan)
        with self.assertRaisesRegex(f.FacelessError, "Add editorial shots"):
            f.load_plan(self.project, require_shots=True)

    def test_input_failures_do_not_create_project(self):
        for kwargs in ({"format": "square"}, {"images": []}, {"transcript": self.audio}):
            with self.subTest(kwargs=kwargs):
                args = {"audio": self.audio, "images": [self.image]}
                args.update(kwargs)
                with self.assertRaises(f.FacelessError):
                    f.initialize(self.project, **args)
                self.assertFalse(self.project.exists())

    def test_full_plan_accepts_repeated_picture_and_warns_upscale(self):
        plan = self.edited()
        first = plan["shots"][0]
        second = copy.deepcopy(first)
        first["end_s"] = 1
        second.update(id="shot-002", start_s=1)
        plan["shots"].append(second)
        self.assertEqual(len(f.validate_plan(plan, self.project)), 2)

    def test_streaming_sha_matches_standard_digest_across_chunks(self):
        for payload in (b"", b"supplied bytes", b"x" * (2 * 1024 * 1024 + 17)):
            self.image.write_bytes(payload)
            self.assertEqual(f.sha256(self.image), hashlib.sha256(payload).hexdigest())

    def test_render_ready_used_images_require_meaning_and_provenance(self):
        valid = self.edited()
        for key in ("description", "source_note"):
            for value in ("", " \n "):
                plan = copy.deepcopy(valid)
                plan["images"][0][key] = value
                with self.subTest(key=key, value=value):
                    with self.assertRaisesRegex(f.FacelessError, "Used images"):
                        f.validate_plan(plan, self.project)
                    f.validate_plan(plan, self.project, require_shots=False)
        unused = copy.deepcopy(valid["images"][0])
        unused.update(id="image-unused", src="assets/images/unused.png", description="", source_note="")
        path = self.project / unused["src"]
        path.write_bytes(b"unused image bytes")
        unused["sha256"] = f.sha256(path)
        valid["images"].append(unused)
        f.validate_plan(valid, self.project)

    def test_invalid_shot_ranges_and_editorial_fields(self):
        valid = self.edited()
        for field, value in (("start_s", 1 / 30), ("end_s", 1), ("end_s", 2.02),
                             ("end_s", 3), ("end_s", -1), ("end_s", True),
                             ("end_s", float("nan")), ("end_s", float("inf")),
                             ("speech", ""), ("purpose", " "), ("id", "../oops"),
                             ("image_id", "missing"), ("image_id", []), ("title", "no overlays")):
            with self.subTest(field=field, value=value):
                plan = copy.deepcopy(valid)
                plan["shots"][0][field] = value
                with self.assertRaises(f.FacelessError):
                    f.validate_plan(plan, self.project)

    def test_gap_overlap_and_duplicate_shot(self):
        valid = self.edited()
        for start in (0.5, 1.5, 1):
            plan = copy.deepcopy(valid)
            plan["shots"][0]["end_s"] = 1
            second = copy.deepcopy(valid["shots"][0])
            second["start_s"] = start
            plan["shots"].append(second)
            with self.assertRaises(f.FacelessError):
                f.validate_plan(plan, self.project)

    def test_shot_ids_cannot_collide_with_generated_dom_ids(self):
        valid = self.edited()
        for reserved in ("root", "narration"):
            plan = copy.deepcopy(valid)
            plan["shots"][0]["id"] = reserved
            with self.subTest(reserved=reserved), self.assertRaisesRegex(f.FacelessError, "DOM ID"):
                f.validate_plan(plan, self.project)
        for first_id, second_id in (("a", "a-image"), ("a-image", "a")):
            plan = copy.deepcopy(valid)
            plan["shots"][0].update(id=first_id, end_s=1)
            second = copy.deepcopy(valid["shots"][0])
            second.update(id=second_id, start_s=1)
            plan["shots"].append(second)
            with self.subTest(ids=(first_id, second_id)), self.assertRaisesRegex(f.FacelessError, "DOM ID"):
                f.validate_plan(plan, self.project)

    def test_invalid_camera_numbers(self):
        valid = self.edited()
        for key, values in {"x": [-0.1, 1.1, True, "0.5", None],
                            "y": [float("nan"), float("inf")], "scale": [0.9, 2.1, False]}.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    plan = copy.deepcopy(valid)
                    plan["shots"][0]["camera"]["from"][key] = value
                    with self.assertRaises(f.FacelessError):
                        f.validate_plan(plan, self.project)

    def test_asset_hash_dimension_and_duration_mismatches(self):
        valid = self.edited()
        for target, key, value in (("audio", "duration_s", 3), ("audio", "sha256", "bad"),
                                   ("image", "width", 1), ("image", "height", True),
                                   ("image", "sha256", "bad")):
            plan = copy.deepcopy(valid)
            record = plan["images"][0] if target == "image" else plan["audio"]
            record[key] = value
            with self.assertRaises(f.FacelessError):
                f.validate_plan(plan, self.project)
        path = self.project / valid["audio"]["src"]
        path.write_bytes(b"tampered")
        with self.assertRaises(f.FacelessError):
            f.load_plan(self.project)

    def test_plan_shapes_and_numbers(self):
        valid = self.edited()
        for key, value in (("schema_version", True), ("fps", True), ("fps", 60),
                           ("format", []), ("duration_s", float("inf")),
                           ("duration_s", True), ("images", []), ("shots", {})):
            plan = copy.deepcopy(valid)
            plan[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(f.FacelessError):
                f.validate_plan(plan, self.project)

    def test_paths_and_symlinks(self):
        plan = self.edited()
        for src in ("../narration.wav", str(self.audio), "assets/audio/../../../narration.wav"):
            plan["audio"]["src"] = src
            with self.assertRaises(f.FacelessError):
                f.validate_plan(plan, self.project)
        link = self.root / "link.png"
        link.symlink_to(self.image)
        with self.assertRaises(f.FacelessError):
            f.initialize(self.root / "other", self.audio, [link])
        outside = self.root / "outside"
        outside.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(f.FacelessError):
            f.initialize(alias / "new", self.audio, [self.image])
        asset = self.project / "assets/images/image-001.png"
        asset.unlink()
        asset.symlink_to(self.image)
        with self.assertRaises(f.FacelessError):
            f.load_plan(self.project)

    def test_srt_normalization_and_transcript_speech(self):
        source = self.transcript(".srt", "1\n00:00:00,000 --> 00:00:02,000\nمرحبا بالعالم\n")
        plan = self.init(source)
        plan["images"][0].update(description="A greeting scene", source_note="User-owned photograph")
        data = json.loads((self.project / "transcript.json").read_text())
        self.assertEqual(data["segments"], [{"start_s": 0, "end_s": 2, "text": "مرحبا بالعالم"}])
        plan["shots"] = [{"id": "shot-001", "start_s": 0, "end_s": plan["duration_s"],
                          "image_id": "image-001", "speech": "مرحبا بالعالم", "purpose": "greeting",
                          "camera": {"from": {"x": 0, "y": 1, "scale": 1},
                                     "to": {"x": 1, "y": 0, "scale": 2}}}]
        f.validate_plan(plan, self.project)
        plan["shots"][0]["speech"] = "invented narration"
        with self.assertRaises(f.FacelessError):
            f.validate_plan(plan, self.project)

    def test_silence_holds_require_no_overlapping_transcript_segments(self):
        """Half-open shot intervals may hold through a transcript-confirmed pause."""
        source = self.transcript(".json", json.dumps({"segments": [
            {"start_s": 0, "end_s": 0.5, "text": "first"},
            {"start_s": 1.5, "end_s": 2, "text": "last"}]}))
        plan = self.init(source)
        plan["images"][0].update(description="Hold on the subject", source_note="Supplied by user")
        camera = {"from": {"x": 0.5, "y": 0.5, "scale": 1},
                  "to": {"x": 0.5, "y": 0.5, "scale": 1.05}}
        plan["shots"] = [{"id": f"shot-{i}", "start_s": start, "end_s": end,
                          "image_id": "image-001", "speech": speech, "purpose": "Hold the viewer takeaway",
                          "camera": copy.deepcopy(camera)}
                         for i, (start, end, speech) in enumerate([
                             (0, 0.5, "first"), (0.5, 1.5, "[silence]"),
                             (1.5, plan["duration_s"], "last")], 1)]
        f.validate_plan(plan, self.project)
        for index, speech in ((0, "[silence]"), (1, "first"), (1, "nonexistent"), (1, ""), (2, "first")):
            invalid = copy.deepcopy(plan)
            invalid["shots"][index]["speech"] = speech
            with self.subTest(index=index, speech=speech), self.assertRaises(f.FacelessError):
                f.validate_plan(invalid, self.project)
        plan["transcript"] = None
        with self.assertRaisesRegex(f.FacelessError, "requires a transcript"):
            f.validate_plan(plan, self.project)

    def test_canonical_and_whisper_transcript(self):
        for data in ({"segments": [{"start_s": 0.1, "end_s": 1.9, "text": "hello"}]},
                     {"transcription": [{"offsets": {"from": 100, "to": 1900}, "text": "hello"}]}):
            path = self.transcript(".json", json.dumps(data))
            normalized = f.normalize_transcript(path, 2.01)
            self.assertEqual(normalized["segments"], [{"start_s": 0.1, "end_s": 1.9, "text": "hello"}])
            self.assertEqual(normalized["timing_level"], "segment")

    def test_word_timing_preserved_and_boolean_whisper_offsets_rejected(self):
        path = self.transcript(".json", json.dumps({"timing_level": "word", "segments": [
            {"start_s": 0, "end_s": 1, "text": "word"}]}))
        self.assertEqual(f.normalize_transcript(path, 2)["timing_level"], "word")
        path = self.transcript(".json", json.dumps({"transcription": [
            {"offsets": {"from": False, "to": 1000}, "text": "word"}]}))
        with self.assertRaises(f.FacelessError):
            f.normalize_transcript(path, 2)
        with self.assertRaises(f.FacelessError):
            f._number(10 ** 1000, "huge number")

    def test_canonical_word_schema_normalizes_milliseconds(self):
        doc = make_word_timing("supplied", 2010, [
            {"word": "مرحبا", "start_ms": 100, "end_ms": 600},
            {"word": "بالعالم", "start_ms": 900, "end_ms": 1900}])
        path = self.transcript(".json", json.dumps(doc))
        normalized = f.normalize_transcript(path, 2.01)
        self.assertEqual(normalized["timing_level"], "word")
        self.assertEqual(normalized["segments"], [
            {"start_s": 0.1, "end_s": 0.6, "text": "مرحبا"},
            {"start_s": 0.9, "end_s": 1.9, "text": "بالعالم"}])

    def test_canonical_word_schema_rejects_malformed_and_out_of_duration(self):
        valid = make_word_timing("supplied", 2010, [
            {"word": "word", "start_ms": 100, "end_ms": 1000}])
        cases = []
        for key, value in (("word", ""), ("start_ms", True), ("start_ms", float("nan")),
                           ("end_ms", float("inf")), ("end_ms", 2200), ("end_ms", 50)):
            doc = copy.deepcopy(valid)
            doc["words"][0][key] = value
            cases.append(doc)
        for key, value in (("provider", ""), ("schema_version", 9),
                           ("audio_duration_ms", float("inf")), ("words", []), ("words", [None])):
            doc = copy.deepcopy(valid)
            doc[key] = value
            cases.append(doc)
        doc = copy.deepcopy(valid)
        doc["audio_duration_ms"] = 3000
        doc["words"][0]["end_ms"] = 2500
        cases.append(doc)  # Valid canonical timing, but beyond the supplied narration.
        for doc in cases:
            with self.subTest(doc=doc):
                path = self.transcript(".json", json.dumps(doc))
                with self.assertRaises(f.FacelessError):
                    f.normalize_transcript(path, 2.01)

    def test_atomic_json_write_does_not_overwrite_linked_source(self):
        source = self.root / "original.json"
        source.write_text("original")
        target = self.root / "output.json"
        os.link(source, target)
        f._write_json(target, {"new": True})
        self.assertEqual(source.read_text(), "original")
        self.assertEqual(json.loads(target.read_text()), {"new": True})
        target.unlink()
        target.symlink_to(source)
        f._write_json(target, {"new": False})
        self.assertFalse(target.is_symlink())
        self.assertEqual(source.read_text(), "original")

    def test_rejects_invalid_transcripts(self):
        for segments in ([], [{"start_s": 0, "end_s": 3, "text": "long"}],
                         [{"start_s": True, "end_s": 1, "text": "bool"}],
                         [{"start_s": 0, "end_s": 1, "text": ""}],
                         [{"start_s": 1, "end_s": 0, "text": "reverse"}],
                         [{"start_s": 0, "end_s": 1, "text": "one"},
                          {"start_s": 0.5, "end_s": 2, "text": "overlap"}]):
            with self.subTest(segments=segments):
                path = self.transcript(".json", json.dumps({"segments": segments}))
                with self.assertRaises(f.FacelessError):
                    f.normalize_transcript(path, 2.01)
        for content in ("not srt", "1\n00:61:00,000 --> 00:62:00,000\ninvalid"):
            with self.assertRaises(f.FacelessError):
                f.normalize_transcript(self.transcript(".srt", content), 2.01)
        for content in ("{", '{"transcription": [{"text": "no offsets"}]}'):
            with self.assertRaises(f.FacelessError):
                f.normalize_transcript(self.transcript(".json", content), 2.01)

    def test_media_probes_reject_invalid_and_animated_inputs(self):
        for data in ({"streams": []}, {"streams": [{"codec_name": "gif"}]},
                     {"streams": [{"codec_name": "png", "width": 1, "height": 1, "nb_read_frames": "2"}]},
                     {"streams": [{"codec_name": "png", "width": 0, "height": 1}]}):
            with mock.patch.object(f, "_run", return_value=json.dumps(data)), self.assertRaises(f.FacelessError):
                f.inspect_image(self.image)
        self.image.write_bytes(b"\x89PNG....acTL....")
        with self.assertRaises(f.FacelessError):
            f.inspect_image(self.image)
        for data in ({"streams": []}, {"streams": [{"codec_type": "audio"}], "format": {"duration": "nan"}},
                     {"streams": [{"codec_type": "audio"}], "format": {"duration": "0"}}):
            with mock.patch.object(f, "_run", return_value=json.dumps(data)), self.assertRaises(f.FacelessError):
                f.inspect_audio(self.audio)

    def test_transcription_is_explicit_local_and_preserves_original(self):
        self.init()
        before = self.audio.read_bytes()
        plan = f.transcribe(self.project, self.model)
        self.assertEqual(f.load_plan(self.project), plan)
        self.assertEqual(self.audio.read_bytes(), before)
        calls = [call.args[0] for call in self.tool.call_args_list]
        command = next(args for args in calls if args[0] == "whisper-cli" and "-m" in args)
        self.assertIn(str(self.model), command)
        self.assertIn("--output-json-full", command)
        ffmpeg = next(args for args in calls if args[0] == "ffmpeg")
        self.assertIn("16000", ffmpeg)
        self.assertIn("-n", ffmpeg)
        scratch = Path(command[command.index("-of") + 1]).parent
        self.assertFalse(scratch.is_relative_to(self.project))
        self.assertFalse(scratch.exists())
        with self.assertRaises(f.FacelessError):
            f.transcribe(self.project, self.model)

    def test_transcription_failures_leave_plan_and_original_untouched(self):
        plan = self.init()
        before = (self.project / "shot-plan.json").read_bytes()
        for stage in ("--help", "ffmpeg", "whisper-cli"):
            def fail(args):
                if (stage == "--help" and "--help" in args):
                    return "old whisper version"
                if args[0] == stage and "--help" not in args:
                    raise f.FacelessError("failed locally")
                return self.run_tool(args)
            with self.subTest(stage=stage), mock.patch.object(f, "_run", side_effect=fail):
                with self.assertRaises(f.FacelessError):
                    f.transcribe(self.project, self.model)
            self.assertFalse((self.project / "transcript.json").exists())
            self.assertEqual((self.project / "shot-plan.json").read_bytes(), before)
            self.assertEqual((self.project / plan["audio"]["src"]).read_bytes(), self.audio.read_bytes())

    def test_subprocess_failure_and_help_on_stderr(self):
        # Exercise the real wrapper, not the fixture's subprocess replacement.
        mock.patch.stopall()
        for error in (FileNotFoundError("missing"), subprocess.CalledProcessError(1, "ffprobe"),
                      subprocess.TimeoutExpired("ffprobe", 300)):
            with mock.patch.object(subprocess, "run", side_effect=error), self.assertRaises(f.FacelessError):
                f._run(["ffprobe"])
        result = subprocess.CompletedProcess([], 0, "", "--output-json-full")
        with mock.patch.object(subprocess, "run", return_value=result):
            self.assertEqual(f._run(["whisper-cli", "--help"]), "--output-json-full")


if __name__ == "__main__":
    unittest.main()
