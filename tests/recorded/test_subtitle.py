"""Exercise the Python subtitle converter and burner without media tools."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]


class SubtitleTest(unittest.TestCase):
    def test_managed_attempt_subtitles_stay_in_same_attempt(self):
        from fayaaeditor.subtitles import subtitle
        (self.directory / "project.json").write_text("{}")
        attempt = self.directory / "output/subtitles-001"
        attempt.mkdir(parents=True)
        video = attempt / "master.mp4"
        video.write_bytes(b"source")
        self.assertEqual(subtitle.destination_video(video.resolve()), video.resolve())

    def test_managed_subtitle_files_and_atomic_staging_are_output_owned(self):
        from fayaaeditor.subtitles import subtitle
        (self.directory / "project.json").write_text("{}")
        source = self.directory / "source"
        source.mkdir()
        video = source / "voice.mp4"
        video.write_bytes(b"original")
        output = self.directory / "output"
        staging_paths = []
        def encode(_args, *, cwd, check):
            staging_paths.append(cwd)
            self.assertEqual(cwd.parent, output.resolve())
            (cwd / "final.mp4").write_bytes(b"subtitled")
        with patch.object(subtitle, "media_duration", return_value=10), \
                patch.object(subtitle, "video_dimensions", return_value=(1080, 1920)), \
                patch.object(subtitle.subprocess, "run", side_effect=encode):
            subtitle.main(video, self.transcript)
        self.assertEqual(list(source.iterdir()), [video])
        self.assertEqual(video.read_bytes(), b"original")
        self.assertTrue((output / "voice.srt").is_file())
        self.assertTrue((output / "voice.ass").is_file())
        self.assertEqual((output / "voice-subtitled.mp4").read_bytes(), b"subtitled")
        self.assertFalse(staging_paths[0].exists())

    def test_literal_ass_controls_are_escaped(self):
        from fayaaeditor.subtitles.subtitle import ass_text

        self.assertEqual(ass_text(r"A\NB {\fnArial}"), "A\\\u2060NB \\{\\\u2060fnArial\\}")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.video = self.directory / "clip with spaces.mp4"
        self.video.write_bytes(b"source footage must stay untouched")
        self.transcript = self.directory / "transcript.json"
        self.log = self.directory / "calls.jsonl"
        self.write_segments([
            {"text": "مرحبا 123 و٤٥٦", "offsets": {"from": 0, "to": 1250}},
            {"text": "النهاية", "offsets": {"from": 6000, "to": 7500}},
        ])
        shims = self.directory / "bin"
        shims.mkdir()
        shim = f"#!{sys.executable}\n" + '''import json, os, pathlib, sys
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["CALLS"], "a") as log:
    log.write(json.dumps([name, *args]) + "\\n")
if name == "ffmpeg":
    assert "-vf" in args, args
    video = pathlib.Path(args[args.index("-i") + 1])
    cwd = pathlib.Path.cwd()
    assert cwd.parent == video.parent, cwd
    ass = pathlib.Path("subtitles.ass").read_text()
    assert "sans-serif" in ass
    assert not pathlib.Path("fonts").exists()
    with open(os.environ["CALLS"], "a") as log:
        log.write(json.dumps(["burn-ass", ass]) + "\\n")
        log.write(json.dumps(["burn-context", str(cwd)]) + "\\n")
    pathlib.Path(args[-1]).write_bytes(b"subtitled video")
    if os.environ.get("FAIL_BURN") == "1":
        sys.exit(1)
elif name == "ffprobe":
    if any("json" in arg for arg in args):
        print(json.dumps({"format": {"duration": "10"}, "streams": [{"duration": "10", "codec_type": "video", "width": 1920, "height": 1080}]}))
    else:
        print("10")
'''
        for name in ("ffmpeg", "ffprobe"):
            path = shims / name
            path.write_text(shim, encoding="utf-8")
            path.chmod(0o755)
        self.env = dict(os.environ, PATH=f'{shims}{os.pathsep}{os.environ["PATH"]}',
                        CALLS=str(self.log), PROJECT_ROOT=str(ROOT))

    def write_segments(self, segments):
        self.transcript.write_text(json.dumps({"transcription": segments}), encoding="utf-8")

    def run_subtitle(self, *args):
        return subprocess.run([sys.executable, "-m", "fayaaeditor.subtitles.subtitle", *map(str, args)],
                              cwd=self.directory, env=self.env, capture_output=True,
                              text=True, timeout=30)

    def calls(self, name):
        rows = self.log.read_text().splitlines() if self.log.exists() else []
        return [row[1:] for line in rows if (row := json.loads(line))[0] == name]

    def test_burn_uses_edited_srt_and_skips_empty_cue(self):
        srt = ("1\n00:00:00,000 --> 00:00:01,250\nEdited 123\n  second line\n\n"
               "9\n00:00:02,000 --> 00:00:03,000\n\n\n"
               "10\n00:00:06,000 --> 00:00:07,500\nLast cue\n")
        self.video.with_suffix(".srt").write_text(srt, encoding="utf-8")
        self.video.with_suffix(".ass").write_text("old ASS must stay untouched")
        source = self.video.read_bytes()
        result = self.run_subtitle("--srt", self.video)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Skipping empty SRT cue 9", result.stderr)
        self.assertEqual(len(self.calls("ffmpeg")), 1)
        (ass_call,) = self.calls("burn-ass")
        (ass,) = ass_call
        self.assertIn(r"Edited {\fnsans-serif\b1}123{\r}\N  second line", ass)
        self.assertIn("Last cue", ass)
        self.assertEqual(ass.count("Dialogue:"), 2)
        self.assertIn("sans-serif,67.2,", ass)
        self.assertEqual(self.video.read_bytes(), source)
        self.assertEqual(self.video.with_suffix(".srt").read_text(), srt)
        self.assertEqual(self.video.with_suffix(".ass").read_text(), "old ASS must stay untouched")
        self.assertEqual(self.video.with_name(self.video.stem + "-subtitled.mp4").read_bytes(),
                         b"subtitled video")

    def test_burn_preexisting_output_stops_tools(self):
        self.video.with_suffix(".srt").write_text("edited SRT")
        output = self.video.with_name(self.video.stem + "-subtitled.mp4")
        output.write_bytes(b"existing video")
        result = self.run_subtitle("--srt", self.video)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("output already exists", result.stderr)
        self.assertEqual(output.read_bytes(), b"existing video")
        self.assertFalse(self.log.exists())

    def test_burn_missing_srt_never_renders(self):
        result = self.run_subtitle("--srt", self.video)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.video.with_suffix(".srt")), result.stderr)
        self.assertEqual(self.calls("ffmpeg"), [])

    def test_burn_failed_render_preserves_srt_and_does_not_publish(self):
        content = "1\n00:00:00,000 --> 00:00:01,000\nEdited\n"
        self.video.with_suffix(".srt").write_text(content)
        self.env["FAIL_BURN"] = "1"
        source = self.video.read_bytes()
        result = self.run_subtitle("--srt", self.video)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.video.read_bytes(), source)
        self.assertEqual(self.video.with_suffix(".srt").read_text(), content)
        self.assertFalse(self.video.with_suffix(".ass").exists())
        self.assertFalse(self.video.with_name(self.video.stem + "-subtitled.mp4").exists())
        self.assertFalse(Path(self.calls("burn-context")[0][0]).exists())

    def test_burn_invalid_cue_does_not_render(self):
        cases = [("bad timing", "invalid", "text"),
                 ("reversed", "00:00:02,000 --> 00:00:01,000", "text"),
                 ("too short", "00:00:00,000 --> 00:00:00,001", "text"),
                 ("past end", "00:00:01,000 --> 00:00:11,000", "text"),
                 ("empty only", "00:00:00,000 --> 00:00:01,000", "")]
        for name, timing, text in cases:
            with self.subTest(name=name):
                content = f"1\n{timing}\n{text}\n"
                self.video.with_suffix(".srt").write_text(content)
                result = self.run_subtitle("--srt", self.video)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.calls("ffmpeg"), [])
                self.assertEqual(self.video.with_suffix(".srt").read_text(), content)
                self.assertFalse(self.video.with_name(self.video.stem + "-subtitled.mp4").exists())

    def assert_no_outputs(self, video):
        for suffix in (".srt", ".ass"):
            self.assertFalse(video.with_suffix(suffix).exists())
        self.assertFalse(video.with_name(video.stem + "-subtitled.mp4").exists())

    def test_full_length_burn_and_subtitle_format(self):
        video = self.directory / "second 'quote:back\\slash.mp4"
        source = b"source footage"
        video.write_bytes(source)
        result = self.run_subtitle(video, self.transcript)
        self.assertEqual(result.returncode, 0, result.stderr)
        (burn,) = self.calls("ffmpeg")
        (context_call,) = self.calls("burn-context")
        (context,) = context_call
        self.assertEqual(video.read_bytes(), source)
        for option in ("-ss", "-t", "-to", "-shortest", "-an"):
            self.assertNotIn(option, burn)
        self.assertEqual(burn[burn.index("-i") + 1], str(video.resolve()))
        self.assertEqual(burn[burn.index("-vf") + 1],
                         "ass=filename=subtitles.ass")
        maps = [burn[index + 1] for index, arg in enumerate(burn) if arg == "-map"]
        self.assertEqual(maps, ["0:v:0", "0:a?"])
        for option, value in (("-c:v", "libx264"), ("-crf", "18"),
                              ("-preset", "medium"), ("-c:a", "copy"),
                              ("-movflags", "+faststart")):
            self.assertEqual(burn[burn.index(option) + 1], value)
        render_directory = Path(context)
        self.assertEqual(render_directory.parent, video.parent.resolve())
        self.assertEqual(Path(burn[-1]), render_directory / "final.mp4")
        self.assertFalse(render_directory.exists(), "temporary render should be cleaned up")
        self.assertEqual(video.with_name(video.stem + "-subtitled.mp4").read_bytes(),
                         b"subtitled video")
        srt = video.with_suffix(".srt").read_text(encoding="utf-8")
        self.assertIn("00:00:00,000 --> 00:00:01,250", srt)
        self.assertIn("00:00:06,000 --> 00:00:07,500", srt)
        self.assertIn("مرحبا 123 و٤٥٦", srt)
        ass = video.with_suffix(".ass").read_text(encoding="utf-8")
        self.assertEqual(self.calls("burn-ass"), [[ass]])
        self.assertIn("sans-serif", ass)
        style = next(line for line in ass.splitlines() if line.startswith("Style:"))
        self.assertEqual(style.split(",")[2], "67.2")
        self.assertEqual(style.split(",")[16], "5")
        self.assertIn(r"{\fnsans-serif\b1}123{\r}", ass)
        self.assertIn("٤٥٦", ass)
        self.assertNotIn(r"{\fnsans-serif\b1}٤٥٦", ass)

    def test_invalid_segments_refuse_both_outputs(self):
        valid = {"text": "valid first cue", "offsets": {"from": 0, "to": 500}}
        invalid = [
            ("empty", "", 1000, 2000),
            ("whitespace", "  ", 1000, 2000),
            ("negative", "bad", -1, 2000),
            ("zero duration", "bad", 1000, 1000),
            ("reversed", "bad", 2000, 1000),
            ("fractional", "bad", 1000.5, 2000),
            ("string", "bad", "1000", 2000),
            ("boolean", "bad", True, 2000),
            ("nonfinite", "bad", 1000, float("inf")),
            ("out of order", "bad", 0, 100),
            ("past duration", "bad", 1000, 10201),
        ]
        for name, text, start, end in invalid:
            with self.subTest(case=name):
                self.write_segments([valid, {"text": text, "offsets": {"from": start, "to": end}}])
                before = self.video.read_bytes()
                result = self.run_subtitle(self.video, self.transcript)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assert_no_outputs(self.video)
                self.assertEqual(self.video.read_bytes(), before)

    def test_preexisting_output_is_untouched_and_preflight_stops_tools(self):
        outputs = [self.video.with_suffix(".srt"), self.video.with_suffix(".ass"),
                   self.video.with_name(self.video.stem + "-subtitled.mp4")]
        for output in outputs:
            with self.subTest(output=output.name):
                output.write_bytes(b"existing subtitle")
                before = self.video.read_bytes()
                result = self.run_subtitle(self.video, self.transcript)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertEqual(output.read_bytes(), b"existing subtitle")
                for other in outputs:
                    if other != output:
                        self.assertFalse(other.exists())
                self.assertEqual(self.video.read_bytes(), before)
                self.assertEqual(self.calls("ffmpeg"), [])
                output.unlink()

    def test_failed_burn_does_not_publish_video_or_change_source(self):
        self.env["FAIL_BURN"] = "1"
        before = self.video.read_bytes()
        result = self.run_subtitle(self.video, self.transcript)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.video.read_bytes(), before)
        self.assertFalse(self.video.with_name(self.video.stem + "-subtitled.mp4").exists())
        self.assertTrue(self.video.with_suffix(".srt").exists())
        self.assertTrue(self.video.with_suffix(".ass").exists())
        self.assertEqual(len([args for args in self.calls("ffmpeg") if "-vf" in args]), 1)
        contexts = self.calls("burn-context")
        self.assertEqual(len(contexts), 1)
        self.assertFalse(Path(contexts[0][0]).exists(), "failed render should be cleaned up")


if __name__ == "__main__":
    unittest.main()
