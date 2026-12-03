"""tools/phone_icons.py and the icons it made, which are committed (phone/): the app icon in its three looks
(light, dark, tinted) and the one-colour knot glyph the app and the widget share. What the tool makes from
bosun's logo is checked in a scratch folder, and against what is committed."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


# Pillow is in the dev group; the smoke suite's --with-unit runs these with a plain python3 that has none.
HAVE_PIL = importlib.util.find_spec("PIL") is not None
NO_PIL = "Pillow is not installed (uv sync installs the dev group)"
if HAVE_PIL:
    from PIL import Image

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import phone_icons

PHONE = Path(__file__).resolve().parents[2] / "phone"
ICON_FILES = [
    "Phone/Resources/Assets.xcassets/AppIcon.appiconset/icon-1024.png",
    "Phone/Resources/Assets.xcassets/AppIcon.appiconset/icon-1024-dark.png",
    "Phone/Resources/Assets.xcassets/AppIcon.appiconset/icon-1024-tinted.png",
]
GLYPH_FILES = {
    "Shared/Assets.xcassets/KnotGlyph.imageset/KnotGlyph.png": 16,
    "Shared/Assets.xcassets/KnotGlyph.imageset/KnotGlyph@2x.png": 32,
    "Shared/Assets.xcassets/KnotGlyph.imageset/KnotGlyph@3x.png": 48,
}


@unittest.skipUnless(HAVE_PIL, NO_PIL)
class PhoneIconsTest(unittest.TestCase):
    temp: tempfile.TemporaryDirectory[str]
    out: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.temp.name)
        phone_icons.make_all(phone_icons.LOGO, cls.out)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temp.cleanup()

    def test_the_three_icons_are_1024_square(self) -> None:
        for name in ICON_FILES:
            with self.subTest(name), Image.open(self.out / name) as image:
                self.assertEqual(image.size, (1024, 1024))

    def test_the_light_icon_has_no_transparent_pixel(self) -> None:
        with Image.open(self.out / ICON_FILES[0]) as image:
            self.assertNotIn("A", image.getbands())

    def test_the_glyph_is_16_32_48_with_alpha(self) -> None:
        for name, side in GLYPH_FILES.items():
            with self.subTest(name), Image.open(self.out / name) as image:
                self.assertEqual(image.size, (side, side))
                self.assertEqual(image.mode, "RGBA")
                self.assertEqual(image.getchannel("A").getextrema()[0], 0)

    def test_what_it_makes_is_what_is_committed(self) -> None:
        for name in [*ICON_FILES, *GLYPH_FILES]:
            with (
                self.subTest(name),
                Image.open(self.out / name) as made,
                Image.open(PHONE / name) as committed,
            ):
                self.assertEqual((made.mode, made.size), (committed.mode, committed.size))
                self.assertEqual(
                    made.tobytes(), committed.tobytes(), f"{name} is not what tools/phone_icons.py makes"
                )

    def test_it_runs_as_a_command(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(phone_icons.main(["--out", folder]), 0)
            for name in [*ICON_FILES, *GLYPH_FILES]:
                self.assertTrue((Path(folder) / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
