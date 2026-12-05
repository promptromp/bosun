"""tools/phone_icons.py and the icons it made, which are committed (phone/): the app icon in its three looks
(light, dark, tinted), the one-colour knot glyph the app and the widget share, and the knot in its colours for
the app's header (one picture for both looks: the knot knocked out, its navy outline cut away), and the
launch screen: the knot over "bosun" in Fredoka on bosun's ground, light and dark. What the tool makes from
bosun's logo is checked in a scratch folder, and against what is committed."""

from __future__ import annotations

import importlib.util
import json
import plistlib
import re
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

MARK_POINTS = 30
MARK_FILES = {
    f"Shared/Assets.xcassets/KnotMark.imageset/KnotMark{suffix}.png": MARK_POINTS * scale
    for scale, suffix in ((1, ""), (2, "@2x"), (3, "@3x"))
}

LAUNCH_FILES = {
    f"Phone/Resources/Assets.xcassets/LaunchMark.imageset/LaunchMark{look}{suffix}.png": scale
    for look in ("", "-dark")
    for scale, suffix in ((1, ""), (2, "@2x"), (3, "@3x"))
}
LAUNCH_GROUND = "Phone/Resources/Assets.xcassets/LaunchGround.colorset/Contents.json"


def palette(name: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """A colour of phone/Shared/Design/Palette.swift: its light and dark values."""
    text = (PHONE / "Shared/Design/Palette.swift").read_text()
    found = re.search(rf"static let {name} = pair\(light: 0x(\w{{6}}), dark: 0x(\w{{6}})\)", text)
    assert found, name
    light, dark = (bytes.fromhex(value) for value in found.groups())
    return (light[0], light[1], light[2]), (dark[0], dark[1], dark[2])


def opaque_mean(image: Image.Image, box: tuple[int, int, int, int]) -> tuple[float, float, float]:
    """The mean colour of the fully opaque pixels inside a box."""
    region = image.convert("RGBA").crop(box)
    flat = region.get_flattened_data()
    pixels = [pixel[:3] for pixel in flat if isinstance(pixel, tuple) and pixel[3] == 255]
    assert pixels, "no opaque pixel"
    return (
        sum(p[0] for p in pixels) / len(pixels),
        sum(p[1] for p in pixels) / len(pixels),
        sum(p[2] for p in pixels) / len(pixels),
    )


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

    def test_the_mark_is_30_points_in_colour_on_clear(self) -> None:
        for name, side in MARK_FILES.items():
            with self.subTest(name), Image.open(self.out / name) as image:
                self.assertEqual(image.size, (side, side))
                self.assertEqual(image.mode, "RGBA")
                self.assertEqual(image.getchannel("A").getextrema()[0], 0)
                self.assertGreater(len(image.convert("RGB").getcolors(1 << 16) or ()), 16)

    def test_the_coloured_knot_has_no_outline(self) -> None:
        # Knocked out: no navy outline on light and no light rim on dark, in the header mark, the launch
        # mark's knot (its top half) and the icon that shows on the system's dark base.
        pictures = {
            "Shared/Assets.xcassets/KnotMark.imageset/KnotMark@3x.png": None,
            "Phone/Resources/Assets.xcassets/LaunchMark.imageset/LaunchMark-dark@3x.png": 1 / 2,
            "Phone/Resources/Assets.xcassets/AppIcon.appiconset/icon-1024-dark.png": None,
        }
        for name, top in pictures.items():
            with self.subTest(name), Image.open(self.out / name) as image:
                rgba = image.convert("RGBA")
                if top:
                    rgba = rgba.crop((0, 0, rgba.width, round(rgba.height * top)))
                alpha = rgba.getchannel("A").point(lambda a: 255 if a == 255 else 0)
                lum = Image.composite(rgba.convert("L"), Image.new("L", rgba.size, 128), alpha)
                histogram = lum.histogram()
                self.assertEqual(sum(histogram[:80]), 0, "a navy outline pixel")
                self.assertEqual(sum(histogram[215:]), 0, "a light rim pixel")

    def test_the_mark_is_one_picture_for_both_looks(self) -> None:
        contents = json.loads(
            (self.out / "Shared/Assets.xcassets/KnotMark.imageset/Contents.json").read_text()
        )
        self.assertFalse([entry for entry in contents["images"] if "appearances" in entry])

    def test_the_launch_mark_has_three_scales_of_one_picture_on_clear(self) -> None:
        sizes: dict[str, tuple[int, int]] = {}
        for name, scale in LAUNCH_FILES.items():
            with self.subTest(name), Image.open(self.out / name) as image:
                self.assertEqual(image.mode, "RGBA")
                corner = image.getpixel((0, 0))
                self.assertIsInstance(corner, tuple)
                assert isinstance(corner, tuple)  # for mypy
                self.assertEqual(corner[3], 0, "a clear corner")
                sizes[name] = (image.width // scale, image.height // scale)
        # Every scale and look is the same picture in points.
        self.assertEqual(len(set(sizes.values())), 1, sizes)

    def test_the_wordmark_is_bosuns_ink_in_each_look(self) -> None:
        for look, ink in zip(("", "-dark"), palette("ink"), strict=True):
            name = f"Phone/Resources/Assets.xcassets/LaunchMark.imageset/LaunchMark{look}@3x.png"
            with self.subTest(name), Image.open(self.out / name) as image:
                # The word is the picture's bottom fifth.
                mean = opaque_mean(image, (0, image.height * 4 // 5, image.width, image.height))
                for got, want in zip(mean, ink, strict=True):
                    self.assertAlmostEqual(got, want, delta=4)

    def test_the_launch_ground_is_palettes_ground(self) -> None:
        contents = json.loads((self.out / LAUNCH_GROUND).read_text())
        looks = {}
        for entry in contents["colors"]:
            dark = entry.get("appearances") == [{"appearance": "luminosity", "value": "dark"}]
            components = entry["color"]["components"]
            self.assertEqual(entry["color"]["color-space"], "srgb")
            rgb = tuple(int(components[key], 16) for key in ("red", "green", "blue"))
            looks["dark" if dark else "light"] = rgb
        light, dark = palette("ground")
        self.assertEqual(looks, {"light": light, "dark": dark})

    def test_the_launch_screen_shows_them(self) -> None:
        with (PHONE / "Phone/Info.plist").open("rb") as handle:
            info = plistlib.load(handle)
        self.assertEqual(info["UILaunchScreen"], {"UIColorName": "LaunchGround", "UIImageName": "LaunchMark"})

    def test_what_it_makes_is_what_is_committed(self) -> None:
        for name in [*ICON_FILES, *GLYPH_FILES, *MARK_FILES]:
            with (
                self.subTest(name),
                Image.open(self.out / name) as made,
                Image.open(PHONE / name) as committed,
            ):
                self.assertEqual((made.mode, made.size), (committed.mode, committed.size))
                self.assertEqual(
                    made.tobytes(), committed.tobytes(), f"{name} is not what tools/phone_icons.py makes"
                )
        # The launch mark's word is drawn by FreeType, whose antialiasing may differ a level between builds.
        for name in LAUNCH_FILES:
            with (
                self.subTest(name),
                Image.open(self.out / name) as made,
                Image.open(PHONE / name) as committed,
            ):
                self.assertEqual((made.mode, made.size), (committed.mode, committed.size))
                diff = [abs(a - b) for a, b in zip(made.tobytes(), committed.tobytes(), strict=True)]
                mean = sum(diff) / len(diff)
                self.assertLessEqual(mean, 1, f"{name} is not what tools/phone_icons.py makes")
        self.assertEqual((self.out / LAUNCH_GROUND).read_text(), (PHONE / LAUNCH_GROUND).read_text())

    def test_it_runs_as_a_command(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(phone_icons.main(["--out", folder]), 0)
            for name in [*ICON_FILES, *GLYPH_FILES, *MARK_FILES, *LAUNCH_FILES, LAUNCH_GROUND]:
                self.assertTrue((Path(folder) / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
