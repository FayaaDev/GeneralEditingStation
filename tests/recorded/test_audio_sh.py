import array
import hashlib
import json
import math
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[2] / "src/fayaaeditor/audio/audio.sh"


def run(*args):
    return subprocess.run(args, check=True, capture_output=True)


def probe(path, *options):
    return json.loads(run("ffprobe", "-v", "error", *options, "-of", "json", str(path)).stdout)


class AudioScriptTest(unittest.TestCase):
    def test_cleans_audio_then_trims_video(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            output = source.with_name("tight.mp4")
            run(
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "testsrc2=size=160x90:rate=25:duration=3",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=1",
                "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=1",
                "-filter_complex", "[1:a][2:a][3:a]concat=n=3:v=0:a=1[a]",
                "-map", "0:v", "-map", "[a]", "-c:v", "mpeg4", "-c:a", "aac", str(source),
            )
            original_hash = hashlib.sha256(source.read_bytes()).digest()
            run("bash", str(SCRIPT), str(source))
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), original_hash)
            streams = probe(output, "-show_streams")["streams"]
            self.assertEqual([s["codec_type"] for s in streams], ["video", "audio"])
            self.assertEqual(streams[1]["codec_name"], "aac")
            for stream in streams:
                self.assertAlmostEqual(float(stream["start_time"]), 0, delta=0.025)
            self.assertLess(float(streams[0]["duration"]), 3)
            self.assertAlmostEqual(
                float(streams[0]["duration"]), float(streams[1]["duration"]), delta=0.025,
            )
            audio = source.with_name("extracted.m4a")
            run("bash", str(SCRIPT), str(source), str(audio))
            samples = array.array("f", run(
                "ffmpeg", "-v", "error", "-i", str(audio), "-map", "0:a:0",
                "-f", "f32le", "-ac", "1", "-ar", "48000", "-",
            ).stdout)
            def rms(start, end):
                window = samples[int(start * 48000):int(end * 48000)]
                return math.sqrt(sum(s * s for s in window) / len(window))
            self.assertGreater(rms(0.2, 0.8), 0.01)
            self.assertLess(rms(1.2, 1.8), 0.001)
            self.assertGreater(rms(2.2, 2.8), 0.01)

            cleaned_hash = hashlib.sha256(output.read_bytes()).digest()
            for destination in (output, source):
                result = subprocess.run(
                    ["bash", str(SCRIPT), str(source), str(destination)], capture_output=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"Output already exists or matches input", result.stderr)
            self.assertEqual(hashlib.sha256(output.read_bytes()).digest(), cleaned_hash)
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), original_hash)
            self.assertEqual([s["codec_type"] for s in probe(audio, "-show_streams")["streams"]], ["audio"])

    def test_audio_only_defaults_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "tone.wav"
            run("ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "sine=duration=3", str(source))
            run("bash", str(SCRIPT), str(source))
            output = source.with_name("tone-clean.m4a")
            self.assertAlmostEqual(float(probe(output, "-show_format")["format"]["duration"]), 3, delta=0.025)
            for args, message in (
                ([], b"Usage:"),
                ([str(source.with_name("missing.mp4"))], b"Input not found:"),
                ([str(source), str(source.with_suffix(".txt"))], b"Output must end in"),
            ):
                with self.subTest(args=args):
                    result = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(message, result.stderr)

    def test_trim_failure_does_not_write_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.mp4"
            output = root / "tight.mp4"
            run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=d=1",
                "-f", "lavfi", "-i", "sine=d=1", "-c:v", "mpeg4", "-c:a", "aac", str(source))
            binary = root / "auto-editor"
            binary.write_text('#!/bin/bash\nprintf partial > "$8"\nexit "${FAIL:-0}"\n')
            binary.chmod(0o755)
            env = dict(os.environ, PATH=f'{root}:{os.environ["PATH"]}', FAIL="1")
            result = subprocess.run(["bash", str(SCRIPT), str(source), str(output)], env=env,
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
