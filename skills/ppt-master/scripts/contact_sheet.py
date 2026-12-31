#!/usr/bin/env python3
"""
PPT Master - Slide Contact Sheets

Arrange rendered slides in reading order with page labels outside the artwork.

Usage:
    Imported by visual_review.py and pptx_preview.py.

Examples:
    build_contact_sheet([Path("slide-01.png")], Path("contact_sheet.png"))

Dependencies:
    Pillow
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path


_PAGE_RE = re.compile(r"^(?:slide-|p)?(\d+)(?:\D|$)", re.IGNORECASE)


def build_contact_sheet(
    image_paths: Sequence[Path],
    out_path: Path,
    *,
    title: str = "Slide review",
    columns: int | None = None,
    tile_width: int = 560,
    unit: str = "slide",
) -> Path:
    """Write a framed PNG grid, keeping source page numbers for partial reviews."""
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
    if out_path.resolve() in {path.resolve() for path in image_paths}:
        raise ValueError("Choose a contact sheet path different from the rendered slides")

    # Measure each row from its own slides. Cap unusually tall tiles without cropping.
    sizes = []
    for path in image_paths:
        with Image.open(path) as image:
            scale = min(tile_width / image.width, 2 * tile_width / image.height)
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
    draw.rectangle((0, 0, width, banner - 1), fill="#152238")
    draw.text((gap, banner // 2), title, font=heading, fill="white", anchor="lm")
    caption = f"{count} {unit}" if count == 1 else f"{count} {unit}s"
    draw.text((width - gap, banner // 2), caption, font=badge, fill="#A9D8FF", anchor="rm")

    top = banner + gap
    for index, path in enumerate(image_paths):
        row, column = divmod(index, columns)
        if column == 0 and row:
            top += heights[row - 1] + label + gap
        w, h = sizes[index]
        left = gap + column * (tile_width + gap) + (tile_width - w) // 2
        match = _PAGE_RE.match(path.stem)
        number = int(match.group(1)) if match else index + 1
        draw.rounded_rectangle((left, top, left + 60, top + 24), radius=5, fill="#284460")
        draw.text((left + 30, top + 12), f"P{number:02d}", font=badge, fill="white", anchor="mm")
        y = top + label
        draw.rectangle((left - 1, y - 1, left + w, y + h), fill="white", outline="#B6C4D5")
        with Image.open(path) as image:
            source = image if image.mode == "RGB" else image.convert("RGBA")
            tile = source.resize((w, h), getattr(Image, "Resampling", Image).LANCZOS)
            sheet.paste(tile, (left, y), tile if tile.mode == "RGBA" else None)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="PNG")
    return out_path
