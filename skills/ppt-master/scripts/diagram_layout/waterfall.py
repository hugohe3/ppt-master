#!/usr/bin/env python3
"""
PPT Master - Waterfall Cards

Cascade equally sized cards down the frame with a native elbow in each gutter.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input waterfall.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from xml.etree import ElementTree as ET

from .geometry import (
    ARROW_CLEARANCE,
    Layout,
    Placement,
    centered,
    projected_route,
)
from .measure import Metrics, fit
from .spec import Box, Spec


def _drop(previous, current):
    start = previous.port("right")
    x, y = current.port("left")
    item = current.item
    if item.metrics.node.item_style == "badge-card":
        x += item.seal_bounds().x
    elif item.metrics.node.item_style == "ribbon-step":
        # The ribbon seal sits on the header, above the center of the panel.
        x += item.seal.x + item.seal.w / 2
    rail = (start[0] + current.box.x) / 2
    return [start, (rail, start[1]), (rail, y), (x, y)]


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Share the available fall evenly, leaving room for both horizontal legs."""
    count = len(metrics)
    body, frame = spec.theme.body_size, spec.frame
    gap = max(spec.gap, 2 * ARROW_CLEARANCE if spec.connector == "elbow-arrow" else 4)
    width = max(max(m.minimum for m in metrics), (frame.w - (count - 1) * gap) / count)
    items = [fit(m, spec.theme, width) for m in metrics]
    height = max(max(item.height for item in items), min(9 * body, frame.h * 0.3))
    step = max(2 * body, min(8 * body, (frame.h - height) / (count - 1)))
    area = centered(frame, count * width + (count - 1) * gap, height + (count - 1) * step)
    nodes = {}
    for i, item in enumerate(items):
        box = Box(area.x + i * (width + gap), area.y + i * step, width, height)
        nodes[item.metrics.node.id] = Placement(item, box)
    routes = {(a, b): _drop(nodes[a], nodes[b]) for a, b in spec.edges}
    return Layout(bounds=area, nodes=nodes, routes=routes)


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Check the fixed rail and triangle clearance after native guide rounding."""
    from .verify import _path_issues

    issues = []
    for edge, route in layout.routes.items():
        a, b = (layout.nodes[key] for key in edge)
        actual = projected_route(route)
        if (len(actual) != 4 or not a.box.right < actual[1][0] < b.box.x
                or actual[1][1] >= actual[2][1] or route != _drop(a, b)):
            issues.append({"edge": edge, "message": "elbow misses waterfall gutter"})
        issues.extend({"edge": edge, "message": msg} for msg in _path_issues(spec, layout, edge, actual))
    return issues


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Paint the cards over their native drop connectors."""
    from .items import _item

    for index, node in enumerate(spec.nodes, 1):
        _item(group, layout.nodes[node.id], index, spec)
