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
from collections import Counter
from itertools import combinations

from . import cycle, pyramid, swimlane
from .geometry import ARROW, STROKE, Layout
from .spec import Box, Spec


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
    if len(item.blocks) != len(expected) or bool(node.icon) != bool(item.icon):
        yield "missing or extra content"
    envelopes = [item.icon] if item.icon else []
    for block in item.blocks:
        source = expected.get(block.role, "")
        if "".join(source.split()) != "".join("".join(block.lines).split()):
            yield f"changed {block.role} content"
        envelopes.append(block.envelope())
    if any(not _contains(item.safe, box) for box in envelopes):
        yield "content outside padded box"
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
        if box.w < item.width - _EPS or box.h < item.height - _EPS:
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
    if spec.kind == "pyramid":
        issues.extend(pyramid.verify_tiers(spec, layout))
        return issues
    entries = {}
    if spec.kind == "hierarchy":
        for key, count in Counter(b for a, b in spec.edges).items():
            entries[key] = layout.nodes[key].entry_ports(spec.direction == "top-down", count)
    for edge, route in layout.routes.items():
        for message in _route_issues(spec, layout, edge, route, entries):
            issues.append({"edge": edge, "message": message})
    return issues
