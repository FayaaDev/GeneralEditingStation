"""Verify the smooth gate preserves speech and attenuates quiet audio."""

import struct
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from fayaaeditor.editing.render import gate_filter


class AudioGateTest(unittest.TestCase):
    def test_stereo_smooth_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.wav"
            output = Path(tmp) / "output.wav"
            with wave.open(str(source), "wb") as wav:
                wav.setnchannels(2)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(struct.pack("<hh", 160, 160) * 4800)
                wav.writeframes(struct.pack("<hh", 640, 640) * 4800)

            subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(source), "-af",
                  gate_filter(-42), "-c:a", "pcm_s16le", str(output)],
                check=True, capture_output=True,
            )
            with wave.open(str(output), "rb") as wav:
                self.assertEqual(wav.getnchannels(), 2)
                wav.setpos(3200)
                quiet = struct.unpack("<hh", wav.readframes(1))
                wav.setpos(8000)
                speech = struct.unpack("<hh", wav.readframes(1))
            self.assertTrue(all(abs(sample) < 20 for sample in quiet), quiet)
            self.assertTrue(all(sample > 500 for sample in speech), speech)

            subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(source), "-af",
                 gate_filter(-42), "-c:a", "aac", str(Path(tmp) / "output.m4a")],
                check=True, capture_output=True,
            )


if __name__ == "__main__":
    unittest.main()
