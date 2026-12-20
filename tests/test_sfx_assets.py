"""Verify the shipped library, including distinct letter recordings."""
import hashlib
import json
import math
from pathlib import Path
import unittest
import wave


LIBRARY = Path(__file__).resolve().parents[1] / "assets" / "audio" / "sfx"


class SoundAssetsTests(unittest.TestCase):
    def test_catalog_matches_shipped_audio(self):
        catalog = json.loads((LIBRARY / "catalog.json").read_text())
        sounds = catalog["sounds"]
        self.assertEqual(catalog["version"], 1)
        self.assertEqual(len({sound["id"] for sound in sounds}), len(sounds))
        self.assertEqual({sound["file"] for sound in sounds},
                         {path.relative_to(LIBRARY).as_posix() for path in LIBRARY.rglob("*")
                          if path.is_file() and path.suffix.lower() in {".wav", ".mp3"}})
        self.assertEqual({sound["category"] for sound in sounds},
                         {"keyboard", "marker", "transition"})
        for sound in sounds:
            with self.subTest(sound=sound["id"]):
                path = (LIBRARY / sound["file"]).resolve()
                self.assertTrue(path.is_relative_to(LIBRARY.resolve()))
                self.assertTrue(path.is_file())
                self.assertTrue(math.isfinite(sound["duration"]))
                self.assertGreater(sound["duration"], 0)
                self.assertEqual(sound["license"], "CC0-1.0")
                self.assertEqual(path.suffix, ".wav")
                self.assertTrue(sound["source"].startswith("https://"))
                with wave.open(str(path)) as audio:
                    self.assertEqual(audio.getframerate(), 48000)
                    self.assertGreater(audio.getnframes(), 0)
                    duration = audio.getnframes() / audio.getframerate()
                    self.assertAlmostEqual(sound["duration"], duration, places=5)
                    self.assertTrue(any(audio.readframes(audio.getnframes())))
                self.assertGreaterEqual(sound.get("sync", 0), 0)
                self.assertLess(sound.get("sync", 0), duration)

    def test_letters_are_distinct_and_special_keys_exist(self):
        sounds = {sound["id"]: sound for sound in
                  json.loads((LIBRARY / "catalog.json").read_text())["sounds"]}
        hashes = set()
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            path = LIBRARY / sounds[f"keyboard.Key{letter}"]["file"]
            with wave.open(str(path)) as audio:
                hashes.add(hashlib.sha256(audio.readframes(audio.getnframes())).hexdigest())
        self.assertEqual(len(hashes), 26)
        for key in ("Enter", "Backspace", "Delete", "Space"):
            self.assertIn(f"keyboard.{key}", sounds)


if __name__ == "__main__":
    unittest.main()
