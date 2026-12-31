#!/usr/bin/env python3
"""
PPT Master - Slide Contact Sheets

Arrange rendered slides in reading order with page labels outside the artwork.

Usage:
    Imported by visual_review.py, pptx_preview.py and reference inspection.

Examples:
    build_contact_sheet([Path("slide-01.png")], Path("contact_sheet.png"))

Dependencies:
    Pillow
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path


PAGES_PER_SHEET = 16
TILE_WIDTH = 560
_PAGE_RE = re.compile(r"^(?:slide-|p)?(\d+)(?:\D|$)", re.IGNORECASE)


def _page_number(path: Path, fallback: int) -> int:
    match = _PAGE_RE.match(path.stem)
    return int(match.group(1)) if match else fallback


def tile_scale(width: float, height: float, tile_width: int = TILE_WIDTH) -> float:
    """Fit a page to the grid width, capping unusually tall tiles without cropping."""
    return min(tile_width / width, 2 * tile_width / height)


def build_contact_sheets(
    image_paths: Sequence[Path],
    out_path: Path,
    *,
    title: str = "Slide review",
    pages_per_sheet: int = PAGES_PER_SHEET,
    tile_width: int = TILE_WIDTH,
    unit: str = "slide",
) -> list[Path]:
    """Paginate a reference in reading order, numbering files only for multiple sheets."""
    if pages_per_sheet < 1:
        raise ValueError("Pages per sheet must be positive")
    count = len(image_paths)
    if count <= pages_per_sheet:
        return [build_contact_sheet(image_paths, out_path, title=title, tile_width=tile_width, unit=unit)]

    # Ranges describe positions in the selection. Badges always show original numbers.
    subset = any(_page_number(path, i) != i for i, path in enumerate(image_paths, 1))
    label = f"Selected {unit}s" if subset else f"{unit.capitalize()}s"
    starts = range(0, count, pages_per_sheet)
    sheets = [out_path.with_name(f"{out_path.stem}_{i + 1:02d}{out_path.suffix}") for i in range(len(starts))]
    sources = {path.resolve() for path in image_paths}
    if any(sheet.resolve() in sources for sheet in sheets):
        raise ValueError("Choose contact sheet paths different from the rendered slides")
    for number, (start, path) in enumerate(zip(starts, sheets), 1):
        end = min(start + pages_per_sheet, count)
        caption = f"{label} {start + 1}–{end} of {count} · Sheet {number}/{len(starts)}"
        _write_contact_sheet(
            image_paths[start:end], path, title, caption, columns=4, tile_width=tile_width, offset=start,
            compress_level=1,
        )
    return sheets


def build_contact_sheet(
    image_paths: Sequence[Path],
    out_path: Path,
    *,
    title: str = "Slide review",
    columns: int | None = None,
    tile_width: int = TILE_WIDTH,
    unit: str = "slide",
) -> Path:
    """Write a framed PNG grid, keeping source page numbers for partial reviews."""
    count = len(image_paths)
    if out_path.resolve() in {path.resolve() for path in image_paths}:
        raise ValueError("Choose a contact sheet path different from the rendered slides")
    caption = f"{count} {unit}" if count == 1 else f"{count} {unit}s"
    return _write_contact_sheet(image_paths, out_path, title, caption, columns, tile_width)


def _write_contact_sheet(
    image_paths: Sequence[Path], out_path: Path, title: str, caption: str,
    columns: int | None, tile_width: int, *, offset: int = 0, compress_level: int = -1,
) -> Path:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError("Contact sheets require Pillow. Run: pip install Pillow") from exc

    count = len(image_paths)
    if not count:
        raise ValueError("At least one rendered slide is required")
    if columns is None:
        columns = 3 if count in (5, 6, 9) else min(count, 4)
    if columns < 1 or tile_width < 1:
        raise ValueError("Columns and tile width must be positive")

    # Measure each row from its own slides.
    sizes = []
    for path in image_paths:
        with Image.open(path) as image:
            scale = tile_scale(image.width, image.height, tile_width)
            sizes.append((max(1, round(image.width * scale)), max(1, round(image.height * scale))))
    heights = [
        max(height for _, height in sizes[start:start + columns])
        for start in range(0, count, columns)
    ]
    gap, banner, label = 20, 60, 32
    width = columns * (tile_width + gap) + gap
    height = banner + gap + sum(label + h + gap for h in heights)
    sheet = Image.new("RGB", (width, height), "#EFF3F8")
    draw = ImageDraw.Draw(sheet)
    for face in ("arialbd.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf"):
        try:
            heading = ImageFont.truetype(face, 24)
            badge = ImageFont.truetype(face, 16)
            break
        except OSError:
            continue
    else:
        heading = badge = ImageFont.load_default()
        caption = caption.replace("–", "-")
    draw.rectangle((0, 0, width, banner - 1), fill="#152238")
    draw.text((gap, banner // 2), title, font=heading, fill="white", anchor="lm")
    draw.text((width - gap, banner // 2), caption, font=badge, fill="#A9D8FF", anchor="rm")

    top = banner + gap
    for index, path in enumerate(image_paths):
        row, column = divmod(index, columns)
        if column == 0 and row:
            top += heights[row - 1] + label + gap
        w, h = sizes[index]
        left = gap + column * (tile_width + gap) + (tile_width - w) // 2
        number = _page_number(path, offset + index + 1)
        draw.rounded_rectangle((left, top, left + 60, top + 24), radius=5, fill="#284460")
        draw.text((left + 30, top + 12), f"P{number:02d}", font=badge, fill="white", anchor="mm")
        y = top + label
        draw.rectangle((left - 1, y - 1, left + w, y + h), fill="white", outline="#B6C4D5")
        with Image.open(path) as image:
            source = image if image.mode == "RGB" else image.convert("RGBA")
            tile = source.resize((w, h), getattr(Image, "Resampling", Image).LANCZOS)
            sheet.paste(tile, (left, y), tile if tile.mode == "RGBA" else None)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="PNG", compress_level=compress_level)
    return out_path
