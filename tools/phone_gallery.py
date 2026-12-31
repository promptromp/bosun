"""The phone's screenshot gallery (docs/design/phone-layout.md): one HTML page of every picture that
`phone/build.sh gallery` took, a row per screen and a column per device, text size and appearance, the
pictures inside it as scaled-down JPEGs, so that the page alone is the file sent with a phone pull request.

Usage: uv run python tools/phone_gallery.py <folder> [--out <file>] [--width <points>]

The pictures are named <device>-<size>-<appearance>-<screen>-<page>.png (GalleryUITests.swift); others are
skipped and counted. Prints the page's path; exit 1 when the folder holds no picture, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image


NAME = re.compile(
    r"^(?P<device>[a-z0-9]+(?:-narrow)?)-(?P<size>default|largest)-(?P<shade>light|dark)"
    r"-(?P<screen>[a-z]+(?:-[a-z]+)*)-(?P<page>\d+)\.png$"
)
SIZES = ("default", "largest")
MIN_WIDTH = 32
SHADES = ("light", "dark")


@dataclass(frozen=True)
class Shot:
    device: str
    size: str
    shade: str
    screen: str
    page: int
    path: Path

    @property
    def column(self) -> tuple[str, str, str]:
        return (self.device, self.size, self.shade)


def parse(path: Path) -> Shot | None:
    """The picture's place in the gallery from its name; None for a file that is not one."""
    found = NAME.match(path.name)
    if found is None:
        return None
    return Shot(found["device"], found["size"], found["shade"], found["screen"], int(found["page"]), path)


def columns(shots: Iterable[Shot]) -> list[tuple[str, str, str]]:
    """The columns in the order they read: the devices by name with a narrow column after the full ones, then
    the size (default, largest), then the appearance (light, dark)."""
    found = {shot.column for shot in shots}
    devices = sorted({column[0] for column in found}, key=lambda device: (device.endswith("-narrow"), device))
    order = [(device, size, shade) for device in devices for size in SIZES for shade in SHADES]
    return [column for column in order if column in found]


def screens(shots: Iterable[Shot]) -> list[str]:
    """The screens in the order of the pictures given (sorted by file name: alphabetical)."""
    seen: dict[str, None] = {}
    for shot in shots:
        seen.setdefault(shot.screen, None)
    return list(seen)


def jpeg(path: Path, width: int) -> str:
    """The picture scaled to `width` pixels wide, as a JPEG data URL."""
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        height = max(1, round(rgb.height * width / rgb.width))
        small = rgb.resize((width, height), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    small.save(out, format="JPEG", quality=72, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


STYLE = """
body { font: 14px -apple-system, system-ui, sans-serif; margin: 24px; background: #f6f5f1; color: #14263b; }
h1 { font-size: 20px; } h2 { font-size: 16px; margin: 28px 0 8px; }
table { border-collapse: collapse; }
th { text-align: left; padding: 4px 8px; font-weight: 600; vertical-align: bottom; }
td { vertical-align: top; padding: 4px 8px; }
td img { display: block; margin-bottom: 6px; border: 1px solid #d8d4cb; }
.page { color: #6b7686; font-size: 12px; }
"""


def render(shots: Sequence[Shot], images: dict[Path, str], title: str) -> str:
    """The page: a heading per screen, under it a table whose columns are the device, size and appearance,
    each cell its pages top to bottom."""
    cols = columns(shots)
    head = "".join(f"<th>{html.escape(' · '.join(column))}</th>" for column in cols)
    parts = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>"]
    parts.append(f"<style>{STYLE}</style></head><body><h1>{html.escape(title)}</h1>")
    for screen in screens(shots):
        parts.append(f"<h2>{html.escape(screen)}</h2><table><tr>{head}</tr><tr>")
        for column in cols:
            cell = sorted(
                (s for s in shots if s.screen == screen and s.column == column), key=lambda s: s.page
            )
            imgs = "".join(
                f"<img src='{images[s.path]}' alt='{html.escape(f'{screen} page {s.page}')}'>" for s in cell
            )
            parts.append(f"<td>{imgs or '<span class=page>none</span>'}</td>")
        parts.append("</tr></table>")
    parts.append("</body></html>")
    return "".join(parts)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="phone_gallery.py", description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--width", type=int, default=320)
    args = parser.parse_args(argv)
    if args.width < MIN_WIDTH:
        parser.error(f"--width must be at least {MIN_WIDTH}")
    files = sorted(args.folder.glob("*.png")) if args.folder.is_dir() else []
    shots = [shot for shot in map(parse, files) if shot is not None]
    if not shots:
        print(f"phone_gallery.py: no gallery picture in {args.folder}", file=sys.stderr)
        return 1
    images = {shot.path: jpeg(shot.path, args.width) for shot in shots}
    out = args.out or args.folder / "gallery.html"
    out.write_text(render(shots, images, f"bosun phone gallery: {args.folder.name}"), encoding="utf-8")
    skipped = len(files) - len(shots)
    note = f" ({skipped} other files skipped)" if skipped else ""
    print(f"{out} ({len(shots)} pictures){note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
