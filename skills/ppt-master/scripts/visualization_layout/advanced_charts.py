#!/usr/bin/env python3
"""
PPT Master - Measured ChartEx Breakdowns

Lay out waterfall, funnel and Pareto series. See scripts/docs/data-visual.md.

Usage:
    Import chart_ex from visualization_layout.advanced_charts.

Examples:
    python3 scripts/data_visual_svg.py describe waterfall_chart pareto_chart --compact

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal

from compact_svg_coordinates import format_coordinate as fmt
from diagram_layout.colors import contrast_text, tint_toward

from .geometry import Drawing, element, line_path
from .spec import LayoutError, Visual


def _number(value):
    # ChartEx uses General for automatic value labels.
    return str(int(value)) if int(value) == value else str(value)


def _has_unit(caption: str, unit: str) -> bool:
    token = rf"(?<!\w){re.escape(unit)}(?!\w)"
    if re.search(token, caption):
        return True
    # Allow CJK compounds within unit annotations, but keep USD distinct from USDC.
    pattern = token if unit.isascii() and unit.isalnum() else re.escape(unit)
    for group in re.findall(r"\([^()（）]*\)|（[^()（）]*）", caption):
        content = group[1:-1].strip()
        if re.search(pattern, content, re.ASCII | re.IGNORECASE):
            return True
        if unit.lower() == "usd" and re.fullmatch(r"(?:us)?\$\s*[kmbt]?", content.lower()):
            return True
    return False


def _header(d):
    v, s = d.v, d.v.size
    caption = v.data.get("value_title", "")
    if unit := v.data.get("unit"):
        caption = caption or v.data["series"][0]["name"]
        if not _has_unit(caption, unit):
            caption = f"{caption} ({unit})"
    if not caption:
        return 0
    d.label(d.root, caption, v.x, v.y + 0.75 * s, "start", bold=True, note=True)
    d.payload.update(y=v.y + 2 * s, height=v.height - 2 * s)
    return 2 * s


def _columns(d, top, pareto=False):
    v, s = d.v, d.v.size
    names, values = d.payload["categories"], d.payload["series"][0]["values"]
    right = s + d.width("100%") if pareto else 0
    width = v.width - right
    slot = width / len(names)
    minimum = max(d.width(_number(n), True) for n in values) + 0.5 * s
    if slot < minimum:
        raise LayoutError("Widen value columns", minimum * len(names) + right, v.height)
    rows = d.categories(names, slot - 0.45 * s, False)
    # Pareto values sit below the plot, clear of the entire cumulative path.
    top += (0.8 if pareto else 1.8) * s
    bottom = (max(map(len, rows)) * 1.34 + (2.5 if pareto else 2.25)) * s
    d.plot(v.x, v.y + top, width, v.height - top - bottom)
    cats = element(d.root, "g", id=v.key + "-categories")
    for i, (name, row) in enumerate(zip(names, rows)):
        x = d.x + (i + 0.5) * slot
        d.category_label(cats, name, row, x, d.y + d.h + 2.75 * s)
    return slot


def _bar(d, x, width, y1, y2, color):
    if y1 == y2:
        element(d.root, "line", x1=x, x2=x + width, y1=y1, y2=y1, stroke=color, stroke_width=2)
        return
    if fmt(abs(y2 - y1)) == "0":
        raise LayoutError("Bar below SVG precision", d.v.width, d.v.height * 2)
    element(d.root, "rect", x=x, y=min(y1, y2), width=width, height=abs(y2 - y1), fill=color)


def _waterfall(d, top):
    v, s = d.v, d.v.size
    values = d.payload["series"][0]["values"]
    d.payload["subtotals"] = v.data.get("subtotals", [0])
    totals = set(d.payload["subtotals"])
    balance = Decimal(0)
    steps = []
    for i, value in enumerate(values):
        amount = Decimal(str(value))
        total = i in totals
        if total and i and amount != balance:
            raise ValueError(f"Subtotal {i} must equal the running balance {balance}")
        start = Decimal(0) if total else balance
        balance = start + amount
        steps.append((start, balance, d.colors[2 if total else int(value < 0)]))

    slot = _columns(d, top)
    low = min(min(a, b) for a, b, _ in steps)
    high = max(max(a, b) for a, b, _ in steps)
    span = high - low or Decimal(1)

    def project(value):
        return d.y + d.h * float((high - value) / span)

    ink = v.theme["secondary_text"]
    baseline = project(0)
    element(d.root, "line", x1=d.x, x2=d.x + d.w, y1=baseline, y2=baseline, stroke=ink, stroke_width=1.5)
    for i, (a, b, color) in enumerate(steps):
        x = d.x + (i + 0.5) * slot
        y = project(b)
        _bar(d, x - slot / 3, 2 * slot / 3, project(a), y, color)
        if i + 1 < len(values):
            element(d.root, "line", x1=x + slot / 3, x2=x + 2 * slot / 3, y1=y, y2=y, stroke=ink)
        d.label(d.root, _number(values[i]), x, y + (s if b < a else -s), bold=True, color=v.theme["text"])


def _funnel(d, top):
    v, s = d.v, d.v.size
    stages, values = d.payload["categories"], d.payload["series"][0]["values"]
    largest = max(values)
    rates = [f"{100 * (n / values[0]):.1f}".removesuffix(".0") + "%" for n in values]
    left = max(map(d.width, stages)) + s
    right = max(map(d.width, rates)) + s
    height = v.height - top
    pitch = height / len(stages)
    if pitch < 1.9 * s:
        raise LayoutError("Increase stage spacing", v.width, top + len(stages) * 1.9 * s)
    d.plot(v.x + left, v.y + top, v.width - left - right, height)
    d.payload["width"] = v.width - right
    center = d.x + d.w / 2
    for i, (stage, value, rate) in enumerate(zip(stages, values, rates)):
        y = d.y + (i + 0.5) * pitch
        w = d.w * (value / largest)
        if fmt(w) == "0":
            raise LayoutError("Stage below SVG precision", v.width * 2, v.height)
        color = d.colors[i]
        element(d.root, "rect", x=center - w / 2, y=y - pitch * 0.46, width=w, height=pitch * 0.92, fill=color)
        d.label(d.root, stage, d.x - 0.6 * s, y, "end", color=v.theme["text"])
        d.label(d.root, rate, v.x + v.width, y, "end", note=True)
        label = _number(value)
        if d.width(label, True) + 0.5 * s <= w:
            d.label(d.root, label, center, y, bold=True, color=contrast_text(color))
        else:
            d.label(d.root, label, center + w / 2 + 0.3 * s, y, "start", bold=True, color=v.theme["text"])


def _pareto(d, top):
    v, s = d.v, d.v.size
    values = d.payload["series"][0]["values"]
    slot = _columns(d, top, pareto=True)
    d.payload.update(width=d.w, height=d.y + d.h - v.y - top)
    if d.h < 7 * s:
        raise LayoutError("Increase percentage axis height", v.width, v.height - d.h + 7 * s)
    axis = element(d.root, "g", id=v.key + "-value-axis")
    ink = v.theme["secondary_text"]
    x = d.x + d.w
    element(axis, "line", x1=x, x2=x, y1=d.y, y2=d.y + d.h, stroke=ink)
    for percent in range(0, 101, 20):
        y = d.y + d.h * (1 - percent / 100)
        d.label(axis, f"{percent}%", x + s * 0.6, y, "start", note=True)
        if percent == 80 and v.data.get("show_80"):
            element(axis, "line", x1=d.x, x2=x, y1=y, y2=y, stroke=ink, stroke_dasharray="6 4")
        elif percent == 0:
            element(axis, "line", x1=d.x, x2=x, y1=y, y2=y, stroke=ink)
    weights = [n / values[0] for n in values]
    total = math.fsum(weights)
    points = []
    running = 0
    for i, weight in enumerate(weights):
        x = d.x + (i + 0.5) * slot
        running += weight
        points.append((x, d.y + d.h * (1 - running / total)))
        _bar(d, x - 0.45 * slot, slot * 0.9, d.y + d.h, d.y + d.h * (1 - weight), d.colors[0])
        d.label(d.root, _number(values[i]), x, d.y + d.h + 1.05 * s, bold=True, note=True, color=v.theme["text"])
    if len(points) > 1:
        element(d.root, "path", d=line_path(*zip(*points)), fill="none", stroke=d.colors[1],
                stroke_width=3, stroke_linejoin="round")
    for x, y in points:
        element(d.root, "circle", cx=x, cy=y, r=4, fill=d.colors[1], stroke=v.theme["bg"], stroke_width=1.5)


def chart_ex(v: Visual) -> dict:
    """Share category order and values between editable marks and the workbook."""
    categories, series = v.data["categories"], v.data["series"]
    if v.kind == "pareto_chart":
        ranked = sorted(zip(categories, series[0]["values"]), key=lambda pair: -pair[1])
        categories, values = map(list, zip(*ranked))
        series = [dict(series[0], values=values)]
    count = {"waterfall_chart": 3, "pareto_chart": 2}.get(v.kind, len(categories))
    d = Drawing(v, count)
    if len(set(d.colors)) == 1 and count > 1:
        d.colors[:] = [tint_toward(d.colors[0], v.theme["bg"], 0.6 * i / (count - 1)) for i in range(count)]
    d.payload.update(type=v.kind.removesuffix("_chart"), categories=categories, series=series)
    draw = {"waterfall_chart": _waterfall, "pareto_chart": _pareto, "funnel_chart": _funnel}
    draw[v.kind](d, _header(d))
    # Keep the SVG plot comment. ChartEx lays out its own axes.
    del d.payload["plot_area"]
    return d.payload
