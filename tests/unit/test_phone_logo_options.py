"""tools/phone_logo_options.py: the four treatments of the knot the owner chose from, kept reproducible."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


HAVE_PIL = importlib.util.find_spec("PIL") is not None
if HAVE_PIL:
    from PIL import Image

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import phone_icons
    import phone_logo_options


@unittest.skipUnless(HAVE_PIL, "Pillow is not installed (uv sync installs the dev group)")
class PhoneLogoOptionsTest(unittest.TestCase):
    def test_it_writes_a_sheet_per_option_and_todays(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(phone_logo_options.main([folder]), 0)
            names = sorted(path.name for path in Path(folder).iterdir())
            self.assertEqual(names, ["option-0-today.png", *(f"option-{n}.png" for n in range(1, 5))])
            with Image.open(Path(folder) / "option-4.png") as sheet:
                self.assertEqual(sheet.size, (1800, 690))

    def test_option_2_is_what_the_app_uses(self) -> None:
        with Image.open(phone_icons.LOGO) as opened:
            logo = opened.convert("RGBA")
        for look in ("light", "dark"):
            with self.subTest(look):
                made = phone_logo_options.OPTIONS[2][2](logo, look)
                self.assertEqual(made.tobytes(), phone_icons.knock_out(logo).tobytes())

    def test_option_4_puts_the_knot_on_an_opaque_tile(self) -> None:
        with Image.open(phone_icons.LOGO) as opened:
            logo = opened.convert("RGBA")
        for look in ("light", "dark"):
            with self.subTest(look):
                tile = phone_logo_options.on_tile(logo, look)
                centre = tile.getpixel((tile.width // 2, tile.height // 8))
                assert isinstance(centre, tuple)
                self.assertEqual(centre[3], 255)


if __name__ == "__main__":
    unittest.main()
