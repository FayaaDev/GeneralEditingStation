"""Public CLI exposes manual native authoring, not the legacy slideshow."""

import contextlib
import io
from pathlib import Path
import unittest
from unittest import mock

from fayaaeditor.rendering import cli, native


class FacelessCliTests(unittest.TestCase):
    def call(self, argv):
        with contextlib.redirect_stdout(io.StringIO()):
            return cli.main(argv)

    def test_explicit_references_are_forwarded_without_shell_interpolation(self):
        with mock.patch.object(native, "initialize") as initialize:
            code = self.call(["faceless-init", "videos/example", "--audio", "a voice.wav",
                              "--images", "a;picture.jpg", "two.png", "--format", "portrait"])
        self.assertEqual(code, 0)
        initialize.assert_called_once_with("videos/example", "a voice.wav", ["a;picture.jpg", "two.png"],
                                          format="portrait", transcript=None)

    def test_only_audio_is_required(self):
        with mock.patch.object(native, "initialize") as initialize:
            self.assertEqual(self.call(["faceless-init", "videos/example", "--audio", "voice.wav"]), 0)
        initialize.assert_called_once_with("videos/example", "voice.wav", [], format="portrait", transcript=None)

    def test_transcript_is_forwarded(self):
        with mock.patch.object(native, "initialize") as initialize:
            self.call(["faceless-init", "videos/example", "--audio", "voice.wav", "--transcript", "words.srt"])
        self.assertEqual(initialize.call_args.kwargs["transcript"], "words.srt")

    def test_removed_routes_and_landscape_are_rejected(self):
        for argv in (["faceless-build", "videos/example"], ["faceless-check", "videos/example"],
                     ["faceless-transcribe", "videos/example"],
                     ["faceless-init", "videos/example", "--audio", "a.wav", "--format", "landscape"],
                     ["faceless-init", "videos/example"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.build_parser().parse_args(argv)

    def test_bad_input_is_a_clear_nonzero_exit(self):
        with mock.patch.object(native, "initialize", side_effect=ValueError("missing narration")):
            self.assertEqual(self.call(["faceless-init", "videos/example", "--audio", "a.wav"]), 1)

    def test_native_starter_is_self_contained(self):
        root = Path(__file__).resolve().parents[4]
        self.assertEqual(native.TEMPLATE, root / "templates/neutral")
        for name in ("index.html", "package.json", "hyperframes.json"):
            self.assertTrue((native.TEMPLATE / name).is_file(), name)
        self.assertIn("gsap.timeline", (native.TEMPLATE / "index.html").read_text())
