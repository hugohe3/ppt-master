#!/usr/bin/env python3
"""
PPT Master - Card Grid

Fit equal-width columns and align each row to its tallest wrapped card.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input grid.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import replace
from xml.etree import ElementTree as ET

from . import medallion
from .colors import contrast_text, tint_toward
from .geometry import Layout, Placement, centered
from .measure import (
    Item,
    Metrics,
    _content,
    fit,
    measure,
)
from .spec import Box, Spec


def _body(node):
    return replace(node, item_style="card", title="", icon="", badge="")


def _minimum(metrics, theme):
    node = metrics.node
    if node.item_style != "badge-card" or not node.body:
        return metrics.minimum
    heading = measure(replace(node, body=""), theme)
    return max(heading.minimum, measure(_body(node), theme).minimum)


def _badge_card(metrics, theme, width):
    """Reserve the top right for the seal, then let the body span the full card."""
    node, d, pad = metrics.node, metrics.diameter, metrics.right
    heading_width = width - pad - metrics.left
    blocks, _, height = _content(replace(node, body=""), theme, heading_width)
    head = max(d, height)
    for block in blocks:
        block.x += pad
        block.baseline += pad + (head - height) / 2
    seal = Box(width - pad - d, pad + (head - d) / 2, d, d)
    y = pad + head
    if node.body:
        lines, _, h = _content(_body(node), theme, width - 2 * pad)
        y += math.ceil(pad * 0.75)
        for block in lines:
            block.x += pad
            block.baseline += y
        blocks.extend(lines)
        y += h
    return Item(metrics, width, y + pad, Box(pad, pad, width - 2 * pad, y - pad), blocks, None, seal)


def _stretch_card(item, height):
    """Share spare row space across the header, body and optional bottom bar."""
    extra = height - item.height
    if extra <= 0:
        return
    node = item.metrics.node
    if node.item_style in ("candy-card", "indexed-card") and not node.body:
        return
    # A short title remains centered in the cap when a neighboring card is taller.
    shift = extra / 6 if node.item_style == "candy-card" else extra / 4
    item.divider += 2 * shift
    if item.icon:
        item.icon = item.icon._replace(y=item.icon.y + shift)
    body_shift = extra / 2 if item.indicator else extra / 2 + shift
    for block in item.blocks:
        block.baseline += body_shift if block.role == "body" else shift
    if item.indicator:
        item.indicator = item.indicator._replace(y=item.indicator.y + extra - shift)
    item.height = height
    item.safe = item.safe._replace(h=item.safe.h + extra)


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Keep short final rows on the same column tracks as their predecessors."""
    count = min(spec.per_row, len(metrics))
    dx, dy = max(1, spec.gap), max(1, spec.row_gap)
    minimum = max(_minimum(m, spec.theme) for m in metrics)
    width = max(minimum, (spec.frame.w - (count - 1) * dx) / count)
    items = [(_badge_card if m.node.item_style == "badge-card" else fit)(m, spec.theme, width)
             for m in metrics]
    rows = [items[i:i + count] for i in range(0, len(items), count)]
    heights = [max(i.height for i in row) for row in rows]
    gaps = (len(rows) - 1) * dy
    target = min((spec.frame.h - gaps) / len(rows), max(heights) + spec.theme.body_size * 3)
    if max(heights) <= target:
        heights = [target] * len(rows)
    area = centered(spec.frame, count * width + (count - 1) * dx, sum(heights) + gaps)
    layout = Layout(area, {}, {})
    y = area.y
    for row, height in zip(rows, heights):
        # Preserve the common title baseline when a neighbor wraps an extra body line.
        row_height = max(item.height for item in row)
        for column, item in enumerate(row):
            if item.metrics.node.item_style in ("badge-card", "icon-medallion"):
                item.height = row_height
            elif item.metrics.node.item_style in ("candy-card", "progress-card", "indexed-card"):
                _stretch_card(item, height)
            box = Box(area.x + column * (width + dx), y, width, height)
            layout.nodes[item.metrics.node.id] = Placement(item, box)
        y += height + dy
    return layout


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Paint the two disc styles on complete tinted cards inside the grid."""
    from .items import (
        _item,
        _rect_attrs,
        _shadow,
        paint_content,
    )

    for index, node in enumerate(spec.nodes, 1):
        placed = layout.nodes[node.id]
        if node.item_style not in ("badge-card", "icon-medallion"):
            _item(group, placed, index, spec)
            continue
        cell = ET.SubElement(group, "g", id=f"{spec.id}--node-{index}")
        if node.alt:
            cell.set("data-pptx-alt", node.alt)
        x, y, w, h = placed.box
        card = Box(x + 0.5, y + 0.5, w - 1, h - 1)
        border = tint_toward(node.accent, spec.theme.surface, 0.65)
        panel = ET.SubElement(cell, "rect", _rect_attrs(card), rx="14", fill=node.fill, stroke=border)
        _shadow(panel, spec)
        x, y = placed.content_origin()
        seal = placed.item.seal
        cx, cy = x + seal.x + seal.w / 2, y + seal.y + seal.h / 2
        medallion.disc(cell, cx, cy, placed.item.seal_bounds().w / 2, spec.theme.surface)
        medallion.paint(cell, node, spec.theme, index, cx, cy, seal.w, node.accent, contrast_text(node.accent))
        paint_content(cell, placed, replace(spec.theme, surface=node.fill))
