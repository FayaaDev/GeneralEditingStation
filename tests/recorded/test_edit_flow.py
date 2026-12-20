"""Check output routing for EDL rendering, timelines, transcripts, and grading."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class EditFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.video = root / "clip.mp4"
        self.video.touch()
        self.edl = root / "edit/edl.json"

    def test_renderer_uses_system_scratch_and_keeps_relative_source_base(self):
        from fayaaeditor.editing import render
        root = self.video.parent.resolve()
        (root / "project.json").write_text("{}")
        self.edl.parent.mkdir()
        self.edl.write_text(json.dumps({
            "sources": {"clip": "../clip.mp4"}, "output_fps": 30,
            "ranges": [{"source": "clip", "start": 0, "end": 1}],
        }))
        original = self.edl.read_bytes()
        output = root / "output" / "review.mp4"
        def composite(*args):
            args[4].write_bytes(b"rendered")
        with patch.object(sys, "argv", ["render", str(self.edl), "-o", str(output),
                                        "--no-subtitles", "--no-loudnorm"]), \
                patch.object(render, "extract_segment") as segment, \
                patch.object(render, "concat_segments") as concat, \
                patch.object(render, "build_final_composite", side_effect=composite):
            render.main()
        self.assertEqual(segment.call_args.args[0].resolve(), self.video.resolve())
        scratch = concat.call_args.args[2]
        self.assertFalse(scratch.is_relative_to(root))
        self.assertFalse(scratch.exists())
        self.assertEqual(list(self.edl.parent.iterdir()), [self.edl])
        self.assertEqual(self.edl.read_bytes(), original)
        self.assertEqual(output.read_bytes(), b"rendered")

    def test_renderer_rejects_explicit_output_outside_owner(self):
        from fayaaeditor.editing import render
        (self.video.parent / "project.json").write_text("{}")
        self.edl.parent.mkdir()
        self.edl.write_text("{}")
        with patch.object(sys, "argv", ["render", str(self.edl), "-o", str(self.video)]), \
                patch.object(render, "extract_all_segments") as extract, \
                self.assertRaises(SystemExit):
            render.main()
        extract.assert_not_called()
        self.assertEqual(self.video.read_bytes(), b"")

    def test_managed_edit_rejects_wrong_media_and_invalid_ranges(self):
        from fayaaeditor import cli

        value = {
            "sources": {"clip": "../wrong.mp4"},
            "ranges": [{"source": "clip", "start": 0, "end": 8}],
        }
        with patch.object(cli, "probe", return_value={"format": {"duration": 10}}):
            with self.assertRaisesRegex(ValueError, "current media"):
                cli.validate_edl(self.edl, self.video, value)
            value["sources"]["clip"] = "../clip.mp4"
            self.assertEqual(cli.validate_edl(self.edl, self.video, value), value)
            for start, end in [(-0.1, 1), (1, 1), (2, 1), (0, 11),
                               (0, float("inf")), (float("nan"), 1), (False, 1)]:
                with self.subTest(start=start, end=end):
                    value["ranges"] = [{"source": "clip", "start": start, "end": end}]
                    with self.assertRaisesRegex(ValueError, "time range"):
                        cli.validate_edl(self.edl, self.video, value)

    def test_timeline_defaults_to_owner_output_and_reads_legacy_transcript(self):
        from fayaaeditor.editing import timeline_view
        (self.video.parent / "project.json").write_text("{}")
        legacy = self.video.parent / "edit" / "transcripts" / "clip.json"
        legacy.parent.mkdir(parents=True)
        legacy.write_text("{}")
        with patch.object(sys, "argv", ["timeline", str(self.video), "0", "1"]), \
                patch.object(timeline_view, "render_timeline") as draw:
            timeline_view.main()
        self.assertEqual(draw.call_args.kwargs["out_path"],
                         self.video.parent.resolve() / "output/timeline/clip_0.00-1.00.png")
        self.assertEqual(draw.call_args.kwargs["transcript"], legacy.resolve())
        self.assertFalse((self.video.parent / "edit/verify").exists())

    def test_import_transcript_defaults_to_owner_output(self):
        from fayaaeditor.transcription import import_transcript
        (self.video.parent / "project.json").write_text("{}")
        transcript = self.video.parent / "original.json"
        transcript.write_text("{}")
        with patch.object(sys, "argv", ["import", str(self.video), str(transcript)]), \
                patch.object(import_transcript, "convert", return_value=[]):
            import_transcript.main()
        self.assertTrue((self.video.parent / "output/transcripts/clip.json").is_file())
        self.assertFalse(self.edl.parent.exists())
        self.assertEqual(transcript.read_text(), "{}")

    def test_grade_rejects_explicit_output_beside_managed_source(self):
        from fayaaeditor.editing import grade
        (self.video.parent / "project.json").write_text("{}")
        with patch.object(sys, "argv", ["grade", str(self.video), "-o",
                                       str(self.video.with_name("graded.mp4"))]), \
                patch.object(grade, "apply_grade") as apply, \
                self.assertRaises(SystemExit):
            grade.main()
        apply.assert_not_called()

    def test_grade_managed_cwd_rejects_external_input_output(self):
        from fayaaeditor.editing import grade
        project = self.video.parent / "managed"
        project.mkdir()
        (project / "project.json").write_text("{}")
        with patch.object(grade.Path, "cwd", return_value=project), \
                patch.object(sys, "argv", ["grade", str(self.video), "-o",
                                          str(self.video.with_name("graded.mp4"))]), \
                patch.object(grade, "apply_grade") as apply, \
                self.assertRaises(SystemExit):
            grade.main()
        apply.assert_not_called()

if __name__ == "__main__":
    unittest.main()
