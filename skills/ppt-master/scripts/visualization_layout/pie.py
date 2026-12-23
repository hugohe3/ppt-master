#!/usr/bin/env python3
"""
PPT Master - Pie and Doughnut Charts

Keep angle-independent outside labels in a measured category and value column.

Usage:
    Import pie from visualization_layout.pie.

Examples:
    python3 scripts/data_visual_svg.py describe donut_chart

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math

from compact_svg_coordinates import format_coordinate as fmt
from diagram_layout.colors import readable

from .geometry import Drawing, element
from .spec import LayoutError, Visual


def _sector(cx, cy, r, hole, start, end):
    def point(radius, angle):
        return f"{fmt(cx + math.cos(angle) * radius)} {fmt(cy + math.sin(angle) * radius)}"

    def arc(radius, a, b):
        # A full circle needs two arcs, even when there is just one category.
        mid = (a + b) / 2
        prefix = f"A {fmt(radius)} {fmt(radius)} 0 0 {int(b > a)}"
        return f"{prefix} {point(radius, mid)} {prefix} {point(radius, b)}"

    outer = f"M {point(r, start)} {arc(r, start, end)}"
    inner = f"{point(hole, end)} {arc(hole, end, start)}" if hole else point(0, 0)
    return f"{outer} L {inner} Z"


def _percent(share: float) -> str:
    percent = share * 100
    digits = max(1, -math.floor(math.log10(percent)))
    return f"{percent:.{digits}f}".removesuffix(".0") + "%"


def pie(v: Visual) -> dict:
    data, s = v.data, v.size
    names = data["categories"]
    d = Drawing(v, len(names))
    values = data["series"][0]["values"]
    largest = max(values)
    weights = [value / largest for value in values]
    total = math.fsum(weights)
    shares = [weight / total for weight in weights]
    if not all(0 < share <= 1 for share in shares):
        raise ValueError("Rescale the data to keep every sector representable")
    show_legend = data.get("show_legend", True)
    reserved = legend_height = 0
    if show_legend:
        percents = [_percent(share) for share in shares]
        label_width = max(d.width(n, True) for n in names) + max(d.width(n, True) for n in percents) + s
        reserved = label_width + 1.8 * s
        legend_height = len(names) * 1.55 * s
    side = min(v.width - reserved, v.height)
    ratio = data.get("hole_size", 66) / 100 if v.kind == "donut_chart" else 0
    center = [t for t in (data.get("center"), data.get("center_title")) if t]
    sizes = [s * (1.75 if t == data.get("center") else 0.92) for t in center]
    height = sum(sizes) * 1.3
    min_side = 7 * s
    if center:
        widest = max(d.width(t, True, size) for t, size in zip(center, sizes))
        min_side = max(min_side, math.hypot(widest, height) / ratio)
    if v.height < legend_height or side < min_side:
        raise LayoutError("Enlarge the chart frame or the doughnut hole",
                          min_side + reserved, max(min_side, legend_height))
    r = side / 2
    cx = v.x + (r if show_legend else v.width / 2)
    cy = v.y + v.height / 2
    d.plot(cx - r, cy - r, side, side)
    angle = -math.pi / 2
    for share, color in zip(shares, d.colors):
        next_angle = angle + math.tau * share
        if (next_angle - angle) * r < 0.02:
            raise LayoutError("Sector below SVG precision", v.width * 2, v.height * 2)
        element(d.root, "path", d=_sector(cx, cy, r, ratio * r, angle, next_angle), fill=color)
        angle = next_angle
    top = cy - height / 2
    for text, size in zip(center, sizes):
        emph = text == data.get("center")
        d.label(d.root, text, cx, top + size * 0.65, note=True, size=size, bold=emph,
                color=v.theme["text" if emph else "secondary_text"])
        top += size * 1.3
    if show_legend:
        # Each measured pair becomes editable companion text. A native legend would duplicate it.
        legend = element(d.root, "g", id=v.key + "-legend")
        pitch = min(2.6 * s, v.height / len(names))
        ink = readable(v.theme["text"], v.theme["bg"])
        for i, (name, text, color) in enumerate(zip(names, percents, d.colors)):
            y = cy + (i - (len(names) - 1) / 2) * pitch
            d.label(legend, name, v.x + v.width - label_width, y, "start",
                    color=readable(color, v.theme["bg"]), bold=True, note=True)
            d.label(legend, text, v.x + v.width, y, "end", color=ink, bold=True, note=True)
    d.payload.update(type="pie" if not ratio else "doughnut", categories=names, series=data["series"])
    if ratio:
        d.payload["hole_size"] = round(ratio * 100)
    return d.payload
