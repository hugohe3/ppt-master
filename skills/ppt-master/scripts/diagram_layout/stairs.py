#!/usr/bin/env python3
"""
PPT Master - Front Elevation Stairs

Stack native horizontal risers with a constant rise and one exposed tread per step.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input stairs.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt

from . import step_badges
from .colors import tint_toward
from .geometry import Placement, centered
from .measure import Metrics, fit
from .milestones import Milestones, verify_milestones
from .spec import Box, Spec


def solve(spec: Spec, metrics: list[Metrics]) -> Milestones:
    """Reserve the tallest caption and badge before sharing the remaining rise."""
    count = len(metrics)
    body, gap = spec.theme.body_size, max(1, spec.gap)
    size = step_badges.diameter(spec, 3.1)
    labels = step_badges.captions(spec, metrics)
    width = max(size + body, max(m.minimum for m in labels), spec.frame.w / count - gap)
    pitch = width + gap
    items = [fit(m, spec.theme, width, center=True, padding=0) for m in labels]
    caption = max(item.height for item in items)
    head = caption + body + size / 2
    rise = max(size / 2 + body / 2, min(6 * body, (spec.frame.h - head) / count))
    area = centered(spec.frame, count * pitch, head + count * rise)
    layout = Milestones(bounds=area, nodes={}, routes={})
    for i, item in enumerate(items):
        item.height = caption
        x = area.x + i * pitch
        y = area.bottom - (i + 1) * rise
        layout.rects.append((Box(x, y, area.right - x, rise), item.metrics.node.accent, 1))
        layout.discs.append(Box(x + (pitch - size) / 2, y - size / 2, size, size))
        box = Box(x + gap / 2, y - head, width, caption)
        layout.nodes[item.metrics.node.id] = Placement(item, box)
    return layout


def verify(spec: Spec, layout: Milestones) -> list[dict]:
    """Check that each cap stays on the exposed part of its own tread."""
    from .verify import _contains, _overlap

    issues = verify_milestones(spec, layout)
    for i, (step, _, _) in enumerate(layout.rects):
        disc = layout.discs[i]
        if not _contains(step, disc._replace(y=step.y, h=disc.h / 2)):
            issues.append({"message": "cap extends beyond its step"})
        if i and _overlap(step, layout.discs[i - 1]):
            issues.append({"message": "step crosses previous cap"})
        if any(_overlap(step, placed.box) for placed in layout.nodes.values()):
            issues.append({"message": "riser crosses caption"})
    return issues


def render(group: ET.Element, spec: Spec, layout: Milestones) -> None:
    """Shade the front edge of each native step beneath its numbered cap."""
    from .items import _rect_attrs

    for band, color, _ in layout.rects:
        depth = band.h * 0.15
        radius = fmt(min(depth, spec.theme.body_size * 0.5))
        ET.SubElement(group, "rect", _rect_attrs(band), rx=radius, fill=color)
        front = band._replace(y=band.y + depth, h=band.h - depth)
        ET.SubElement(group, "rect", _rect_attrs(front), rx=radius,
                      fill=tint_toward(color, spec.theme.surface, 0.54))
    step_badges.render(group, spec, layout)
