#!/usr/bin/env python3
"""
PPT Master - Two-Sided Mind Map

Place independent branch stacks on both sides of a centered root.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input mindmap.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import replace
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from svg_to_pptx.drawingml.utils import font_px_to_hpt

from .compare import _mirror
from .geometry import (
    ARROW_CLEARANCE,
    Layout,
    Placement,
    centered,
    projected_route,
)
from .measure import Metrics, fit, measure
from .spec import Box, Spec


def _split(branches):
    """Count pinned branches first, then fill the shorter side in source order."""
    counts = Counter(n.side for n in branches if n.side)
    sides = {"left": [], "right": []}
    for node in branches:
        side = node.side
        if not side:
            side = min(sides, key=counts.__getitem__)
            counts[side] += 1
        sides[side].append(node.id)
    return sides


def _widths(spec, levels, gap):
    """Keep the root centered by reserving both flanks, even for pinned trees."""
    pad = spec.theme.body_size
    root, main, leaves = levels
    outer = leaves or main
    depth = 2 if leaves else 1
    remaining = spec.frame.w - 2 * depth * gap
    flank_min = max(m.minimum for m in outer)
    main_min = max(m.minimum for m in main) if leaves else 0
    root_cap = min(remaining / (2 * depth + 1), remaining - 2 * (main_min + flank_min))
    root_w = max(root[0].minimum, min(root_cap, max(9 * pad, root[0].preferred)))
    flank = (remaining - root_w) / 2
    if leaves:
        preferred = max(9 * pad, max(m.preferred for m in main))
        main_w = max(main_min, min(preferred, flank * 0.48, flank - flank_min))
    else:
        main_w = 0
    outer_w = max(flank_min, min(19 * pad, flank - main_w))
    return [root_w, main_w, outer_w] if leaves else [root_w, outer_w]


def _face_right(item):
    """Mirror the header and text anchors of a left-side item."""
    if item.metrics.node.item_style in ("badge-card", "capsule", "ribbon-step"):
        _mirror(item)
    elif not item.seal and not item.metrics.notch:
        if item.icon:
            item.icon = item.icon._replace(x=item.width - item.icon.right)
        if item.indicator:
            item.indicator = item.indicator._replace(x=item.width - item.indicator.right)
        for block in item.blocks:
            block.x = item.width - block.x
            block.anchor = {"start": "end", "end": "start", "middle": "middle"}[block.anchor]


def _stack(keys, heights, gap, room, cap):
    """Return vertical centers relative to the middle of a subtree."""
    if not keys:
        return 0, {}
    height = sum(heights[k] for k in keys) + gap * (len(keys) - 1)
    if len(keys) > 1:
        extra = max(0, min(cap, (room - height) / (len(keys) - 1)))
        gap += extra
        height += extra * (len(keys) - 1)
    y, centers = -height / 2, {}
    for key in keys:
        centers[key] = y + heights[key] / 2
        y += heights[key] + gap
    return height, centers


def _route(layout, source, target, side, ratio):
    """Fan the colored branches out from separate ports on the root capsule."""
    a, b = layout.nodes[source], layout.nodes[target]
    sx, sy = a.port(side)
    tx, ty = b.port("right" if side == "left" else "left")
    if b.item.metrics.node.item_style in ("badge-card", "ribbon-step"):
        # Stop on the white rim, which sits inside the measured card bounds.
        x, y = b.content_origin()
        rim = b.item.seal_bounds()
        tx = x + (rim.right if side == "left" else rim.x)
        ty = y + rim.y + rim.h / 2
    rail = sx + (tx - sx) * (0.65 - 0.3 * abs(ratio) if ratio else 0.5)
    if ratio:
        radius = min(a.box.w, a.box.h) / 2
        offset = min(radius * 0.55, abs(ty - sy) * 0.8) * ratio
        inset = radius - math.sqrt(radius ** 2 - offset ** 2)
        sx += inset if side == "left" else -inset
        sy += offset
    layout.routes[source, target] = [(sx, sy), (rail, sy), (rail, ty), (tx, ty)]


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Center each main branch on its own measured stack of leaves."""
    theme = spec.theme
    display = replace(theme, title_size=round(theme.title_size * 1.2, 2))
    font_px_to_hpt(display.title_size)
    gap = max(spec.gap, 2)
    gutter = max(spec.level_gap, 3 * ARROW_CLEARANCE if spec.connector == "elbow-arrow" else 12)
    levels = [[], [], []]
    children = defaultdict(list)
    for parent, child in spec.edges:
        children[parent].append(child)
    for m in metrics:
        rank = spec.depth[m.node.id]
        levels[rank].append(m if rank else measure(m.node, display))
    sides = _split([m.node for m in levels[1]])
    widths = _widths(spec, levels, gutter)
    root = levels[0][0].node.id
    items = {m.node.id: fit(m, theme, widths[rank], center=False)
             for rank in (1, 2) for m in levels[rank]}
    items[root] = fit(levels[0][0], display, widths[0], padding=theme.body_size * 1.2)
    heights = {key: item.height for key, item in items.items()}
    spans, offsets = {}, {}
    for m in levels[1]:
        key = m.node.id
        span, offsets[key] = _stack(children[key], heights, gap / 2, 0, 0)
        spans[key] = max(span, heights[key])
    stacks = {side: _stack(keys, spans, gap, spec.frame.h, 5 * theme.body_size)
              for side, keys in sides.items()}
    height = max(heights[root], *(h for h, _ in stacks.values()))
    width = widths[0] + 2 * sum(w + gutter for w in widths[1:])
    bounds = centered(spec.frame, width, height)
    hub = centered(bounds, widths[0], heights[root])
    layout = Layout(bounds, {root: Placement(items[root], hub)}, {})
    for side, (_, centers) in stacks.items():
        left = side == "left"
        sign = -1 if left else 1
        x = hub.x if left else hub.right
        extent = max(map(abs, centers.values()), default=0)
        for key, dy in centers.items():
            cy = bounds.y + height / 2 + dy
            cursor = x + sign * gutter
            for node, offset in [(key, 0), *offsets[key].items()]:
                item = items[node]
                if left:
                    _face_right(item)
                start = cursor if node == key else cursor + sign * (widths[1] + gutter)
                box = Box(start - (item.width if left else 0), cy + offset - item.height / 2,
                          item.width, item.height)
                layout.nodes[node] = Placement(item, box)
                _route(layout, root if node == key else key, node, side,
                       dy / extent if node == key and extent else 0)
    return layout


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Check both the authored elbows and the rails projected into Office units."""
    from .verify import _path_issues

    issues = []
    for edge, route in layout.routes.items():
        for points in (route, projected_route(route)):
            for message in _path_issues(spec, layout, edge, points):
                issues.append({"edge": edge, "message": message})
    return issues


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Keep the root capsule and its foreground together as one editable group."""
    from .items import (
        _item,
        _rect_attrs,
        _shadow,
        paint_content,
    )

    for index, node in enumerate(spec.nodes, 1):
        placed = layout.nodes[node.id]
        if spec.depth[node.id]:
            _item(group, placed, index, spec)
            continue
        hub = ET.SubElement(group, "g", id=f"{spec.id}--node-{index}")
        if node.alt:
            hub.set("data-pptx-alt", node.alt)
        pill = ET.SubElement(hub, "rect", _rect_attrs(placed.box), rx=fmt(placed.box.h / 2), fill=node.fill)
        _shadow(pill, spec)
        paint_content(hub, placed, spec.theme, ensure_contrast=True)
