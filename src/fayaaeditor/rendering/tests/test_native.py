"""Native starter tests use synthetic local resources, never private video assets."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from fayaaeditor.rendering import faceless, native


class NativeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.canonical = self.root / "canonical"
        for name in native.SUPPORT:
            path = self.canonical / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"synthetic test resource")
        self.audio = self.root / "voice.wav"
        self.audio.write_bytes(b"original audio bytes")
        self.project = self.root / "project"
        patcher = mock.patch.object(native, "SUPPORT_ROOT", self.canonical)
        patcher.start()
        self.addCleanup(patcher.stop)
        probe = mock.patch.object(faceless, "_run", return_value=json.dumps({
            "streams": [{"codec_type": "audio"}], "format": {"duration": "2.01"}}))
        self.probe = probe.start()
        self.addCleanup(probe.stop)

    def test_audio_only_creates_blocked_native_draft(self):
        meta = native.initialize(self.project, self.audio)
        self.assertEqual(meta["format"], "portrait")
        self.assertFalse(meta["production_ready"])
        self.assertEqual(meta["brand"], "neutral")
        self.assertFalse(meta["design_manifest"]["visual_reference"]["supplied"])
        self.assertAlmostEqual(meta["production"]["duration_s"], 61 / 30)
        self.assertEqual(meta["production"]["forbidden_text"], [native.DRAFT])
        text = (self.project / "index.html").read_text()
        self.assertIn(native.DRAFT, text)
        self.assertIn('data-object="native-text"', text)
        self.assertIn('<div id="root" data-composition-id="main"', text)
        self.assertIn("gsap.timeline", text)
        self.assertIn("tl.from(", text)
        self.assertNotIn("ManFath", text)
        self.assertNotIn("__DURATION__", text)
        self.assertNotIn('dir="rtl">\n<head>', text)
        self.assertFalse((self.project / "shot-plan.json").exists())
        self.assertEqual((self.project / "assets/audio/voice.wav").read_bytes(), self.audio.read_bytes())
        self.assertEqual(self.probe.call_args.args[0][0], "ffprobe")
        self.assertIn("hyperframes@0.8.35", (self.project / "package.json").read_text())
        self.assertNotIn("--port 3009", (self.project / "package.json").read_text())
        for name in native.SUPPORT:
            self.assertEqual((self.project / name).read_bytes(), (self.canonical / name).read_bytes())

    def test_transcript_exact_bytes_and_references_are_not_slides(self):
        transcript = self.root / "timings.srt"
        transcript.write_bytes(b"\xef\xbb\xbf1\r\n00:00:00,000 --> 00:00:01,000\r\nOriginal\r\n")
        image = self.root / "reference.png"
        image.write_bytes(b"synthetic image")
        with mock.patch.object(faceless, "inspect_image", return_value=(100, 100)):
            native.initialize(self.project, self.audio, [image], transcript=transcript)
        self.assertEqual((self.project / "assets/transcript/original.srt").read_bytes(), transcript.read_bytes())
        self.assertEqual((self.project / "assets/references/ref-001.png").read_bytes(), image.read_bytes())
        records = json.loads((self.project / "native-inputs.json").read_text())["assets"]
        self.assertEqual([r["role"] for r in records[:3]], ["narration", "transcript", "reference"])
        for record in records:
            self.assertEqual(record["sha256"], hashlib.sha256((self.project / record["src"]).read_bytes()).hexdigest())
            self.assertIn("original_path", record)
        self.assertNotIn("ref-001", (self.project / "index.html").read_text())

    def test_text_led_draft_requires_real_voiceover_timing_and_pilot_review(self):
        transcript = self.root / "words.json"
        transcript.write_bytes(b'{"segments": []}\n')
        meta = native.initialize(self.project, self.audio, transcript=transcript, text_led=True)
        self.assertFalse(meta["production_ready"])
        self.assertEqual(meta["production"]["forbidden_text"], [native.DRAFT])
        self.assertEqual((self.project / "assets/transcript/original.json").read_bytes(),
                         transcript.read_bytes())
        self.assertEqual((self.project / "assets/audio/voice.wav").read_bytes(), self.audio.read_bytes())
        for name in ("BRIEF.md", "DESIGN.md"):
            guidance = (self.project / name).read_text()
            for phrase in ("Explicitly text-led", "graphics support the text",
                           "Verify real word/phrase onsets", "start_ms/end_ms are milliseconds",
                           "STOP for actual human playback approval", "export only on explicit request"):
                self.assertIn(phrase, guidance)

    def test_existing_project_is_never_overwritten(self):
        self.project.mkdir()
        manual = self.project / "index.html"
        manual.write_text("manual edits")
        with self.assertRaisesRegex(ValueError, "already exists"):
            native.initialize(self.project, self.audio)
        self.assertEqual(manual.read_text(), "manual edits")
        self.probe.assert_not_called()

    def test_new_managed_draft_is_output_owned(self):
        (self.root / "project.json").write_text("{}")
        source = self.audio.read_bytes()
        native.initialize(self.project, self.audio)
        draft = self.root / "output" / self.project.name
        self.assertTrue((draft / "index.html").is_file())
        self.assertFalse(self.project.exists())
        self.assertEqual(self.audio.read_bytes(), source)
        with self.assertRaisesRegex(ValueError, "already exists"):
            native.initialize(self.project, self.audio)

    def test_landscape_is_rejected_before_creating_project(self):
        with self.assertRaisesRegex(ValueError, "portrait only"):
            native.initialize(self.project, self.audio, format="landscape")
        self.assertFalse(self.project.exists())

    def test_missing_canonical_resource_does_not_create_project(self):
        with mock.patch.object(native, "TEMPLATE", self.root / "missing"):
            with self.assertRaises(ValueError):
                native.initialize(self.project, self.audio)
        self.assertFalse(self.project.exists())

    def test_symlinked_canonical_resource_is_rejected(self):
        template = self.root / "template"
        template.mkdir()
        (template / "index.html").symlink_to(self.audio)
        with mock.patch.object(native, "TEMPLATE", template):
            with self.assertRaisesRegex(ValueError, "without symlinks"):
                native.initialize(self.project, self.audio)
        self.assertFalse(self.project.exists())

    def test_symlinked_reference_is_rejected(self):
        image = self.root / "reference.png"
        image.symlink_to(self.audio)
        with self.assertRaisesRegex(ValueError, "without symlinks"):
            native.initialize(self.project, self.audio, [image])
        self.assertFalse(self.project.exists())

    def test_audio_without_audio_stream_is_rejected(self):
        self.probe.return_value = json.dumps({"streams": [], "format": {"duration": "2"}})
        with self.assertRaisesRegex(ValueError, "audio stream"):
            native.initialize(self.project, self.audio)
        self.assertFalse(self.project.exists())


class MergedLayoutTests(unittest.TestCase):
    def test_native_resources_resolve_inside_new_workspace(self):
        self.assertEqual(native.SUPPORT_ROOT, native.ROOT / "templates/neutral")

    def test_bundled_initializer_needs_no_private_master(self):
        import shutil
        import wave
        if not shutil.which("ffprobe"):
            self.skipTest("ffprobe required")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            audio = root / "synthetic.wav"
            with wave.open(str(audio), "wb") as stream:
                stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                stream.writeframes(b"\0\0" * 1600)
            project = root / "native"
            native.initialize(project, audio)
            for name in native.SUPPORT:
                self.assertEqual((project / name).read_bytes(), (native.SUPPORT_ROOT / name).read_bytes())
            records = json.loads((project / "native-inputs.json").read_text())
            self.assertEqual(records["starter_composition"], str(native.TEMPLATE / "index.html"))
