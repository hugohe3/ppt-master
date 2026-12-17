#!/usr/bin/env python3
"""
PPT Master - Sequence Milestones

Lay out alternating roadmap callouts or rising pillars around measured discs.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input roadmap.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from itertools import combinations
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from pptx_to_svg.preset_authoring import render_preset_shape_fragment

from . import medallion
from .colors import contrast_text, readable, tint_toward
from .geometry import Layout, Placement, centered
from .measure import fit, measure
from .spec import Box, Spec


_RIM = 0.45  # Fraction of the body font size on each side of the solid disc.


@dataclass
class Milestones(Layout):
    discs: list[Box] = field(default_factory=list)


def _roadmap(spec, metrics, size):
    """Space alternate banks at twice the pitch of the central discs."""
    vertical = spec.direction == "vertical"
    body, gap = spec.theme.body_size, max(1, spec.gap)
    count = len(metrics)
    minimum = max(m.minimum for m in metrics)
    stem = math.ceil(1.35 * body)
    length, breadth = (spec.frame.h, spec.frame.w) if vertical else (spec.frame.w, spec.frame.h)
    # Each bank needs room for cards at twice the disc pitch. Reduce the
    # optional breathing space before requesting a larger frame.
    along_limit = min((2 * length - (count - 1) * gap) / (count + 1),
                      length - (count - 1) * (size + body))
    across_limit = (breadth - size) / 2 - stem
    if vertical:
        width = max(minimum, min(25 * body, across_limit))
    else:
        width = max(minimum, size, min(16 * body, 1.36 * length / count, along_limit))
    items = [fit(m, spec.theme, width, center=True) for m in metrics]
    height = max(item.height for item in items)
    height = max(height, min(height + math.ceil(body * 0.9), along_limit if vertical else across_limit))
    along, across = (max(height, size), width) if vertical else (width, height)
    pitch = max(size + body, (along + gap) / 2, (length - along) / (count - 1))
    stem = max(stem, min(3.3 * body, (breadth - size) / 2 - across))
    length = along + (count - 1) * pitch
    breadth = size + 2 * (across + stem)
    area = centered(spec.frame, breadth, length) if vertical else centered(spec.frame, length, breadth)
    layout = Milestones(bounds=area, nodes={}, routes={})
    for i, item in enumerate(items):
        u = along / 2 + i * pitch
        v = breadth / 2
        offset = (1 if i % 2 else -1) * (size / 2 + stem + across / 2)
        cx, cy = (area.x + v, area.y + u) if vertical else (area.x + u, area.y + v)
        layout.discs.append(Box(cx - size / 2, cy - size / 2, size, size))
        x, y = (cx + offset, cy) if vertical else (cx, cy + offset)
        card = Box(x - width / 2, y - height / 2, width, height)
        layout.nodes[item.metrics.node.id] = Placement(item, card)
    return layout


def _steps(spec, metrics, size):
    """Leave the shortest pillar room for the tallest caption below its disc."""
    body, gap = spec.theme.body_size, max(1, spec.gap)
    count = len(metrics)
    width = max(size + body, max(m.minimum for m in metrics),
                (spec.frame.w - (count - 1) * gap) / count)
    items = [fit(m, spec.theme, width, center=True) for m in metrics]
    height = max(item.height for item in items)
    base = height + 1.6 * body
    extent = max(spec.frame.h, size + base + (count - 1) * body)
    area = centered(spec.frame, count * width + (count - 1) * gap, extent)
    rise = (extent - size - max(base, (extent - size) * 0.34)) / (count - 1)
    layout = Milestones(bounds=area, nodes={}, routes={})
    for i, item in enumerate(items):
        x = area.x + i * (width + gap)
        y = area.y + (count - 1 - i) * rise
        layout.discs.append(Box(x + (width - size) / 2, y, size, size))
        card = Box(x, y + size + body * 0.5, width, height)
        layout.nodes[item.metrics.node.id] = Placement(item, card)
    return layout


def solve_milestones(spec: Spec) -> Milestones:
    """Keep an explicit badge with its callout if the icon occupies the disc."""
    theme = spec.theme
    minimum = theme.body_size * (3 if spec.direction == "vertical" else 3.7)
    diameter = max(medallion.diameter(n, theme, i, minimum) for i, n in enumerate(spec.nodes, 1))
    size = math.ceil(diameter + 2 * _RIM * theme.body_size)
    metrics = []
    for node in spec.nodes:
        fill = theme.surface if node.fill == "none" else node.fill
        caption = replace(node, item_style="card", icon="", badge=node.badge if node.icon else "",
                          accent=readable(node.accent, fill))
        metrics.append(measure(caption, theme))
    return (_roadmap if spec.variant == "roadmap" else _steps)(spec, metrics, size)


def verify_milestones(spec: Spec, layout: Milestones) -> list[dict]:
    """Check the full halo against the frame, caption boxes and adjacent stations."""
    from .verify import _contains, _overlap

    if len(layout.discs) != len(spec.nodes):
        return [{"message": "missing or extra milestone"}]
    issues = []
    for i, (node, disc) in enumerate(zip(spec.nodes, layout.discs), 1):
        if not _contains(spec.frame, disc):
            issues.append({"node": node.id, "message": "milestone exceeds frame"})
        if medallion.diameter(node, spec.theme, i, 0) > disc.w - 2 * _RIM * spec.theme.body_size + 1e-6:
            issues.append({"node": node.id, "message": "badge exceeds milestone"})
        if any(_overlap(disc, other.box) for other in layout.nodes.values()):
            issues.append({"node": node.id, "message": "milestone overlaps caption"})
    if any(_overlap(a, b) for a, b in combinations(layout.discs, 2)):
        issues.append({"message": "overlapping milestones"})
    return issues


def _gradient(group, ident, colors, vertical):
    defs = ET.SubElement(group, "defs")
    gradient = ET.SubElement(defs, "linearGradient", id=ident)
    if vertical:
        gradient.attrib.update(x2="0", y2="1")
    for i, color in enumerate(colors):
        stop = ET.SubElement(gradient, "stop", offset=fmt(i / (len(colors) - 1)))
        stop.set("stop-color", color)
    return f"url(#{ident})"


def _connector(parent, ident, name, x1, y1, x2, y2, color, **style):
    # Undirected stems can use the positive native axes in both banks.
    frame = (min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))
    fragment = render_preset_shape_fragment(
        "straightConnector1", frame, element_id=ident, name=name, object_kind="connector",
        style={"fill": "none", "stroke": color, "stroke-width": "2", **style},
    )
    parent.append(ET.fromstring(fragment))


def _track(group, spec, layout):
    from .items import _rect_attrs

    vertical = spec.direction == "vertical"
    fill = _gradient(group, f"{spec.id}--shape-0", [n.accent for n in spec.nodes], vertical)
    first, last = layout.discs[0], layout.discs[-1]
    r = first.w / 2
    half = spec.theme.body_size * 0.62
    x1, y1, x2, y2 = first.x + r, first.y + r, last.x + r, last.y + r
    box = Box(x1 - half, y1 - half, x2 - x1 + 2 * half, y2 - y1 + 2 * half)
    ET.SubElement(group, "rect", _rect_attrs(box), rx=fmt(half), fill=fill)
    inks = {contrast_text(n.accent) for n in spec.nodes}
    dashes = inks.pop() if len(inks) == 1 else spec.theme.surface
    _connector(group, f"{spec.id}--edge-0", "Roadmap centerline", x1, y1, x2, y2, dashes,
               **{"stroke-dasharray": "8 8", "stroke-linecap": "round"})


def render_milestones(group: ET.Element, spec: Spec, layout: Milestones) -> None:
    """Group each label, medallion and stem or pillar as one editable step."""
    from .items import _rect_attrs, _shadow, paint_content

    theme = spec.theme
    roadmap = spec.variant == "roadmap"
    if roadmap:
        _track(group, spec, layout)
    for i, (node, disc) in enumerate(zip(spec.nodes, layout.discs), 1):
        parent = ET.SubElement(group, "g", id=f"{spec.id}--node-{i}")
        if node.alt:
            parent.set("data-pptx-alt", node.alt)
        placed = layout.nodes[node.id]
        r = disc.w / 2
        cx, cy = disc.x + r, disc.y + r
        box = placed.box
        fill = theme.surface if node.fill == "none" else node.fill
        if roadmap:
            vertical = spec.direction == "vertical"
            side = ("right" if i % 2 else "left") if vertical else ("bottom" if i % 2 else "top")
            tx, ty = placed.port(side)
            leader = readable(node.accent, theme.surface)
            _connector(parent, f"{spec.id}--edge-{i}", f"{node.id} leader", cx, cy, tx, ty, leader)
            text = replace(theme, text=placed.item.metrics.node.accent,
                           secondary_text=readable(theme.secondary_text, fill))
            face, ink = node.accent, contrast_text(node.accent)
        else:
            box = Box(box.x, cy, box.w, layout.bounds.bottom - cy)
            color = contrast_text(fill)
            text = replace(theme, text=color, secondary_text=color)
            end = tint_toward(fill, contrast_text(color), 0.18)
            fill = _gradient(parent, f"{spec.id}--shape-{i}", [fill, end], True)
            face, ink = theme.surface, readable(node.accent, theme.surface)
        panel = ET.SubElement(parent, "rect", _rect_attrs(box), rx=fmt(theme.body_size * 0.8), fill=fill)
        _shadow(panel, spec)
        if roadmap:
            medallion.disc(parent, tx, ty, theme.body_size * 0.27, leader)
        paint_content(parent, placed, text)
        rim = theme.body_size * _RIM
        halo = tint_toward(node.accent, theme.surface, 0.68) if roadmap else theme.surface
        medallion.disc(parent, cx, cy, r, halo)
        medallion.disc(parent, cx, cy, r - rim / 2, theme.surface if roadmap else node.accent)
        medallion.paint(parent, node, theme, i, cx, cy, 2 * (r - rim), face, ink)
