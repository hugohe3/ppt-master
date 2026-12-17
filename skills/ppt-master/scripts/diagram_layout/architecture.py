#!/usr/bin/env python3
"""
PPT Master - Layered Architecture

Align named layer strips and evenly sized module cards, including nested groups.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input layers.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

from .colors import readable, surface, tint_toward
from .geometry import Layout, Placement, centered
from .measure import Metrics, fit
from .spec import Box, Spec


@dataclass
class Stack(Layout):
    panels: dict[str, Box] = field(default_factory=dict)


def _columns(count):
    return min(count, 2) if count != 3 else 3


def _minimum(key, children, sizes, gap):
    width = sizes[key].minimum
    modules = children[key]
    if modules:
        columns = _columns(len(modules))
        row = columns * max(sizes[k].minimum for k in modules) + (columns - 1) * gap
        width = max(width, row) + 2 * gap
    return width


def solve(spec: Spec, metrics: list[Metrics]) -> Stack:
    """Measure from the innermost modules out and place all strips on one grid."""
    theme = spec.theme
    layers = [m.node.id for m in metrics if not spec.depth[m.node.id]]
    children = defaultdict(list)
    for key, child in spec.edges:
        children[key].append(child)
    sizes = {m.node.id: m for m in metrics}
    gap = max(1, spec.gap)
    pad = max(2, theme.body_size * 0.7)
    inner = pad * 0.7
    content_min = max(
        len(children[key]) * (max(_minimum(k, children, sizes, inner) for k in children[key]) + pad) + pad
        for key in layers
    )
    preferred = max(9 * theme.body_size, max(sizes[k].preferred for k in layers))
    cap = min(spec.frame.w * 0.23, spec.frame.w - content_min)
    strip = max(max(sizes[k].minimum for k in layers), min(preferred, cap))
    width = max(spec.frame.w, content_min + strip)

    items, heights, cell_heights = {}, {}, {}
    for key in layers:
        items[key] = fit(sizes[key], theme, strip, center=True)
        cell = (width - strip - pad) / len(children[key]) - pad
        height = items[key].height
        for k in children[key]:
            members = children[k]
            if not members:
                items[k] = fit(sizes[k], theme, cell, center=True)
                height = max(height, items[k].height + 2 * pad)
                continue
            items[k] = fit(sizes[k], theme, cell - 2 * inner, center=True, padding=0)
            columns = _columns(len(members))
            child_w = (cell - inner * (columns + 1)) / columns
            for child in members:
                items[child] = fit(sizes[child], theme, child_w, center=True, padding=inner)
            row_h = max(items[child].height for child in members)
            rows = (len(members) + columns - 1) // columns
            cell_heights[k] = (rows, row_h)
            group_h = items[k].height + 2 * inner + rows * (row_h + inner)
            height = max(height, group_h + 2 * pad)
        heights[key] = height

    available = spec.frame.h - (len(layers) - 1) * gap
    target = min(available / len(layers), max(heights.values()) + 3 * pad)
    if target >= max(heights.values()):
        heights = dict.fromkeys(layers, target)
    height = sum(heights.values()) + gap * (len(layers) - 1)
    bounds = centered(spec.frame, width, height)
    layout = Stack(bounds, {}, {edge: [] for edge in spec.edges})
    y = bounds.y
    for key in layers:
        h = heights[key]
        layout.panels[key] = Box(bounds.x, y, width, h)
        layout.nodes[key] = Placement(items[key], Box(bounds.x, y, strip, h))
        x = bounds.x + strip + pad
        for k in children[key]:
            members = children[k]
            if not members:
                layout.nodes[k] = Placement(items[k], Box(x, y + pad, items[k].width, h - 2 * pad))
                x += items[k].width + pad
                continue
            panel = Box(x, y + pad, items[k].width + 2 * inner, h - 2 * pad)
            layout.panels[k] = panel
            header = Box(x + inner, panel.y + inner, items[k].width, items[k].height)
            layout.nodes[k] = Placement(items[k], header)
            rows, row_h = cell_heights[k]
            top = header.bottom + (panel.bottom - header.bottom - rows * row_h - (rows - 1) * inner) / 2
            for index, child in enumerate(members):
                row, col = divmod(index, _columns(len(members)))
                child_x = header.x + col * (items[child].width + inner)
                child_y = top + row * (row_h + inner)
                box = Box(child_x, child_y, items[child].width, row_h)
                layout.nodes[child] = Placement(items[child], box)
            x += panel.w + pad
        y += h + gap
    return layout


def verify(spec: Spec, layout: Stack) -> list[dict]:
    """Validate the nesting of module boxes and subgroup panels."""
    from .verify import _contains

    issues = []
    for key, panel in layout.panels.items():
        if not _contains(spec.frame, panel) or not _contains(panel, layout.nodes[key].box):
            issues.append({"node": key, "message": "panel or heading outside bounds"})
    for key, child in spec.edges:
        box = layout.panels.get(child, layout.nodes[child].box)
        if not _contains(layout.panels[key], box):
            issues.append({"node": child, "message": f"module exceeds panel {key}"})
    return issues


def render(group: ET.Element, spec: Spec, layout: Stack) -> None:
    """Paint the row, subgroups and modules in hierarchy order."""
    from .items import _item, _rect_attrs, paint_content

    theme = spec.theme
    for index, node in enumerate(spec.nodes, 1):
        placed = layout.nodes[node.id]
        if node.id not in layout.panels:
            _item(group, placed, index, spec)
            continue
        header = ET.SubElement(group, "g", id=f"{spec.id}--node-{index}")
        if node.alt:
            header.set("data-pptx-alt", node.alt)
        band = layout.panels[node.id]
        shape = Box(band.x + 0.5, band.y + 0.5, band.w - 1, band.h - 1)
        nested = spec.depth[node.id] > 0
        fill = node.fill if nested else surface(node.accent, theme.surface)
        stroke = tint_toward(node.accent, theme.surface, 0.7)
        ET.SubElement(header, "rect", _rect_attrs(shape), rx="12", fill=fill, stroke=stroke)
        if not nested:
            ET.SubElement(header, "rect", _rect_attrs(placed.box), rx="12", fill=node.fill)
        paint_content(header, placed, theme, title_color=readable(node.accent, fill), ensure_contrast=True)
