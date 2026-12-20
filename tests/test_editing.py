"""Editing checks with disposable frames and no external media tools."""

import builtins
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from fayaaeditor.editing import render, timeline_view


class EditingTests(unittest.TestCase):
    def test_bundled_grade_import_failure_is_not_hidden(self):
        original = builtins.__import__

        def import_module(name, *args, **kwargs):
            if name == "fayaaeditor.editing.grade":
                raise RuntimeError("broken bundled grade")
            return original(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=import_module):
            with self.assertRaisesRegex(RuntimeError, "broken bundled grade"):
                runpy.run_path(render.__file__)

    def test_timeline_expands_to_keep_full_height_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            frame = root / "frame.png"
            Image.new("RGB", (320, 180), "red").save(frame)
            for count in (2, 10):
                with self.subTest(count=count):
                    output = root / f"timeline-{count}.png"
                    with patch.object(timeline_view, "extract_frames", return_value=[frame] * count), \
                         patch.object(timeline_view, "compute_envelope", return_value=[]):
                        timeline_view.render_timeline(frame, 0, 1, output, count, None)
                    with Image.open(output) as image:
                        self.assertEqual(image.width, max(1920, count * 320 + (count - 1) * 4 + 100))
                        for index in range(count):
                            x = 50 + index * 324
                            self.assertEqual(image.getpixel((x, 50)), (255, 0, 0))
                            self.assertEqual(image.getpixel((x + 319, 229)), (255, 0, 0))


if __name__ == "__main__":
    unittest.main()
