#!/usr/bin/env python3
"""
PPT Master - Inside Sector Labels

Fit upright labels between the radial edges and both circles of native wedges.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input sectors.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import replace
from xml.etree import ElementTree as ET

from pptx_to_svg.emu_units import PERCENT_UNIT

from .circular import CircularLayout, _arc
from .colors import contrast_text
from .geometry import Placement, centered
from .measure import fit, measure
from .medallion import disc
from .spec import Spec


_GAP = 1.6
_INNER = 0.4
_MID = (1 + _INNER) / 2
_HUB = 0.37
_CLEARANCE = 5


def _required_radius(item, angle, half):
    """Solve the outer corner quadratic and the three straight clearances."""
    x, y = item.width / 2 + _CLEARANCE, item.height / 2 + _CLEARANCE
    if angle is None:
        return math.hypot(x, y) / _HUB
    # Bound the inner arc by its tangent at the mid-angle. For either radial
    # edge the center's perpendicular clearance is mid-radius * sin(half).
    projection = x * abs(math.cos(angle)) + y * abs(math.sin(angle))
    a = 1 - _MID ** 2
    b = projection * _MID
    outer = (b + math.sqrt(b * b + a * (x * x + y * y))) / a
    side = max(x * abs(math.sin(t)) + y * abs(math.cos(t)) for t in (angle - half, angle + half))
    return max(outer, projection / (_MID - _INNER), side / (_MID * math.sin(half)))


def _label(node, theme, angle, half, target):
    if angle is not None:
        ink = contrast_text(node.accent)
        node = replace(node, item_style="card", fill=node.accent, accent=ink, text_color=ink)
    else:
        node = replace(node, item_style="card", fill=theme.surface)
    metrics = measure(node, theme)
    minimum = metrics.minimum - metrics.left - metrics.right
    preferred = metrics.preferred - metrics.left - metrics.right
    metrics = replace(metrics, left=0, right=0, minimum=minimum, preferred=preferred)
    choices = []
    for lines in (1, 2, 3, 4):
        width = max(minimum, math.ceil(preferred / lines))
        item = fit(metrics, theme, width, center=True, padding=0)
        radius = _required_radius(item, angle, half)
        if radius <= target:
            return radius, item
        choices.append((radius, item))
        if width == minimum:
            break
    return min(choices, key=lambda pair: pair[0])


def solve_inside(spec: Spec, angles: tuple[float, ...]) -> CircularLayout:
    """Prefer a single line, retaining the smallest retryable alternative."""
    target = min(spec.frame.w, spec.frame.h) / 2
    half = math.radians(180 / len(angles) - _GAP / 2)
    directions = [math.radians(a) for a in angles]
    if spec.center:
        directions.append(None)
    labels = [_label(n, spec.theme, a, half, target) for n, a in zip(spec.nodes, directions)]
    radius = max(target, max(r for r, _ in labels))
    bounds = centered(spec.frame, 2 * radius, 2 * radius)
    layout = CircularLayout(bounds, {}, {}, radius=radius)
    for angle, (_, item) in zip(directions, labels):
        box = centered(bounds, item.width, item.height)
        if angle is not None:
            box = box._replace(x=box.x + _MID * radius * math.cos(angle),
                               y=box.y + _MID * radius * math.sin(angle))
        layout.nodes[item.metrics.node.id] = Placement(item, box)
    return layout


def verify_inside(spec: Spec, layout: CircularLayout, angles: tuple[float, ...]) -> list[dict]:
    """Check actual boxes against the two rays and nearest/farthest arc distances."""
    issues = []
    r = layout.radius
    half = math.radians(180 / len(angles) - _GAP / 2)
    for i, node in enumerate(spec.nodes):
        box = layout.nodes[node.id].box
        x, y = box.x - layout.bounds.x - r, box.y - layout.bounds.y - r
        corners = [(u, v) for u in (x, x + box.w) for v in (y, y + box.h)]
        outer = max(math.hypot(u, v) for u, v in corners)
        if node.id == spec.center:
            if outer > r * _HUB - 2:
                issues.append({"node": node.id, "message": "label crosses center disc"})
            continue
        inner = math.hypot(max(0, x, -x - box.w), max(0, y, -y - box.h))
        theta = math.radians(angles[i])
        side = min(sign * (u * math.sin(theta + sign * half) - v * math.cos(theta + sign * half))
                   for sign in (-1, 1) for u, v in corners)
        if min(side, inner - r * _INNER, r - outer) < 2:
            issues.append({"node": node.id, "message": "label crosses sector boundary"})
    return issues


def render_inside(group: ET.Element, spec: Spec, layout: CircularLayout, angles: tuple[float, ...]) -> None:
    """Paint arcs behind independent, unrotated text and icon siblings."""
    from .items import _shadow, paint_content

    box, r = layout.bounds, layout.radius
    for index, (node, angle) in enumerate(zip(spec.nodes, angles), 1):
        _arc(group, spec, box, angle, len(angles), index, node,
             thickness=round((1 - _INNER) * PERCENT_UNIT / 2), gap=_GAP)
    hub = disc(group, box.x + r, box.y + r, _HUB * r, spec.theme.surface)
    hub.set("stroke", spec.theme.border)
    _shadow(hub, spec)
    for index, node in enumerate(spec.nodes, 1):
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{index}")
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        paint_content(part, layout.nodes[node.id], spec.theme, ensure_contrast=True)
