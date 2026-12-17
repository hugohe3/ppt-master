#!/usr/bin/env python3
"""
PPT Master - Diagram Geometry

Keep one directed route per edge and map its bends to Office adjustment guides.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input diagram.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NamedTuple

from compact_svg_coordinates import COORDINATE_DECIMAL_PLACES

from .measure import Item
from .spec import Box, Edge

if TYPE_CHECKING:
    from .pyramid import Tier


Point = tuple[float, float]
STROKE = 2
ARROW = 5 * STROKE
# Native large line ends can extend beyond the SVG marker's nominal size.
ARROW_CLEARANCE = ARROW + 2 * STROKE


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

    def entry_ports(self, down: bool, count: int) -> list[Point]:
        """Spread incoming edges across a flat side when their tips fit."""
        x, y = self.port("top" if down else "left")
        style = self.item.metrics.node.item_style
        span = self.box.w if down else self.box.h
        if style == "pill":
            span = max(0, self.box.w - self.box.h) if down else 0
        elif style == "chevron" and not down:
            span = 0
        elif down:
            span -= 2 * self.item.metrics.notch
        step = span / (count + 1)
        if step < ARROW_CLEARANCE:
            return [(x, y)] * count
        offsets = [(i - (count - 1) / 2) * step for i in range(count)]
        return [(x + d, y) if down else (x, y + d) for d in offsets]

    def exit_port(self, down: bool, end: Point, lane: float) -> Point:
        """Leave room for an outside lane when a long edge returns to its axis."""
        x, y = self.port("bottom" if down else "right")
        across = x if down else y
        # A zero transverse extent also zeros bentConnector5's adj2 guide.
        precision = 10 ** -COORDINATE_DECIMAL_PLACES
        if abs(across - end[0 if down else 1]) >= precision or abs(lane - across) < precision:
            return x, y
        shift = math.copysign(min(ARROW, (self.box.w if down else self.box.h) / 4), lane - across)
        if down:
            return x + shift, y
        inset = self.item.metrics.notch * abs(shift) * 2 / self.box.h
        if self.item.metrics.node.item_style == "pill":
            radius = self.box.h / 2
            inset = radius - math.sqrt(radius ** 2 - shift ** 2)
        return x - inset, y + shift

    def content_origin(self) -> Point:
        offset = self.item.metrics.right - self.item.metrics.left if self.reverse else 0
        return self.box.x + offset, self.box.y + (self.box.h - self.item.height) / 2


@dataclass
class Layout:
    bounds: Box
    nodes: dict[str, Placement]
    routes: dict[Edge, list[Point]]
    rects: list[tuple[Box, str, float]] = field(default_factory=list)
    labels: list[Placement] = field(default_factory=list)
    tiers: list[Tier] = field(default_factory=list)


def centered(frame: Box, width: float, height: float) -> Box:
    """Keep an oversize layout intact for the diagnostic and exact-size retry."""
    return Box(frame.x + (frame.w - width) / 2, frame.y + (frame.h - height) / 2, width, height)


def connector_geometry(route: list[Point]) -> tuple[str, Box, tuple[float, ...], dict[str, int]]:
    """Map a page route to the local axes in presetShapeDefinitions.xml."""
    def coordinate(value):
        # Remove accumulated noise before rounding both ends to slide precision.
        return round(round(value, 6), COORDINATE_DECIMAL_PLACES)

    route = [(coordinate(x), coordinate(y)) for x, y in route]
    start, end = route[0], route[-1]
    # Each interior pair is one trip along a bus.
    bends = []
    for a, b in zip(route[1:-1:2], route[2:-1:2]):
        if a != b:
            bends.extend((a, b))

    dx, dy = end[0] - start[0], end[1] - start[1]
    sx, sy = (-1 if dx < 0 else 1), (-1 if dy < 0 else 1)
    if not bends:
        return "straightConnector1", Box(0, 0, abs(dx), abs(dy)), (sx, 0, 0, sy, *start), {}

    # Office elbows begin along local x. Swap the axes for a vertical first leg.
    vertical = route[1][0] == start[0]
    matrix = (0, sy, sx, 0) if vertical else (sx, 0, 0, sy)
    w, h = (abs(dy), abs(dx)) if vertical else (abs(dx), abs(dy))
    if len(bends) > 4 or not w or not h:
        raise ValueError("Cannot express this route as one native elbow. Reorder sibling nodes.")
    # adj1 and adj3 locate the two rails along local x, adj2 the lane along y.
    guides = {}
    for index, point in enumerate(bends[:-1]):
        axis = (index + int(vertical)) % 2
        ratio = (point[axis] - start[axis]) / (end[axis] - start[axis])
        guides[f"adj{index + 1}"] = round(100000 * ratio)
    return f"bentConnector{len(bends) + 1}", Box(0, 0, w, h), (*matrix, *start), guides
