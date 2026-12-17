#!/usr/bin/env python3
"""
PPT Master - Native Solid Steps

Position upright badges on the measured faces of DrawingML cans and cubes.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input steps.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from pptx_to_svg.emu_units import PERCENT_UNIT
from pptx_to_svg.preset_authoring import render_preset_shape_fragment
from svg_to_pptx.drawingml.utils import font_px_to_hpt

from . import step_badges
from .colors import readable, tint_toward
from .geometry import (
    Layout,
    Placement,
    centered,
    projected_route,
    segment_crosses_box,
)
from .measure import Metrics, fit, measure
from .milestones import _gradient
from .spec import CARD_STYLES, Box, Spec


@dataclass
class Solid:
    box: Box
    adj: int

    def face(self, cube: bool) -> Box:
        """Evaluate cube x4/y1 or can y2 from the quantized Office guide."""
        x, y, w, h = self.box
        depth = min(w, h) * self.adj / PERCENT_UNIT
        if cube:
            return Box(x, y + depth, w - depth, h - depth)
        return Box(x, y, w, min(h / 2, depth))


@dataclass
class Steps(Layout):
    solids: list[Solid] = field(default_factory=list)


def _badges(spec, cube, pucks):
    theme = spec.theme
    size = round(theme.title_size * (1.55 if cube else 1.1 if pucks else 1), 2)
    font_px_to_hpt(size)
    scale = replace(theme, title_size=size, body_size=theme.body_size * (1.4 if cube else 1))
    badges = []
    for i, node in enumerate(spec.nodes, 1):
        color = readable(node.accent, "#FFFFFF")
        face, ink = (color, "#FFFFFF") if cube or pucks else ("#FFFFFF", color)
        title = "" if node.icon else node.badge or f"{i:02d}"
        badge = replace(node, item_style="card", title=title, body="", badge="",
                        fill=face, text_color=ink, accent=ink)
        m = measure(badge, scale)
        width = m.preferred - m.left - m.right + 2
        item = fit(replace(m, left=1, right=1), scale, width, center=True, padding=0)
        if title.isdecimal():
            # Digits have no descenders. Center their ink at a 0.34 em baseline
            # and retain the full checker descent inside the inscribed rectangle.
            block = item.blocks[0]
            offset = size * 0.09
            extra = max(0, offset - (item.height - block.envelope().h) / 2)
            item.height += 2 * extra
            item.safe = item.safe._replace(h=item.height)
            block.baseline += offset + extra
        badges.append(item)
    return badges


def _diagonal(a, b):
    """Clip a centerline against the vertical wall or the curved end of each puck."""
    x, y, w, h = a
    dx, dy = b.x - x, b.y - y
    # With adj=50000 the two end ellipses have radii w/2 and h/4.
    # On a cap, (t*dx/rx)^2 + (t*abs(dy)/ry - 1)^2 = 1.
    u, v = dx / (w / 2), abs(dy) / (h / 4)
    inset = 1 / u if u >= v else 2 * v / (u * u + v * v)
    return [(x + w / 2 + t * dx, y + h / 2 + t * dy) for t in (inset, 1 - inset)]


def solve(spec: Spec, metrics: list[Metrics]) -> Steps:
    """Solve the common column pitch before fitting captions and solid heights."""
    cube = spec.variant == "ascending-stairs-3d"
    pucks = spec.variant == "zigzag-pucks-3d"
    n, frame, body = len(metrics), spec.frame, spec.theme.body_size
    gap = max(2, spec.gap)
    captions = step_badges.captions(spec, metrics)
    badges = _badges(spec, cube, pucks)
    bw, bh = max(b.width for b in badges), max(b.height for b in badges)
    minimum = max(m.minimum for m in captions)
    # The next step starts at the front face's right edge. Keep this overhang
    # independent of frame height so retrying at min_required preserves the wrap.
    depth = 2.4 * body if cube else 0
    minimum = max(minimum, bw + body if cube else max(1.65 * bw, 2.75 * bh))
    pitch = max(minimum + gap, (frame.w - depth) / n)
    width = pitch - gap
    items = [fit(m, spec.theme, width, center=True, padding=0) for m in captions]
    cap = max(item.height for item in items)
    if cube:
        w = pitch + depth
        front = frame.h - cap - depth - n * body
        h = depth + max(bh + body, min(5.6 * body, frame.h * 0.20, front))
        rise = max(body, min(0.75 * h, (frame.h - cap - body - h) / (n - 1)))
        height = cap + body + h + (n - 1) * rise
    else:
        w = max(1.65 * bw, 2.75 * bh, min(10 * body, width * (0.76 if pucks else 0.56)))
        # Inscribe the widest and tallest badge together inside the inset top oval.
        depth = max((0.28 if pucks else 0.34) * w, bh / math.sqrt(0.85 ** 2 - (bw / w) ** 2))
        if pucks:
            h = 2 * depth
            bank = max(cap, h)
            rise = max(bank + body, min(0.85 * pitch, frame.h - bank))
            height = bank + rise
        else:
            h = max(2 * depth, 0.37 * (frame.h - cap - body))
            rise = max(body, (frame.h - cap - body - h) / (n - 1))
            height = cap + body + h + (n - 1) * rise
    area = centered(frame, n * pitch + (w - pitch if cube else 0), height)
    layout = Steps(bounds=area, nodes={}, routes={})
    for i, (item, badge) in enumerate(zip(items, badges)):
        x = area.x + i * pitch
        if cube:
            y = area.y + (n - 1 - i) * rise
            box = Box(x, y + cap + body, w, h)
        elif pucks:
            y = area.y + (bank - cap) / 2 + (1 - i % 2) * rise
            box = Box(x + (pitch - w) / 2, area.y + (bank - h) / 2 + i % 2 * rise, w, h)
        else:
            y = area.bottom - cap
            box = Box(x + (pitch - w) / 2, y - body - h - i * rise, w, h + i * rise)
        item.height = cap
        layout.nodes[item.metrics.node.id] = Placement(item, Box(x + gap / 2, y, width, cap))
        solid = Solid(box, round(PERCENT_UNIT * depth / min(box.w, box.h)))
        layout.solids.append(solid)
        layout.labels.append(Placement(badge, centered(solid.face(cube), badge.width, badge.height)))
    for edge, a, b in zip(spec.edges, layout.solids, layout.solids[1:]):
        layout.routes[edge] = _diagonal(a.box, b.box)
    return layout


def verify(spec: Spec, layout: Steps) -> list[dict]:
    """Check the complete badge rectangle, exposed captions and projected diagonals."""
    from .verify import _contains, _overlap

    issues = []
    cube = spec.variant == "ascending-stairs-3d"
    for node, solid, badge in zip(spec.nodes, layout.solids, layout.labels):
        face = solid.face(cube)
        if not _contains(spec.frame, solid.box):
            issues.append({"node": node.id, "message": "solid exceeds frame"})
        center = centered(face, badge.box.w, badge.box.h)
        if not _contains(face, badge.box) or badge.box != center or (
                not cube and math.hypot(badge.box.w / face.w, badge.box.h / face.h) > 0.9):
            issues.append({"node": node.id, "message": "badge exceeds the native face"})
        if any(_overlap(solid.box, p.box) for p in layout.nodes.values()):
            issues.append({"node": node.id, "message": "solid crosses caption"})
    for edge, route in layout.routes.items():
        native = projected_route(route)
        if any(segment_crosses_box(native, p.box, 2) for p in layout.nodes.values()):
            issues.append({"edge": edge, "message": "diagonal crosses caption"})
    return issues


def render(group: ET.Element, spec: Spec, layout: Steps) -> None:
    """Keep the cap, index and caption editable as siblings of the native solid."""
    from .items import _item, paint_content

    cube = spec.variant == "ascending-stairs-3d"
    for i, (node, solid, badge) in enumerate(zip(spec.nodes, layout.solids, layout.labels), 1):
        card = node.item_style in CARD_STYLES
        index = i + len(spec.nodes) if card else i
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{index}")
        if node.alt and not card:
            part.set("data-pptx-alt", node.alt)
        label = badge.item.metrics.node
        color = label.fill
        if not cube:
            base = node.accent
            if spec.variant == "zigzag-pucks-3d":
                base = tint_toward(base, label.fill, 0.24)
            shades = [base, tint_toward(base, "#FFFFFF", 0.28), base, tint_toward(base, "#000000", 0.23)]
            color = _gradient(part, f"{spec.id}--shape-{index + len(spec.nodes)}", shades, False)
        fragment = render_preset_shape_fragment(
            "cube" if cube else "can", tuple(solid.box), element_id=f"{spec.id}--shape-{index}",
            adjustments={"adj": solid.adj}, style={"fill": color, "stroke": "none"},
            filter_id=f"{spec.id}--shadow" if spec.theme.shadow else None,
        )
        part.append(ET.fromstring(fragment))
        if not cube:
            # The preset lightens the top. Give the badge a known contrast surface.
            x, y, w, h = solid.face(False)
            ET.SubElement(part, "ellipse", cx=fmt(x + w / 2), cy=fmt(y + h / 2),
                          rx=fmt(w * 0.46), ry=fmt(h * 0.46), fill=label.fill)
        paint_content(part, badge, spec.theme, ensure_contrast=True)
        caption = layout.nodes[node.id]
        if card:
            _item(group, caption, i, spec)
        else:
            paint_content(part, caption, spec.theme, ensure_contrast=True, title_color=node.accent)
