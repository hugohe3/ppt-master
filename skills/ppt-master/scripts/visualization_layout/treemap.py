#!/usr/bin/env python3
"""
PPT Master - Squarified Treemap Layout

Partition parent and leaf areas in workbook order. See scripts/docs/data-visual.md.

Usage:
    Import treemap from visualization_layout.treemap.

Examples:
    python3 scripts/data_visual_svg.py describe treemap_chart

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math

from diagram_layout.colors import contrast_text, tint_toward
from text_measure import wrap_text

from .advanced_charts import _header, _number
from .geometry import Drawing, element
from .spec import LayoutError, Visual


def _squarify(weights, box):
    """Pack a strip along the short edge while its worst aspect ratio improves."""
    x, y, w, h = box
    factor = w * h / math.fsum(weights)
    areas = [weight * factor for weight in weights]
    order = sorted(range(len(areas)), key=areas.__getitem__, reverse=True)
    boxes = {}
    start = 0
    while start < len(order):
        side = min(w, h)
        largest = areas[order[start]]
        total, worst, end = 0, math.inf, start
        while end < len(order):
            smallest = areas[order[end]]
            thickness = (total + smallest) / side
            ratio = max(largest / thickness ** 2, thickness ** 2 / smallest)
            if ratio > worst:
                break
            total += smallest
            worst = ratio
            end += 1
        thickness = total / side
        offset = 0
        for i in order[start:end]:
            length = areas[i] / thickness
            boxes[i] = ((x, y + offset, thickness, length) if w >= h
                        else (x + offset, y, length, thickness))
            offset += length
        if w >= h:
            x, w = x + thickness, w - thickness
        else:
            y, h = y + thickness, h - thickness
        start = end
    return boxes


def _partition(d, weights, groups):
    """Keep leaf areas proportional across parents, including those with headings."""
    frame = d.x, d.y, d.w, d.h
    if not groups:
        return _squarify(weights, frame), {}
    members = {}
    for i, name in enumerate(groups):
        members.setdefault(name, []).append(i)
    totals = [math.fsum(weights[i] for i in indices) for indices in members.values()]
    parents = _squarify(totals, frame)
    palette = d.colors[:len(members)]
    boxes, headings = {}, {}
    for j, (name, indices) in enumerate(members.items()):
        leaves = _squarify([weights[i] for i in indices], parents[j])
        # Squarification starts with the largest leaf in the parent's top left.
        headings[indices[next(iter(leaves))]] = name
        for rank, (k, box) in enumerate(leaves.items()):
            boxes[indices[k]] = box
            if "palette" not in d.v.theme:
                d.colors[indices[k]] = tint_toward(palette[j], d.v.theme["bg"], 0.09 * (rank % 4))
    return boxes, headings


def _tile(d, parent, box, name, value, fill, heading):
    x, y, w, h = box
    v, s = d.v, d.v.size
    text = _number(value)
    inset = 0.45 * s
    lines, widths, _ = wrap_text(name, size=s, family=v.theme["font_family"],
                                 max_width=max(0, w - 2 * inset))
    value_width = d.width(text, True)
    needed = max(max(widths), value_width, d.width(heading, True)) + 2 * inset
    banner = 1.7 * s if heading else 0
    height = banner + (len(lines) * 1.34 + 1.9) * s
    inline_width = d.width(name) + 0.65 * s + value_width
    inline = h < height and inline_width + 2 * inset <= w
    if inline:
        height = banner + 1.9 * s
    if w < needed or h < height:
        factor = max(needed / w, height / h)
        raise LayoutError(f"Enlarge the treemap or shorten the label for {name!r}",
                          v.width * factor, v.height * factor)
    element(parent, "rect", x=x, y=y, width=w, height=h, fill=fill, stroke=v.theme["bg"],
            stroke_width=2)
    color = contrast_text(fill)
    if heading:
        d.label(parent, heading, x + inset, y + s, "start", bold=True, color=color)
    cx = x + w / 2
    if inline:
        cy = y + (h + banner) / 2
        d.label(parent, name, cx - inline_width / 2, cy, "start", color=color)
        d.label(parent, text, cx + inline_width / 2, cy, "end", bold=True, color=color)
        return
    top = y + (h + banner) / 2 - len(lines) * 0.67 * s
    d.category_label(parent, name, lines, cx, top, color=color)
    d.label(parent, text, cx, top + len(lines) * 1.34 * s, bold=True, color=color)


def treemap(v: Visual) -> dict:
    """Paint tiles in input order so each ChartEx color matches its source value."""
    names, groups = v.data["categories"], v.data.get("groups")
    values = v.data["series"][0]["values"]
    d = Drawing(v, len(names))
    top = _header(d)
    d.plot(v.x + 1, v.y + top + 1, v.width - 2, v.height - top - 2)
    # ChartEx lays out its own plot. Keep only the scoped SVG plot comment.
    d.payload.pop("plot_area")
    largest = max(values)
    weights = [value / largest for value in values]
    if min(weights) * d.w * d.h / math.fsum(weights) < 1:
        raise LayoutError("Group tiny treemap leaves or increase chart area",
                          v.width * 2, v.height * 2)
    boxes, headings = _partition(d, weights, groups)
    tiles = element(d.root, "g", id=v.key + "-tiles")
    for i, (name, value) in enumerate(zip(names, values)):
        _tile(d, tiles, boxes[i], name, value, d.colors[i], headings.get(i, ""))
    d.payload.update(type="treemap", series=v.data["series"], levels=[groups, names] if groups else [names],
                     parent_label_layout="banner" if groups else "none")
    return d.payload
