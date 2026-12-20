import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "import_transcript", Path(__file__).resolve().parents[2] / "src/fayaaeditor/transcription/import_transcript.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(MODULE)


class ConvertTest(unittest.TestCase):
    def test_normalizes_whisper_subword_tokens(self):
        token = lambda text, start, end: {
            "text": text,
            "timestamps": {"from": str(start), "to": str(end)},
            "offsets": {"from": start, "to": end},
        }
        data = {
            "result": {"language": "ar"},
            "transcription": [
                {
                    "text": " مرحبا عالم",
                    "timestamps": {"from": "0", "to": "300"},
                    "offsets": {"from": 0, "to": 300},
                    "tokens": [
                        token("[_BEG_]", 0, 0),
                        token(" مرح", 0, 100),
                        token("با", 100, 200),
                        token(" عالم", 200, 300),
                    ],
                }
            ],
        }

        result = MODULE.normalize_whisper(data, "clip.mp4")

        self.assertEqual(result["language"], "ar")
        self.assertEqual(result["source"], "clip.mp4")
        self.assertEqual(
            result["segments"][0]["words"],
            [
                {
                    "word": "مرحبا",
                    "start": "0",
                    "end": "200",
                    "start_ms": 0,
                    "end_ms": 200,
                },
                {
                    "word": "عالم",
                    "start": "200",
                    "end": "300",
                    "start_ms": 200,
                    "end_ms": 300,
                },
            ],
        )

    def test_converts_words_to_cached_schema(self):
        data = {
            "source": "clip.mp4",
            "segments": [
                {"words": [{"word": "مرحبا", "start_ms": 120, "end_ms": 540}]}
            ],
        }
        with patch.object(MODULE, "media_duration", return_value=1.0):
            self.assertEqual(
                MODULE.convert(data, Path("clip.mp4")),
                [{"type": "word", "text": "مرحبا", "start": 0.12, "end": 0.54}],
            )

    def test_applies_timestamp_offset(self):
        data = {
            "source": "clip.mp4",
            "timestamp_offset_ms": 5054,
            "segments": [
                {"words": [{"word": "مرحبا", "start_ms": 0, "end_ms": 420}]}
            ],
        }
        with patch.object(MODULE, "media_duration", return_value=6.0):
            self.assertEqual(
                MODULE.convert(data, Path("clip.mp4")),
                [{"type": "word", "text": "مرحبا", "start": 5.054, "end": 5.474}],
            )

    def test_rejects_negative_timestamp_after_offset(self):
        data = {
            "source": "clip.mp4",
            "segments": [
                {"words": [{"word": "خطأ", "start_ms": 100, "end_ms": 200}]}
            ],
        }
        with self.assertRaisesRegex(ValueError, "negative timestamp"):
            MODULE.convert(data, Path("clip.mp4"), -201)

    def test_accepts_zero_duration_word(self):
        data = {
            "source": "clip.mp4",
            "segments": [
                {"words": [{"word": "لحظة", "start_ms": 120, "end_ms": 120}]}
            ],
        }
        with patch.object(MODULE, "media_duration", return_value=1.0):
            self.assertEqual(
                MODULE.convert(data, Path("clip.mp4")),
                [{"type": "word", "text": "لحظة", "start": 0.12, "end": 0.12}],
            )

    def test_rejects_negative_duration_word(self):
        data = {
            "source": "clip.mp4",
            "segments": [
                {"words": [{"word": "خطأ", "start_ms": 120, "end_ms": 119}]}
            ],
        }
        with patch.object(MODULE, "media_duration", return_value=1.0):
            with self.assertRaisesRegex(ValueError, "negative duration"):
                MODULE.convert(data, Path("clip.mp4"))


if __name__ == "__main__":
    unittest.main()
