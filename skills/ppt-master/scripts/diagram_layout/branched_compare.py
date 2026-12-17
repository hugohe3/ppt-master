#!/usr/bin/env python3
"""
PPT Master - Branched Comparison

Fan two central labels out to mirrored stacks of numbered or illustrated badges.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input comparison.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import replace
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from svg_to_pptx.drawingml.utils import font_px_to_hpt

from . import medallion, mindmap
from .colors import contrast_text, tint_toward
from .compare import Comparison, _divider, _mirror
from .geometry import Layout, Placement, centered
from .measure import Metrics, fit, measure
from .spec import CARD_STYLES, Box, Spec


_RIM = 0.2  # Outer ring thickness in body font units.


def solve(spec: Spec, metrics: list[Metrics]) -> Comparison:
    """Match card heights across both stacks while centering unequal counts."""
    theme = spec.theme
    display = replace(theme, title_size=round(theme.title_size * 1.18, 2))
    font_px_to_hpt(display.title_size)
    label = _divider(spec)
    font_px_to_hpt(label.blocks[0].size)
    text = label.blocks[0].envelope()
    diameter = max(3 * theme.title_size, math.hypot(text.w, text.h) * 1.12)
    spine = max(diameter + 2 * theme.body_size, label.width + theme.body_size)
    rail = max(32, theme.body_size * 3)
    gap = max(2, spec.gap)
    headings, sides, discs = [], [], {}
    for column in (metrics[:spec.split_at], metrics[spec.split_at:]):
        headings.append(measure(replace(column[0].node, item_style="card"), display))
        rows = []
        for index, m in enumerate(column[1:], 1):
            if m.node.item_style in CARD_STYLES:
                # The branch disc owns the index. Never repeat it in the card.
                number = replace(m.node, icon="")
                face = medallion.diameter(number, theme, index, 2.6 * theme.body_size)
                discs[m.node.id] = math.ceil(face + 2 * _RIM * theme.body_size)
                rows.append(measure(replace(m.node, badge=""), theme) if number.badge else m)
            else:
                rows.append(measure(replace(m.node, item_style="badge-card"), theme))
        sides.append(rows)

    available = (spec.frame.w - spine) / 2 - rail
    minimum = max(m.minimum + discs.get(m.node.id, 0) for side in sides for m in side)
    cap = min(available * 0.39, available - minimum)
    target = max(9 * theme.body_size, max(m.preferred for m in headings))
    head_w = max(max(m.minimum for m in headings), min(target, cap))
    row_w = max(minimum, available - head_w)
    headers = [fit(m, display, head_w, center=True) for m in headings]
    head_h = max(5 * theme.body_size, max(item.height for item in headers))
    stacks = [[fit(m, theme, row_w - discs.get(m.node.id, 0)) for m in side] for side in sides]
    count = max(map(len, stacks))
    row_h = max(max(item.height for stack in stacks for item in stack), max(discs.values(), default=0))
    slot_h = (spec.frame.h + gap) / count - gap
    row_h = max(row_h, min(slot_h, row_h + 1.5 * theme.body_size))
    height = max(head_h, diameter + theme.body_size, label.height, count * (row_h + gap) - gap)
    width = spine + 2 * (row_w + rail + head_w)
    bounds = centered(spec.frame, width, height)
    layout = Comparison(bounds, {}, {}, diameter=diameter)
    layout.labels.append(Placement(label, centered(bounds, label.width, label.height)))
    cy = bounds.y + height / 2
    for side, header, stack in zip(("left", "right"), headers, stacks):
        left = side == "left"
        source = header.metrics.node.id
        hx = bounds.x + row_w + rail if left else bounds.right - row_w - rail - head_w
        layout.nodes[source] = Placement(header, Box(hx, cy - head_h / 2, head_w, head_h))
        x = bounds.x if left else bounds.right - row_w
        y = cy - (len(stack) * (row_h + gap) - gap) / 2
        for item in stack:
            if left and item.seal:
                _mirror(item)
            target = item.metrics.node.id
            layout.nodes[target] = Placement(item, Box(x, y, row_w, row_h))
            mindmap._route(layout, source, target, side, 0)
            y += row_h + gap
    return layout


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Keep each projected branch clear of the opposite heading and divider."""
    issues = mindmap.verify(spec, layout)
    for key, placed in layout.nodes.items():
        if placed.box.w - placed.item.width > placed.box.h + 1e-6:
            issues.append({"node": key, "message": "branch disc exceeds row height"})
    return issues


def _numbered_card(group, spec, placed, i):
    """Split the reserved row into a branch disc and the original styled card."""
    from .items import _item

    theme = spec.theme
    left = i < spec.split_at
    position = i if left else i - spec.split_at
    node = spec.nodes[i]
    number = replace(node, icon="")
    item, box, _ = placed
    r = (box.w - item.width) / 2
    cx, cy = box.right - r if left else box.x + r, box.y + box.h / 2
    panel = box._replace(x=box.x if left else box.x + 2 * r, w=item.width)
    _item(group, Placement(item, panel), i + 1, spec)
    row = group[-1]
    medallion.disc(row, cx, cy, r, theme.surface)
    face = 2 * (r - _RIM * theme.body_size)
    medallion.paint(row, number, theme, position, cx, cy, face, number.accent, contrast_text(number.accent))


def render(group: ET.Element, spec: Spec, layout: Comparison) -> None:
    """Pair the two bold header pills with a common comparison medallion."""
    from .items import (
        _item,
        _rect_attrs,
        _shadow,
        paint_content,
    )

    theme = spec.theme
    cx = layout.bounds.x + layout.bounds.w / 2
    cy = layout.bounds.y + layout.bounds.h / 2
    radius = layout.diameter / 2
    halo = tint_toward(theme.accent, theme.surface, 0.8)
    medallion.disc(group, cx, cy, radius + theme.body_size * 0.32, halo)
    medallion.disc(group, cx, cy, radius, theme.accent)
    paint_content(group, layout.labels[0], theme, ensure_contrast=True)
    for i, node in enumerate(spec.nodes):
        placed = layout.nodes[node.id]
        if node.item_style in CARD_STYLES:
            _numbered_card(group, spec, placed, i)
            continue
        if i not in (0, spec.split_at):
            _item(group, placed, i + 1, spec)
            continue
        pill = ET.SubElement(group, "g", id=f"{spec.id}--node-{i + 1}")
        rounding = min(placed.box.h / 2, 1.65 * theme.body_size)
        panel = ET.SubElement(pill, "rect", _rect_attrs(placed.box), fill=node.fill, rx=fmt(rounding))
        _shadow(panel, spec)
        paint_content(pill, placed, theme, ensure_contrast=True)
