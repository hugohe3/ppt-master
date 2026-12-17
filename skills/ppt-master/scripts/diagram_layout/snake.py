#!/usr/bin/env python3
"""
PPT Master - Color Snake

Connect two reversing rows with a single tangential Office block arc.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input snake.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from pptx_to_svg.emu_units import ANGLE_UNIT, PERCENT_UNIT
from pptx_to_svg.preset_authoring import render_preset_shape_fragment

from . import medallion, step_badges
from .geometry import Placement, centered
from .measure import Metrics, fit
from .milestones import Milestones, _gradient, verify_milestones
from .spec import CARD_STYLES, Box, Spec


@dataclass
class Snake(Milestones):
    bend: Box | None = None


def _lanes(labels, spec, size, thickness, clearance, stagger):
    """Widen the bend until both inward-facing rows of labels fit at this wrap."""
    count = len(labels)
    columns = (count + 1) // 2
    gap = max(1, spec.gap)
    minimum = columns * (gap + max(size + thickness, max(m.minimum for m in labels)))
    # On equally long rows, alternate tall cards by column on both passes.
    # Inward cards then share the central lane without sharing any column.
    banks = [(2 if i >= columns else 0) + (i + int(stagger and i >= columns)) % 2
             for i in range(count)]
    outer = size
    while True:
        run = max(minimum, spec.frame.w - outer)
        items = []
        # The shorter return row of an odd-length sequence spans the same run.
        for i, m in enumerate(labels):
            width = run / (columns if i < columns else count - columns) - gap
            items.append(fit(m, spec.theme, width, center=True, padding=0))
        # Align title baselines within each of the four caption banks.
        heights = [0] * 4
        for bank, item in zip(banks, items):
            heights[bank] = max(heights[bank], item.height)
        above, upper, lower, below = heights
        # The two centerlines are one outer diameter minus one stroke apart.
        inner = max(upper, lower) if stagger else upper + lower + gap
        required = math.ceil((size + 2 * clearance + inner + thickness) / 2)
        if required <= outer:
            for bank, item in zip(banks, items):
                item.height = heights[bank]
            return run, outer, items, banks, above, below
        outer = required


def solve(spec: Spec, metrics: list[Metrics]) -> Snake:
    """Place the pins on the straight sections, alternating above and below copy."""
    body = spec.theme.body_size
    cards = any(m.node.item_style in CARD_STYLES for m in metrics)
    stagger = cards and len(metrics) % 2 == 0
    size = step_badges.diameter(spec, 2.45 if cards else 3.4)
    clearance = body * 0.6 if cards else body
    thickness = 2 * math.ceil(0.65 * body)
    labels = step_badges.captions(spec, metrics)
    run, outer, items, banks, above, below = _lanes(labels, spec, size, thickness, clearance, stagger)
    columns = (len(items) + 1) // 2
    pitch = 2 * outer - thickness
    height = above + below + pitch + size + 2 * clearance
    # Keep even the invisible half of the preset within the frame.
    area = centered(spec.frame, max(run, outer) + outer, height)
    top = area.y + above + clearance + size / 2
    bend = Box(area.right - 2 * outer, top - thickness / 2, 2 * outer, 2 * outer)
    layout = Snake(bounds=area, nodes={}, routes={}, bend=bend)
    for i, item in enumerate(items):
        returning = i >= columns
        col = len(items) - 1 - i if returning else i
        step = run / (len(items) - columns if returning else columns)
        left = area.right - outer - run + col * step
        cx, cy = left + step / 2, top + (pitch if returning else 0)
        layout.discs.append(Box(cx - size / 2, cy - size / 2, size, size))
        ribbon = Box(left, cy - thickness / 2, step, thickness)
        layout.rects.append((ribbon, item.metrics.node.accent, 1))
        offset = size / 2 + clearance
        y = cy + offset if banks[i] % 2 else cy - offset - item.height
        layout.nodes[item.metrics.node.id] = Placement(item, Box(cx - item.width / 2, y, item.width, item.height))
    return layout


def _guide(layout):
    return round(PERCENT_UNIT * layout.rects[0][0].h / layout.bend.h)


def verify(spec: Spec, layout: Snake) -> list[dict]:
    """Check the turn's quantized radial thickness and its visible half."""
    from .verify import _contains, _overlap

    issues = verify_milestones(spec, layout)
    bend = layout.bend
    visible = bend._replace(x=bend.x + bend.w / 2, w=bend.w / 2)
    if not _contains(spec.frame, bend) or any(_overlap(visible, d) for d in layout.discs):
        issues.append({"message": "insufficient clearance for the ribbon turn"})
    if abs(_guide(layout) * bend.h / PERCENT_UNIT - layout.rects[0][0].h) > 0.01:
        issues.append({"message": "reduce label height to keep the native turn tangent"})
    for key, caption in layout.nodes.items():
        if _overlap(visible, caption.box) or any(_overlap(box, caption.box) for box, _, _ in layout.rects):
            issues.append({"node": key, "message": "caption crosses ribbon"})
    return issues


def render(group: ET.Element, spec: Spec, layout: Snake) -> None:
    """Hold each endpoint color through the full thickness of the turn."""
    from .items import _rect_attrs

    columns = (len(spec.nodes) + 1) // 2
    first, last = spec.nodes[columns - 1].accent, spec.nodes[columns].accent
    fill = _gradient(group, f"{spec.id}--shape-0", [first, first, last, last], True)
    arc = render_preset_shape_fragment(
        "blockArc", tuple(layout.bend), element_id=f"{spec.id}--shape-{len(spec.nodes) + 1}",
        adjustments={"adj1": 270 * ANGLE_UNIT, "adj2": 90 * ANGLE_UNIT, "adj3": _guide(layout)},
        style={"fill": fill, "stroke": "none"},
    )
    group.append(ET.fromstring(arc))
    for i, (bar, color, _) in enumerate(layout.rects):
        # Overpaint by a subpixel at shared edges to suppress rasterizer seams.
        if i in (0, len(layout.rects) - 1):
            r = bar.h / 2
            medallion.disc(group, bar.x + r, bar.y + r, r, color)
            bar = bar._replace(x=bar.x + r, w=bar.w - r)
        ET.SubElement(group, "rect", _rect_attrs(bar._replace(w=bar.w + 0.75)), fill=color)
    step_badges.render(group, spec, layout)
