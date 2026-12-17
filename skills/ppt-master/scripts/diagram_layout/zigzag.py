#!/usr/bin/env python3
"""
PPT Master - Zigzag Diamonds

Alternate upright labels and diamond badges along a clipped diagonal route.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input zigzag.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from xml.etree import ElementTree as ET

from pptx_to_svg.preset_authoring import render_preset_shape_fragment

from .colors import readable
from .geometry import (
    ARROW_CLEARANCE,
    Layout,
    Placement,
    centered,
    projected_route,
)
from .measure import fit, measure
from .spec import Box, Spec


@dataclass
class Zigzag(Layout):
    size: float = 0


def _badge(node, theme, index, large=False):
    label = node.badge or f"{index:02d}"
    if len(label.splitlines()) != 1:
        raise ValueError(f"{node.id}: use a single line for a diamond badge")
    face = replace(node, item_style="card", title=label, body="", badge="",
                   text_color=readable(node.accent, node.fill))
    if node.icon:
        theme = (replace(theme, body_size=theme.body_size * 1.25) if large
                 else replace(theme, title_size=theme.body_size))
    metrics = measure(face, theme)
    return fit(metrics, theme, metrics.preferred, center=True)


def _minimum(item):
    # The four sides satisfy |x| + |y| = radius about the diamond center.
    boxes = [block.envelope() for block in item.blocks]
    if item.icon:
        boxes.append(item.icon)
    radius = max(box.w / 2 + max(item.height / 2 - box.y, box.bottom - item.height / 2)
                 for box in boxes)
    return max(item.width, item.height, 2 * radius + 16)


def _route(a, b, size):
    x, y = a.x + a.w / 2, a.y + a.h / 2
    dx, dy = b.x + b.w / 2 - x, b.y + b.h / 2 - y
    inset = size / (2 * (abs(dx) + abs(dy)))
    return [(x + dx * t, y + dy * t) for t in (inset, 1 - inset)]


def solve(spec: Spec) -> Zigzag:
    """Reserve one caption lane opposite each badge, keeping both clear of the midline."""
    theme = spec.theme
    count = len(spec.nodes)
    gap = max(spec.gap, ARROW_CLEARANCE if spec.connector == "arrow" else 3)
    badges = [_badge(n, theme, i) for i, n in enumerate(spec.nodes, 1)]
    metrics = [measure(replace(n, item_style="card", icon="", badge="", fill=theme.surface), theme)
               for n in spec.nodes]
    minimum = max(_minimum(item) for item in badges)
    width = max(minimum + 4, max(m.minimum for m in metrics),
                (spec.frame.w - (count - 1) * gap) / count)
    captions = [fit(m, theme, width, center=True) for m in metrics]
    height = max(item.height for item in captions)
    clearance = max(theme.body_size, ARROW_CLEARANCE)
    size = max(minimum, min(width * 0.86, 8.5 * theme.body_size, (spec.frame.h - clearance) / 2 - 4))
    if any(n.icon for n in spec.nodes):
        large = [_badge(n, theme, i, large=True) for i, n in enumerate(spec.nodes, 1)]
        if all(_minimum(item) <= size for item in large):
            badges = large
    lane = max(size + 4, height)
    step = width + gap
    rise = max(lane + clearance, min(1.08 * step, spec.frame.h - lane))
    area = centered(spec.frame, count * step - gap, lane + rise)
    layout = Zigzag(bounds=area, nodes={}, routes={}, size=size)
    for i, (caption, badge) in enumerate(zip(captions, badges)):
        x = area.x + i * step
        top = area.y + lane / 2
        y = top + rise * (i % 2)
        label = Box(x + (width - badge.width) / 2, y - badge.height / 2, badge.width, badge.height)
        layout.labels.append(Placement(badge, label))
        caption.height = height
        box = Box(x, top + rise * (1 - i % 2) - height / 2, width, height)
        layout.nodes[caption.metrics.node.id] = Placement(caption, box)
    for edge, a, b in zip(spec.edges, layout.labels, layout.labels[1:]):
        layout.routes[edge] = [] if spec.connector == "none" else _route(a.box, b.box, size)
    return layout


def _crosses(route, box, pad):
    """Test the box against the segment axes and the diagonal's normal."""
    (x, y), (u, v) = route
    dx, dy = u - x, v - y
    if max(x, u) < box.x - pad or min(x, u) > box.right + pad:
        return False
    if max(y, v) < box.y - pad or min(y, v) > box.bottom + pad:
        return False
    dist = abs(dx * (box.y + box.h / 2 - y) - dy * (box.x + box.w / 2 - x))
    return dist <= (abs(dx) * box.h + abs(dy) * box.w) / 2 + pad * math.hypot(dx, dy)


def verify(spec: Spec, layout: Zigzag) -> list[dict]:
    """Check the complete diamonds and the quantized native route against the captions."""
    from .verify import _contains, _overlap

    issues = []
    for node, label in zip(spec.nodes, layout.labels):
        box = centered(label.box, layout.size + 4, layout.size + 4)
        if not _contains(spec.frame, box) or _minimum(label.item) > layout.size:
            issues.append({"node": node.id, "message": "diamond or badge exceeds available space"})
        if any(_overlap(box, placed.box) for placed in layout.nodes.values()):
            issues.append({"node": node.id, "message": "diamond overlaps caption"})
    if spec.connector == "none":
        return issues
    for edge, a, b in zip(spec.edges, layout.labels, layout.labels[1:]):
        route = projected_route(layout.routes[edge])
        expected = _route(a.box, b.box, layout.size)
        if any(math.dist(p, q) > 0.02 for p, q in zip(route, expected)):
            issues.append({"edge": edge, "message": "connector misses diamond"})
        pad = ARROW_CLEARANCE / 2 if spec.connector == "arrow" else 2
        if any(_crosses(route, placed.box, pad) for placed in layout.nodes.values()):
            issues.append({"edge": edge, "message": "diagonal crosses caption"})
    return issues


def render(group: ET.Element, spec: Spec, layout: Zigzag) -> None:
    """Keep the icon and number as untransformed siblings of the native preset."""
    from .items import paint_content

    for i, (node, label) in enumerate(zip(spec.nodes, layout.labels), 1):
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{i}")
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        diamond = centered(label.box, layout.size, layout.size)
        fragment = render_preset_shape_fragment(
            "diamond", tuple(diamond), element_id=f"{spec.id}--shape-{i}",
            style={"fill": node.fill, "stroke": node.accent, "stroke-width": "2"},
            filter_id=f"{spec.id}--shadow" if spec.theme.shadow else None,
        )
        part.append(ET.fromstring(fragment))
        paint_content(part, label, spec.theme, ensure_contrast=True)
        paint_content(part, layout.nodes[node.id], spec.theme, ensure_contrast=True,
                      title_color=readable(node.accent, spec.theme.surface))
