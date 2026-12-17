#!/usr/bin/env python3
"""
PPT Master - Diagram Geometry

Track logical edge routes separately from shared visible bus segments and arrowheads.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input diagram.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from .measure import Item
from .spec import Box, Edge, Spec


Point = tuple[float, float]
STROKE = 2
ARROW = 9


class Placement(NamedTuple):
    item: Item
    box: Box
    reverse: bool = False

    def port(self, side: str) -> Point:
        x, y, w, h = self.box
        if side in ("left", "right"):
            notch = self.item.metrics.notch if self.item.metrics.node.item_style == "chevron" else 0
            if side == "left":
                return x + (0 if self.reverse else notch), y + h / 2
            return x + w - (notch if self.reverse else 0), y + h / 2
        return x + w / 2, y if side == "top" else y + h

    def content_origin(self) -> Point:
        offset = self.item.metrics.right - self.item.metrics.left if self.reverse else 0
        return self.box.x + offset, self.box.y + (self.box.h - self.item.height) / 2


@dataclass
class Layout:
    bounds: Box
    nodes: dict[str, Placement]
    routes: dict[Edge, list[Point]]


def centered(frame: Box, width: float, height: float) -> Box:
    """Keep an oversize layout intact for the diagnostic and exact-size retry."""
    return Box(frame.x + (frame.w - width) / 2, frame.y + (frame.h - height) / 2, width, height)


def arrowhead(start: Point, tip: Point) -> tuple[Point, Point, Point]:
    """Return the shaft endpoint and two corners perpendicular to an axis-aligned edge."""
    dx = (tip[0] > start[0]) - (tip[0] < start[0])
    dy = (tip[1] > start[1]) - (tip[1] < start[1])
    x, y = tip[0] - dx * ARROW, tip[1] - dy * ARROW
    return (x, y), (x - dy * 5, y + dx * 5), (x + dy * 5, y - dx * 5)


def strokes(spec: Spec, layout: Layout) -> tuple[list[tuple[Point, Point]], list[tuple[Point, ...]]]:
    """Coalesce coincident bus intervals and emit each target arrow exactly once."""
    tracks = {}
    heads = {}
    for route in layout.routes.values():
        if not route:
            continue
        points = route.copy()
        if spec.connector in ("arrow", "elbow-arrow"):
            tip = points[-1]
            points[-1], left, right = arrowhead(points[-2], tip)
            heads[tip] = (tip, left, right)
        for a, b in zip(points, points[1:]):
            if a == b:
                continue
            axis = 1 if a[0] == b[0] else 0
            track = (axis, a[1 - axis])
            tracks.setdefault(track, []).append(sorted((a[axis], b[axis])))
    lines = []
    for (axis, fixed), intervals in tracks.items():
        merged = []
        for low, high in sorted(intervals):
            if merged and low <= merged[-1][1]:
                merged[-1][1] = max(high, merged[-1][1])
            else:
                merged.append([low, high])
        for low, high in merged:
            if axis == 0:
                lines.append(((low, fixed), (high, fixed)))
            else:
                lines.append(((fixed, low), (fixed, high)))
    return lines, list(heads.values())
