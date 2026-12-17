#!/usr/bin/env python3
"""
PPT Master - Sequence Layout

Allocate measured rows, vertical stacks and alternating rows with outside turns.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input diagram.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math

from .geometry import (
    ARROW,
    STROKE,
    Layout,
    Placement,
    centered,
)
from .measure import Metrics, fit
from .spec import Box, Spec


def _gap(spec):
    if spec.connector == "arrow":
        return max(spec.gap, ARROW + STROKE)
    return max(spec.gap, 1)


def _vertical(spec, metrics):
    width = max(max(m.minimum for m in metrics), min(spec.frame.w, max(m.preferred for m in metrics)))
    items = [fit(m, spec.theme, width) for m in metrics]
    heights = [item.height for item in items]
    if spec.sizing == "equal":
        heights = [max(heights)] * len(items)
    gap = _gap(spec)
    area = centered(spec.frame, width, sum(heights) + gap * (len(items) - 1))
    nodes = {}
    y = area.y
    for item, h in zip(items, heights):
        nodes[item.metrics.node.id] = Placement(item, Box(area.x, y, width, h))
        y += h + gap
    routes = {}
    for a, b in spec.edges:
        routes[a, b] = [] if spec.connector == "none" else [
            nodes[a].port("bottom"), nodes[b].port("top")
        ]
    return Layout(bounds=area, nodes=nodes, routes=routes)


def _allocate(row, available):
    """Give each node its unbreakable width before distributing the wrapping budget."""
    minimum = sum(m.minimum for m in row)
    natural = sum(m.preferred for m in row)
    available = max(minimum, available)
    if available >= natural:
        extra = (available - natural) / len(row)
        return [m.preferred + extra for m in row]
    ratio = (available - minimum) / (natural - minimum)
    return [m.minimum + ratio * (m.preferred - m.minimum) for m in row]


def _offset(spec, metrics):
    # A homePlate has a flat back. Only a receiving chevron admits the prior tip.
    if spec.connector == "interlock" and metrics.node.item_style == "chevron":
        return _gap(spec) - metrics.notch
    return _gap(spec)


def _rows(spec, metrics, count):
    rows = [metrics[i:i + count] for i in range(0, len(metrics), count)]
    spaces = [sum(_offset(spec, m) for m in row[1:]) for row in rows]
    turn = max(ARROW + STROKE, _gap(spec) * 0.6) if spec.connector != "none" else 0
    left = turn + STROKE / 2 if len(rows) > 2 and turn else 0
    right = turn + STROKE / 2 if len(rows) > 1 and turn else 0
    equal = spec.sizing == "equal"
    minimum = max(m.minimum for m in metrics)
    needed = max(s + (minimum * len(row) if equal else sum(m.minimum for m in row))
                 for row, s in zip(rows, spaces))
    width = max(needed, spec.frame.w - left - right)
    uniform = (width - spaces[0]) / len(rows[0])
    items, heights = [], []
    for row, space in zip(rows, spaces):
        widths = [uniform] * len(row) if equal else _allocate(row, width - space)
        fitted = [fit(m, spec.theme, w) for m, w in zip(row, widths)]
        items.append(fitted)
        heights.append(max(it.height for it in fitted))
    if equal:
        heights = [max(heights)] * len(rows)
    row_gap = max(1, spec.row_gap)
    height = sum(heights) + row_gap * (len(rows) - 1)
    area = centered(spec.frame, width + left + right, height)
    nodes, routes = {}, {}
    y = area.y
    previous = None
    for index, (row, h) in enumerate(zip(items, heights)):
        reverse = index % 2 == 1
        x = area.right - right if reverse else area.x + left
        for column, item in enumerate(row):
            key = item.metrics.node.id
            if column:
                x += (-1 if reverse else 1) * _offset(spec, item.metrics)
            if reverse:
                x -= item.width
            nodes[key] = Placement(item, Box(x, y, item.width, h), reverse)
            if previous is not None:
                route = []
                if spec.connector not in ("none", "interlock"):
                    entry = "right" if reverse else "left"
                    exit_side = ("left" if reverse else "right") if column else entry
                    start = nodes[previous].port(exit_side)
                    end = nodes[key].port(entry)
                    route = [start, end]
                    if not column:
                        lane = area.right - STROKE / 2 if reverse else area.x + STROKE / 2
                        route = [start, (lane, start[1]), (lane, end[1]), end]
                routes[previous, key] = route
            previous = key
            if not reverse:
                x += item.width
        y += h + row_gap
    return Layout(bounds=area, nodes=nodes, routes=routes)


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Prefer balanced full rows, trying other splits if the preferred one cannot fit."""
    if spec.direction == "vertical":
        return _vertical(spec, metrics)
    n = len(metrics)
    if spec.direction == "horizontal" or spec.per_row or n <= 2:
        return _rows(spec, metrics, spec.per_row or n)
    counts = sorted(range(2, n), key=lambda k: ((-n) % k, abs(k - math.sqrt(1.5 * n))))
    best, cost = None, math.inf
    for count in counts:
        layout = _rows(spec, metrics, count)
        scale = max(layout.bounds.w / spec.frame.w, layout.bounds.h / spec.frame.h)
        if scale <= 1 + 1e-9:
            return layout
        if scale < cost:
            best, cost = layout, scale
    return best
