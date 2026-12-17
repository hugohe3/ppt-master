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
from pptx_to_svg.emu_units import PERCENT_UNIT
from svg_to_pptx.drawingml.utils import EMU_PER_PX, px_to_emu, rect_to_dml_xfrm

from .measure import Item
from .spec import Box, Edge

if TYPE_CHECKING:
    from .pyramid import Tier


Point = tuple[float, float]
STROKE = 2
ARROW = 5 * STROKE
# Native large line ends can extend beyond the SVG marker's nominal size.
ARROW_CLEARANCE = ARROW + 2 * STROKE
_MAX_GUIDE = 2147483647  # bentConnector3/5 handle limits in presetShapeDefinitions.xml


def _coordinate(value):
    # Remove accumulated noise before rounding both ends to slide precision.
    return round(round(value, 6), COORDINATE_DECIMAL_PLACES)


def _needs_offset(start, end, lane):
    """Test the transverse guide after both SVG rounding and EMU quantization."""
    start, end, lane = map(_coordinate, (start, end, lane))
    if lane in (start, end):
        return False
    span = end - start
    extent = px_to_emu(span)
    if not extent:
        return True
    guide = round(PERCENT_UNIT * (lane - start) / span)
    if abs(guide) > _MAX_GUIDE:
        return True
    projected = start + extent * guide / (EMU_PER_PX * PERCENT_UNIT)
    return abs(projected - lane) > 10 ** -COORDINATE_DECIMAL_PLACES


class LayoutError(ValueError):
    """Carry input identifiers when a solver cannot build a complete layout."""

    def __init__(self, message: str, *, nodes: list[str]) -> None:
        super().__init__(message)
        self.nodes = nodes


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
        if style in ("pill", "capsule"):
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
        if not _needs_offset(across, end[0 if down else 1], lane):
            return x, y
        shift = math.copysign(min(ARROW, (self.box.w if down else self.box.h) / 4), lane - across)
        if down:
            return x + shift, y
        inset = self.item.metrics.notch * abs(shift) * 2 / self.box.h
        if self.item.metrics.node.item_style in ("pill", "capsule"):
            radius = self.box.h / 2
            inset = radius - math.sqrt(radius ** 2 - shift ** 2)
        return x - inset, y + shift

    def content_origin(self) -> Point:
        offset = self.item.metrics.right - self.item.metrics.left if self.reverse and self.item.metrics.notch else 0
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
    route = [(_coordinate(x), _coordinate(y)) for x, y in route]
    start, end = route[0], route[-1]
    # Each interior pair is one trip along a bus.
    bends = []
    for a, b in zip(route[1:-1:2], route[2:-1:2]):
        if a != b:
            bends.extend((a, b))

    dx, dy = _coordinate(end[0] - start[0]), _coordinate(end[1] - start[1])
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
        guide = round(PERCENT_UNIT * (point[axis] - start[axis]) / (end[axis] - start[axis]))
        if abs(guide) > _MAX_GUIDE:
            raise ValueError("Bend exceeds the Office adjustment range. Reorder sibling nodes.")
        guides[f"adj{index + 1}"] = guide
    return f"bentConnector{len(bends) + 1}", Box(0, 0, w, h), (*matrix, *start), guides


def projected_route(route: list[Point]) -> list[Point]:
    """Reconstruct the native path from the exporter's integer offset and extents."""
    _, frame, matrix, guides = connector_geometry(route)
    _, x, y, w, h, _ = rect_to_dml_xfrm(*frame, matrix, preserve_degenerate_axes=True)
    local = [(0, 0)]
    if guides:
        first = w * guides["adj1"] / PERCENT_UNIT
        last = w * guides.get("adj3", guides["adj1"]) / PERCENT_UNIT
        local.append((first, 0))
        if "adj2" in guides:
            lane = h * guides["adj2"] / PERCENT_UNIT
            local.extend([(first, lane), (last, lane)])
        local.append((last, h))
    local.append((w, h))
    # The signed permutation in the SVG matrix is the native flip/rotation
    # about the quantized frame center. Its translation is already in x/y.
    a, b, c, d = matrix[:4]
    cx, cy = x + w / 2, y + h / 2
    return [((cx + a * (u - w / 2) + c * (v - h / 2)) / EMU_PER_PX,
             (cy + b * (u - w / 2) + d * (v - h / 2)) / EMU_PER_PX) for u, v in local]
