"""Makes the phone app's icon set and its one-colour glyph from bosun's knot logo.

    uv run python tools/phone_icons.py [--logo docs/assets/logo.png] [--out phone]

Writes, into <out>/Phone/Resources/Assets.xcassets/AppIcon.appiconset:
  icon-1024.png         the knot at 78% width, centered on white, opaque
  icon-1024-dark.png    the knot on a transparent background, for the system's dark base (iOS 18 dark)
  icon-1024-tinted.png  the knot in grayscale on black (iOS 18 tinted: the system maps luminance onto the
                        user's tint, so the field must be dark, not white)
Every picture of the knot in colour is knocked out: the logo's navy outline is cut away to transparency, so
the ground shows between the strands and one picture reads on light and dark alike (the owner's pick,
2026-12-05; tools/phone_logo_options.py renders the options he chose from).
and into <out>/Shared/Assets.xcassets/KnotGlyph.imageset (the app and the widget both compile that catalog):
KnotGlyph.png, @2x, @3x at 16, 32 and 48 px, black on transparent (a template image), made by keeping the
logo's dark outline (luminance < 80) and dropping the fills; and KnotMark.imageset, the knot in its colours on
clear at 30 points (1x, 2x, 3x) for the app's header, one picture for both looks.
And the launch screen's, into <out>/Phone/Resources/Assets.xcassets: LaunchMark.imageset, the knot over
"bosun" in Fredoka Bold in bosun's ink (light and dark, from phone/Shared/Design/Palette.swift), on clear; and
LaunchGround.colorset, Palette's ground. Info.plist's UILaunchScreen names both.

Pillow is in the dev group (uv sync). Exit status: 0 done.
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont


ROOT = Path(__file__).resolve().parent.parent
LOGO = ROOT / "docs" / "assets" / "logo.png"
OUT = ROOT / "phone"
ICONSET = "Phone/Resources/Assets.xcassets/AppIcon.appiconset"
GLYPHSET = "Shared/Assets.xcassets/KnotGlyph.imageset"
SIZE = 1024
KNOT_WIDTH = 0.78
OUTLINE_LUMINANCE = 80
GLYPH_POINTS = 16
MARKSET = "Shared/Assets.xcassets/KnotMark.imageset"
MARK_POINTS = 30
LANCZOS = Image.Resampling.LANCZOS
LAUNCHSET = "Phone/Resources/Assets.xcassets/LaunchMark.imageset"
GROUNDSET = "Phone/Resources/Assets.xcassets/LaunchGround.colorset"
PALETTE = ROOT / "phone" / "Shared" / "Design" / "Palette.swift"
FONT = ROOT / "phone" / "Shared" / "Fonts" / "Fredoka.ttf"
# The launch screen's picture, in points: the knot's width, the space under it, the word's size (Fredoka).
LAUNCH_KNOT = 112
LAUNCH_GAP = 18
LAUNCH_WORD = 44
WORD = "bosun"
DARK_LOOK = [{"appearance": "luminosity", "value": "dark"}]
RGB = tuple[int, int, int]


def outline_weight(value: int) -> int:
    """How much of a pixel of this luminance is outline: 255 below 80, fading to 0 over the next 60."""
    return round(255 * min(1.0, max(0.0, (OUTLINE_LUMINANCE + 60 - value) / 60)))


def knock_out(logo: Image.Image) -> Image.Image:
    """The logo with its dark outline (luminance < 80, antialiased edges blended) cut out to transparency."""
    outline = ImageChops.multiply(logo.convert("L").point(outline_weight), logo.getchannel("A"))
    out = logo.copy()
    out.putalpha(ImageChops.subtract(logo.getchannel("A"), outline))
    return out


def icon_contents() -> dict[str, object]:
    def entry(filename: str, appearance: str | None) -> dict[str, object]:
        found: dict[str, object] = {}
        if appearance:
            found["appearances"] = [{"appearance": "luminosity", "value": appearance}]
        return {
            **found,
            "filename": filename,
            "idiom": "universal",
            "platform": "ios",
            "size": "1024x1024",
        }

    return {
        "images": [
            entry("icon-1024.png", None),
            entry("icon-1024-dark.png", "dark"),
            entry("icon-1024-tinted.png", "tinted"),
        ],
        "info": {"author": "xcode", "version": 1},
    }


def make_icons(logo: Image.Image, out: Path) -> None:
    width = round(SIZE * KNOT_WIDTH)
    knot = knock_out(logo).resize((width, round(width * logo.height / logo.width)), LANCZOS)
    offset = ((SIZE - knot.width) // 2, (SIZE - knot.height) // 2)

    light = Image.new("RGB", (SIZE, SIZE), "#FFFFFF")
    light.paste(knot, offset, knot)
    dark = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    dark.paste(knot, offset)
    tinted = Image.new("RGB", (SIZE, SIZE), "#000000")
    tinted.paste(knot, offset, knot)
    folder = out / ICONSET
    folder.mkdir(parents=True, exist_ok=True)
    light.save(folder / "icon-1024.png")
    dark.save(folder / "icon-1024-dark.png")
    tinted.convert("L").convert("RGB").save(folder / "icon-1024-tinted.png")
    (folder / "Contents.json").write_text(json.dumps(icon_contents(), indent=2) + "\n")


def glyph_level(value: int) -> int:
    """Opaque below the cutoff less 20, clear above it plus 20, half between."""
    if value < OUTLINE_LUMINANCE - 20:
        return 255
    return 0 if value > OUTLINE_LUMINANCE + 20 else 128


def glyph_square(logo: Image.Image) -> Image.Image:
    """The outline only, as a square alpha mask: opaque where the logo is dark, thickened for 16 points."""
    rgba = logo.convert("RGBA")
    lum = rgba.convert("L")
    # Soft threshold around the cutoff keeps the edges antialiased; the alpha channel drops the margin.
    mask = lum.point(glyph_level)
    mask = Image.composite(mask, Image.new("L", mask.size, 0), rgba.getchannel("A"))
    mask = mask.crop(mask.getbbox() or (0, 0, *mask.size))
    side = max(mask.size)
    square = Image.new("L", (side, side), 0)
    square.paste(mask, ((side - mask.width) // 2, (side - mask.height) // 2))
    # Thicken the outline a little so it survives the reduction to 16 points.
    return square.filter(ImageFilter.MaxFilter(5))


def glyph_contents() -> dict[str, object]:
    return {
        "images": [
            {"filename": "KnotGlyph.png", "idiom": "universal", "scale": "1x"},
            {"filename": "KnotGlyph@2x.png", "idiom": "universal", "scale": "2x"},
            {"filename": "KnotGlyph@3x.png", "idiom": "universal", "scale": "3x"},
        ],
        "info": {"author": "xcode", "version": 1},
        "properties": {"template-rendering-intent": "template"},
    }


def make_glyph(logo: Image.Image, out: Path) -> None:
    square = glyph_square(logo)
    folder = out / GLYPHSET
    folder.mkdir(parents=True, exist_ok=True)
    for scale, suffix in ((1, ""), (2, "@2x"), (3, "@3x")):
        px = GLYPH_POINTS * scale
        image = Image.new("RGBA", (px, px), (0, 0, 0, 0))
        image.putalpha(square.resize((px, px), LANCZOS))
        image.save(folder / f"KnotGlyph{suffix}.png")
    (folder / "Contents.json").write_text(json.dumps(glyph_contents(), indent=2) + "\n")


def mark_contents(name: str = "KnotMark", looks: Sequence[str] = ("",)) -> dict[str, object]:
    """An image set of <name>, <name>@2x, @3x, and the same with -dark for dark mode if looks has it."""

    def entry(look: str, scale: int, suffix: str) -> dict[str, object]:
        found: dict[str, object] = {
            "filename": f"{name}{look}{suffix}.png",
            "idiom": "universal",
            "scale": f"{scale}x",
        }
        if look:
            found["appearances"] = DARK_LOOK
        return found

    scales = ((1, ""), (2, "@2x"), (3, "@3x"))
    return {
        "images": [entry(look, scale, suffix) for look in looks for scale, suffix in scales],
        "info": {"author": "xcode", "version": 1},
    }


def cropped(image: Image.Image) -> Image.Image:
    """The image cropped to what it draws."""
    return image.crop(image.getchannel("A").getbbox() or (0, 0, *image.size))


def square_on_clear(image: Image.Image) -> Image.Image:
    """The image cropped to what it draws, centred on a clear square."""
    image = cropped(image)
    side = max(image.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    return square


def make_mark(logo: Image.Image, out: Path) -> None:
    folder = out / MARKSET
    folder.mkdir(parents=True, exist_ok=True)
    square = square_on_clear(knock_out(logo))
    for scale, suffix in ((1, ""), (2, "@2x"), (3, "@3x")):
        px = MARK_POINTS * scale
        square.resize((px, px), LANCZOS).save(folder / f"KnotMark{suffix}.png")
    (folder / "Contents.json").write_text(json.dumps(mark_contents(), indent=2) + "\n")


def palette_pair(name: str, palette: Path = PALETTE) -> tuple[RGB, RGB]:
    """A colour of Palette.swift (`static let <name> = pair(light: 0x..., dark: 0x...)`): light, then dark."""
    pattern = rf"static let {name} = pair\(light: 0x(\w{{6}}), dark: 0x(\w{{6}})\)"
    found = re.search(pattern, palette.read_text())
    if found is None:
        raise ValueError(f"{name} is not in {palette}")
    light, dark = (bytes.fromhex(value) for value in found.groups())
    return (light[0], light[1], light[2]), (dark[0], dark[1], dark[2])


def word_font(scale: int) -> ImageFont.FreeTypeFont:
    # Basic layout, never Raqm: Linux wheels of Pillow carry Raqm and macOS ones may not, and its shaping
    # moved the word enough that CI made other pictures than a Mac.
    font = ImageFont.truetype(str(FONT), LAUNCH_WORD * scale, layout_engine=ImageFont.Layout.BASIC)
    font.set_variation_by_axes([700, 100])  # weight Bold, width normal: the app's wordmark
    return font


def word_image(ink: RGB, scale: int) -> Image.Image:
    """The word in the ink, cropped to what it draws."""
    font = word_font(scale)
    left, top, right, bottom = (int(edge) for edge in font.getbbox(WORD, anchor="ls"))
    image = Image.new("RGBA", (right - left, bottom - top), (0, 0, 0, 0))
    ImageDraw.Draw(image).text((-left, -top), WORD, font=font, fill=(*ink, 255), anchor="ls")
    return image


def knot_points(knot: Image.Image) -> int:
    """The knot's height in points at LAUNCH_KNOT wide (knot: cropped to what it draws)."""
    return round(LAUNCH_KNOT * knot.height / knot.width)


def launch_points(knot: Image.Image) -> tuple[int, int]:
    """The picture's size in points, the same at every scale and in both looks (the 3x word's, rounded up)."""
    word = word_image((0, 0, 0), 3)
    return max(LAUNCH_KNOT, -(-word.width // 3)), knot_points(knot) + LAUNCH_GAP + -(-word.height // 3)


def launch_mark(knot: Image.Image, ink: RGB, scale: int, points: tuple[int, int]) -> Image.Image:
    """The knot centred at the top, the word centred under it, on clear."""
    canvas = Image.new("RGBA", (points[0] * scale, points[1] * scale), (0, 0, 0, 0))
    width, height = LAUNCH_KNOT * scale, knot_points(knot) * scale
    canvas.alpha_composite(knot.resize((width, height), LANCZOS), ((canvas.width - width) // 2, 0))
    word = word_image(ink, scale)
    top = (knot_points(knot) + LAUNCH_GAP) * scale
    canvas.alpha_composite(word, ((canvas.width - word.width) // 2, top))
    return canvas


def ground_contents(light: RGB, dark: RGB) -> dict[str, object]:
    def entry(rgb: RGB, dark_look: bool) -> dict[str, object]:
        red, green, blue = (f"0x{value:02X}" for value in rgb)
        components = {"alpha": "1.000", "blue": blue, "green": green, "red": red}
        found: dict[str, object] = {
            "color": {"color-space": "srgb", "components": components},
            "idiom": "universal",
        }
        if dark_look:
            found["appearances"] = DARK_LOOK
        return found

    return {"colors": [entry(light, False), entry(dark, True)], "info": {"author": "xcode", "version": 1}}


def make_launch(logo: Image.Image, out: Path) -> None:
    folder = out / LAUNCHSET
    folder.mkdir(parents=True, exist_ok=True)
    inks = palette_pair("ink")
    knot = cropped(knock_out(logo))
    points = launch_points(knot)
    for look, ink in (("", inks[0]), ("-dark", inks[1])):
        for scale, suffix in ((1, ""), (2, "@2x"), (3, "@3x")):
            launch_mark(knot, ink, scale, points).save(folder / f"LaunchMark{look}{suffix}.png")
    (folder / "Contents.json").write_text(
        json.dumps(mark_contents("LaunchMark", ("", "-dark")), indent=2) + "\n"
    )
    ground = out / GROUNDSET
    ground.mkdir(parents=True, exist_ok=True)
    contents = ground_contents(*palette_pair("ground"))
    (ground / "Contents.json").write_text(json.dumps(contents, indent=2) + "\n")


def make_all(logo_path: Path, out: Path) -> None:
    with Image.open(logo_path) as opened:
        logo = opened.convert("RGBA")
    make_icons(logo, out)
    make_glyph(logo, out)
    make_mark(logo, out)
    make_launch(logo, out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make the phone app's icons from bosun's logo.")
    parser.add_argument("--logo", type=Path, default=LOGO, help="the logo (default docs/assets/logo.png)")
    parser.add_argument("--out", type=Path, default=OUT, help="the phone folder (default: phone)")
    args = parser.parse_args(argv)
    make_all(args.logo, args.out)
    print(f"wrote the icons and the glyph into {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
