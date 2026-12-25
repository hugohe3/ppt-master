#!/usr/bin/env python3
"""
PPT Master - Radar Chart Layout

Project series onto a shared radial scale. See scripts/docs/data-visual.md.

Usage:
    Import radar from visualization_layout.radar.

Examples:
    python3 scripts/data_visual_svg.py describe radar_chart

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math

from compact_svg_coordinates import format_coordinate as fmt
from diagram_layout.colors import tint_toward

from .geometry import Drawing, element, scale
from .spec import LayoutError, Visual


_TYPES = {"standard": "radar", "markers": "radarMarkers", "filled": "radarFilled"}


def _points(vertices):
    return " ".join(f"{fmt(x)},{fmt(y)}" for x, y in vertices)


def _radius(d, directions, top):
    """Solve each outer label's horizontal bound using its spoke angle."""
    v, s = d.v, d.v.size
    radius = min(v.width / 2, (v.height - top) / 2 - 2.2 * s)
    width = 6 * s
    for name, (dx, _) in zip(v.data["categories"], directions):
        extent = d.width(name) + 0.25 * s
        if abs(dx) < 0.01:
            width = max(width, extent)
        else:
            radius = min(radius, (v.width / 2 - extent) / abs(dx) - 0.85 * s)
            width = max(width, 2 * (extent + 3.85 * s * abs(dx)))
    if radius < 3 * s - 1e-6 or width > v.width + 1e-6:
        raise LayoutError("Enlarge the radar or shorten dimension labels",
                          math.ceil(width), math.ceil(top + 10.4 * s))
    return radius


def _web(d, directions, axis):
    """Keep axis-end labels outside the grid and the legend above the web."""
    v, s = d.v, d.v.size
    names = v.data["categories"]
    top = d.legend([row["name"] for row in v.data["series"]])
    caption = f"{axis.labels[0]} – {axis.labels[-1]}"
    d.label(d.root, caption, v.x, v.y + top + 0.8 * s, "start", note=True)
    if top:
        # Native top legends include box padding and render the 12 o'clock
        # category label outside the inner plot box; reserve clear headroom.
        top += 1.6 * s
    elif d.width(caption) + s > (v.width - d.width(names[0])) / 2:
        top += 1.6 * s
    radius = _radius(d, directions, top)
    cx, cy = v.x + v.width / 2, v.y + (v.height + top) / 2
    d.plot(cx - radius, cy - radius, 2 * radius, 2 * radius)
    d.root[0].text = (f" chart-plot-area: object={v.key} | radar | "
                      f"center: {fmt(cx)},{fmt(cy)} | radius: {fmt(radius)} ")
    pale = v.theme.get("grid") or tint_toward(v.theme["secondary_text"], v.theme["bg"], 0.7)
    if "grid" in v.theme:
        d.style["grid_color"] = pale
    grid = element(d.root, "g", id=v.key + "-grid", fill="none", stroke=pale)
    for tick in axis.ticks[1:]:
        r = radius * axis.fraction(tick)
        vertices = [(cx + dx * r, cy + dy * r) for dx, dy in directions]
        element(grid, "polygon", points=_points(vertices))
    labels = element(d.root, "g", id=v.key + "-categories")
    for name, (dx, dy) in zip(names, directions):
        element(grid, "line", x1=cx, y1=cy, x2=cx + dx * radius, y2=cy + dy * radius)
        vertical = abs(dx) < 0.01
        anchor = "middle" if vertical else ("start" if dx > 0 else "end")
        offset = radius + (1.4 if vertical else 0.85) * s
        d.label(labels, name, cx + dx * offset, cy + dy * offset, anchor, color=v.theme["text"])
    return cx, cy, radius


def radar(v: Visual) -> dict:
    """Start at twelve o'clock and advance clockwise in workbook category order."""
    series, names = v.data["series"], v.data["categories"]
    style = v.data.get("style", "standard")
    d = Drawing(v, len(series))
    angles = (math.tau * i / len(names) for i in range(len(names)))
    directions = [(math.sin(angle), -math.cos(angle)) for angle in angles]
    values = [n for row in series for n in row["values"]]
    axis = scale(values, v.data.get("unit", ""), zero=True)
    # Axis padding need not add an empty outer ring for an exact endpoint.
    if max(values) == axis.ticks[-2]:
        axis.ticks.pop()
        axis.labels.pop()
        axis.config["maximum"] = axis.ticks[-1]
    cx, cy, radius = _web(d, directions, axis)
    opacity = 0.32
    for row, color in zip(series, d.colors):
        vertices = []
        for n, (dx, dy) in zip(row["values"], directions):
            r = radius * axis.fraction(n)
            vertices.append((cx + dx * r, cy + dy * r))
        paint = dict(fill=color, fill_opacity=opacity) if style == "filled" else dict(fill="none")
        element(d.root, "polygon", points=_points(vertices), stroke=color, stroke_width=2.5,
                stroke_linejoin="round", **paint)
        if style == "markers":
            for x, y in vertices:
                element(d.root, "circle", cx=x, cy=y, r=4, fill=color)
    payload_series = [
        dict(row, fill_opacity=opacity, line_width=2.5) if style == "filled" else dict(row, line_width=2.5)
        for row in series
    ]
    d.payload.update(type=_TYPES[style], categories=names, series=payload_series,
                     show_value_axis_labels=False, axes={
                         "category": dict(major_gridlines=True),
                         "value": dict(axis.config, major_gridlines=True, label_position="none"),
                     })
    return d.payload
