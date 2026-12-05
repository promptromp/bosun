"""Renders the four treatments of the knot the owner chose from (2026-12-05), each on light and dark.

    uv run python tools/phone_logo_options.py <out folder>

He picked option 2, the knock-out, which tools/phone_icons.py now makes (`knock_out`); this keeps the others,
option 4 above all, reproducible in case he switches after seeing 2 on the device. Each sheet, option-<n>.png,
shows the launch screen (the knot over "bosun"), the header's mark at 3x and at its 30 points, and the app
icon, on bosun's light and dark grounds; option-0-today.png is the look before, its outline light gray on
dark. Writes only into <out folder>. Exit status: 0 done, 2 usage.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from pathlib import Path

import phone_icons as pi
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont


RGB = tuple[int, int, int]
Treatment = Callable[[Image.Image, str], Image.Image]
LANCZOS = Image.Resampling.LANCZOS
GROUND: dict[str, RGB] = {"light": (0xF6, 0xF5, 0xF1), "dark": (0x0D, 0x17, 0x20)}
INK: dict[str, RGB] = {"light": (0x13, 0x2A, 0x3E), "dark": (0xE6, 0xED, 0xF2)}
MUTED: dict[str, RGB] = {"light": (0x56, 0x67, 0x7A), "dark": (0x93, 0xA4, 0xB3)}
ICON_FIELD: dict[str, RGB] = {"light": (255, 255, 255), "dark": (0x12, 0x14, 0x17)}
TILE: dict[str, RGB] = {"light": (255, 255, 255), "dark": (0x1B, 0x2A, 0x38)}
SLATE: RGB = (0x3B, 0x50, 0x63)
TEAL_EDGE: RGB = (0x13, 0x6E, 0x66)
AMBER_EDGE: RGB = (0xA8, 0x6B, 0x10)
OUTLINE_ON_DARK: RGB = (224, 228, 232)
HALF = (900, 600)
SOLID = 128  # a fill pixel is one at least half opaque once the outline is taken out
HUE_STEP = 20  # how much greener than red a teal pixel is
TILE_OPTION = 4


def outline_mask(image: Image.Image) -> Image.Image:
    """255 where the pixel is the navy outline (antialiased edges blended), inside the drawn area."""
    return ImageChops.multiply(image.convert("L").point(pi.outline_weight), image.getchannel("A"))


def recolour_outline(image: Image.Image, colour: Image.Image | RGB) -> Image.Image:
    fill = colour if isinstance(colour, Image.Image) else Image.new("RGBA", image.size, (*colour, 255))
    out = Image.composite(fill, image, outline_mask(image))
    out.putalpha(image.getchannel("A"))
    return out


def strand_is_teal(image: Image.Image, grow: int = 14) -> Image.Image:
    """255 where the nearest strand is teal: the teal fills grown out over the outline."""
    red, green, _ = image.convert("RGB").split()
    fills = ImageChops.subtract(image.getchannel("A"), outline_mask(image)).point(
        lambda v: 255 if v > SOLID else 0
    )
    teal = ImageChops.multiply(
        ImageChops.subtract(green, red).point(lambda v: 255 if v > HUE_STEP else 0), fills
    )
    for _ in range(grow):
        teal = teal.filter(ImageFilter.MaxFilter(3))
    return teal


def today(image: Image.Image, look: str) -> Image.Image:
    return image if look == "light" else recolour_outline(image, OUTLINE_ON_DARK)


def quiet_outline(image: Image.Image, look: str) -> Image.Image:
    return image if look == "light" else recolour_outline(image, SLATE)


def knock_out(image: Image.Image, look: str) -> Image.Image:  # noqa: ARG001 (every treatment takes the look)
    return pi.knock_out(image)


def tonal_outline(image: Image.Image, look: str) -> Image.Image:  # noqa: ARG001 (as knock_out)
    teal = Image.new("RGBA", image.size, (*TEAL_EDGE, 255))
    amber = Image.new("RGBA", image.size, (*AMBER_EDGE, 255))
    return recolour_outline(image, Image.composite(teal, amber, strand_is_teal(image)))


def on_tile(image: Image.Image, look: str) -> Image.Image:
    """The knocked-out knot on a rounded tile: white with a soft shadow on light, frosted on dark."""
    cut = pi.cropped(pi.knock_out(image))
    side, pad = round(max(cut.size) * 1.32), 40
    canvas = Image.new("RGBA", (side + 2 * pad, side + 2 * pad), (0, 0, 0, 0))
    box, radius = (pad, pad, pad + side, pad + side), round(side * 0.26)
    plate = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(plate).rounded_rectangle(box, radius=radius, fill=255)
    strength = 0.18 if look == "light" else 0.6
    shadow = Image.new("RGBA", canvas.size, (*(INK["light"] if look == "light" else (0, 0, 0)), 255))
    shadow.putalpha(
        ImageChops.offset(plate.filter(ImageFilter.GaussianBlur(16)), 0, 10).point(
            lambda v: round(v * strength)
        )
    )
    canvas.alpha_composite(shadow)
    tile = Image.new("RGBA", canvas.size, (*TILE[look], 255))
    tile.putalpha(plate)
    canvas.alpha_composite(tile)
    if look == "dark":  # a hairline of light along the top edge
        rim = Image.new("L", canvas.size, 0)
        ImageDraw.Draw(rim).rounded_rectangle(box, radius=radius, outline=60, width=3)
        fade = Image.linear_gradient("L").resize(canvas.size).point(lambda v: 255 - v)
        light = Image.new("RGBA", canvas.size, (255, 255, 255, 255))
        light.putalpha(ImageChops.multiply(rim, fade))
        canvas.alpha_composite(light)
    canvas.alpha_composite(cut, ((canvas.width - cut.width) // 2, (canvas.height - cut.height) // 2))
    return canvas


# number: its title, a line saying what it does, and the treatment of the knot.
OPTIONS: dict[int, tuple[str, str, Treatment]] = {
    0: ("Today", "navy outline on light, light-gray outline on dark", today),
    1: ("Quiet outline", "navy on light as today; on dark a slate outline, never white", quiet_outline),
    2: (
        "Knock-out",
        "the outline cut out: the ground shows between the strands; one picture for both",
        knock_out,
    ),
    3: ("Tonal outline", "each edge a deeper shade of its own strand; no navy, no white rim", tonal_outline),
    4: (
        "On a soft tile",
        "option 2's knot on a tile: white with a soft shadow on light, frosted on dark",
        on_tile,
    ),
}


def fit(image: Image.Image, width: int) -> Image.Image:
    image = pi.cropped(image)
    return image.resize((width, round(width * image.height / image.width)), LANCZOS)


def font(size: int, weight: int = 700) -> ImageFont.FreeTypeFont:
    face = ImageFont.truetype(str(pi.FONT), size, layout_engine=ImageFont.Layout.BASIC)
    face.set_variation_by_axes([weight, 100])
    return face


def icon(size: int, field: RGB, knot: Image.Image) -> Image.Image:
    tile = Image.new("RGBA", (size, size), (*field, 255))
    mark = fit(knot, round(size * pi.KNOT_WIDTH))
    tile.alpha_composite(mark, ((size - mark.width) // 2, (size - mark.height) // 2))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=round(size * 0.225), fill=255)
    tile.putalpha(mask)
    return tile


def half(number: int, logo: Image.Image, look: str) -> Image.Image:
    treated = OPTIONS[number][2](logo, look)
    # The icon is a tile already: option 4's shows option 2's knot on the tile's colour.
    icon_knot, field = (
        (pi.knock_out(logo), TILE[look]) if number == TILE_OPTION else (treated, ICON_FIELD[look])
    )
    panel = Image.new("RGBA", HALF, (*GROUND[look], 255))
    draw = ImageDraw.Draw(panel)
    label = font(26, 500)
    knot = fit(treated, 336)
    panel.alpha_composite(knot, (60, 70))
    draw.text((228, 124 + knot.height), "bosun", font=font(132), fill=INK[look], anchor="mt")
    draw.text((60, 26), "Launch screen", font=label, fill=MUTED[look])
    draw.text((480, 56), "Header (3x and actual size)", font=label, fill=MUTED[look])
    for width, top, size in ((90, 110, 72), (30, 240, 24)):
        mark = fit(treated, width)
        panel.alpha_composite(mark, (480, top))
        draw.text(
            (480 + width * 5 // 4, top + mark.height // 2),
            "bosun",
            font=font(size),
            fill=INK[look],
            anchor="lm",
        )
    draw.text((480, 330), "App icon", font=label, fill=MUTED[look])
    panel.alpha_composite(icon(180, field, icon_knot), (480, 372))
    panel.alpha_composite(icon(60, field, icon_knot), (690, 492))
    return panel


def sheet(number: int, logo: Image.Image) -> Image.Image:
    title, line, _ = OPTIONS[number]
    page = Image.new("RGBA", (2 * HALF[0], HALF[1] + 90), (255, 255, 255, 255))
    draw = ImageDraw.Draw(page)
    heading = title if number == 0 else f"Option {number}: {title}"
    draw.text((30, 18), heading, font=font(36, 600), fill=INK["light"])
    draw.text((30, 60), line, font=font(22, 400), fill=MUTED["light"])
    for i, look in enumerate(("light", "dark")):
        page.alpha_composite(half(number, logo, look), (i * HALF[0], 90))
    return page.convert("RGB")


def write_sheets(logo_path: Path, out: Path) -> list[Path]:
    with Image.open(logo_path) as opened:
        logo = opened.convert("RGBA")
    logo = logo.resize((logo.width * 2, logo.height * 2), LANCZOS)  # at twice the size for clean edges
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for number in OPTIONS:
        path = out / ("option-0-today.png" if number == 0 else f"option-{number}.png")
        sheet(number, logo).save(path)
        written.append(path)
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the knot's four treatments on light and dark.")
    parser.add_argument("out", type=Path, help="the folder to write the sheets into")
    parser.add_argument("--logo", type=Path, default=pi.LOGO, help="the logo (default docs/assets/logo.png)")
    args = parser.parse_args(argv)
    for path in write_sheets(args.logo, args.out):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
