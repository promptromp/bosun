"""tools/phone_gallery.py: the phone's screenshot gallery as one HTML page, from GalleryUITests' pictures."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import phone_gallery


class PhoneGalleryTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def picture(self, name: str, size: tuple[int, int] = (750, 1334)) -> Path:
        path = self.dir / name
        Image.new("RGB", size, (20, 38, 59)).save(path)
        return path

    def run_main(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = phone_gallery.main([str(self.dir), *args])
        return code, out.getvalue(), err.getvalue()

    def test_a_name_says_where_the_picture_goes(self) -> None:
        shot = phone_gallery.parse(Path("ipad-narrow-largest-dark-waiting-3.png"))
        assert shot is not None
        self.assertEqual(
            (shot.device, shot.size, shot.shade, shot.screen, shot.page),
            ("ipad-narrow", "largest", "dark", "waiting", 3),
        )
        # A screen's own name may have hyphens: such pictures were once left out of the page.
        hyphens = phone_gallery.parse(Path("iphone-default-light-diagnostics-send-failed-0.png"))
        assert hyphens is not None
        self.assertEqual((hyphens.screen, hyphens.page), ("diagnostics-send-failed", 0))
        self.assertIsNone(phone_gallery.parse(Path("task-6-waiting-default.png")))
        self.assertIsNone(phone_gallery.parse(Path("iphone-huge-light-waiting-0.png")))

    def test_columns_read_device_then_size_then_appearance(self) -> None:
        names = [
            "ipad-narrow-largest-light-a-0.png",
            "iphone-largest-dark-a-0.png",
            "iphone-default-light-a-0.png",
            "ipad-default-light-a-0.png",
        ]
        shots = [s for s in map(phone_gallery.parse, map(Path, names)) if s is not None]
        self.assertEqual(
            phone_gallery.columns(shots),
            [
                ("ipad", "default", "light"),
                ("iphone", "default", "light"),
                ("iphone", "largest", "dark"),
                ("ipad-narrow", "largest", "light"),
            ],
        )

    def test_the_page_holds_every_picture_scaled_down(self) -> None:
        self.picture("iphone-default-light-waiting-0.png")
        self.picture("iphone-default-light-waiting-1.png")
        self.picture("iphone-largest-dark-history-0.png")
        (self.dir / "notes.txt").write_text("x")
        self.picture("stray.png")
        code, out, _ = self.run_main("--width", "100")
        self.assertEqual(code, 0)
        self.assertIn("(3 pictures) (1 other files skipped)", out)
        page = (self.dir / "gallery.html").read_text()
        self.assertEqual(page.count("data:image/jpeg;base64,"), 3)
        self.assertIn("<h2>history</h2>", page)
        self.assertIn("<th>iphone · largest · dark</th>", page)
        self.assertIn("alt='waiting page 1'", page)
        # A column without the screen says so, rather than leaving a gap that reads as a missing picture.
        self.assertIn("<span class=page>none</span>", page)

    def test_a_picture_is_scaled_to_the_width(self) -> None:
        import base64

        url = phone_gallery.jpeg(self.picture("x.png", (750, 1334)), 150)
        with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as image:
            self.assertEqual(image.size, (150, 267))
            self.assertEqual(image.format, "JPEG")

    def test_an_empty_folder_fails_in_one_line(self) -> None:
        code, _, err = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual(err.strip(), f"phone_gallery.py: no gallery picture in {self.dir}")

    def test_the_out_option_names_the_page(self) -> None:
        self.picture("iphone-default-light-waiting-0.png")
        target = self.dir / "sub.html"
        code, out, _ = self.run_main("--out", str(target))
        self.assertEqual(code, 0)
        self.assertTrue(target.is_file())
        self.assertTrue(out.startswith(str(target)))


if __name__ == "__main__":
    unittest.main()
