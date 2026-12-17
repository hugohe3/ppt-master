#!/usr/bin/env python3
"""
PPT Master - Binary Comparison Layout

Align unequal columns by measured row height around a circular divider.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input comparison.json

Dependencies:
    Standard library and local PPT Master modules.
"""

import math
from dataclasses import dataclass, replace
from itertools import zip_longest
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt

from . import medallion
from .colors import contrast_text, tint_toward
from .geometry import Layout, Placement, centered
from .measure import Metrics, fit, measure
from .spec import Box, Node, Spec


@dataclass
class Comparison(Layout):
    diameter: float = 0


def _divider(spec):
    theme = spec.theme
    label = Node("center_label", "card", theme.accent, theme.accent,
                 title=spec.center_label, text_color=contrast_text(theme.accent))
    display = replace(theme, title_size=round(1.28 * theme.title_size, 2))
    metrics = measure(label, display)
    width = max(metrics.minimum, min(metrics.preferred, 5 * display.title_size))
    return fit(metrics, display, width, center=True)


def _mirror(item):
    """Face the left column inward without reflecting text or icon artwork."""
    item.seal = item.seal._replace(x=item.width - item.seal.right)
    item.safe = item.safe._replace(x=item.width - item.safe.right)
    for block in item.blocks:
        block.x = item.width - block.x
        block.anchor = "end"


def solve(spec: Spec, metrics: list[Metrics]) -> Comparison:
    theme = spec.theme
    label = _divider(spec)
    text = label.blocks[0].envelope()
    diameter = max(3.4 * theme.title_size, math.hypot(text.w, text.h) * 1.12)
    spine = max(diameter + 3 * theme.body_size, label.width + theme.body_size)
    gap = max(1, spec.gap)
    width = max((spec.frame.w - spine) / 2, max(m.minimum for m in metrics))
    columns = (metrics[:spec.split_at], metrics[spec.split_at:])
    rows = []
    for index, pair in enumerate(zip_longest(*columns)):
        row = [fit(m, theme, width, center=index == 0 or spec.variant == "mirror-bars") if m else None
               for m in pair]
        if row[0] and row[0].metrics.node.item_style == "badge-card":
            _mirror(row[0])
        rows.append(row)
    heights = [max(item.height for item in row if item) for row in rows]
    height = max(sum(heights) + gap * (len(rows) - 1), diameter + theme.body_size, label.height)
    height = max(height, min(spec.frame.h, height + len(rows) * theme.body_size * 1.6))
    extra = (height - sum(heights) - gap * (len(rows) - 1)) / len(rows)
    bounds = centered(spec.frame, width * 2 + spine, height)
    layout = Comparison(bounds, {}, {}, diameter=diameter)
    layout.labels.append(Placement(label, centered(bounds, label.width, label.height)))
    y = bounds.y
    for row, h in zip(rows, heights):
        for side, item in enumerate(row):
            if item:
                box = Box(bounds.x + side * (width + spine), y, width, h + extra)
                reverse = side == 1 and item.metrics.node.item_style == "homePlate"
                layout.nodes[item.metrics.node.id] = Placement(item, box, reverse)
        y += h + extra + gap
    return layout


def render_divider(group: ET.Element, spec: Spec, layout: Comparison) -> None:
    theme, box = spec.theme, layout.bounds
    cx, cy = box.x + box.w / 2, box.y + box.h / 2
    radius = layout.diameter / 2
    halo = tint_toward(theme.accent, theme.surface, 0.73)
    ET.SubElement(group, "rect", x=fmt(cx - 1), y=fmt(box.y), width="2", height=fmt(box.h), fill=halo)
    medallion.disc(group, cx, cy, radius + theme.body_size / 2, halo)
    medallion.disc(group, cx, cy, radius + theme.body_size / 5, theme.surface)
    medallion.disc(group, cx, cy, radius, theme.accent)
