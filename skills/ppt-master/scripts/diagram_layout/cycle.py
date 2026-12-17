#!/usr/bin/env python3
"""
PPT Master - Circular Diagram Layout

Fit a ring or radial hub on one circle and clip native chords to item boundaries.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input cycle.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from itertools import combinations
from typing import Iterable
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt

from .colors import tint_toward
from .geometry import (
    ARROW,
    ARROW_CLEARANCE,
    STROKE,
    Layout,
    LayoutError,
    Placement,
    Point,
    centered,
)
from .measure import Metrics, fit
from .spec import Box, Edge, Spec


_EPS = 1e-8
_MARGIN = ARROW / 2 + STROKE / 2


def _ratio(extent, distance):
    return extent / distance if distance > _EPS else math.inf


def _segment_scale(start, end, center, item):
    """Find the scale separating a segment and a box with room for its line ends.

    The separating axes are X, Y and the normal of the segment. Centers and
    segment coordinates scale together, while the measured box stays fixed.
    """
    x, y = center
    w, h = item.width / 2 + _MARGIN, item.height / 2 + _MARGIN
    ax, ay = start[0] - x, start[1] - y
    bx, by = end[0] - x, end[1] - y
    dx, dy = bx - ax, by - ay
    return min(
        _ratio(w, max(min(ax, bx), -max(ax, bx))),
        _ratio(h, max(min(ay, by), -max(ay, by))),
        _ratio(w * abs(dy) + h * abs(dx), abs(ax * dy - ay * dx)),
    )


def _minimum_radius(spec, items, unit):
    gap = max(1, spec.gap)
    if spec.connector not in ("line", "none"):
        gap = max(gap, ARROW_CLEARANCE * (2 if spec.connector == "bidirectional" else 1))
    radius = 0
    for a, b in combinations(items, 2):
        width = (items[a].width + items[b].width) / 2 + gap
        height = (items[a].height + items[b].height) / 2 + gap
        dx, dy = abs(unit[a][0] - unit[b][0]), abs(unit[a][1] - unit[b][1])
        radius = max(radius, min(_ratio(width, dx), _ratio(height, dy)))
    if spec.connector != "none":
        for a, b in spec.edges:
            for key, item in items.items():
                if key not in (a, b):
                    radius = max(radius, _segment_scale(unit[a], unit[b], unit[key], item))
    return radius


def _center(box):
    return box.x + box.w / 2, box.y + box.h / 2


def _port(placed, target, theme):
    """Intersect the outward ray with a flat, slanted or circular boundary."""
    cx, cy = _center(placed.box)
    w, h = placed.box.w / 2, placed.box.h / 2
    dx, dy = target[0] - cx, target[1] - cy
    length = math.hypot(dx, dy)
    if not length or not math.isfinite(length):
        raise LayoutError("Cannot resolve distinct cycle ports. Use smaller page coordinates.",
                          nodes=[placed.item.metrics.node.id])
    ux, uy = abs(dx) / length, abs(dy) / length
    metrics = placed.item.metrics
    style = metrics.node.item_style
    along = _ratio(w, ux)
    if metrics.notch:
        slope = metrics.notch / h
        if dx > 0:
            along = _ratio(w, ux + slope * uy)
        elif style == "chevron":
            along = _ratio(w - metrics.notch, ux - slope * uy)
    distance = min(along, _ratio(h, uy))
    if style in ("card", "pill", "capsule"):
        # The rect is inset by half its stroke. Clip at the outside of that stroke.
        radius = min(w, h)
        if style == "card":
            radius = min(radius, theme.body_size * 0.4 + 0.5)
        x, y = w - radius, h - radius
        if ux * distance > x and uy * distance > y:
            chord = math.sqrt(max(0, radius ** 2 - (x * uy - y * ux) ** 2))
            distance = x * ux + y * uy + chord
    return cx + dx * distance / length, cy + dy * distance / length


def _chord(a, b, theme):
    return [_port(a, _center(b.box), theme), _port(b, _center(a.box), theme)]


def _arrange(spec, items, unit):
    frame = spec.frame
    radius = _minimum_radius(spec, items, unit)
    # Grow only if the whole circle, including the optional hub, can fit.
    available = math.inf
    for key, item in items.items():
        w = (frame.w - item.width) / 2 - _MARGIN
        h = (frame.h - item.height) / 2 - _MARGIN
        if w < 0 or h < 0:
            available = 0
            break
        x, y = unit[key]
        available = min(available, _ratio(w, abs(x)), _ratio(h, abs(y)))
    radius = max(radius, available)
    cx, cy = _center(frame)
    width = height = 0
    nodes = {}
    for key, item in items.items():
        dx, dy = (v * radius for v in unit[key])
        width = max(width, 2 * abs(dx) + item.width)
        height = max(height, 2 * abs(dy) + item.height)
        box = Box(cx + dx - item.width / 2, cy + dy - item.height / 2, item.width, item.height)
        nodes[key] = Placement(item, box)
    bounds = centered(frame, width + 2 * _MARGIN, height + 2 * _MARGIN)
    routes = {(a, b): [] if spec.connector == "none" else _chord(nodes[a], nodes[b], spec.theme)
              for a, b in spec.edges}
    return Layout(bounds=bounds, nodes=nodes, routes=routes)


def _wraps(spec, metrics):
    """Advance to the next line break without refitting unchanged labels."""
    cap = max(m.preferred for m in metrics)
    # Bound the number of measurements for very long paragraphs.
    step = max(1, (cap - min(m.minimum for m in metrics)) // 64)
    items = {}
    while True:
        next_cap = 0
        for m in metrics:
            width = max(m.minimum, min(m.preferred, cap))
            item = items.get(m.node.id)
            if item is None or item.width > width:
                item = fit(m, spec.theme, width, center=True)
                tight = item.tight_width()
                if tight < width:
                    item = fit(m, spec.theme, tight, center=True)
                items[m.node.id] = item
            if item.width > m.minimum:
                next_cap = max(next_cap, item.width)
        yield items
        if not next_cap:
            return
        cap = next_cap - step


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Prefer unwrapped text, then try narrower labels on symmetric clock positions."""
    if spec.variant == "segmented-ring":
        from . import circular

        return circular.solve(spec, spec.frame)
    count = len(metrics) - int(spec.center is not None)
    orientations = []
    for offset in (0, math.pi / count if count % 2 == 0 else math.pi / (2 * count)):
        unit = {}
        for i, m in enumerate(metrics[:count]):
            angle = i * math.tau / count + offset
            unit[m.node.id] = math.sin(angle), -math.cos(angle)
        if spec.center is not None:
            unit[spec.center] = (0, 0)
        orientations.append(unit)

    # Keep the candidate wraps independent of the frame so an exact-size retry
    # always includes the selected layout, even after rounding up to whole pixels.
    best, cost = None, math.inf
    for items in _wraps(spec, metrics):
        for unit in orientations:
            layout = _arrange(spec, items, unit)
            if layout.bounds.w <= spec.frame.w + _EPS and layout.bounds.h <= spec.frame.h + _EPS:
                return layout
            scale = max(layout.bounds.w / spec.frame.w, layout.bounds.h / spec.frame.h)
            if best is None or scale < cost:
                best, cost = layout, scale
    return best


def render_halo(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Nest two tints in the radial hub clearance, behind the native spokes."""
    if spec.variant != "radial":
        return
    hub = layout.nodes[spec.center]
    node = hub.item.metrics.node
    if not spec.theme.palette and node.item_style not in ("capsule", "icon-medallion"):
        return
    space = min(_MARGIN, spec.gap / 2)
    if space < 1:
        return
    for pad, ratio in ((space, 0.87), (space / 2, 0.68)):
        x, y, w, h = hub.box
        ET.SubElement(group, "rect", x=fmt(x - pad), y=fmt(y - pad), width=fmt(w + 2 * pad),
                      height=fmt(h + 2 * pad), rx=fmt(min(w, h) / 2 + pad),
                      fill=tint_toward(node.accent, spec.theme.surface, ratio))


def route_issues(spec: Spec, layout: Layout, edge: Edge, route: list[Point]) -> Iterable[str]:
    """Check a single native line, its boundary contacts and the line-end envelope."""
    if spec.connector == "none":
        if route:
            yield "unexpected connector"
        return
    if len(route) != 2:
        yield "expected a single straight chord"
        return
    start, end = route
    a, b = (layout.nodes[key] for key in edge)
    if route != _chord(a, b, spec.theme):
        yield "connector misses node boundary"
    heads = 2 if spec.connector == "bidirectional" else 1
    if spec.connector != "line" and math.dist(start, end) <= ARROW * heads:
        yield "insufficient arrow clearance"
    frame = spec.frame
    for x, y in route:
        if (x < frame.x + _MARGIN - _EPS or x > frame.right - _MARGIN + _EPS
                or y < frame.y + _MARGIN - _EPS or y > frame.bottom - _MARGIN + _EPS):
            yield "connector outside frame"
            break
    for key, placed in layout.nodes.items():
        if key not in edge and _segment_scale(start, end, _center(placed.box), placed.item) > 1 + _EPS:
            yield f"connector crosses node {key}"
