#!/usr/bin/env python3
"""
PPT Master - Cross-Functional Swimlanes

Pack measured tasks by stage and lane, reserving empty gutters for native elbows.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input workflow.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import replace
from typing import Iterable

from .geometry import (
    ARROW_CLEARANCE,
    STROKE,
    Layout,
    Placement,
    Point,
    centered,
)
from .measure import Metrics, fit, measure
from .spec import (
    Box,
    Edge,
    Node,
    Spec,
)


_SPACING = 4 * STROKE


def _tracks(spec):
    """Give concurrent tasks in the same cell parallel tracks in input order."""
    stages = sorted(set(spec.depth.values()))
    rank = {value: index for index, value in enumerate(stages)}
    stage = {k: rank[d] for k, d in spec.depth.items()}
    counts, track = Counter(), {}
    tracks = {lane.id: [(lane.id, 0)] for lane in spec.lanes}
    for key in stage:
        lane = spec.lane_of[key]
        track[key] = (lane, counts[lane, stage[key]])
        counts[lane, stage[key]] += 1
        if counts[lane, stage[key]] > len(tracks[lane]):
            tracks[lane].append(track[key])
    return stage, tracks, track


def _rails(spec, stage, track):
    """Find a clear single turn, or reserve two rails for a lane-edge detour."""
    occupied = defaultdict(set)
    for key, i in stage.items():
        occupied[track[key]].add(i)
    rails = [[] for _ in range(max(stage.values()))]
    detours = defaultdict(list)
    departures = defaultdict(set)
    arrivals = []
    for a, b in spec.edges:
        first, last = stage[a], stage[b] - 1
        while first < last and first + 1 not in occupied[track[a]]:
            first += 1
        while last > first and last not in occupied[track[b]]:
            last -= 1
        if first < last:
            detours[track[a]].append((a, b))
            first, last = stage[a], stage[b] - 1
            rails[last].append((a, b))
        elif track[a] == track[b]:
            continue
        rails[first].append((a, b))
        # A stub occupies every stage gap between its port and its turn.
        # Opposing stubs can meet even when the turns use different rails.
        departures[track[a]].update(range(stage[a], first + 1))
        arrivals.append((b, range(last, stage[b])))
    opposing = {b for b, gaps in arrivals if not departures[track[b]].isdisjoint(gaps)}
    return rails, detours, opposing


def _widths(columns, available, headers, down, tracks):
    """Allocate from unbreakable minima toward each column's single-line width."""
    def sizes(field):
        result = {k: max((getattr(m, field) for m in group), default=0) for k, group in columns.items()}
        if down:
            for lane, keys in tracks.items():
                share = (getattr(headers[lane], field) + 2) / len(keys) - 2 * ARROW_CLEARANCE
                for k in keys:
                    result[k] = max(result[k], share)
        return result

    minimum, preferred = sizes("minimum"), sizes("preferred")
    free = max(0, available - sum(minimum.values()))
    need = sum(preferred.values()) - sum(minimum.values())
    if free >= need:
        return {k: size + (free - need) / len(columns) for k, size in preferred.items()}
    return {k: size + (preferred[k] - size) * free / need for k, size in minimum.items()}


def _entry(placed, down, offset):
    """Project an incoming port onto the receiving edge, including curved caps."""
    x, y = placed.port("top" if down else "left")
    style = placed.item.metrics.node.item_style
    if style in ("pill", "capsule"):
        radius = placed.box.h / 2
        shift = max(0, abs(offset) - (placed.box.w / 2 - radius)) if down else abs(offset)
        inset = radius - math.sqrt(radius ** 2 - shift ** 2)
        if down:
            y += inset
        else:
            x += inset
    elif not down and style == "chevron":
        x -= placed.item.metrics.notch * abs(offset) * 2 / placed.box.h
    return (x + offset, y) if down else (x, y + offset)


def _routes(spec, nodes, rails, gutters, opposing):
    down = spec.direction == "vertical"
    axis = 0 if down else 1
    parents, positions = defaultdict(list), defaultdict(list)
    for a, b in spec.edges:
        parents[b].append(a)

    def across(key):
        return nodes[key].port("top" if down else "left")[axis]

    # Send the longest fork around its siblings. At a merge the outermost
    # source takes the last rail, so its leg never bisects a nearer arrow.
    def rail_order(edge):
        a, b = edge
        span = abs(across(a) - across(b))
        return span if len(parents[b]) > 1 else -span

    for edges, center in rails:
        for i, edge in enumerate(sorted(edges, key=rail_order)):
            positions[edge].append(center + (i - (len(edges) - 1) / 2) * _SPACING)

    def point(u, v):
        return (u, v) if down else (v, u)

    # Keep the center port for an aligned direct handoff even on a merge.
    entries = {}
    for b, sources in parents.items():
        sources.sort(key=across)
        direct = next((a for a in sources if not positions[a, b]), None)
        count = len(sources)
        middle = count // 2 if direct else (count - 1) / 2
        if direct:
            if sources.index(direct) < middle:
                middle = (count - 1) // 2
            sources.remove(direct)
            sources.insert(middle, direct)
        elif b in opposing and count % 2:
            middle += 0.5
        for i, a in enumerate(sources):
            entries[a, b] = _entry(nodes[b], down, (i - middle) * ARROW_CLEARANCE)

    routes = {}
    for a, b in spec.edges:
        turns, end = positions[a, b], entries[a, b]
        lane = gutters.get((a, b), end[axis])
        start = nodes[a].exit_port(down, end, lane)
        if not turns:
            routes[a, b] = [point(end[axis], start[1 - axis]), end]
            continue
        route = [start, point(start[axis], turns[0])]
        if len(turns) == 2:
            route.extend((point(lane, turns[0]), point(lane, turns[1])))
        routes[a, b] = [*route, point(end[axis], turns[-1]), end]
    return routes


def port_issues(spec: Spec, layout: Layout, edge: Edge, route: list[Point]) -> Iterable[str]:
    """Check the emitted endpoints against the actual source and target surfaces."""
    a, b = edge
    down = spec.direction == "vertical"
    axis = 0 if down else 1
    end = route[-1]
    lane = route[2][axis] if len(route) == 6 else end[axis]
    if math.dist(route[0], layout.nodes[a].exit_port(down, end, lane)) > 1e-6:
        yield f"connector misses port of {a}"
    target = layout.nodes[b]
    offset = end[axis] - target.port("top" if down else "left")[axis]
    if abs(offset) >= target.box[axis + 2] / 2 or math.dist(end, _entry(target, down, offset)) > 1e-6:
        yield f"connector misses port of {b}"


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Measure columns first, then fit rows and place the lane header bands."""
    down = spec.direction == "vertical"
    stage, tracks, track = _tracks(spec)
    rails, detours, opposing = _rails(spec, stage, track)
    gaps = [max(spec.gap, 2 * ARROW_CLEARANCE + _SPACING * max(0, len(edges) - 1)) for edges in rails]
    padding = ARROW_CLEARANCE
    ranks = range(len(rails) + 1)
    slots = [k for keys in tracks.values() for k in keys]
    margins = {k: 2 * padding + _SPACING * max(0, len(detours[k]) - 1) for k in slots}
    headers = {
        lane.id: measure(Node(id=lane.id, title=lane.label, item_style="card", text_color=lane.text_color,
                              fill=lane.fill, accent=lane.accent), spec.theme)
        for lane in spec.lanes
    }
    columns = {k: [] for k in (slots if down else ranks)}
    incoming = Counter(b for a, b in spec.edges)
    for m in metrics:
        key = m.node.id
        if incoming[key] > 1 and (down or m.node.item_style in ("pill", "capsule")):
            ports = ARROW_CLEARANCE * (incoming[key] + 1) + 2 * m.notch
            m = replace(m, minimum=max(m.minimum, ports), preferred=max(m.preferred, ports))
        columns[(track if down else stage)[key]].append(m)
    if not down:
        columns["header"] = list(headers.values())
    space = sum(margins.values()) if down else sum(gaps) + 2 * padding
    widths = _widths(columns, spec.frame.w - space, headers, down, tracks)
    items = {m.node.id: fit(m, spec.theme, widths[k]) for k in columns if k != "header" for m in columns[k]}
    breadths = {k: widths[k] if down else 0 for k in slots}
    lengths = {i: 0 if down else widths[i] for i in ranks}
    heights = {}
    for key, item in items.items():
        if down:
            heights[key] = item.height
            lengths[stage[key]] = max(lengths[stage[key]], item.height)
        else:
            heights[key] = max(item.height, ARROW_CLEARANCE * (incoming[key] + 1))
            breadths[track[key]] = max(breadths[track[key]], heights[key])
    labels = {}
    for lane, keys in tracks.items():
        width = sum(breadths[k] + margins[k] for k in keys) - 2 if down else widths["header"]
        labels[lane] = fit(headers[lane], spec.theme, width, center=True)
        if not down:
            breadths[keys[0]] = max(breadths[keys[0]], labels[lane].height)
    head = max(label.height for label in labels.values()) if down else widths["header"]
    length = head + sum(lengths.values()) + sum(gaps) + 2 * padding
    breadth = sum(breadths.values()) + sum(margins.values())
    if down:
        padding_along = padding + max(0, spec.frame.h - length) / (2 * len(ranks))
        length = max(length, spec.frame.h)
        gaps = [g + 2 * (padding_along - padding) for g in gaps]
    else:
        padding_along = padding
        extra = max(0, spec.frame.h - breadth) / len(slots)
        breadths = {k: size + extra for k, size in breadths.items()}
        breadth = max(breadth, spec.frame.h)

    def box(u, v, w, h):
        return Box(u, v, w, h) if down else Box(v, u, h, w)

    area = centered(spec.frame, breadth, length) if down else centered(spec.frame, length, breadth)
    layout = Layout(bounds=area, nodes={}, routes={})
    u, v = (area.x, area.y) if down else (area.y, area.x)
    centers, gutters = {}, {}
    for lane in spec.lanes:
        start = u
        for k in tracks[lane.id]:
            centers[k] = u + padding + breadths[k] / 2
            u += margins[k] + breadths[k]
            for i, edge in enumerate(detours[k]):
                gutters[edge] = u - padding / 2 - i * _SPACING
        span = u - start
        header = box(start, v, span, head)
        layout.rects.extend([
            (box(start, v + head, span, length - head), lane.accent, 0.05),
            (header, lane.fill, 1),
            (box(start, v, span, min(4, head)), lane.accent, 1),
            (box(u - 1, v, 1, length), spec.theme.border, 1),
        ])
        label = labels[lane.id]
        layout.labels.append(Placement(label, centered(header, label.width, label.height)))

    cursor = v + head + padding_along
    positions, turns = {}, []
    for i in ranks:
        positions[i] = cursor + lengths[i] / 2
        cursor += lengths[i]
        if i < len(rails):
            turns.append((rails[i], cursor + gaps[i] / 2))
            cursor += gaps[i]
    for key, item in items.items():
        u, v = centers[track[key]], positions[stage[key]]
        x, y = (u, v) if down else (v, u)
        node = Box(x - item.width / 2, y - heights[key] / 2, item.width, heights[key])
        layout.nodes[key] = Placement(item, node)
    layout.routes = _routes(spec, layout.nodes, turns, gutters, opposing)
    return layout
