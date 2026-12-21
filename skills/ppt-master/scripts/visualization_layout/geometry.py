#!/usr/bin/env python3
"""
PPT Master - Data Visual Geometry

Measure text once for SVG labels and native companion boxes.

Usage:
    Import Drawing and Scale from visualization_layout.geometry.

Examples:
    python3 scripts/data_visual_svg.py render --input chart.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from diagram_layout.geometry import segment_crosses_box
from diagram_layout.measure import measure_text, wrap_text
from diagram_layout.spec import Box

from .spec import LayoutError, Visual


def element(parent: ET.Element, tag: str, **attrs) -> ET.Element:
    """Keep visible coordinates compact without rounding the source data."""
    return ET.SubElement(parent, tag, {
        k.replace("_", "-"): v if isinstance(v, str) else fmt(v) for k, v in attrs.items()
    })


def plot_comment(key: str, area: dict[str, float]) -> ET.Element:
    """Write the scoped plot rectangle consumed by chart verification."""
    fields = " ".join(f"{k}={fmt(n)}" for k, n in area.items())
    return ET.Comment(f" chart-plot-area: object={key} {fields} ")


def number_format(values: list, unit: str) -> tuple[int, str]:
    if '"' in unit:
        raise ValueError("Units cannot contain double quotes")
    exponents = (Decimal(str(v)).normalize().as_tuple().exponent for v in values)
    digits = max(0, -min(exponents, default=0))
    if digits > 30:
        raise ValueError("Rescale the data to fit Excel's fixed-point decimal precision")
    return digits, "0" + ("." + "0" * digits if digits else "") + (f'"{unit}"' if unit else "")


def _nice(value: Decimal) -> Decimal:
    power = Decimal(1).scaleb(value.adjusted())
    steps = (Decimal(f) * power for f in (1, 2, 2.5, 3, 4, 5, 10))
    return next(step for step in steps if step >= value)


@dataclass
class Scale:
    ticks: list
    labels: list[str]
    config: dict

    def fraction(self, value: float) -> float:
        return (value - self.ticks[0]) / (self.ticks[-1] - self.ticks[0])


def scale(values: list, unit: str, *, zero: bool, reference: float | None = None) -> Scale:
    """Center an optional quadrant guide on a real native major gridline."""
    lo, hi = Decimal(str(min(values))), Decimal(str(max(values)))
    if not lo.is_finite() or not hi.is_finite():
        raise ValueError("Rescale the data to keep axis limits finite")
    if zero:
        lo, hi = min(lo, Decimal(0)), max(hi, Decimal(0))
    if hi == lo:
        hi += max(1, abs(lo) / 5)
    if reference is not None:
        center = Decimal(str(reference))
        step = _nice(max(hi - center, center - lo) * Decimal("1.06"))
        start, count = center - step, 2
    else:
        pad = (hi - lo) * Decimal("0.06")
        low, high = lo - (pad if lo != 0 else 0), hi + (pad if hi != 0 else 0)
        step = _nice((high - low) / 5)
        first = math.floor(low / step)
        start, count = first * step, math.ceil(high / step) - first
    exact = [start + i * step for i in range(count + 1)]
    ticks = [float(n) for n in exact]
    if (not math.isfinite(ticks[-1] - ticks[0]) or float(step) <= 0
            or any(not math.isclose(b - a, float(step)) for a, b in zip(ticks, ticks[1:]))
            or any(Decimal(str(n)) != target for n, target in zip(ticks, exact))):
        raise ValueError("Rescale the data to keep axis ticks representable")
    digits, code = number_format(ticks, unit)
    labels = [f"{n:.{digits}f}{unit}" for n in exact]
    return Scale(ticks, labels, dict(minimum=ticks[0], maximum=ticks[-1], major_unit=float(step),
                                     number_format=code, label_position="low"))


class Drawing:
    """Collect native chrome and measured editable labels for one chart."""

    def __init__(self, v: Visual, colors: int):
        self.v = v
        palette = v.theme["palette"]
        self.colors = [palette[i % len(palette)] for i in range(colors)]
        self.style = dict(colors=self.colors, font_family=v.theme["font_family"],
                          axis_font_size=v.size, axis_title_font_size=v.size, legend_font_size=v.size)
        self.payload = {"style": self.style}
        self.root = element(v.group, "g", id=v.key + "-chartArea")
        self.bounds = []
        self.markers = []
        self.segments = []

    def width(self, text: str, bold: bool = False, size: float | None = None) -> float:
        return measure_text(text, size=size or self.v.size, family=self.v.theme["font_family"],
                            weight="bold" if bold else "normal")

    def categories(self, values: list[str], width: float, horizontal: bool) -> list[list[str]]:
        """Apply the widest unbreakable unit to every equal-width category slot."""
        rows, minimum = [], 0
        for value in values:
            lines, _, large = wrap_text(value, size=self.v.size, family=self.v.theme["font_family"],
                                        max_width=max(0, width + 0.01))
            rows.append(lines)
            for _, measured in large:
                minimum = max(minimum, measured)
        if minimum:
            needed = minimum / 0.32 if horizontal else self.v.width + (minimum - width) * len(values)
            raise LayoutError("Widen category labels", needed, self.v.height)
        return rows

    def plot(self, x: float, y: float, width: float, height: float) -> None:
        v = self.v
        if width < 5 * v.size or height < 4 * v.size:
            raise LayoutError("Increase plot space", v.width + max(0, 5 * v.size - width),
                              v.height + max(0, 4 * v.size - height))
        self.x, self.y, self.w, self.h = x, y, width, height
        area = dict(x=x, y=y, width=width, height=height)
        self.payload["plot_area"] = {k: float(fmt(n)) for k, n in area.items()}
        self.root.insert(0, plot_comment(v.key, area))

    def fits(self, box: tuple) -> bool:
        x, y, w, h = box
        v = self.v
        if x < v.x - 0.01 or y < v.y - 0.01 or x + w > v.x + v.width + 0.01 or y + h > v.y + v.height + 0.01:
            return False
        return (all(x + w <= a or x >= a + c or y + h <= b or y >= b + d
                    for a, b, c, d in self.bounds + self.markers)
                and not any(segment_crosses_box(seg, Box(*box), 2) for seg in self.segments))

    def label(self, parent: ET.Element, text: str, x: float, y: float, anchor: str = "middle",
              *, color: str | None = None, bold: bool = False, size: float | None = None,
              note: bool = False, optional: bool = False) -> bool:
        """Use centerline coordinates. Try alternate point positions before failing."""
        v = self.v
        size = size or v.size
        color = color or v.theme["secondary_text"]
        width = self.width(text, bold, size)
        left = x - {"start": 0, "middle": width / 2, "end": width}[anchor]
        box = (left, y - 0.6 * size, width, 1.2 * size)
        if not self.fits(box):
            if optional:
                return False
            raise LayoutError(f"Label {text!r} needs more space in {v.key}",
                              max(v.width * 1.2, width + size), v.height * 1.2)
        self.bounds.append(box)
        line = element(parent, "text", x=x, y=y + size * 0.25, text_anchor=anchor, fill=color,
                       font_size=size, font_weight="bold" if bold else "normal")
        line.text = text
        if note:
            self.payload.setdefault("notes", []).append(dict(
                text=text, x=left, y=box[1], width=width, height=box[3], color=color,
                font_size=size, bold=bold, align={"start": "l", "middle": "ctr", "end": "r"}[anchor],
            ))
        return True
