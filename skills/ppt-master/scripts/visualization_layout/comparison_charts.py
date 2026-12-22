#!/usr/bin/env python3
"""
PPT Master - Measured Comparison Charts

Draw bullet, dumbbell and heatmap charts as editable SVG primitives.
See scripts/docs/data-visual.md for the input contract.

Usage:
    Import bullet, dumbbell or heatmap from visualization_layout.comparison_charts.

Examples:
    python3 scripts/data_visual_svg.py render --input chart.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from decimal import Decimal

from compact_svg_coordinates import format_coordinate as fmt
from diagram_layout.colors import contrast_text, tint_toward

from .geometry import Drawing, element, number_format
from .spec import LayoutError, Visual


def _plot(d, left, top, right, bottom, min_width, min_height):
    """Reserve all label gutters before checking the per-item space."""
    v, s = d.v, d.v.size
    width = left + max(5 * s, min_width) + right
    height = top + max(4 * s, min_height) + bottom
    if width > v.width or height > v.height:
        raise LayoutError(f"Increase the frame for {v.key} or shorten labels", width, height)
    d.plot(v.x + left, v.y + top, v.width - left - right, v.height - top - bottom)


def _tracks(d, categories, notes, *, legend_width=0, point_width=0):
    """Place categories and aligned annotations outside horizontal or vertical tracks."""
    v, s = d.v, d.v.size
    horizontal = v.data.get("orientation", "horizontal") == "horizontal"
    header = 2 * s if legend_width else 0
    name_width = max(map(d.width, categories))
    widths = [max(d.width(text, bold=j == 0) for text in column) for j, column in enumerate(notes)]
    count = len(categories)
    if horizontal:
        pad = point_width + 0.8 * s if point_width else 0
        left = name_width + s + pad
        right = sum(widths) + len(widths) * 1.4 * s + pad
        _plot(d, left, header, right, 0, legend_width - left - right, count * 1.65 * s)
        start, slot = d.y, d.h / count
    else:
        pad = 2 * s if point_width else 0
        top = header + len(notes) * 1.65 * s + pad
        width = max(name_width, point_width, *(w + j * s for j, w in enumerate(widths))) + 0.8 * s
        _plot(d, 0, top, 0, 1.8 * s + pad, max(legend_width, count * width), 0)
        start, slot = d.x, d.w / count
    labels = element(d.root, "g", id=v.key + "-categories")
    centers = [start + (i + 0.5) * slot for i in range(count)]
    for i, (name, center) in enumerate(zip(categories, centers)):
        if horizontal:
            d.label(labels, name, v.x, center, "start", color=v.theme["text"])
        else:
            d.label(labels, name, center, v.y + v.height - 0.8 * s, color=v.theme["text"])
        x = d.x + d.w + pad
        for j, (column, width) in enumerate(zip(notes, widths)):
            if horizontal:
                x += 1.4 * s + width
                y = center
            else:
                x, y = center + j * 0.5 * s, v.y + header + (j + 0.5) * 1.65 * s
            d.label(labels, column[i], x, y, "end" if horizontal else "middle",
                    bold=j == 0, color=v.theme["secondary_text"] if j else v.theme["text"])
            if j:
                # Repeat the target mark beside its number without imposing a language.
                tx = x - (width if horizontal else d.width(column[i]) / 2) - 0.55 * s
                element(labels, "line", x1=tx, y1=y - 0.46 * s, x2=tx, y2=y + 0.46 * s,
                        stroke=v.theme["text"], stroke_width=0.18 * s)
    return horizontal, centers, slot


def bullet(v: Visual) -> None:
    """Scale each KPI to its own bounds and keep over-target values visible."""
    d, s, items = Drawing(v, 1), v.size, v.data["items"]
    for item in items:
        poor, ok, good = item["ranges"]
        if not 0 < poor < ok < good:
            raise ValueError("Set increasing bullet ranges: 0 < poor < ok < good")
    unit = v.data.get("unit", "")
    digits, _ = number_format([item[k] for item in items for k in ("actual", "target")], unit)
    notes = [[f"{Decimal(str(item[k])):.{digits}f}{unit}" for item in items]
             for k in ("actual", "target")]
    horizontal, centers, slot = _tracks(d, [item["label"] for item in items], notes)
    thickness = min(slot * 0.62, 3.5 * s)
    length = d.w if horizontal else d.h
    bands = [tint_toward(v.theme["bg"], d.colors[0], t) for t in (0.1, 0.22, 0.36)]
    bars = element(d.root, "g", id=v.key + "-bars")
    for center, item in zip(centers, items):
        actual, target, ranges = item["actual"], item["target"], item["ranges"]
        maximum = max(actual, target, ranges[-1])
        segments = [(a, b, thickness, color) for a, b, color in zip([0, *ranges], ranges, bands)]
        if actual:
            segments.append((0, actual, thickness * 0.38, d.colors[0]))
        for lower, upper, span, color in segments:
            start, end = length * (lower / maximum), length * (upper / maximum)
            if fmt(end - start) == "0":
                raise LayoutError("Extend the bullet scale or rescale the values",
                                  v.width * 2, v.height * 2)
            if horizontal:
                x, y, w, h = d.x + start, center - span / 2, end - start, span
            else:
                x, y, w, h = center - span / 2, d.y + d.h - end, span, end - start
            element(bars, "rect", x=x, y=y, width=w, height=h, fill=color)
        mark = length * (target / maximum)
        a, b = center - 0.6 * thickness, center + 0.6 * thickness
        if horizontal:
            line = dict(x1=d.x + mark, y1=a, x2=d.x + mark, y2=b)
        else:
            line = dict(x1=a, y1=d.y + d.h - mark, x2=b, y2=d.y + d.h - mark)
        element(bars, "line", **line, stroke=v.theme["text"], stroke_width=0.22 * s)


def _dot(d, group, x, y, before):
    s, theme = d.v.size, d.v.theme
    if before:
        element(group, "circle", cx=x, cy=y, r=0.43 * s, fill=theme["bg"],
                stroke=theme["secondary_text"], stroke_width=0.14 * s)
    else:
        element(group, "circle", cx=x, cy=y, r=0.29 * s, fill=theme["text"])


def _legend(d, names, width):
    v, s = d.v, d.v.size
    group = element(d.root, "g", id=v.key + "-legend")
    x, y = v.x + (v.width - width) / 2, v.y + 0.8 * s
    for j, name in enumerate(names):
        _dot(d, group, x + 0.5 * s, y, j == 0)
        d.label(group, name, x + 1.4 * s, y, "start", color=v.theme["text"])
        x += d.width(name) + 3.1 * s


def dumbbell(v: Visual) -> None:
    """Compare endpoints on one domain, with outward labels even at a tie."""
    d, s = Drawing(v, 2), v.size
    data, unit = v.data, v.data.get("unit", "")
    before, after = [[Decimal(str(n)) for n in row["values"]] for row in data["series"]]
    values = before + after
    lo, hi = min(values), max(values)
    digits, _ = number_format(values, unit)
    labels = {n: f"{n:.{digits}f}{unit}" for n in values}
    deltas = [f"Δ {b - a:+.{digits}f}{unit}" for a, b in zip(before, after)]
    names = [row["name"] for row in data["series"]]
    legend_width = sum(map(d.width, names)) + 4.5 * s
    horizontal, centers, _ = _tracks(d, data["categories"], [deltas], legend_width=legend_width,
                                      point_width=max(map(d.width, labels.values())))
    _legend(d, names, legend_width)
    marks = element(d.root, "g", id=v.key + "-points")
    track = tint_toward(v.theme["bg"], v.theme["secondary_text"], 0.25)

    def point(center, value):
        t = float((value - lo) / (hi - lo)) if hi > lo else 0.5
        return (d.x + d.w * t, center) if horizontal else (center, d.y + d.h * (1 - t))

    for center, a, b in zip(centers, before, after):
        if horizontal:
            line = dict(x1=d.x, y1=center, x2=d.x + d.w, y2=center)
        else:
            line = dict(x1=center, y1=d.y, x2=center, y2=d.y + d.h)
        element(marks, "line", **line, stroke=track, stroke_width=0.1 * s)
        start, end = point(center, a), point(center, b)
        if a != b:
            element(marks, "line", x1=start[0], y1=start[1], x2=end[0], y2=end[1],
                    stroke=d.colors[0 if b > a else 1], stroke_width=0.32 * s)
        _dot(d, marks, *start, True)
        _dot(d, marks, *end, False)
        # Keep the smaller and larger values in gutters on their respective sides.
        small, large = labels[min(a, b)], labels[max(a, b)]
        if horizontal:
            d.label(marks, small, d.x - 0.75 * s, center, "end")
            d.label(marks, large, d.x + d.w + 0.75 * s, center, "start")
        else:
            d.label(marks, small, center, d.y + d.h + 1.28 * s)
            d.label(marks, large, center, d.y - 1.28 * s)


def heatmap(v: Visual) -> None:
    """Measure cell contents, row and column headers, and a stepped color key."""
    d, s, data = Drawing(v, 1), v.size, v.data
    rows, columns, matrix = data["rows"], data["columns"], data["values"]
    if len(matrix) != len(rows) or any(len(row) != len(columns) for row in matrix):
        raise ValueError("Match heatmap values to the number of rows and columns")
    unit, show = data.get("unit", ""), data.get("show_values", True)
    values = [Decimal(str(n)) for row in matrix for n in row]
    lo, hi = min(values), max(values)
    digits, _ = number_format(values, unit)
    low, high = data.get("low_color", v.theme["surface"]), data.get("high_color", d.colors[0])

    def label(n):
        return f"{n:.{digits}f}{unit}"

    headings = max(map(d.width, columns))
    cell = max(d.width(label(n)) for n in values) if show else 0
    left = max(map(d.width, rows)) + s
    min_width = len(columns) * (max(headings, cell) + 0.8 * s)
    steps = [i / 6 for i in range(7)] if hi > lo else [0.5]
    key_width = d.width(label(lo)) + (len(steps) + 0.6) * s
    if hi > lo:
        key_width += d.width(label(hi)) + 0.6 * s
    _plot(d, left, 1.9 * s, 0, 2.2 * s, max(min_width, key_width - left), len(rows) * 1.7 * s)
    w, h = d.w / len(columns), d.h / len(rows)
    cells = element(d.root, "g", id=v.key + "-cells")
    for j, name in enumerate(columns):
        d.label(cells, name, d.x + (j + 0.5) * w, v.y + 0.8 * s, color=v.theme["text"])
    gap = 0.12 * s
    for i, name in enumerate(rows):
        y = d.y + i * h
        d.label(cells, name, d.x - 0.7 * s, y + h / 2, "end", color=v.theme["text"])
        for j in range(len(columns)):
            x, n = d.x + j * w, values[i * len(columns) + j]
            fill = tint_toward(low, high, float((n - lo) / (hi - lo)) if hi > lo else 0.5)
            element(cells, "rect", x=x + gap / 2, y=y + gap / 2, width=w - gap,
                    height=h - gap, fill=fill)
            if show:
                d.label(cells, label(n), x + w / 2, y + h / 2, color=contrast_text(fill))
    key = element(d.root, "g", id=v.key + "-legend")
    x, y = v.x + (v.width - key_width) / 2, v.y + v.height - 0.9 * s
    d.label(key, label(lo), x, y, "start")
    x += d.width(label(lo)) + 0.6 * s
    for t in steps:
        element(key, "rect", x=x, y=y - 0.36 * s, width=s, height=0.72 * s,
                fill=tint_toward(low, high, t))
        x += s
    if hi > lo:
        d.label(key, label(hi), x + 0.6 * s, y, "start")
