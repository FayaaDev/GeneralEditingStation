import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fayaaeditor.transcription.import_transcript import convert
from fayaaeditor.transcription import transcribe_chunks


class ChunkTranscriptionTest(unittest.TestCase):
    def test_splits_at_midpoint_of_long_pause_and_restores_source_time(self):
        log = ("silence_start: 3.0\nsilence_end: 9.0\n"
               "silence_start: 10.0\nsilence_end: 10.5\n")
        self.assertEqual(transcribe_chunks.split_points(log), [6000])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav = root / "clip.wav"
            with wave.open(str(wav), "wb") as audio:
                audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                audio.writeframes(b"\0" * 16000 * 16 * 2)
            output = root / "words.json"
            starts = []
            scratch = []

            def run(command, **kwargs):
                if "-af" in command:
                    return type("Result", (), {"stderr": log})()
                if command[0] == "ffmpeg":
                    starts.append(command[command.index("-ss") + 1])
                    scratch.append(Path(command[-1]).parent)
                else:
                    target = Path(command[command.index("-of") + 1] + ".json")
                    target.write_text(json.dumps({
                        "result": {"language": "ar"},
                        "transcription": [{"text": " كلمة", "timestamps": {"from": "", "to": ""},
                                           "offsets": {"from": 100, "to": 300},
                                           "tokens": [{"text": " كلمة", "timestamps": {"from": "", "to": ""},
                                                       "offsets": {"from": 100, "to": 300}}]}],
                    }))

            with patch.object(transcribe_chunks.subprocess, "run", side_effect=run), \
                patch("fayaaeditor.transcription.import_transcript.media_duration", return_value=16):
                transcribe_chunks.main(root / "clip.mp4", wav, root / "model", output)
                words = convert(json.loads(output.read_text()), root / "clip.mp4")

            self.assertEqual(starts, ["0.0", "6.0"])
            self.assertTrue(all(not path.is_relative_to(root) for path in scratch))
            self.assertTrue(all(not path.exists() for path in scratch))
            data = json.loads(output.read_text())
            self.assertEqual(data["timestamp_offset_ms"], 0)
            self.assertEqual([(s["words"][0]["start_ms"], s["words"][0]["end_ms"])
                              for s in data["segments"]], [(100, 300), (6100, 6300)])
            self.assertEqual([(w["start"], w["end"]) for w in words],
                             [(0.1, 0.3), (6.1, 6.3)])

    def test_rejects_reversed_timing_without_writing_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav = root / "clip.wav"
            with wave.open(str(wav), "wb") as audio:
                audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                audio.writeframes(b"\0" * 32000)
            output = root / "words.json"

            def run(command, **kwargs):
                if "-af" in command:
                    return type("Result", (), {"stderr": ""})()
                if command[0] == "whisper-cli":
                    target = Path(command[command.index("-of") + 1] + ".json")
                    target.write_text(json.dumps({
                        "result": {"language": "ar"},
                        "transcription": [{"text": " خطأ", "timestamps": {"from": "", "to": ""},
                                           "offsets": {"from": 200, "to": 100},
                                           "tokens": [{"text": " خطأ", "timestamps": {"from": "", "to": ""},
                                                       "offsets": {"from": 200, "to": 100}}]}],
                    }))

            with patch.object(transcribe_chunks.subprocess, "run", side_effect=run):
                with self.assertRaisesRegex(ValueError, "negative duration"):
                    transcribe_chunks.main(root / "clip.mp4", wav, root / "model", output)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
