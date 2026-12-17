#!/usr/bin/env python3
"""
PPT Master - Diagram Geometry Checks

Reject incomplete, overlapping or out-of-frame layouts before serialization.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input diagram.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from collections import defaultdict
from itertools import combinations, product
from typing import NamedTuple

from compact_svg_coordinates import COORDINATE_DECIMAL_PLACES

from . import cycle, pyramid, swimlane
from .geometry import (
    ARROW,
    STROKE,
    Layout,
    projected_route,
)
from .spec import Box, Spec
from .variants import VARIANT_ENGINES


_EPS = 1e-6


def _contains(outer, inner):
    return (outer.x <= inner.x + _EPS and outer.y <= inner.y + _EPS
            and inner.right <= outer.right + _EPS and inner.bottom <= outer.bottom + _EPS)


def _overlap(a, b, margin=0):
    return (min(a.right, b.right) - max(a.x, b.x) > _EPS - margin
            and min(a.bottom, b.bottom) - max(a.y, b.y) > _EPS - margin)


def _item_issues(item):
    node = item.metrics.node
    expected = {k: getattr(node, k) for k in ("badge", "title", "body") if getattr(node, k)}
    if node.item_style in ("progress-card", "circular-progress"):
        expected["value_label"] = node.value_label
    if item.seal and not node.icon:
        expected.pop("badge", None)
    if len(item.blocks) != len(expected) or (not item.seal and bool(node.icon) != bool(item.icon)):
        yield "missing or extra content"
    envelopes = [item.icon] if item.icon else []
    for block in item.blocks:
        source = expected.get(block.role, "")
        if "".join(source.split()) != "".join("".join(block.lines).split()):
            yield f"changed {block.role} content"
        box = block.envelope()
        if block.role == "value_label" and node.item_style == "circular-progress":
            ring = item.indicator
            dx = abs(box.x + box.w / 2 - ring.x - ring.w / 2)
            dy = abs(box.y + box.h / 2 - ring.y - ring.h / 2)
            if math.hypot(dx + box.w / 2, dy + box.h / 2) > ring.w * 0.4:
                yield "progress label crosses ring"
        else:
            envelopes.append(box)
    if item.indicator:
        envelopes.append(item.indicator)
    if any(not _contains(item.safe, box) for box in envelopes):
        yield "content outside padded box"
    if item.seal:
        bounds = item.seal_bounds()
        if not _contains(Box(0, 0, item.width, item.height), bounds):
            yield "medallion outside node"
        envelopes.append(bounds)
    if any(_overlap(a, b) for a, b in combinations(envelopes, 2)):
        yield "overlapping content"


def _bounds(points, pad_x=0, pad_y=0):
    xs, ys = zip(*points)
    return Box(min(xs) - pad_x, min(ys) - pad_y,
               max(xs) - min(xs) + 2 * pad_x, max(ys) - min(ys) + 2 * pad_y)


def _route_issues(spec, layout, edge, route, entries):
    if spec.kind == "cycle":
        yield from cycle.route_issues(spec, layout, edge, route)
        return
    if spec.connector in ("none", "interlock"):
        return
    if len(route) < (4 if spec.kind == "hierarchy" else 2):
        yield "missing connector"
        return
    a, b = edge
    if spec.kind == "hierarchy":
        down = spec.direction == "top-down"
        lane = route[2][0 if down else 1]
        if route[0] != layout.nodes[a].exit_port(down, route[-1], lane):
            yield f"connector misses port of {a}"
        if route[-1] not in entries[b]:
            yield f"connector misses port of {b}"
    elif spec.kind == "swimlane":
        yield from swimlane.port_issues(spec, layout, edge, route)
    elif spec.kind == "sequence":
        for key, point in ((a, route[0]), (b, route[-1])):
            if not any(point == layout.nodes[key].port(side) for side in ("left", "right", "top", "bottom")):
                yield f"connector misses port of {key}"
    yield from _path_issues(spec, layout, edge, route)


def _path_issues(spec, layout, edge, route):
    pieces = []
    for start, end in zip(route, route[1:]):
        if start == end:
            continue
        if start[0] != end[0] and start[1] != end[1]:
            yield "non-orthogonal segment"
        vertical = start[0] == end[0]
        pieces.append(_bounds((start, end), STROKE / 2 if vertical else 0, 0 if vertical else STROKE / 2))
    if spec.connector in ("arrow", "elbow-arrow"):
        if math.dist(route[-2], route[-1]) <= ARROW:
            yield "insufficient arrow clearance"
        (sx, sy), (x, y) = route[-2:]
        if x == sx:
            base = (x, y - math.copysign(ARROW, y - sy))
            pieces.append(_bounds((base, (x, y)), pad_x=ARROW / 2))
        else:
            base = (x - math.copysign(ARROW, x - sx), y)
            pieces.append(_bounds((base, (x, y)), pad_y=ARROW / 2))
    if any(not _contains(spec.frame, piece) for piece in pieces):
        yield "connector outside frame"
    for key, other in layout.nodes.items():
        if (spec.kind == "quadrant" or key not in edge) and any(_overlap(other.box, piece) for piece in pieces):
            yield f"connector crosses node {key}"
    if any(_overlap(label.box, piece) for label in layout.labels for piece in pieces):
        yield "connector crosses label"


class _Segment(NamedTuple):
    axis: int
    position: float
    low: float
    high: float
    first: bool
    last: bool


def _segments(route):
    # Two native guides at a common junction can differ by a fraction of
    # a slide coordinate unit. Compare their visible spans at SVG precision.
    route = [tuple(round(v, COORDINATE_DECIMAL_PLACES) for v in point) for point in route]
    for i, (start, end) in enumerate(zip(route, route[1:])):
        if start == end:
            continue
        axis = 0 if start[0] == end[0] else 1
        low, high = sorted((start[1 - axis], end[1 - axis]))
        yield _Segment(axis, start[axis], low, high, i == 0, i == len(route) - 2)


def _conflicts(spec, routes, parents):
    """Compare whole orthogonal paths, allowing intentional forks and collectors."""
    paths = {edge: list(_segments(route)) for edge, route in routes.items()}
    for (first, left), (second, right) in combinations(paths.items(), 2):
        a, b = first
        c, d = second
        for s, t in product(left, right):
            if s.axis != t.axis or s.position != t.position or min(s.high, t.high) <= max(s.low, t.low):
                continue
            if (s.first and t.first and a == c) or (s.last and t.last and b == d):
                continue
            # Hierarchy buses deliberately join every parent to every target
            # with that same parent set. Only transverse rails share that bus.
            if spec.kind == "hierarchy" and s.axis == int(spec.direction == "top-down"):
                if a == c or parents[b] == parents[d]:
                    continue
            yield {"edges": [first, second], "message": "Overlapping connector segments. Reorder nodes."}
            break


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Check each complete directed route, including its native line end."""
    issues = []
    if set(layout.nodes) != {n.id for n in spec.nodes}:
        issues.append({"message": "layout node set differs from input"})
    if set(layout.routes) != set(spec.edges):
        issues.append({"message": "layout edge set differs from input"})
    if issues:
        return issues
    if not _contains(spec.frame, layout.bounds):
        issues.append({"message": "layout exceeds frame"})
    for box, _, _ in layout.rects:
        if not _contains(spec.frame, box):
            issues.append({"message": "lane backdrop exceeds frame"})
    for placed in [*layout.nodes.values(), *layout.labels]:
        item, box = placed.item, placed.box
        key = item.metrics.node.id
        if not _contains(spec.frame, box):
            issues.append({"node": key, "message": "outside frame"})
        width, height = item.width, item.height
        if spec.kind == "wordcloud" and key in layout.rotated:
            width, height = height, width
        if box.w < width - _EPS or box.h < height - _EPS:
            issues.append({"node": key, "message": "measured size exceeds node"})
        for message in _item_issues(item):
            issues.append({"node": key, "message": message})
    for index, label in enumerate(layout.labels):
        others = [*layout.nodes.values(), *layout.labels[:index]]
        if any(_overlap(label.box, other.box) for other in others):
            issues.append({"label": label.item.metrics.node.id, "message": "overlapping label"})
    for a, b in combinations(layout.nodes, 2):
        first, second = layout.nodes[a], layout.nodes[b]
        if spec.connector == "interlock" and (a, b) in layout.routes:
            # The bounding rectangles can intersect only in the matching V cut.
            notch = second.item.metrics.notch if second.item.metrics.node.item_style == "chevron" else 0
            if (first.box.y == second.box.y and first.box.h == second.box.h
                    and second.box.x + notch - first.box.right >= max(1, spec.gap) - _EPS):
                continue
        if _overlap(first.box, second.box, margin=1):
            issues.append({"nodes": [a, b], "message": "insufficient node clearance"})
    engine = VARIANT_ENGINES.get(spec.variant or spec.kind)
    if engine:
        return issues + engine.verify(spec, layout)
    if spec.variant in ("zigzag-diamonds", "winding-road"):
        from . import winding_road, zigzag

        engine = zigzag if spec.variant == "zigzag-diamonds" else winding_road
        return issues + engine.verify(spec, layout)
    if spec.variant in ("opposing-arrows", "venn"):
        from . import compare

        return issues + compare.verify(spec, layout)
    if spec.variant in ("segmented-ring", "quarter-circular"):
        from .circular import verify_circular

        issues.extend(verify_circular(spec, layout))
    elif spec.variant in ("roadmap", "ascending-steps"):
        from .milestones import verify_milestones

        issues.extend(verify_milestones(spec, layout))
    elif spec.kind == "pyramid":
        issues.extend(pyramid.verify_tiers(spec, layout))
        return issues
    entries, parents = {}, defaultdict(set)
    if spec.kind == "hierarchy":
        for a, b in spec.edges:
            parents[b].add(a)
        for key, sources in parents.items():
            entries[key] = layout.nodes[key].entry_ports(spec.direction == "top-down", len(sources))
    for edge, route in layout.routes.items():
        for message in _route_issues(spec, layout, edge, route, entries):
            issues.append({"edge": edge, "message": message})
    if spec.kind in ("hierarchy", "swimlane", "sequence") and spec.connector not in ("none", "interlock"):
        issues.extend(_conflicts(spec, layout.routes, parents))
        if issues:
            return issues
        native = {}
        for edge, route in layout.routes.items():
            try:
                native[edge] = projected_route(route)
            except ValueError as exc:
                issues.append({"edge": edge, "message": str(exc)})
                continue
            for message in _path_issues(spec, layout, edge, native[edge]):
                issues.append({"edge": edge, "message": f"DrawingML {message}"})
        issues.extend(_conflicts(spec, native, parents))
    return issues
