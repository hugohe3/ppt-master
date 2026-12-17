#!/usr/bin/env python3
"""
PPT Master - Directional Circle

Arrange callout cards around native segments with tangent line ends in the gaps.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input loop.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from xml.etree import ElementTree as ET

from . import circular, medallion
from .colors import tint_toward
from .geometry import centered
from .measure import Metrics
from .spec import Spec


_GAP = 19
_THICKNESS = 14500


def _tangent(box, angle):
    """Center a clockwise arrow on the mid-radius, normal to the gap bisector."""
    r = box.w / 2
    theta = math.radians(angle)
    c, s = math.cos(theta), math.sin(theta)
    reach = r * (1 - _THICKNESS / 100000)
    x, y = box.x + r + reach * c, box.y + r + reach * s
    return [(x - distance * s, y + distance * c) for distance in (-0.10 * r, 0.10 * r)]


def solve(spec: Spec, metrics: list[Metrics]) -> circular.CircularLayout:
    """Fit both flanks before computing the tangent positions."""
    layout = circular.solve(spec, spec.frame, cards=metrics)
    box = centered(layout.bounds, 2 * layout.radius, 2 * layout.radius)
    for edge, angle in zip(spec.edges, circular._angles(spec)):
        layout.routes[edge] = _tangent(box, angle + 180 / len(spec.edges))
    return layout


def verify(spec: Spec, layout: circular.CircularLayout) -> list[dict]:
    """Check that each arrow remains in its intended gap after routing."""
    issues = circular.verify_circular(spec, layout)
    box = centered(spec.frame, 2 * layout.radius, 2 * layout.radius)
    for edge, angle in zip(spec.edges, circular._angles(spec)):
        target = _tangent(box, angle + 180 / len(spec.edges))
        route = layout.routes[edge]
        if len(route) != 2 or any(math.dist(a, b) > 0.01 for a, b in zip(target, route)):
            issues.append({"edge": edge, "message": "arrow outside the ring gap"})
    return issues


def render(group: ET.Element, spec: Spec, layout: circular.CircularLayout) -> None:
    """Draw the shared ring, its optional hub and independent callout cards."""
    from .items import _item, _shadow, paint_content

    r = layout.radius
    box = centered(layout.bounds, 2 * r, 2 * r)
    angles = circular._angles(spec)
    for index, (node, angle) in enumerate(zip(spec.nodes, angles), 1):
        circular._arc(group, spec, box, angle, len(angles), index + len(spec.nodes), node,
                      thickness=_THICKNESS, gap=_GAP)
        _item(group, layout.nodes[node.id], index, spec)
    if spec.center:
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{len(spec.nodes)}")
        node = spec.nodes[-1]
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        disc = medallion.disc(part, box.x + r, box.y + r, r * 0.58, spec.theme.surface)
        disc.set("stroke", tint_toward(node.accent, spec.theme.surface, 0.8))
        _shadow(disc, spec)
        paint_content(part, layout.nodes[spec.center], spec.theme, ensure_contrast=True)
