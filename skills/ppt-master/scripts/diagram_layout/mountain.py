#!/usr/bin/env python3
"""
PPT Master - Mountain Milestones

Layer native triangular peaks under measured summit pins and a common caption row.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input mountain.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from dataclasses import replace
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from pptx_to_svg.preset_authoring import render_preset_shape_fragment

from . import step_badges
from .colors import readable, tint_toward
from .geometry import Placement, centered
from .measure import Metrics, fit
from .milestones import Milestones, _connector, verify_milestones
from .spec import Box, Spec


_SPAN = 1.42  # Peak base as a multiple of the distance between summits.


def solve(spec: Spec, metrics: list[Metrics]) -> Milestones:
    """Fit the two outer slopes and center each caption under its own summit."""
    n, frame, body = len(metrics), spec.frame, spec.theme.body_size
    gap = max(1, spec.gap)
    size = step_badges.diameter(spec, 2.9)
    labels = step_badges.captions(spec, metrics)
    pitches = n - 1 + _SPAN
    pitch = max(frame.w / pitches, size / (2 - _SPAN), max(m.minimum for m in labels) + gap)
    items = [fit(m, spec.theme, pitch - gap, center=True, padding=0) for m in labels]
    caption = max(item.height for item in items)
    reserve = size + 2.5 * body + caption
    tallest = max(4 * body, min(frame.h - reserve, 1.24 * pitch))
    area = centered(frame, pitches * pitch, tallest + reserve)
    layout = Milestones(bounds=area, nodes={}, routes={})
    for i, item in enumerate(items):
        node = item.metrics.node
        item.height = caption
        height = tallest * (0.52 + 0.48 * i / (n - 1))
        peak = Box(area.x + i * pitch, area.y + size + body + tallest - height, _SPAN * pitch, height)
        cx = peak.x + peak.w / 2
        layout.rects.append((peak, node.accent, 1))
        layout.discs.append(Box(cx - size / 2, peak.y - body - size, size, size))
        box = Box(cx - item.width / 2, area.bottom - caption, item.width, caption)
        layout.nodes[node.id] = Placement(item, box)
    return layout


def verify(spec: Spec, layout: Milestones) -> list[dict]:
    """Keep every summit and its tick clear even of neighboring peak bounding boxes."""
    from .verify import _overlap

    issues = verify_milestones(spec, layout)
    for node, (peak, _, _) in zip(spec.nodes, layout.rects):
        if any(_overlap(peak, disc) for disc in layout.discs):
            issues.append({"node": node.id, "message": "peak crosses a summit pin"})
        if any(_overlap(peak, p.box) for p in layout.nodes.values()):
            issues.append({"node": node.id, "message": "peak crosses a caption"})
    return issues


def _peak(parent, spec, index, box, color):
    """Use one editable triangle with a jagged snowcap and a shaded eastern face."""
    fragment = render_preset_shape_fragment(
        "triangle", tuple(box), element_id=f"{spec.id}--shape-{index}",
        style={"fill": color, "stroke": "none"},
    )
    parent.append(ET.fromstring(fragment))
    x, y, w, h = box
    apex = f"M {fmt(x + w / 2)} {fmt(y)}"
    # The first and last points lie exactly on the two slopes at 31% height.
    snow = [(0.345, 0.31), (0.42, 0.26), (0.475, 0.38), (0.56, 0.235), (0.655, 0.31)]
    edge = "".join(f" L {fmt(x + dx * w)} {fmt(y + dy * h)}" for dx, dy in snow)
    ET.SubElement(parent, "path", d=apex + edge + " Z", fill="#FFFFFF", **{"fill-opacity": "0.63"})
    facet = f"{apex} L {fmt(x + w)} {fmt(y + h)} L {fmt(x + w / 2)} {fmt(y + h)} Z"
    ET.SubElement(parent, "path", d=facet, fill="#000000", **{"fill-opacity": "0.16"})


def render(group: ET.Element, spec: Spec, layout: Milestones) -> None:
    """Anchor one native stem to each summit and add a shared ground rule."""
    for i, ((peak, color, _), disc) in enumerate(zip(layout.rects, layout.discs), 1):
        index = i + len(spec.nodes)
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{index}")
        _peak(part, spec, index, peak, color)
        cx = peak.x + peak.w / 2
        _connector(part, f"{spec.id}--edge-{i}", "Summit pin", cx, disc.bottom - 1, cx, peak.y + 1, color,
                   **{"stroke-width": "1.5"})
    area = layout.bounds
    ground = tint_toward(spec.theme.text, spec.theme.surface, 0.65)
    ET.SubElement(group, "rect", x=fmt(area.x), y=fmt(layout.rects[0][0].bottom),
                  width=fmt(area.w), height="1.5", fill=ground)
    pins = [replace(node, accent=readable(node.accent, "#FFFFFF")) for node in spec.nodes]
    step_badges.render(group, replace(spec, nodes=pins), layout)
