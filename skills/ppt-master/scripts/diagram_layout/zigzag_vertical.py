#!/usr/bin/env python3
"""
PPT Master - Vertical Zigzag

Alternate measured cards around a single spine with independent native arms.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input zigzag.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from dataclasses import replace
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt

from . import step_badges
from .colors import tint_toward
from .compare import _mirror
from .geometry import Placement, centered, projected_route
from .measure import Metrics, fit, measure
from .milestones import Milestones, _gradient, verify_milestones
from .spec import Box, Spec


def _card(m, theme):
    """Let the spine carry the icon or number while preserving styled card headers."""
    node = m.node
    if node.item_style in ("badge-card", "capsule", "icon-medallion", "ribbon-step"):
        return m
    badge = node.badge if node.icon or node.item_style == "indexed-card" else ""
    return measure(replace(node, icon="", badge=badge), theme)


def _arm(disc, placed, left):
    start = (disc.x if left else disc.right, disc.y + disc.h / 2)
    end = placed.port("right" if left else "left")
    item = placed.item
    if item.metrics.node.item_style == "badge-card":
        seal = item.seal_bounds()
        end = (placed.box.x + (seal.right if left else seal.x), end[1])
    return [start, end]


def solve(spec: Spec, metrics: list[Metrics]) -> Milestones:
    """Give neighboring cards on each bank twice the disc pitch."""
    count = len(metrics)
    theme, frame = spec.theme, spec.frame
    body = theme.body_size
    size = step_badges.diameter(spec, 2.45)
    cards = [_card(m, theme) for m in metrics]
    minimum = max(m.minimum for m in cards)
    arm = max(body, min(5 * body, frame.w * 0.08, (frame.w - size) / 2 - minimum))
    width = max(minimum, (frame.w - size) / 2 - arm)
    items = [fit(m, theme, width) for m in cards]
    height = max(item.height for item in items)
    edge = max(size, height)
    pitch = max((height + max(1, spec.gap)) / 2, size + body / 2, (frame.h - edge) / (count - 1))
    area = centered(frame, 2 * (arm + width) + size, edge + pitch * (count - 1))
    layout = Milestones(bounds=area, nodes={}, routes={})
    for i, item in enumerate(items):
        left = i % 2 == 0
        if left and item.metrics.node.item_style == "badge-card":
            _mirror(item)
        cy = area.y + edge / 2 + i * pitch
        disc = Box(area.x + width + arm, cy - size / 2, size, size)
        layout.discs.append(disc)
        x = area.x if left else area.right - width
        placed = Placement(item, Box(x, cy - height / 2, width, height))
        key = item.metrics.node.id
        layout.nodes[key] = placed
        layout.routes[key, key] = _arm(disc, placed, left)
    return layout


def verify(spec: Spec, layout: Milestones) -> list[dict]:
    """Require one horizontal arm from each disc to its corresponding bank."""
    from .verify import _path_issues

    issues = verify_milestones(spec, layout)
    for i, (disc, node) in enumerate(zip(layout.discs, spec.nodes)):
        edge = (node.id, node.id)
        route = layout.routes[edge]
        actual = projected_route(route)
        if actual[0][1] != actual[-1][1] or route != _arm(disc, layout.nodes[node.id], i % 2 == 0):
            issues.append({"node": node.id, "message": "arm misses card or disc"})
        issues.extend({"edge": edge, "message": msg} for msg in _path_issues(spec, layout, edge, actual))
    return issues


def render(group: ET.Element, spec: Spec, layout: Milestones) -> None:
    """Draw one spine behind the numbered stations."""
    from .items import _item

    first, last = layout.discs[0], layout.discs[-1]
    r = first.w / 2
    colors = [tint_toward(node.accent, spec.theme.surface, 0.5) for node in spec.nodes]
    fill = _gradient(group, f"{spec.id}--shape-0", colors, True)
    ET.SubElement(group, "rect", x=fmt(first.x + r - 2), y=fmt(first.y + r),
                  width="4", height=fmt(last.y - first.y), rx="2", fill=fill)
    for i, (node, disc) in enumerate(zip(spec.nodes, layout.discs), 1):
        step_badges.paint_disc(group, spec, disc, i)
        _item(group, layout.nodes[node.id], i, spec)
