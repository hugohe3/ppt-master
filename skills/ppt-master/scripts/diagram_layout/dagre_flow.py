#!/usr/bin/env python3
"""
PPT Master - Directed Flow Graphs

Reduce crossings with barycenter sweeps and route each edge on private native rails.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input dagre-flow.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import combinations
from xml.etree import ElementTree as ET

from pptx_to_svg.preset_authoring import render_preset_shape_fragment

from . import relation_labels
from .geometry import (
    ARROW,
    ARROW_CLEARANCE,
    STROKE,
    Layout,
    Placement,
    arrow_bounds,
    centered,
    projected_route,
)
from .measure import Metrics, fit
from .spec import Box, Spec


_PITCH = 10
_NUDGE = 4


def _diamond_bounds(box, pad=0.02):
    """Expand each vertex by the half-stroke divided by its half-angle sine."""
    diagonal = math.hypot(box.w, box.h)
    # Allow for independent rounding of SVG origin and dimensions.
    dx = STROKE / 2 * diagonal / box.h + pad
    dy = STROKE / 2 * diagonal / box.w + pad
    return centered(box, box.w + 2 * dx, box.h + 2 * dy)


def ordered_layers(depths: dict[str, int], edges: list[tuple[str, str]]) -> list[list[str]]:
    """Alternate stable barycenter sweeps using normalized positions across ranks."""
    levels = [[] for _ in range(max(depths.values()) + 1)]
    for key, depth in depths.items():
        levels[depth].append(key)
    parents, children = defaultdict(list), defaultdict(list)
    for a, b in edges:
        parents[b].append(a)
        children[a].append(b)
    positions = {k: (i + 0.5) / len(level) for level in levels for i, k in enumerate(level)}
    for _ in range(3):
        for sweep, links in ((levels[1:], parents), (reversed(levels[:-1]), children)):
            for level in sweep:
                def barycenter(key):
                    peers = links[key] or [key]
                    return sum(positions[p] for p in peers) / len(peers)

                level.sort(key=barycenter)
                positions.update((k, (i + 0.5) / len(level)) for i, k in enumerate(level))
    return levels


def _tracks(spec, levels):
    """Give each rank crossing a separate rail and each skip edge an outside lane."""
    rails = [[] for _ in levels[:-1]]
    bypass = {}
    for edge in spec.edges:
        a, b = edge
        first, last = spec.depth[a], spec.depth[b] - 1
        rails[first].append(edge)
        if first != last:
            rails[last].append(edge)
            bypass[edge] = len(bypass)
    return rails, bypass


def _outside_lanes(bypass, labels, down):
    """Reserve the full cross-axis label height or width on a skip lane."""
    cursors = [1, 1]
    offsets = {}
    for edge, index in bypass.items():
        width = _PITCH
        if edge in labels:
            item = labels[edge]
            width += item.width if down else item.height
        offsets[edge] = cursors[index % 2] + width / 2
        cursors[index % 2] += width
    return offsets, max(cursors) + 5 if bypass else 0


def _rail_sizes(edges, labels):
    """Branches on opposite sides can share label space in a single gutter."""
    shared = [edge for edge in edges if edge in labels]
    space = max((labels[e] for e in shared), default=0)
    widths = dict.fromkeys(edges, _PITCH)
    if len(shared) == 1:
        space += 12
        widths[shared[0]] += space
    return widths, space + (len(edges) - 1) * _PITCH


def _items(spec, metrics, levels, gaps, margin, down, faces):
    """Balance measured widths, keeping the center half of a decision gate clear."""
    sizes = {}
    for m in metrics:
        if m.node.id in spec.diamonds:
            # A centered rectangle of half the width and half the height is inscribed.
            m = replace(m, minimum=2 * (m.minimum - m.left - m.right + 8),
                        preferred=2 * (m.preferred - m.left - m.right + 8))
        if down and m.node.id in faces:
            width = faces[m.node.id]
            if m.node.item_style in ("badge-card", "ribbon-step"):
                width += m.diameter + math.ceil(spec.theme.body_size * 0.8)
            m = replace(m, minimum=max(m.minimum, width), preferred=max(m.preferred, width))
        sizes[m.node.id] = m
    widths = {}
    if down:
        for level in levels:
            available = spec.frame.w - 2 * margin - (len(level) - 1) * max(8, spec.gap)
            # Height >= 0.65 * width limits each horizontal miter to < 2 px.
            available -= 4 * len(spec.diamonds.intersection(level))
            cap = min(available / len(level), 14 * spec.theme.body_size)
            for k in level:
                target = max(8 * spec.theme.body_size, sizes[k].preferred)
                widths[k] = max(sizes[k].minimum, min(cap, target))
    else:
        available = spec.frame.w - sum(gaps) - 4 * sum(not spec.diamonds.isdisjoint(level) for level in levels)
        limits = [max(sizes[k].minimum for k in level) for level in levels]
        preferred = [max(8 * spec.theme.body_size, *(sizes[k].preferred for k in level)) for level in levels]
        # Raise the cap monotonically so intrinsically wide labels retain their space.
        lo, hi = 0, max(preferred)
        while hi - lo > 0.1:
            cap = (lo + hi) / 2
            if sum(max(a, min(b, cap)) for a, b in zip(limits, preferred)) <= available:
                lo = cap
            else:
                hi = cap
        for level, low, high in zip(levels, limits, preferred):
            widths.update(dict.fromkeys(level, max(low, min(high, lo))))
    result = {}
    for key, m in sizes.items():
        width = widths[key]
        if key in spec.diamonds:
            m = replace(m, left=width / 4 + 4, right=width / 4 + 4)
            item = fit(m, spec.theme, width, center=True, padding=4)
            item.height = max(2 * item.height, 0.65 * width)
            shift = (item.height - item.safe.h) / 2 - item.safe.y
            item.safe = item.safe._replace(y=item.safe.y + shift)
            if item.icon:
                item.icon = item.icon._replace(y=item.icon.y + shift)
            for block in item.blocks:
                block.baseline += shift
        else:
            item = fit(m, spec.theme, width, center=True)
        result[key] = item
    return result


def _port(placed, down, source, offset, diamond):
    """Return a visible port in rank and transverse coordinates."""
    if not diamond:
        entry, exit_side = ("top", "bottom") if down else ("left", "right")
        x, y = placed.port(exit_side if source else entry, offset)
        return (y, x) if down else (x, y)
    x, y, w, h = _diamond_bounds(placed.box, pad=0)
    along, across = (h, w) if down else (w, h)
    inset = abs(offset) * along / across
    u = (y if down else x) + (along - inset if source else inset)
    v = (x if down else y) + across / 2 + offset
    return u, v


def _ports(spec, layout, lanes, down):
    """Keep all legs on disjoint tracks, including fan-in and fan-out stubs."""
    centers = {k: p.box.x + p.box.w / 2 if down else p.box.y + p.box.h / 2
               for k, p in layout.nodes.items()}
    ports = {}
    departures = defaultdict(list)
    for index in (0, 1):
        fans = defaultdict(list)
        for edge in spec.edges:
            fans[edge[index]].append(edge)
        for key, fan in fans.items():
            fan.sort(key=lambda edge: lanes.get(edge, centers[edge[1 - index]]))
            node = layout.nodes[key]
            across = node.box.w if down else node.box.h
            step = min(ARROW_CLEARANCE + 2, (across - 4) / len(fan))
            offsets = [(i - (len(fan) - 1) / 2) * step for i in range(len(fan))]
            if index:
                # Shift the whole fan to avoid departures and degenerate bypass
                # guides. Moving tips independently can collapse their spacing.
                near = departures[spec.depth[key] - 1]
                avoid = [v - centers[key] - offset for edge, offset in zip(fan, offsets)
                         for other, v in near if other != edge]
                avoid.extend(ports[e, 0][1] - centers[key] - d for e, d in zip(fan, offsets) if e in lanes)
                shift = min(_NUDGE, step / 3)
                for delta in (0, shift, -shift):
                    if all(abs(delta - v) >= shift - 1e-6 for v in avoid):
                        offsets = [d + delta for d in offsets]
                        break
            for edge, offset in zip(fan, offsets):
                if not index:
                    departures[spec.depth[key]].append((edge, centers[key] + offset))
                ports[edge, index] = _port(node, down, index == 0, offset, key in spec.diamonds)
    return ports


def _routes(spec, layout, rails, lanes, gutters, down):
    """Assign each edge one complete two-, four- or six-point preset path."""
    ports = _ports(spec, layout, lanes, down)
    tracks = {}
    for rank, widths in enumerate(rails):
        # Longer upward branches leave early. Downward branches leave in reverse order.
        def order(edge):
            start, end = ports[edge, 0][1], ports[edge, 1][1]
            if edge in lanes:
                if spec.depth[edge[0]] == rank:
                    end = lanes[edge]
                else:
                    start = lanes[edge]
            return (start + end) * (1 if end <= start else -1)

        cursor = gutters[rank] - sum(widths.values()) / 2
        for edge in sorted(widths, key=order):
            tracks[rank, edge] = cursor + widths[edge] / 2
            cursor += widths[edge]

    for edge in spec.edges:
        first = tracks[spec.depth[edge[0]], edge]
        last = tracks[spec.depth[edge[1]] - 1, edge]
        start, end = ports[edge, 0], ports[edge, 1]
        path = [start]
        if edge in lanes:
            path.extend(((first, start[1]), (first, lanes[edge]), (last, lanes[edge]), (last, end[1])))
        elif abs(start[1] - end[1]) > 1e-6:
            path.extend(((first, start[1]), (first, end[1])))
        path.append(end)
        layout.routes[edge] = [(v, u) for u, v in path] if down else path


def _arrange(spec, metrics, levels, rails, bypass, labels):
    down = spec.direction == "top-down"
    offsets, margin = _outside_lanes(bypass, labels, down)
    direct = {e: (item.height if down else item.width) for e, item in labels.items() if e not in bypass}
    widths, gaps = [], []
    for i, edges in enumerate(rails):
        tracks, span = _rail_sizes(edges, direct)
        widths.append(tracks)
        straight = len(edges) == len(levels[i]) == len(levels[i + 1]) == 1
        clearance = ARROW_CLEARANCE + 2 if straight else 2 * ARROW_CLEARANCE
        gaps.append(clearance + span)
    incoming = Counter(b for a, b in spec.edges)
    faces = {k: count * ARROW_CLEARANCE + 2 * _NUDGE for k, count in incoming.items()}
    items = _items(spec, metrics, levels, gaps, margin, down, faces)
    heights = {k: item.height if down else max(item.height, faces.get(k, 0)) for k, item in items.items()}
    along, across = {}, {}
    for k, item in items.items():
        box = Box(0, 0, item.width, heights[k])
        if k in spec.diamonds:
            box = _diamond_bounds(box)
        along[k], across[k] = (box.h, box.w) if down else (box.w, box.h)
    lengths = [max(along[k] for k in level) for level in levels]
    length, breadth = (spec.frame.h, spec.frame.w) if down else (spec.frame.w, spec.frame.h)
    length = max(length, sum(lengths) + sum(gaps))
    extra = (length - sum(lengths) - sum(gaps)) / len(gaps)
    span = max(sum(across[k] for k in level) + (len(level) - 1) * max(8, spec.gap) for level in levels)
    breadth = max(breadth, span + 2 * margin)
    area = centered(spec.frame, breadth, length) if down else centered(spec.frame, length, breadth)
    layout = Layout(area, {}, {})
    u, v = (area.y, area.x) if down else (area.x, area.y)
    gutters = []
    for rank, level in enumerate(levels):
        free = breadth - 2 * margin - sum(across[k] for k in level)
        spacing = max(min(free / max(1, len(level) - 0.5), 12 * spec.theme.body_size), max(8, spec.gap))
        cursor = v + margin + (free - (len(level) - 1) * spacing) / 2
        for k in level:
            pos = u + (lengths[rank] - along[k]) / 2
            x, y = (cursor, pos) if down else (pos, cursor)
            item = items[k]
            outer = Box(x, y, across[k], along[k]) if down else Box(x, y, along[k], across[k])
            layout.nodes[k] = Placement(item, centered(outer, item.width, heights[k]))
            cursor += across[k] + spacing
        u += lengths[rank]
        if rank < len(gaps):
            gutters.append(u + (gaps[rank] + extra) / 2)
            u += gaps[rank] + extra
    lanes = {}
    for edge, index in bypass.items():
        inset = offsets[edge]
        lanes[edge] = v + (breadth - inset if index % 2 else inset)
    _routes(spec, layout, widths, lanes, gutters, down)
    return layout


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Size the layered graph and its collision-checked edge pills."""
    levels = ordered_layers(spec.depth, spec.edges)
    rails, bypass = _tracks(spec, levels)
    labels = relation_labels.measure_labels(spec)
    layout = _arrange(spec, metrics, levels, rails, bypass, {})
    if not relation_labels.place(layout, labels):
        layout = _arrange(spec, metrics, levels, rails, bypass, labels)
        if not relation_labels.place(layout, labels):
            layout.labels.clear()
    return layout


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Check obstacle clearance and collinearity after Office guide rounding."""
    from .verify import _contains, _overlap, _path_issues, _segments

    routes = {edge: projected_route(route) for edge, route in layout.routes.items()}
    issues = relation_labels.verify(spec, replace(layout, routes=routes))
    obstacles = replace(layout, labels=[])
    for key in spec.diamonds:
        if not _contains(spec.frame, _diamond_bounds(layout.nodes[key].box)):
            issues.append({"node": key, "message": "Decision gate stroke exceeds frame"})
    heads = {edge: arrow_bounds(path) for edge, path in routes.items()}
    paths = {}
    for edge, path in routes.items():
        paths[edge] = list(_segments(path))
        for msg in _path_issues(spec, obstacles, edge, path):
            issues.append({"edge": edge, "message": msg})
    for (a, first), (b, second) in combinations(paths.items(), 2):
        if _overlap(heads[a], heads[b], margin=ARROW_CLEARANCE - ARROW - 0.02):
            issues.append({"edges": [a, b], "message": "Overlapping flow arrowheads. Increase the spacing."})
        if any(s.axis == t.axis and abs(s.position - t.position) < 1
               and min(s.high, t.high) > max(s.low, t.low) + 0.01 for s in first for t in second):
            issues.append({"edges": [a, b], "message": "Overlapping flow rails. Increase the spacing."})
    return issues


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Emit one editable diamond for each decision and native cards elsewhere."""
    from .items import _item, paint_content

    relation_labels.render(group, spec, layout)
    for index, node in enumerate(spec.nodes, 1):
        placed = layout.nodes[node.id]
        if node.id not in spec.diamonds:
            _item(group, placed, index, spec)
            continue
        gate = ET.SubElement(group, "g", id=f"{spec.id}--node-{index}")
        if node.alt:
            gate.set("data-pptx-alt", node.alt)
        # Preserve the acute tips of tall, tightly wrapped decision gates.
        w, h = placed.box.w, placed.box.h
        limit = math.ceil(math.hypot(w, h) / min(w, h)) + 1
        shape = render_preset_shape_fragment(
            "diamond", tuple(placed.box), element_id=f"{spec.id}--shape-{index}",
            style={"fill": node.fill, "stroke": node.accent, "stroke-width": str(STROKE),
                   "stroke-linejoin": "miter", "stroke-miterlimit": str(limit)},
            filter_id=f"{spec.id}--shadow" if spec.theme.shadow else None,
        )
        gate.append(ET.fromstring(shape))
        paint_content(gate, placed, spec.theme, ensure_contrast=True)
