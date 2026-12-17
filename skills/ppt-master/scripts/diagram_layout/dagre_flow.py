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
from collections import defaultdict
from dataclasses import replace
from itertools import combinations
from xml.etree import ElementTree as ET

from pptx_to_svg.preset_authoring import render_preset_shape_fragment

from . import relation_labels
from .geometry import (
    ARROW_CLEARANCE,
    Layout,
    Placement,
    centered,
    projected_route,
)
from .measure import Metrics, fit
from .spec import Box, Spec


_PITCH = 10


def _layers(spec):
    """Alternate stable barycenter sweeps using normalized positions across ranks."""
    levels = [[] for _ in range(max(spec.depth.values()) + 1)]
    for key, depth in spec.depth.items():
        levels[depth].append(key)
    parents, children = defaultdict(list), defaultdict(list)
    for a, b in spec.edges:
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


def _items(spec, metrics, levels, gaps, margin, down):
    """Balance measured widths, keeping the center half of a decision gate clear."""
    sizes = {}
    for m in metrics:
        if m.node.id in spec.diamonds:
            # A centered rectangle of half the width and half the height is inscribed.
            m = replace(m, minimum=2 * (m.minimum - m.left - m.right + 8),
                        preferred=2 * (m.preferred - m.left - m.right + 8))
        sizes[m.node.id] = m
    widths = {}
    if down:
        for level in levels:
            available = spec.frame.w - 2 * margin - (len(level) - 1) * max(8, spec.gap)
            cap = min(available / len(level), 14 * spec.theme.body_size)
            for k in level:
                target = max(8 * spec.theme.body_size, sizes[k].preferred)
                widths[k] = max(sizes[k].minimum, min(cap, target))
    else:
        available = spec.frame.w - sum(gaps)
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
    """Intersect a parallel stub with a sloping decision gate or rounded pill."""
    x, y, w, h = placed.box
    along, across = (h, w) if down else (w, h)
    inset = 0
    if diamond:
        inset = abs(offset) * along / across
    elif placed.item.metrics.node.item_style in ("pill", "capsule"):
        r = min(w, h) / 2
        d = max(0, abs(offset) - (across / 2 - r))
        inset = r - math.sqrt(max(0, r * r - d * d))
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
            for i, edge in enumerate(fan):
                offset = (i - (len(fan) - 1) / 2) * step
                if index:
                    # A stub entering a rank must not share a line with a different
                    # departure. A bypass also needs nonzero transverse extent.
                    near = departures[spec.depth[key] - 1]
                    avoid = [v for other, v in near if other != edge]
                    if edge in lanes:
                        avoid.append(ports[edge, 0][1])
                    shift = min(4, step / 3)
                    for delta in (0, shift, -shift):
                        if all(abs(centers[key] + offset + delta - v) >= shift - 1e-6 for v in avoid):
                            offset += delta
                            break
                else:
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
    items = _items(spec, metrics, levels, gaps, margin, down)
    along = {k: item.height if down else item.width for k, item in items.items()}
    across = {k: item.width if down else item.height for k, item in items.items()}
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
            layout.nodes[k] = Placement(item, Box(x, y, item.width, item.height))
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
    levels = _layers(spec)
    rails, bypass = _tracks(spec, levels)
    labels = relation_labels.measure_labels(spec)
    layout = _arrange(spec, metrics, levels, rails, bypass, {})
    if not relation_labels.place(layout, labels):
        layout = _arrange(spec, metrics, levels, rails, bypass, labels)
        relation_labels.place(layout, labels)
    return layout


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Check obstacle clearance and collinearity after Office guide rounding."""
    from .verify import _path_issues, _segments

    routes = {edge: projected_route(route) for edge, route in layout.routes.items()}
    issues = relation_labels.verify(spec, replace(layout, routes=routes))
    obstacles = replace(layout, labels=[])
    paths = {}
    for edge, path in routes.items():
        paths[edge] = list(_segments(path))
        for msg in _path_issues(spec, obstacles, edge, path):
            issues.append({"edge": edge, "message": msg})
    for (a, first), (b, second) in combinations(paths.items(), 2):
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
        shape = render_preset_shape_fragment(
            "diamond", tuple(placed.box), element_id=f"{spec.id}--shape-{index}",
            style={"fill": node.fill, "stroke": node.accent, "stroke-width": "2"},
            filter_id=f"{spec.id}--shadow" if spec.theme.shadow else None,
        )
        gate.append(ET.fromstring(shape))
        paint_content(gate, placed, spec.theme, ensure_contrast=True)
