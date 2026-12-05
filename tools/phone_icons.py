"""Makes the phone app's icon set and its one-colour glyph from bosun's knot logo.

    uv run python tools/phone_icons.py [--logo docs/assets/logo.png] [--out phone]

Writes, into <out>/Phone/Resources/Assets.xcassets/AppIcon.appiconset:
  icon-1024.png         the knot at 78% width, centered on white, opaque
  icon-1024-dark.png    the knot on a transparent background, its navy outline lightened so it reads on the
                        system's dark base (iOS 18 dark)
  icon-1024-tinted.png  that light-outline knot in grayscale on black (iOS 18 tinted: the system maps
                        luminance onto the user's tint, so the field must be dark, not white)
and into <out>/Shared/Assets.xcassets/KnotGlyph.imageset (the app and the widget both compile that catalog):
KnotGlyph.png, @2x, @3x at 16, 32 and 48 px, black on transparent (a template image), made by keeping the
logo's dark outline (luminance < 80) and dropping the fills; and KnotMark.imageset, the knot in its colours on
clear at 30 points (1x, 2x, 3x) for the app's header, with a dark-mode copy whose navy outline is light.

Pillow is in the dev group (uv sync). Exit status: 0 done.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageFilter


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
OUTLINE_ON_DARK = (224, 228, 232)
LANCZOS = Image.Resampling.LANCZOS


def outline_weight(value: int) -> int:
    """How much of a pixel of this luminance is outline: 255 below 80, fading to 0 over the next 60."""
    return round(255 * min(1.0, max(0.0, (OUTLINE_LUMINANCE + 60 - value) / 60)))


def light_outline(logo: Image.Image) -> Image.Image:
    """The logo with its dark outline pixels (luminance < 80, antialiased edges blended) turned light gray."""
    weight = logo.convert("L").point(outline_weight)
    light = Image.new("RGBA", logo.size, (*OUTLINE_ON_DARK, 255))
    out = Image.composite(light, logo, weight)
    out.putalpha(logo.getchannel("A"))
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
    knot = logo.resize((width, round(width * logo.height / logo.width)), LANCZOS)
    offset = ((SIZE - knot.width) // 2, (SIZE - knot.height) // 2)

    light = Image.new("RGB", (SIZE, SIZE), "#FFFFFF")
    light.paste(knot, offset, knot)
    bright = light_outline(logo).resize(knot.size, LANCZOS)
    dark = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    dark.paste(bright, offset)
    tinted = Image.new("RGB", (SIZE, SIZE), "#000000")
    tinted.paste(bright, offset, bright)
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


def mark_contents() -> dict[str, object]:
    def entry(look: str, scale: int, suffix: str) -> dict[str, object]:
        found: dict[str, object] = {
            "filename": f"KnotMark{look}{suffix}.png",
            "idiom": "universal",
            "scale": f"{scale}x",
        }
        if look:
            found["appearances"] = [{"appearance": "luminosity", "value": "dark"}]
        return found

    scales = ((1, ""), (2, "@2x"), (3, "@3x"))
    return {
        "images": [entry(look, scale, suffix) for look in ("", "-dark") for scale, suffix in scales],
        "info": {"author": "xcode", "version": 1},
    }


def square_on_clear(image: Image.Image) -> Image.Image:
    """The image cropped to what it draws, centred on a clear square."""
    image = image.crop(image.getchannel("A").getbbox() or (0, 0, *image.size))
    side = max(image.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
    return square


def make_mark(logo: Image.Image, out: Path) -> None:
    folder = out / MARKSET
    folder.mkdir(parents=True, exist_ok=True)
    for look, source in (("", logo), ("-dark", light_outline(logo))):
        square = square_on_clear(source)
        for scale, suffix in ((1, ""), (2, "@2x"), (3, "@3x")):
            px = MARK_POINTS * scale
            square.resize((px, px), LANCZOS).save(folder / f"KnotMark{look}{suffix}.png")
    (folder / "Contents.json").write_text(json.dumps(mark_contents(), indent=2) + "\n")


def make_all(logo_path: Path, out: Path) -> None:
    with Image.open(logo_path) as opened:
        logo = opened.convert("RGBA")
    make_icons(logo, out)
    make_glyph(logo, out)
    make_mark(logo, out)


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
