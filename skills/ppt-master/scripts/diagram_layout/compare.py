#!/usr/bin/env python3
"""
PPT Master - Binary Comparison Layout

Align measured rows around a divider, under opposing arrows or beside a Venn diagram.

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
from pptx_to_svg.emu_units import PERCENT_UNIT
from pptx_to_svg.preset_authoring import render_preset_shape_fragment
from svg_to_pptx.drawingml.utils import font_px_to_hpt

from . import medallion, venn
from .colors import contrast_text, readable, tint_toward
from .geometry import Layout, Placement, centered
from .measure import Metrics, fit, measure
from .spec import Box, Node, Spec


_SHAFT = 72000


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


def _place_pairs(layout, rows, heights, width, spine, gap):
    y = layout.bounds.y
    for row, h in zip(rows, heights):
        if row[0] and row[0].metrics.node.item_style == "badge-card":
            _mirror(row[0])
        for side, item in enumerate(row):
            if item:
                box = Box(layout.bounds.x + side * (width + spine), y, width, h)
                reverse = side == 1 and item.metrics.node.item_style == "homePlate"
                layout.nodes[item.metrics.node.id] = Placement(item, box, reverse)
        y += h + gap


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    if spec.variant == "opposing-arrows":
        return _arrows(spec)
    if spec.variant == "venn":
        return venn.solve(spec)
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
        rows.append(row)
    heights = [max(item.height for item in row if item) for row in rows]
    height = max(sum(heights) + gap * (len(rows) - 1), diameter + theme.body_size, label.height)
    height = max(height, min(spec.frame.h, height + len(rows) * theme.body_size * 1.6))
    extra = (height - sum(heights) - gap * (len(rows) - 1)) / len(rows)
    bounds = centered(spec.frame, width * 2 + spine, height)
    layout = Comparison(bounds, {}, {}, diameter=diameter)
    layout.labels.append(Placement(label, centered(bounds, label.width, label.height)))
    _place_pairs(layout, rows, [h + extra for h in heights], width, spine, gap)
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


def _tip(spec):
    return math.ceil(2.8 * spec.theme.body_size)


def _banner(metrics, theme, width):
    """Place a lone icon beside a short title when the shaft has room."""
    item = fit(metrics, theme, width, center=True)
    if not item.icon or len(item.blocks) != 1:
        return item
    title, = item.blocks
    advance = item.icon.w + theme.body_size * 0.75
    if len(title.lines) > 1 or advance + 1.05 * title.width > item.safe.w:
        return item
    h = max(item.icon.h, title.envelope().h)
    pad = math.ceil(theme.body_size * 0.7)
    center = title.x
    item.height = 2 * pad + h
    item.safe = item.safe._replace(h=h)
    item.icon = item.icon._replace(x=center - (advance + title.width) / 2, y=pad + (h - item.icon.h) / 2)
    title.x = center + advance / 2
    title.baseline = pad + (h - title.envelope().h) / 2 + 0.85 * title.size
    return item


def _arrows(spec):
    theme, frame = spec.theme, spec.frame
    display = replace(theme, title_size=round(theme.title_size * 1.4, 2))
    font_px_to_hpt(display.title_size)
    tip = _tip(spec)
    headers, columns = [], []
    for i, side in enumerate((spec.nodes[:spec.split_at], spec.nodes[spec.split_at:])):
        # Reserve the entire arrowhead. Darken a bright banner just enough for white type.
        face = readable(side[0].accent, "#FFFFFF")
        label = replace(side[0], item_style="card", fill=face, accent="#FFFFFF", text_color="#FFFFFF")
        header = measure(label, display)
        headers.append(replace(header, left=header.left + i * tip, right=header.right + (1 - i) * tip,
                               minimum=header.minimum + tip, preferred=header.preferred + tip))
        column = []
        for node in side[1:]:
            m = measure(replace(node, item_style="badge-card"), theme)
            extra = max(0, math.ceil(3.6 * theme.body_size) - m.diameter)
            column.append(replace(m, minimum=m.minimum + extra, preferred=m.preferred + extra,
                                  left=m.left + extra, diameter=m.diameter + extra))
        columns.append(column)
    gap = max(1, spec.gap)
    gutter = max(gap, theme.body_size)
    width = max((frame.w - gutter) / 2, max(m.minimum for m in [*headers, *columns[0], *columns[1]]))
    banners = [_banner(m, display, width) for m in headers]
    height = max(5.5 * theme.body_size, max(b.height for b in banners) * PERCENT_UNIT / _SHAFT)
    rows = [[fit(m, theme, width) if m else None for m in pair] for pair in zip_longest(*columns)]
    heights = [max(item.height for item in pair if item) for pair in rows]
    total = height + sum(heights) + len(rows) * gap
    extra = max(0, min(2.5 * theme.body_size, (frame.h - total) / len(rows)))
    bounds = centered(frame, 2 * width + gutter, total + extra * len(rows))
    layout = Layout(bounds, {}, {})
    _place_pairs(layout, [banners, *rows], [height] + [h + extra for h in heights], width, gutter, gap)
    return layout


def _tip_guide(spec, box):
    return round(PERCENT_UNIT * _tip(spec) / min(box.w, box.h))


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Check content against the shaft produced by the quantized Office guides."""
    if spec.variant == "venn":
        return venn.verify(spec, layout)
    issues = []
    for side, node in enumerate((spec.nodes[0], spec.nodes[spec.split_at])):
        item, box, _ = layout.nodes[node.id]
        depth = min(box.w, box.h) * _tip_guide(spec, box) / PERCENT_UNIT
        inset = item.safe.x if side else box.w - item.safe.right
        if inset < depth or item.height > box.h * _SHAFT / PERCENT_UNIT + 1e-6:
            issues.append({"node": node.id, "message": "header exceeds arrow shaft"})
    return issues


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Keep each preset and its independently editable header together."""
    from .items import _item, paint_content

    if spec.variant == "venn":
        return venn.render(group, spec, layout)
    for i, node in enumerate(spec.nodes):
        placed = layout.nodes[node.id]
        if i not in (0, spec.split_at):
            _item(group, placed, i + 1, spec)
            continue
        banner = ET.SubElement(group, "g", id=f"{spec.id}--node-{i + 1}")
        fragment = render_preset_shape_fragment(
            "leftArrow" if i else "rightArrow", tuple(placed.box), element_id=f"{spec.id}--shape-{i + 1}",
            adjustments={"adj1": _SHAFT, "adj2": _tip_guide(spec, placed.box)},
            style={"fill": placed.item.metrics.node.fill, "stroke": "none"},
        )
        banner.append(ET.fromstring(fragment))
        paint_content(banner, placed, spec.theme, ensure_contrast=True)
