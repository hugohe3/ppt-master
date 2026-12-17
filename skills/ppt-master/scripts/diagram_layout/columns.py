#!/usr/bin/env python3
"""
PPT Master - Column Board

Align measured headers and bullet lists across banner or pillar columns.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input columns.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import replace
from itertools import zip_longest
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from svg_to_pptx.drawingml.utils import font_px_to_hpt

from . import medallion
from .colors import contrast_text, readable
from .geometry import Layout, Placement, centered
from .measure import (
    Item,
    Metrics,
    _block,
    _content,
    fit,
    measure,
)
from .spec import CARD_STYLES, Box, Spec


def _emblem(node, theme):
    """Keep the emblem and optional icon on one line above the heading."""
    size = round(3.1 * theme.title_size, 2)
    font_px_to_hpt(size)
    letter = _block("badge", node.badge, replace(theme, body_size=size), math.inf)
    if len(letter.lines) != 1:
        raise ValueError(f"{node.id}: use a single line for the column emblem")
    icon = size * 0.7 if node.icon else 0
    advance = icon + theme.body_size if icon else 0
    return letter, icon, math.ceil(letter.width * 1.05) + advance


def _banner(metrics, theme, width, emblem):
    node = metrics.node
    letter, size, span = emblem
    pad = metrics.left
    x, h = (width - span) / 2, letter.envelope().h
    icon = Box(x, pad + (h - size) / 2, size, size) if size else None
    letter.x = width / 2 + (size + theme.body_size) / 2 if icon else width / 2
    letter.anchor = "middle"
    letter.baseline = pad + 0.85 * letter.size
    blocks, _, height = _content(replace(node, badge="", icon=""), theme, width - 2 * pad, center=True)
    for block in blocks:
        block.x += pad
        block.baseline += pad + h
    ink = contrast_text(node.accent)
    face = replace(node, fill=node.accent, accent=ink, text_color=ink)
    safe = Box(pad, pad, width - 2 * pad, h + height)
    return Item(replace(metrics, node=face), width, safe.bottom + pad, safe, [letter, *blocks], icon)


def _caption(node):
    return replace(node, icon="", badge=node.badge if node.icon else "")


def _bullet_metrics(metrics, theme):
    """Reserve a common gutter even when small dots share a list with icons."""
    display = replace(theme, title_size=theme.body_size)
    diameters = [
        medallion.diameter(m.node, display, 1, math.ceil(2 * theme.body_size))
        if m.node.item_style not in CARD_STYLES and (m.node.icon or m.node.badge) else max(3, 0.52 * theme.body_size)
        for m in metrics
    ]
    gutter = max(diameters) + math.ceil(theme.body_size * 0.65)
    result = []
    for m, d in zip(metrics, diameters):
        if m.node.item_style in CARD_STYLES:
            result.append(m)
            continue
        caption = measure(_caption(m.node), theme) if m.node.icon or m.node.badge else m
        result.append(replace(m, minimum=caption.minimum + gutter, left=m.left + gutter, diameter=d))
    return result


def _bullet(metrics, theme, width):
    """Align the marker to the first line without sacrificing wrapped body width."""
    node, d = metrics.node, metrics.diameter
    available = width - metrics.left - metrics.right
    blocks, _, height = _content(_caption(node), theme, available)
    h = max(height, d)
    for block in blocks:
        block.x += metrics.left
        block.baseline += (h - height) / 2
    cy = blocks[0].baseline - 0.32 * blocks[0].size
    cx = (metrics.left + metrics.right - math.ceil(theme.body_size * 0.65)) / 2
    seal = Box(cx - d / 2, min(h - d, max(0, cy - d / 2)), d, d)
    safe = Box(metrics.left, 0, available, h)
    return Item(metrics, width, h, safe, blocks, None, seal)


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Use shared vertical tracks so unequal columns keep their row alignment."""
    starts = spec.column_starts
    theme, gap = spec.theme, max(1, spec.gap)
    pillar = spec.variant == "pillar-cards"
    heads = [metrics[i] for i in starts]
    rows = [_bullet_metrics(metrics[start + 1:end], theme)
            for start, end in zip(starts, [*starts[1:], len(metrics)])]
    if pillar:
        heads = [measure(replace(m.node, item_style="icon-medallion"), theme) for m in heads]
    inset = theme.body_size * 0.75
    minimum = max(m.minimum + (2 * inset if m.node.item_style in CARD_STYLES else 0)
                  for col in [heads, *rows] for m in col)
    if not pillar:
        emblems = [_emblem(m.node, theme) for m in heads]
        minimum = max(minimum, max(e[2] + 2 * m.left for m, e in zip(heads, emblems)))
    gaps = (len(starts) - 1) * gap
    width = max((spec.frame.w - gaps) / len(starts), minimum)
    headers = ([fit(m, theme, width) for m in heads] if pillar else
               [_banner(m, theme, width, e) for m, e in zip(heads, emblems)])
    columns = [[fit(m, theme, width - 2 * inset) if m.node.item_style in CARD_STYLES else _bullet(m, theme, width)
                for m in column] for column in rows]
    header = max(item.height for item in headers)
    heights = [max(item.height for item in row if item) for row in zip_longest(*columns)]
    # Bound the optional space in sparse boards. Keep one full text line between dense rows.
    spaces = len(heights) + 1
    spacing = (spec.frame.h - header - sum(heights)) / spaces
    spacing = max(theme.body_size, min(3.3 * theme.body_size, spacing))
    extent = header + sum(heights) + spaces * spacing
    area = centered(spec.frame, width * len(starts) + gaps, extent)
    layout = Layout(area, {}, {})
    for i, (head, column) in enumerate(zip(headers, columns)):
        x = area.x + i * (width + gap)
        head.height = header
        layout.nodes[head.metrics.node.id] = Placement(head, Box(x, area.y, width, header))
        y = area.y + header + spacing
        for item, h in zip(column, heights):
            box = Box(x + (width - item.width) / 2, y, item.width, item.height)
            layout.nodes[item.metrics.node.id] = Placement(item, box)
            y += h + spacing
    return layout


def _panel(group, spec, layout, node, placed):
    from .items import _rect_attrs, _shadow

    box = placed.box
    pillar = spec.variant == "pillar-cards"
    top = box.y
    if pillar:
        seal = placed.item.seal
        top += seal.y + seal.h / 2
    body = Box(box.x, top, box.w, layout.bounds.bottom - top)
    panel = ET.SubElement(group, "rect", _rect_attrs(body), rx="14", fill=node.fill)
    _shadow(panel, spec)
    if pillar:
        strip = Box(box.x + 0.08 * box.w, top, box.w * 0.84, spec.theme.body_size * 0.3)
        ET.SubElement(group, "rect", _rect_attrs(strip), rx="2", fill=node.accent)
    else:
        radius = min(14, box.h / 3, box.w / 3)
        ET.SubElement(group, "rect", _rect_attrs(box), rx=fmt(radius), fill=node.accent)
        # Square the lower corners of the banner where the tinted body starts.
        seam = Box(box.x, box.bottom - radius, box.w, radius)
        ET.SubElement(group, "rect", _rect_attrs(seam), fill=node.accent)


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Keep each panel and its nodes together in the PowerPoint Selection Pane."""
    from .items import _item, paint_content

    theme = spec.theme
    small = replace(theme, title_size=theme.body_size)
    for i, node in enumerate(spec.nodes):
        placed = layout.nodes[node.id]
        header = i in spec.column_starts
        if header:
            column = ET.SubElement(group, "g", id=f"{spec.id}--shape-{i + 1}")
            _panel(column, spec, layout, node, placed)
        elif node.item_style in CARD_STYLES:
            _item(column, placed, i + 1, spec)
            continue
        part = ET.SubElement(column, "g", id=f"{spec.id}--node-{i + 1}")
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        seal = placed.item.seal
        if seal:
            x, y = placed.content_origin()
            cx, cy = x + seal.x + seal.w / 2, y + seal.y + seal.h / 2
            if header:
                medallion.disc(part, cx, cy, placed.item.seal_bounds().w / 2, theme.surface)
            if node.icon or node.badge:
                medallion.paint(part, node, theme if header else small, i + 1, cx, cy, seal.w,
                                node.accent, contrast_text(node.accent))
            else:
                medallion.disc(part, cx, cy, seal.w / 2, node.accent)
        title = readable(node.accent, node.fill)
        paint_content(part, placed, replace(theme, surface=node.fill), title_color=title, ensure_contrast=True)
