#!/usr/bin/env python3
"""
PPT Master - Segmented Circle Layout

Fit one native arc frame between two measured columns of editorial callouts.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input cycle.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from pptx_to_svg.emu_units import ANGLE_UNIT, PERCENT_UNIT
from pptx_to_svg.preset_authoring import render_preset_shape_fragment
from svg_to_pptx.drawingml.utils import font_px_to_hpt

from . import medallion
from .colors import readable, tint_toward
from .geometry import Layout, Placement, centered
from .measure import Metrics, fit, measure
from .spec import Box, Spec


_RING_THICKNESS = round(PERCENT_UNIT / 6)


@dataclass
class CircularLayout(Layout):
    radius: float = 0


def _angles(spec):
    """Start above the right column. Odd rings keep one step at three o'clock."""
    if spec.kind == "quadrant":
        return (225, 315, 135, 45)  # TL, TR, BL, BR
    count = len(spec.nodes) - int(spec.center is not None)
    start = -90 + (90 if count % 2 and spec.label_mode != "inside" else 180) / count
    return tuple(start + i * 360 / count for i in range(count))


def _place_column(layout, column, left, gap, quadrant, cards):
    """Keep polar order and reserve space for every remaining wrapped label."""
    frame, r = layout.bounds, layout.radius
    cy = frame.y + frame.h / 2
    latest = frame.bottom - sum(item.height + gap for _, item in column) + gap
    top = frame.y
    for dy, item in sorted(column, key=lambda pair: pair[0]):
        if quadrant:
            offset = max(r * 0.54, (gap + item.height) / 2)
            dy = math.copysign(offset, dy)
        y = max(top, min(latest, cy + dy - item.height / 2))
        x = frame.x if left else frame.right - item.width
        box = Box(x, y, item.width, item.height)
        if left and not quadrant and not cards:
            for block in item.blocks:
                block.anchor = "end"
                block.x = item.safe.right
        layout.nodes[item.metrics.node.id] = Placement(item, box)
        top = box.bottom + gap
        latest += item.height + gap


def _arrange(spec, frame, radius, metrics, angles):
    quadrant = spec.kind == "quadrant"
    cards = spec.variant == "circle-arrows"
    # Borderless labels already have vertical breathing room in the measured box.
    gap = max(spec.gap, spec.theme.body_size) if quadrant or cards else max(2, spec.gap - 1.4 * spec.theme.body_size)
    gutter = radius * 0.1 + max(spec.gap, spec.theme.body_size)
    width = max(frame.w / 2 - radius - gutter, max(m.minimum for m in metrics))
    columns = ([], [])
    for m, angle in zip(metrics, angles):
        theta = math.radians(angle)
        column = columns[int(math.cos(theta) > 0)]
        column.append((radius * 0.84 * math.sin(theta), fit(m, spec.theme, width)))
    if quadrant:
        # A short description keeps the same header baseline as its opposite panel.
        row_height = max(item.height for col in columns for _, item in col)
        for col in columns:
            for _, item in col:
                item.height = row_height
        height = 2 * row_height + gap
    else:
        height = max(sum(i.height + gap for _, i in col) - gap for col in columns)
    bounds = centered(frame, 2 * (width + radius + gutter), max(frame.h, height, 2.14 * radius))
    layout = CircularLayout(bounds, {}, {}, radius=radius)
    for i, column in enumerate(columns):
        _place_column(layout, column, i == 0, gap, quadrant, cards)
    return layout


def _disc_ratio(spec):
    return 0.48 if spec.kind == "quadrant" else 0.34


def solve(spec: Spec, frame: Box, *, cards: list[Metrics] | None = None) -> CircularLayout:
    """Trade arc radius for more text width, down to the badge and hub limits."""
    angles = _angles(spec)
    if spec.label_mode == "inside":
        from .sectors import solve_inside

        return solve_inside(spec, angles)
    theme = spec.theme
    peers = spec.nodes[:len(angles)]
    if cards is not None:
        metrics = cards[:len(peers)]
        minimum = max(80, theme.body_size * 6)
    else:
        labels = [replace(n, item_style="minimal-line", fill="none", icon="", badge=n.badge if n.icon else "")
                  for n in peers]
        metrics = [measure(n, theme) for n in labels]
        minimum = max(medallion.diameter(n, theme, i, 2 * theme.body_size)
                      for i, n in enumerate(peers, 1)) / _disc_ratio(spec)
    if spec.center is not None:
        display = theme
        if cards is not None:
            display = replace(theme, title_size=round(theme.title_size * 1.32, 2))
            font_px_to_hpt(display.title_size)
        hub = measure(replace(spec.nodes[-1], item_style="minimal-line", fill="none"), display)
        width = max(hub.minimum, min(hub.preferred, 9 * display.title_size))
        core = fit(hub, display, width, center=True)
        minimum = max(minimum, math.hypot(core.width, core.height) / 1.04)
    target = min(frame.w * 0.21, frame.h * 0.46)
    # The last candidate is independent of the frame, including on an exact-size retry.
    for fraction in (1, 0.75, 0.5, 0.25, 0):
        radius = minimum + max(0, target - minimum) * fraction
        layout = _arrange(spec, frame, radius, metrics, angles)
        if target <= minimum or (layout.bounds.w <= frame.w + 1e-6 and layout.bounds.h <= frame.h + 1e-6):
            break
    if spec.center is not None:
        layout.nodes[spec.center] = Placement(core, centered(frame, core.width, core.height))
    return layout


def verify_circular(spec: Spec, layout: CircularLayout) -> list[dict]:
    """Check the space consumed by the shapes beyond the measured text boxes."""
    issues = []
    if spec.label_mode == "inside":
        from .sectors import verify_inside

        return verify_inside(spec, layout, _angles(spec))
    r = layout.radius
    cx, cy = spec.frame.x + spec.frame.w / 2, spec.frame.y + spec.frame.h / 2
    if 2.14 * r > min(spec.frame.w, spec.frame.h) + 1e-6:
        issues.append({"message": "circle and badges exceed frame"})
    for i, (node, angle) in enumerate(zip(spec.nodes, _angles(spec)), 1):
        box = layout.nodes[node.id].box
        distance = box.x - cx if math.cos(math.radians(angle)) > 0 else cx - box.right
        if distance < 1.07 * r:
            issues.append({"node": node.id, "message": "callout crosses circle"})
        if (spec.variant != "circle-arrows"
                and medallion.diameter(node, spec.theme, i, 0) > r * _disc_ratio(spec) + 1e-6):
            issues.append({"node": node.id, "message": "badge exceeds disc"})
    if spec.center is not None:
        box = layout.nodes[spec.center].box
        dx = max(abs(box.x - cx), abs(box.right - cx))
        dy = max(abs(box.y - cy), abs(box.bottom - cy))
        if math.hypot(dx, dy) > 0.52 * r + 1e-6:
            issues.append({"node": spec.center, "message": "hub exceeds inner disc"})
    return issues


def _arc(group, spec, box, angle, count, index, node, *, thickness=_RING_THICKNESS, gap=4):
    # Office measures thickness against the diameter. Keep a nonzero inner
    # radius for the quadrant's central seam, and a 2:3 inner radius for rings.
    quadrant = spec.kind == "quadrant"
    half = 45 if quadrant else 180 / count - gap / 2
    guides = {"adj1": round((angle - half) % 360 * ANGLE_UNIT),
              "adj2": round((angle + half) % 360 * ANGLE_UNIT),
              "adj3": 48000 if quadrant else thickness}
    style = {"fill": node.accent, "stroke": "none"}
    if quadrant:
        style.update({"stroke": spec.theme.surface, "stroke-width": fmt(box.w * 0.017)})
    fragment = render_preset_shape_fragment(
        "blockArc", tuple(box), element_id=f"{spec.id}--shape-{index}",
        adjustments=guides, style=style,
        filter_id=f"{spec.id}--shadow" if spec.label_mode == "inside" and spec.theme.shadow else None,
    )
    group.append(ET.fromstring(fragment))


def _rule(group, spec, box, radius, node):
    """Connect the inner edge of the column to a dot just outside the arc."""
    quadrant = spec.kind == "quadrant"
    cx, cy = spec.frame.x + spec.frame.w / 2, spec.frame.y + spec.frame.h / 2
    left = box.x < cx
    y = box.y + box.h / 2
    if quadrant:
        y = box.y + 0.25 * spec.theme.body_size if y < cy else box.bottom - 0.25 * spec.theme.body_size
    reach = math.sqrt(max((radius * 0.5) ** 2, (radius * 1.09) ** 2 - (y - cy) ** 2))
    dot = cx - reach if left else cx + reach
    x = box.right if left else box.x
    if quadrant:
        x = box.x + spec.theme.body_size if left else box.right - spec.theme.body_size
    thickness = 2 if quadrant else 1.5
    ET.SubElement(group, "rect", x=fmt(min(x, dot)), y=fmt(y - thickness / 2),
                  width=fmt(abs(dot - x)), height=fmt(thickness),
                  fill=tint_toward(node.accent, spec.theme.surface, 0.3))
    medallion.disc(group, dot, y, spec.theme.body_size * 0.22, node.accent)


def render(group: ET.Element, spec: Spec, layout: CircularLayout) -> None:
    """Use the same center and radius for all guides, discs and annotations."""
    from .items import _connectors, paint_content

    r, theme = layout.radius, spec.theme
    quadrant = spec.kind == "quadrant"
    box = centered(spec.frame, 2 * r, 2 * r)
    cx, cy = box.x + r, box.y + r
    angles = _angles(spec)
    if spec.label_mode == "inside":
        from .sectors import render_inside

        return render_inside(group, spec, layout, angles)
    for i, (node, angle) in enumerate(zip(spec.nodes, angles), 1):
        _arc(group, spec, box, angle, len(angles), i, node)
    _connectors(group, spec, layout)
    for label in layout.labels:
        paint_content(group, label, theme)
    for i, node in enumerate(spec.nodes, 1):
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{i}")
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        placed = layout.nodes[node.id]
        if node.id == spec.center:
            medallion.disc(part, cx, cy, r * 0.57, tint_toward(node.accent, theme.surface, 0.82))
            medallion.disc(part, cx, cy, r * 0.54, theme.surface)
            paint_content(part, placed, theme)
            continue
        # A quarter-disc's centroid lies 4R/(3π) from each axis.
        distance = r * (4 * math.sqrt(2) / (3 * math.pi) if quadrant else 1 - _RING_THICKNESS / PERCENT_UNIT)
        theta = math.radians(angles[i - 1])
        x, y = cx + distance * math.cos(theta), cy + distance * math.sin(theta)
        size = r * _disc_ratio(spec)
        fill = "#FFFFFF" if quadrant else theme.surface
        if not quadrant:
            medallion.disc(part, x, y, size / 2 + 0.04 * r, theme.surface)
        rim = tint_toward(node.accent, fill, 0.35) if quadrant else node.accent
        medallion.disc(part, x, y, size / 2 + 0.017 * r, rim)
        ink = readable(node.accent, fill)
        medallion.paint(part, node, theme, i, x, y, size, fill, ink)
        _rule(part, spec, placed.box, r, node)
        paint_content(part, placed, theme, title_color=readable(node.accent, theme.surface))
