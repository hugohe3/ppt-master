#!/usr/bin/env python3
"""
PPT Master - Hierarchy Layout

Lay out measured subtrees and shared outcomes on orthogonal collection buses.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input diagram.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from collections import defaultdict
from graphlib import CycleError, TopologicalSorter

from .colors import contrast_text, surface
from .geometry import (
    ARROW_CLEARANCE,
    STROKE,
    Layout,
    LayoutError,
    Placement,
    centered,
)
from .measure import Metrics, fit
from .spec import (
    RICH_STYLES,
    STYLES,
    Box,
    Spec,
    _choice,
    _color,
)


def branch_styles(spec: Spec, items: list[dict], levels: list[str]) -> list[dict]:
    """Assign primaries in input order and propagate the first incoming branch at a merge."""
    parents = defaultdict(list)
    for source, target in spec.edges:
        parents[target].append(source)
    nodes = {item["id"]: dict(item) for item in items}
    mindmap = spec.variant == "mindmap"
    if mindmap and spec.direction != "left-right":
        raise ValueError("mindmap requires left-right direction")
    if mindmap and (not 1 <= max(spec.depth.values()) <= 2
                    or list(spec.depth.values()).count(0) != 1 or any(len(p) != 1 for p in parents.values())):
        raise ValueError("mindmap requires one root, main branches and optional leaves with one parent each")
    branch = 0
    for key in sorted(nodes, key=spec.depth.get):
        depth = spec.depth[key]
        node = nodes[key]
        node.setdefault("item_style", levels[min(depth, len(levels) - 1)])
        if not spec.theme.palette and not mindmap:
            continue
        if not depth:
            color = spec.theme.accent
        elif any(spec.depth[parent] == 0 for parent in parents[key]):
            color = spec.theme.primary(branch)
            branch += 1
        else:
            color = nodes[parents[key][0]]["accent"]
        node.setdefault("accent", color)
        if mindmap:
            accent = _color(node["accent"], f"{key}.accent")
            if not depth:
                _choice(node["item_style"], STYLES, f"{key}.item_style")
                node["item_style"] = "pill"
            if depth <= 1 and node["item_style"] in ("card", "pill"):
                fill = _color(node.setdefault("fill", accent), f"{key}.fill")
                node.setdefault("text_color", contrast_text(fill))
            elif depth == 2 and node["item_style"] == "card":
                node.setdefault("fill", surface(accent, spec.theme.surface))
    return list(nodes.values())


def _ranks(spec):
    """Give edges spanning multiple levels their own empty pass-through lanes."""
    levels = [[] for _ in range(max(spec.depth.values()) + 1)]
    for key, rank in spec.depth.items():
        levels[rank].append(key)
    parents = defaultdict(list)
    chains = {}
    for a, b in spec.edges:
        chain = [a]
        for depth in range(spec.depth[a] + 1, spec.depth[b]):
            lane = (a, b, depth)
            levels[depth].append(lane)
            chain.append(lane)
        chain.append(b)
        chains[a, b] = chain
        for source, target in zip(chain, chain[1:]):
            parents[target].append(source)

    # Count each subtree once. A sole collection node starts a new centered tier.
    children = defaultdict(list)
    roots = [levels[0]]
    for level in levels[1:]:
        for key in level:
            incoming = parents[key]
            if len(level) == 1 and len(incoming) > 1:
                roots.append(level)
            else:
                children[incoming[len(incoming) // 2]].append(key)
    return levels, children, roots, chains, parents


def _subtrees(levels, children, roots, sizes, gap):
    """Reserve spans bottom up, then center each child row in its parent's span."""
    spans = {}

    def extent(row):
        return sum(spans[key] for key in row) + gap * max(0, len(row) - 1)

    for level in reversed(levels):
        for key in level:
            spans[key] = max(sizes.get(key, STROKE), extent(children[key]))
    breadth = max(extent(row) for row in roots)
    centers = {}

    def arrange(row, center):
        start = center - extent(row) / 2
        for key in row:
            centers[key] = start + spans[key] / 2
            start += spans[key] + gap

    for row in roots:
        arrange(row, breadth / 2)
    for level in levels:
        for key in level:
            arrange(children[key], centers[key])
    return breadth, centers


def _tracks(level, parents, centers):
    """Share a bus only for targets reached from exactly the same source set."""
    groups = defaultdict(list)
    for key in level:
        groups[frozenset(parents[key])].append(key)
    before = {sources: set() for sources in groups}
    intervals = {}
    for sources, targets in groups.items():
        ends = [centers[key] for key in (*sources, *targets)]
        low, high = min(ends), max(ends)
        intervals[sources] = (low, high)
        for other, sinks in groups.items():
            if other == sources:
                continue
            # Branches must leave before a collector joins them. Keep unrelated
            # input and output stubs on their own side of every crossing bus.
            if other < sources or any(low <= centers[k] <= high for k in other - sources):
                before[sources].add(other)
            if any(low <= centers[k] <= high for k in sinks):
                before[other].add(sources)

    slots, occupied = {}, []
    dependencies = {s: [p for p in groups if p in before[s]] for s in groups}
    try:
        order = tuple(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        # A pass-through lane is (source, target, depth), never a public node ID.
        conflicts = set(exc.args[1])
        targets = [key for key in level if frozenset(parents[key]) in conflicts]
        nodes = list(dict.fromkeys(key if isinstance(key, str) else key[1] for key in targets))
        raise LayoutError(f"Cannot separate crossing buses for {nodes}. Reorder sibling nodes.", nodes=nodes) from exc
    for sources in order:
        slot = max((slots[p] + 1 for p in before[sources]), default=0)
        low, high = intervals[sources]
        while slot < len(occupied) and any(low <= b and a <= high for a, b in occupied[slot]):
            slot += 1
        if slot == len(occupied):
            occupied.append([])
        occupied[slot].append((low, high))
        slots[sources] = slot
    return {k: slots[p] for p, targets in groups.items() for k in targets}, len(occupied)


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Solve in depth and breadth coordinates, transposing only at page placement."""
    levels, children, roots, chains, parents = _ranks(spec)
    down = spec.direction == "top-down"
    gap = max(spec.gap, 1)
    level_gap = max(spec.level_gap, 2 * ARROW_CLEARANCE if spec.connector == "elbow-arrow" else 2)
    spacing = 4 * STROKE
    # Non-identical source sets can need separate tracks in a shared gap.
    # Reserve that space before sizing columns so extending the frame is a stable retry.
    gaps = []
    for level in levels[1:]:
        groups = {frozenset(parents[key]) for key in level}
        allowance = spacing * (len(groups) - 1) if any(len(g) > 1 for g in groups) else 0
        gaps.append(max(level_gap, 2 * ARROW_CLEARANCE + allowance) if allowance else level_gap)

    def level_sizes(sizes):
        return [max(sizes.get(k, 0) for k in level) for level in levels]

    def widths(cap):
        return {m.node.id: max(m.minimum, min(m.preferred, cap)) for m in metrics}

    def required_width(cap):
        sizes = widths(cap)
        if down:
            return _subtrees(levels, children, roots, sizes, gap)[0]
        return sum(level_sizes(sizes)) + sum(gaps)

    # Width consumption is monotone even where wrapping changes the other axis.
    lo, hi = 0, max(m.preferred for m in metrics)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if required_width(mid) <= spec.frame.w + 1e-8:
            lo = mid
        else:
            hi = mid - 1
    sizes = widths(lo)
    if not down:
        # Align the leading discs and text along one vertical per rich level.
        columns = level_sizes(sizes)
        for m in metrics:
            if m.node.item_style in RICH_STYLES:
                sizes[m.node.id] = columns[spec.depth[m.node.id]]
    items = {m.node.id: fit(m, spec.theme, sizes[m.node.id]) for m in metrics}
    heights = {key: item.height for key, item in items.items()}
    breadth, centers = _subtrees(levels, children, roots, sizes if down else heights, gap)
    lengths = level_sizes(heights if down else sizes)
    tracks = [_tracks(level, parents, centers) for level in levels[1:]]
    length = sum(lengths) + sum(gaps)
    area = centered(spec.frame, breadth, length) if down else centered(spec.frame, length, breadth)

    def point(across, along):
        return (across, along) if down else (along, across)

    centers = {key: value + (area.x if down else area.y) for key, value in centers.items()}

    nodes, buses = {}, {}
    cursor = area.y if down else area.x
    for rank, (level, length) in enumerate(zip(levels, lengths)):
        for key in level:
            if key in items:
                item = items[key]
                x, y = point(centers[key], cursor + length / 2)
                box = Box(x - item.width / 2, y - item.height / 2, item.width, item.height)
                nodes[key] = Placement(item, box)
        cursor += length
        if rank < len(tracks):
            slots, count = tracks[rank]
            first = cursor + (gaps[rank] - spacing * (count - 1)) / 2
            buses.update({key: first + spacing * slot for key, slot in slots.items()})
            cursor += gaps[rank]

    # Order ports by the actual incoming lanes, independent of JSON edge order.
    entries = {}
    for key, node in nodes.items():
        sources = sorted(parents[key], key=centers.get)
        entries[key] = dict(zip(sources, node.entry_ports(down, len(sources))))

    routes = {}
    axis = 0 if down else 1
    for (a, b), chain in chains.items():
        end = entries[b][chain[-2]]
        # Intermediate ranks reserve a continuous empty lane for this edge.
        lane = centers[chain[1]] if len(chain) > 2 else end[axis]
        start = nodes[a].exit_port(down, end, lane)
        first, last = buses[chain[1]], buses[b]
        route = [start, point(start[axis], first)]
        if len(chain) > 2:
            route.extend((point(lane, first), point(lane, last)))
        routes[a, b] = [*route, point(end[axis], last), end]
    return Layout(bounds=area, nodes=nodes, routes=routes)
