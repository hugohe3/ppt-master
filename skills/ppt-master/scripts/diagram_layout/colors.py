#!/usr/bin/env python3
"""
PPT Master - Diagram Palette

Derive solid Office paints from a primary color and the slide surface.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input diagram.json

Dependencies:
    Standard library.
"""


def _rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def tint_toward(color: str, bg: str, ratio: float) -> str:
    """Composite a primary with a fraction of the background in sRGB."""
    return "#" + "".join(f"{round(a + (b - a) * ratio):02X}" for a, b in zip(_rgb(color), _rgb(bg)))


def _luminance(color):
    channels = (n / 255 for n in _rgb(color))
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def surface(accent: str, bg: str) -> str:
    """Keep 12% primary on light canvas and 21% on dark canvas."""
    return tint_toward(accent, bg, 0.79 if _luminance(bg) < 0.18 else 0.88)


def contrast_text(bg: str) -> str:
    """Choose white or dark ink for a solid accent."""
    base = _luminance(bg) + 0.05
    if 1.05 / base >= 4.5:
        return "#FFFFFF"
    return "#080D12" if base >= 4.5 * (_luminance("#080D12") + 0.05) else "#000000"


def readable(color: str, bg: str) -> str:
    """Retain as much hue as possible while reaching 4.5:1 for small text."""
    base = _luminance(bg) + 0.05
    ink = contrast_text(bg)
    for step in range(11):
        candidate = tint_toward(color, ink, step / 10)
        ratio = (_luminance(candidate) + 0.05) / base
        if max(ratio, 1 / ratio) >= 4.5:
            return candidate
    return ink
