#!/usr/bin/env python3
"""
PPT Master - Venn Comparison

Fit separate labels into the two crescents and their shared lens.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input comparison.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt

from . import medallion
from .colors import contrast_text, readable, tint_toward
from .geometry import Layout, Placement, centered
from .measure import fit, measure
from .milestones import _connector
from .spec import Box, Spec


_OFFSET = 0.56  # Each circle center is this many radii from the lens center.
_ALPHA = 0.72
_CLEARANCE = 3


@dataclass
class Venn(Layout):
    radius: float = 0


def _labels(node, theme, fill, offset):
    """Find radii for several wraps by solving the farthest corner inequality."""
    ink = readable(theme.text, fill)
    node = replace(node, item_style="card", accent=ink, fill=fill, text_color=ink)
    m = measure(node, theme)
    options = []
    # At a distance offset * r, the padded stack must satisfy
    # (offset * r + w/2)^2 + (h/2)^2 <= r^2. The opposite arc of a
    # crescent is farther from this stack than its own outside arc.
    scale = 1 - offset ** 2
    for cap in (10, 8, 6, 5, 4, 3):
        width = max(m.minimum, min(m.preferred, cap * theme.title_size))
        if options and width == options[-1][1].width:
            continue
        item = fit(m, theme, width, center=True)
        x, y = width / 2 + _CLEARANCE, item.height / 2 + _CLEARANCE
        radius = (offset * x + math.sqrt(x * x + scale * y * y)) / scale
        options.append((radius, item))
    return options


def _callout(node, theme):
    """Use a small dot in the medallion slot when no label or icon is supplied."""
    m = measure(replace(node, item_style="badge-card", fill=theme.surface), theme)
    diameter = m.diameter if node.icon or node.badge else math.ceil(theme.body_size * 0.62)
    # A borderless label needs no extra inset along the outside of the frame.
    shift = diameter - m.diameter
    return replace(m, minimum=m.minimum + shift - m.right, preferred=m.preferred + shift - m.right,
                   left=m.left + shift, right=0, diameter=diameter)


def _arrange(spec, columns, radius):
    from .compare import _mirror

    frame = spec.frame
    gap = max(1, spec.gap)
    half = radius * (1 + _OFFSET) + max(gap, 1.4 * spec.theme.body_size, 8)
    width = max(frame.w / 2 - half, max(m.minimum for col in columns for m in col))
    stacks = [[fit(m, spec.theme, width) for m in col] for col in columns]
    heights = [[item.height for item in col] for col in stacks]
    # Align paired leaders. Unequal lists each keep their own vertical center.
    if len(stacks[0]) == len(stacks[1]):
        heights = [list(map(max, *heights))] * 2
    totals = [sum(col) + gap * (len(col) - 1) for col in heights]
    height = max(*totals, 2 * (radius + _CLEARANCE))
    bounds = centered(frame, 2 * (width + half), height)
    layout = Venn(bounds, {}, {}, radius=radius)
    for i, col in enumerate(stacks):
        x = bounds.x if i == 0 else bounds.right - width
        extent = max(totals[i], radius * 1.96) if len(col) > 1 else totals[i]
        y = bounds.y + (height - extent) / 2
        spacing = gap + (extent - totals[i]) / max(1, len(col) - 1)
        for item, h in zip(col, heights[i]):
            if not i:
                _mirror(item)
            layout.nodes[item.metrics.node.id] = Placement(item, Box(x, y, width, h))
            y += h + spacing
    return layout


def solve(spec: Spec) -> Venn:
    """Balance the circle diameter against the width of the two flanking lists."""
    theme, frame = spec.theme, spec.frame
    left, right = spec.nodes[0], spec.nodes[spec.split_at]
    lfill = tint_toward(left.accent, theme.surface, 1 - _ALPHA)
    rfill = tint_toward(right.accent, theme.surface, 1 - _ALPHA)
    labels = [(-1, _labels(left, theme, lfill, 1 - _OFFSET)),
              (1, _labels(right, theme, rfill, 1 - _OFFSET))]
    end = len(spec.nodes)
    if spec.center:
        end -= 1
        blend = tint_toward(right.accent, lfill, 1 - _ALPHA)
        labels.append((0, _labels(spec.nodes[-1], theme, blend, _OFFSET)))
    columns = [[_callout(n, theme) for n in col] for col in
               (spec.nodes[1:spec.split_at], spec.nodes[spec.split_at + 1:end])]
    minimum = max(min(r for r, _ in options) for _, options in labels)
    target = min(frame.w * 0.17, frame.h * 0.46)
    for fraction in (1, 0.75, 0.5, 0.25, 0):
        radius = minimum + max(0, target - minimum) * fraction
        layout = _arrange(spec, columns, radius)
        if target <= minimum or (layout.bounds.w <= frame.w + 1e-6 and layout.bounds.h <= frame.h + 1e-6):
            break
    for direction, options in labels:
        item = next(item for required, item in options if required <= radius)
        box = centered(frame, item.width, item.height)
        layout.nodes[item.metrics.node.id] = Placement(item, box._replace(x=box.x + direction * radius))
    return layout


def verify(spec: Spec, layout: Venn) -> list[dict]:
    """Test both the far corner inside a circle and the nearest point outside its peer."""
    r = layout.radius
    cx, cy = spec.frame.x + spec.frame.w / 2, spec.frame.y + spec.frame.h / 2
    sides = (spec.nodes[0].id, spec.nodes[spec.split_at].id)
    issues = []
    for side, direction in zip(sides, (-1, 1)):
        x = cx + direction * _OFFSET * r
        for key, placed in layout.nodes.items():
            box = placed.box
            if key in (side, spec.center):
                dx = max(abs(box.x - x), abs(box.right - x))
                dy = max(abs(box.y - cy), abs(box.bottom - cy))
                if math.hypot(dx, dy) > r - _CLEARANCE + 1e-6:
                    issues.append({"node": key, "message": "label exceeds Venn arc"})
            else:
                dx = max(0, box.x - x, x - box.right)
                dy = max(0, box.y - cy, cy - box.bottom)
                if math.hypot(dx, dy) < r + _CLEARANCE - 1e-6:
                    issues.append({"node": key, "message": "label crosses Venn arc"})
    return issues


def render(group: ET.Element, spec: Spec, layout: Venn) -> None:
    """Paint the overlapping circles first so both labels and the lens stay editable."""
    from .items import paint_content

    theme, r = spec.theme, layout.radius
    cx, cy = spec.frame.x + spec.frame.w / 2, spec.frame.y + spec.frame.h / 2
    for index, sign in ((0, -1), (spec.split_at, 1)):
        color = spec.nodes[index].accent
        circle = medallion.disc(group, cx + sign * r * _OFFSET, cy, r, color)
        circle.attrib.update({"fill-opacity": fmt(_ALPHA), "stroke": color, "stroke-width": "2"})
    for i, node in enumerate(spec.nodes):
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{i + 1}")
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        placed = layout.nodes[node.id]
        if placed.item.seal:
            seal = placed.item.seal
            x, y = placed.content_origin()
            x, y = x + seal.x + seal.w / 2, y + seal.y + seal.h / 2
            sign = -1 if i < spec.split_at else 1
            # Hold the outer leaders horizontal even for a list taller than the circles.
            reach = math.sqrt(max((0.46 * r) ** 2, (r + 4) ** 2 - (y - cy) ** 2))
            tx = cx + sign * (r * _OFFSET + reach)
            _connector(part, f"{spec.id}--edge-{i + 1}", f"{node.id} leader", x, y, tx, y,
                       tint_toward(node.accent, theme.surface, 0.35), **{"stroke-width": "1.5"})
            if node.icon or node.badge:
                medallion.paint(part, node, theme, i + 1, x, y, seal.w, node.accent, contrast_text(node.accent))
            else:
                medallion.disc(part, x, y, seal.w / 2, node.accent)
        paint_content(part, placed, theme, title_color=readable(node.accent, theme.surface),
                      ensure_contrast=True)
