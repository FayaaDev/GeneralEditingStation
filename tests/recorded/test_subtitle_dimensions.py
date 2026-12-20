import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from fayaaeditor.subtitles.subtitle import make_ass, video_dimensions


class SubtitleDimensionsTests(unittest.TestCase):
    def test_default_landscape_is_backward_compatible(self):
        text = make_ass([(0, 1000, "123")])
        self.assertIn("PlayResX: 1920\nPlayResY: 1080", text)
        self.assertIn(",67.2,", text)
        self.assertIn(",5,0,2,80,80,60,-1", text)

    def test_portrait_keeps_short_side_scale_and_avoids_controls(self):
        text = make_ass([(0, 1000, "123")], 1080, 1920)
        self.assertIn("PlayResX: 1080\nPlayResY: 1920", text)
        self.assertIn(",67.2,", text)
        self.assertIn(",80,180,538,-1", text)
        self.assertIn(r"{\fnsans-serif\b1}123{\r}", text)
        with self.assertRaises(ValueError):
            make_ass([], 0, 1920)

    def test_probe_uses_display_orientation(self):
        stream = {"width": 1920, "height": 1080, "side_data_list": [{"rotation": -90}]}
        with patch("fayaaeditor.subtitles.subtitle.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 0, json.dumps({"streams": [stream]}))):
            self.assertEqual(video_dimensions(Path("synthetic.mp4")), (1080, 1920))

    def test_triple_size_and_automatic_bidi_preserve_logical_word_order(self):
        text = make_ass([(0, 3180, "تقريبا نخلص 50 تيكت في ثلاث ثواني")],
                        1080, 1920, font_scale=3)
        style = next(line for line in text.splitlines() if line.startswith("Style: Default,"))
        self.assertEqual(float(style.split(",")[2]), 201.6)
        self.assertEqual(float(style.split(",")[16]), 15)
        self.assertTrue(style.endswith(",-1"))
        self.assertIn(r"تقريبا نخلص {\fnsans-serif\b1}50{\r} تيكت في ثلاث ثواني", text)
        for scale in (0, -1, float("nan"), float("inf")):
            with self.subTest(scale=scale), self.assertRaises(ValueError):
                make_ass([], font_scale=scale)
