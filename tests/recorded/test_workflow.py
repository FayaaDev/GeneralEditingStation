"""Exercise cleanup, silence cuts, EDL rendering, and subtitle burn with real media."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fayaaeditor.projects import store


class WorkflowTest(unittest.TestCase):
    def test_real_media_pipeline(self):
        for tool in ("ffmpeg", "ffprobe", "auto-editor"):
            self.assertIsNotNone(shutil.which(tool), f"workflow prerequisite missing: {tool}")

        with tempfile.TemporaryDirectory(prefix="scribe-workflow-") as directory:
            root = Path(directory)
            env = dict(os.environ, TMPDIR=str(root))

            def run(*args, binary=False):
                result = subprocess.run(
                    list(map(str, args)), cwd=root, env=env,
                    capture_output=True, text=not binary, timeout=120,
                )
                self.assertEqual(
                    result.returncode, 0,
                    f"Command: {args}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}",
                )
                return result.stdout

            def probe(video):
                return json.loads(run(
                    "ffprobe", "-v", "error", "-show_streams", "-show_format",
                    "-of", "json", video,
                ))

            def tiktok(*args):
                run(sys.executable, "-m", "fayaaeditor.cli", *args)

            def duration(video):
                return float(probe(video)["format"]["duration"])

            def audio_hashes(video):
                packets = json.loads(run(
                    "ffprobe", "-v", "error", "-select_streams", "a:0",
                    "-show_packets", "-show_data_hash", "sha256",
                    "-show_entries", "packet=data_hash", "-of", "json", video,
                ))["packets"]
                self.assertTrue(packets, "expected encoded audio packets")
                return [packet["data_hash"] for packet in packets]

            project = store.create("workflow", "recording", root)
            source = project / "source/source.mp4"
            run(
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "color=c=black:s=640x360:r=25:d=3", "-f", "lavfi", "-i",
                "aevalsrc=if(between(t\\,1\\,2)\\,0\\,0.5*sin(2*PI*440*t)):s=48000:d=3",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-t", "3", source,
            )
            source_hash = hashlib.sha256(source.read_bytes()).digest()
            store.add_source(project, source)
            tiktok("audio", project, "--cut-silence")
            tight, _ = store.selected_media(project, store.load(project), "edit")
            tight_info = probe(tight)
            self.assertGreaterEqual(float(tight_info["format"]["duration"]), 2)
            self.assertLessEqual(float(tight_info["format"]["duration"]), 2.7)
            streams = {stream["codec_type"]: stream for stream in tight_info["streams"]}
            self.assertAlmostEqual(
                float(streams["video"]["duration"]),
                float(streams["audio"]["duration"]), delta=0.08,
            )

            transcript = root / "tight-words.json"
            transcript.write_text(json.dumps({
                "source": "tight.mp4", "language": "ar",
                "segments": [{"words": [
                    {"word": "مرحبا", "start_ms": 0, "end_ms": 200},
                    {"word": "123", "start_ms": 200, "end_ms": 300},
                ]}],
            }), encoding="utf-8")
            tiktok("transcribe", project, "--transcript", transcript)
            data = store.load(project)
            attempt = store.local(project, data["stages"]["transcribe"]["attempt"])
            self.assertTrue((attempt / "takes_packed.md").is_file())
            self.assertTrue(json.loads((attempt / "transcripts/tight.json").read_text()))

            edl = store.saved_edit(project, data, "edl.json")
            edl.parent.mkdir(parents=True)
            edl.write_text(json.dumps({
                "sources": {"tight": os.path.relpath(tight, edl.parent)},
                "ranges": [{"source": "tight", "start": 0, "end": 1.5}],
                "output_width": 640, "output_height": 360,
                "subtitle_images_manifest": "must-not-read.json",
                "subtitles": "must-not-read.srt",
            }))
            original_edl = edl.read_bytes()
            tiktok("edit", project)
            self.assertEqual(edl.read_bytes(), original_edl)
            final, _ = store.selected_media(project, store.load(project), "subtitles")
            from fayaaeditor.editing.render import source_fps
            self.assertEqual(source_fps(final), source_fps(tight))
            self.assertAlmostEqual(duration(final), 1.5, delta=0.08)
            self.assertFalse(final.with_suffix(".srt").exists())
            self.assertFalse(final.with_suffix(".ass").exists())

            shims = root / "bin"
            shims.mkdir()
            whisper = shims / "whisper-cli"
            whisper.write_text(
                f"#!{sys.executable}\n"
                "import json, pathlib, sys\n"
                "output = pathlib.Path(sys.argv[sys.argv.index('-of') + 1] + '.json')\n"
                "output.write_text(json.dumps({'transcription': ["
                "{'text': '\u0645\u0631\u062d\u0628\u0627 123', 'offsets': {'from': 0, 'to': 1000}}"
                "]}), encoding='utf-8')\n",
                encoding="utf-8",
            )
            whisper.chmod(0o755)
            model = root / "dummy-model.bin"
            model.touch()
            env.update(PATH=f"{shims}{os.pathsep}{env['PATH']}", WHISPER_MODEL=str(model))
            tiktok("subtitles", project)
            data = store.load(project)
            attempt = store.local(project, data["stages"]["subtitles"]["attempt"])
            self.assertEqual((attempt / "master.srt").read_text(encoding="utf-8"),
                             "1\n00:00:00,000 --> 00:00:01,000\nمرحبا 123\n")
            ass = (attempt / "master.ass").read_text(encoding="utf-8")
            self.assertIn("Dialogue: 0,0:00:00.00,0:00:01.00", ass)
            self.assertIn("مرحبا", ass)
            self.assertIn(r"{\fnsans-serif\b1}123{\r}", ass)
            subtitled = project / "output/review.mp4"
            self.assertAlmostEqual(duration(subtitled), 1.5, delta=0.08)
            self.assertEqual(audio_hashes(final), audio_hashes(subtitled))

            # White subtitle pixels on a black source prove the real burn happened.
            def bright_pixels(video):
                frame = run(
                    "ffmpeg", "-v", "error", "-ss", "0.5", "-i", video,
                    "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-",
                    binary=True,
                )
                self.assertEqual(len(frame), 640 * 360)
                return sum(pixel > 200 for pixel in frame)

            self.assertEqual(bright_pixels(final), 0)
            self.assertGreater(bright_pixels(subtitled), 0)
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), source_hash)


if __name__ == "__main__":
    unittest.main()
