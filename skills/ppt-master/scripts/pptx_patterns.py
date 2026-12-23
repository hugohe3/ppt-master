#!/usr/bin/env python3
"""PPT Master - DrawingML Pattern Tiles

Share the native preset vocabulary and SVG preview geometry across both directions.

Usage:
    from pptx_patterns import OOXML_PATTERN_PRESETS, pattern_tile

Examples:
    tile = pattern_tile("grid", "smGrid", "#123456", "#FFFFFF", fg_opacity=0.5)

Dependencies:
    Standard library and local SVG formatting helpers.
"""

from __future__ import annotations

import math
from xml.etree import ElementTree as ET

from svg_draft import _attrs


# Fixed 12px SVG previews. PowerPoint uses the preset name and the two paints.
_PATTERN_PATHS = {
    "smGrid": "M3 0V12 M9 0V12 M0 3H12 M0 9H12",
    "lgGrid": "M6 0V12 M0 6H12",
    "cross": "M3 0V12 M9 0V12 M0 3H12 M0 9H12",
    "diagCross": "M0 0L12 12 M0 12L12 0",
    "smCheck": "M0 0H3V3H0Z M6 0H9V3H6Z M3 3H6V6H3Z M9 3H12V6H9Z "
               "M0 6H3V9H0Z M6 6H9V9H6Z M3 9H6V12H3Z M9 9H12V12H9Z",
    "lgCheck": "M0 0H6V6H0Z M6 6H12V12H6Z",
    "smConfetti": "M1 2H3V4H1Z M8 1H9V3H8Z M5 7H7V9H5Z M10 10H12V11H10Z",
    "lgConfetti": "M1 1H6V4H1Z M7 6H11V11H7Z",
    "horzBrick": "M0 3H12 M0 9H12 M3 3V9 M9 0V3 M9 9V12",
    "diagBrick": "M0 0L12 12 M6 0L12 6 M0 6L6 12 M3 3L6 0 M6 12L9 9",
    "weave": "M0 3H8 M0 5H8 M4 9H12 M4 11H12 M2 6V12 M10 0V8",
    "plaid": "M0 2H12 M0 4H12 M2 0V12 M4 0V12 M0 9H12 M9 0V12",
    "trellis": "M0 0L12 12 M0 12L12 0 M0 2L10 12 M2 12L12 2",
    "zigZag": "M0 8L6 2L12 8",
    "wave": "M0 6Q3 0 6 6T12 6",
    "sphere": "M1 6A5 5 0 1 0 11 6A5 5 0 1 0 1 6 M3 6Q3 3 6 3",
    "divot": "M1 3L3 5L5 3 M7 9L9 7L11 9",
    "shingle": "M0 3H4Q6 3 6 6Q6 9 8 9H12",
    "solidDmnd": "M6 0L12 6L6 12L0 6Z",
    "openDmnd": "M6 0L12 6L6 12L0 6L6 0",
}
_PATTERN_LINES = {"horz": "M0 6H12", "vert": "M6 0V12", "upDiag": "M0 12L12 0", "dnDiag": "M0 0L12 12"}
_PATTERN_PATHS.update(_PATTERN_LINES)
_PATTERN_PATHS.update({
    prefix + axis[0].upper() + axis[1:]: path
    for axis, path in _PATTERN_LINES.items() for prefix in ("lt", "dk", "dash")
})
_PATTERN_PATHS.update({
    "narHorz": "M0 3H12 M0 9H12", "narVert": "M3 0V12 M9 0V12",
    "wdUpDiag": "M0 12L12 0", "wdDnDiag": "M0 0L12 12",
})
_PATTERN_PERCENT = {f"pct{n}": n for n in (5, 10, 20, 25, 30, 40, 50, 60, 70, 75, 80, 90)}
_PATTERN_DOTS = {"dotGrid": (6,), "dotDmnd": (3, 9)}

# Keep the exporter's closed ST_PresetPatternVal vocabulary tied to the previews.
OOXML_PATTERN_PRESETS = frozenset(_PATTERN_PATHS.keys() | _PATTERN_PERCENT.keys() | _PATTERN_DOTS.keys())


def pattern_tile(
    pattern_id: str,
    preset: str,
    fg: str,
    bg: str | None,
    *,
    fg_opacity: float = 1.0,
    bg_opacity: float = 1.0,
) -> ET.Element:
    """Build a named SVG tile with independent foreground and background paints."""
    tile = ET.Element("pattern", _attrs(
        id=pattern_id, data_pptx_pattern=preset, patternUnits="userSpaceOnUse", width=12, height=12,
    ))
    # The exporter infers the background from the first filled rectangle.
    # Reserve it even for transparent tiles whose foreground is also a rectangle.
    if bg is None:
        bg, bg_opacity = "#FFFFFF", 0
    ET.SubElement(tile, "rect", _attrs(width=12, height=12, fill=bg, fill_opacity=bg_opacity))
    fill = _attrs(fill=fg, fill_opacity=fg_opacity)
    if preset in _PATTERN_PERCENT:
        side = 12 * math.sqrt(_PATTERN_PERCENT[preset] / 100)
        offset = 6 - side / 2
        ET.SubElement(tile, "rect", _attrs(x=offset, y=offset, width=side, height=side) | fill)
    elif preset in _PATTERN_DOTS:
        for n in _PATTERN_DOTS[preset]:
            ET.SubElement(tile, "circle", _attrs(cx=n, cy=n, r=1) | fill)
    else:
        path = _PATTERN_PATHS[preset]
        width = {"lt": 0.5, "dk": 2, "sm": 0.5, "lg": 0.5, "wd": 3}.get(preset[:2], 1)
        dash = "3 3" if preset.startswith("dash") else None
        paint = fill if path.endswith("Z") else _attrs(
            fill="none", stroke=fg, stroke_width=width, stroke_opacity=fg_opacity, stroke_dasharray=dash,
        )
        ET.SubElement(tile, "path", paint, d=path)
    return tile
