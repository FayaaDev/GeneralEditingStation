"""Verify libass resolves the neutral subtitle font."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from fayaaeditor.editing.render import SUB_FORCE_STYLE


class RenderFontTest(unittest.TestCase):
    def test_system_font_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            srt = Path(tmp) / "captions.srt"
            srt.write_text("1\n00:00:00,000 --> 00:00:00,500\nمرحبا\n")
            result = subprocess.run(
                ["ffmpeg", "-hide_banner", "-f", "lavfi", "-i", "color=s=320x240:d=0.5",
                 "-vf", f"subtitles='{srt}':force_style='{SUB_FORCE_STYLE}'",
                 "-f", "null", "-"],
                check=True, capture_output=True, text=True,
            )
            self.assertRegex(result.stderr, r"fontselect: \(sans-serif, 700, 0\) -> ")


if __name__ == "__main__":
    unittest.main()
