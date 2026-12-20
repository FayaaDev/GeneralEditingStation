import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from fayaaeditor.editing.render import source_fps


class SourceFpsTests(unittest.TestCase):
    def test_fractional_source_rate_and_invalid_average_fallback(self):
        for stream, expected in [
            ({"avg_frame_rate": "30000/1001"}, 30000 / 1001),
            ({"avg_frame_rate": "0/0", "r_frame_rate": "25/1"}, 25),
        ]:
            with patch("fayaaeditor.editing.render.subprocess.run",
                       return_value=subprocess.CompletedProcess([], 0, json.dumps({"streams": [stream]}))):
                self.assertAlmostEqual(source_fps(Path("synthetic.mp4")), expected)

    def test_unknown_rate_is_not_silently_retimed(self):
        with patch("fayaaeditor.editing.render.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 0, '{"streams":[{"avg_frame_rate":"0/0"}]}')):
            with self.assertRaisesRegex(ValueError, "frame rate"):
                source_fps(Path("synthetic.mp4"))
