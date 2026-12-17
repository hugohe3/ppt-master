#!/usr/bin/env python3
"""
PPT Master - Winding Road

Join native road bars and semicircular Office bends on one measured centerline.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input winding.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from xml.etree import ElementTree as ET

from compact_svg_coordinates import COORDINATE_DECIMAL_PLACES, format_coordinate as fmt
from pptx_to_svg.emu_units import ANGLE_UNIT, PERCENT_UNIT
from pptx_to_svg.preset_authoring import render_preset_shape_fragment

from . import medallion
from .colors import contrast_text, readable
from .geometry import Layout, Placement, centered
from .measure import fit, measure
from .spec import Box, Spec, Theme


_ASPHALT = "#344459"
# Keep 1/8 pitch on the SVG coordinate grid. The centerline radius, road
# width, outer radius and inner radius are respectively 4, 2, 5 and 3 units.
_STEP = 8 * 10 ** -COORDINATE_DECIMAL_PLACES


@dataclass
class Road(Layout):
    strip: Box | None = None
    pitch: float = 0
    pin_size: float = 0
    pin_theme: Theme | None = None

    def stop(self, index: int) -> tuple[float, float]:
        inset = self.pitch * 5 / 8
        x = self.strip.right - inset if index % 2 else self.strip.x + inset
        return x, self.strip.y + inset + index * self.pitch


def solve(spec: Spec) -> Road:
    """Fit the pins into the inner bends and reserve a bank of text on each side."""
    theme, frame = spec.theme, spec.frame
    count = len(spec.nodes)
    gap = max(spec.gap, theme.body_size * 0.6)
    pin = replace(theme, title_size=theme.body_size)
    diameter = max(medallion.diameter(n, pin, i, 2 * theme.body_size)
                   for i, n in enumerate(spec.nodes, 1))
    metrics = [measure(replace(n, item_style="card", icon="", badge=n.badge if n.icon else "",
                               fill=theme.surface), theme) for n in spec.nodes]
    minimum = max(m.minimum for m in metrics)
    min_span = max(12 * theme.body_size, 2.5 * math.ceil((diameter + 12) / (0.75 * _STEP)) * _STEP)
    span = max(min_span, min(0.4 * frame.w, 27 * theme.body_size, frame.w - 2 * (minimum + gap)))
    # When tall captions require wider bends, try a fixed minimum-width bank.
    # This same split remains feasible on a retry at the reported dimensions.
    for width in (max(minimum, (frame.w - span) / 2 - gap), minimum):
        captions = [fit(m, theme, width) for m in metrics]
        height = max(c.height for c in captions)
        required = max((height + 2) / 2, (diameter + 12) / 0.75)
        needed = max(min_span, 2.5 * math.ceil(required / _STEP) * _STEP)
        if needed <= span or width == minimum:
            span = max(needed, min(span, frame.w - 2 * (width + gap)))
            break
    available = min(frame.h / (count + 0.25), (frame.h - height) / (count - 1), span / 2.5)
    pitch = max(math.ceil(required / _STEP), math.floor(available / _STEP)) * _STEP
    pin_size = min(pitch * 0.75 - 6, max(diameter + 6, 3.3 * theme.body_size))
    if all(medallion.diameter(n, theme, i, 0) <= pin_size - 6 for i, n in enumerate(spec.nodes, 1)):
        pin = theme
    road_h = pitch * (count + 0.25)
    area = centered(frame, span + 2 * (width + gap), max(road_h, (count - 1) * pitch + height))
    layout = Road(bounds=area, nodes={}, routes={}, strip=centered(area, span, road_h),
                  pitch=pitch, pin_size=pin_size, pin_theme=pin)
    for i, item in enumerate(captions):
        _, cy = layout.stop(i)
        x = area.right - width if i % 2 else area.x
        if not i % 2:
            for block in item.blocks:
                block.anchor = "end"
                block.x = item.safe.right
        layout.nodes[item.metrics.node.id] = Placement(item, Box(x, cy - item.height / 2, width, item.height))
    return layout


def verify(spec: Spec, layout: Road) -> list[dict]:
    """Check full pin diameter, inner bend clearance and caption banks."""
    from .verify import _contains, _overlap

    issues = []
    if not _contains(spec.frame, layout.strip):
        issues.append({"message": "winding road exceeds frame"})
    if layout.pin_size + 6 > layout.pitch * 0.75 + 1e-6:
        issues.append({"message": "pin exceeds inner bend"})
    for i, node in enumerate(spec.nodes, 1):
        if medallion.diameter(node, layout.pin_theme, i, 0) > layout.pin_size - 6 + 1e-6:
            issues.append({"node": node.id, "message": "badge exceeds road pin"})
        if _overlap(layout.strip, layout.nodes[node.id].box):
            issues.append({"node": node.id, "message": "caption crosses road"})
    return issues


def _road(group, spec, layout):
    pitch, strip = layout.pitch, layout.strip
    width, outer = pitch / 4, pitch * 5 / 8
    r = fmt(pitch / 2)
    inset = width / 3
    line = [f"M {fmt(strip.right - inset)} {fmt(strip.y + width / 2)}"]
    previous = strip.right
    count = len(spec.nodes)
    for i in range(count + 1):
        if i < count:
            x, y = layout.stop(i)
            start = 270 if i % 2 else 90
            # blockArc adj3 is the radial thickness divided by the diameter.
            arc = render_preset_shape_fragment(
                "blockArc", (x - outer, y - outer, 2 * outer, 2 * outer),
                element_id=f"{spec.id}--shape-{i + 1}",
                adjustments={"adj1": start * ANGLE_UNIT, "adj2": (360 - start) * ANGLE_UNIT,
                             "adj3": PERCENT_UNIT // 5},
                style={"fill": _ASPHALT, "stroke": "none"},
            )
            group.append(ET.fromstring(arc))
            line.append(f"H {fmt(x)} A {r} {r} 0 0 {i % 2} {fmt(x)} {fmt(y + pitch / 2)}")
        else:
            x = strip.x if i % 2 == 0 else strip.right
            line.append(f"H {fmt(x + (inset if i % 2 == 0 else -inset))}")
        # Overpaint just inside the tangencies to suppress antialiasing seams.
        left = max(strip.x, min(previous, x) - 0.75)
        right = min(strip.right, max(previous, x) + 0.75)
        ET.SubElement(group, "rect", x=fmt(left), y=fmt(strip.y + i * pitch),
                      width=fmt(right - left), height=fmt(width), fill=_ASPHALT)
        previous = x
    # A single editable stroke preserves the dash phase through every turn.
    ET.SubElement(group, "path", d=" ".join(line), stroke="#FFFFFF", fill="none",
                  **{"stroke-width": fmt(max(1, width * 0.12)), "stroke-dasharray": "8 8",
                     "stroke-linecap": "round"})


def render(group: ET.Element, spec: Spec, layout: Road) -> None:
    """Group each stop's editable pin, white ring and caption together."""
    from .items import _shadow, paint_content

    _road(group, spec, layout)
    theme = spec.theme
    for i, node in enumerate(spec.nodes):
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{i + 1}")
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        cx, cy = layout.stop(i)
        radius = layout.pin_size / 2
        _shadow(medallion.disc(part, cx, cy, radius, node.accent), spec)
        medallion.disc(part, cx, cy, radius - 1, "#FFFFFF")
        medallion.paint(part, node, layout.pin_theme, i + 1, cx, cy, layout.pin_size - 6,
                        node.accent, contrast_text(node.accent))
        paint_content(part, layout.nodes[node.id], theme, title_color=readable(node.accent, theme.surface),
                      ensure_contrast=True)
