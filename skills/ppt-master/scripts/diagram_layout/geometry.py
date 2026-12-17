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
from .spec import CARD_STYLES, Box, Edge

if TYPE_CHECKING:
    from .pyramid import Tier


Point = tuple[float, float]
STROKE = 2
ARROW = 5 * STROKE
# Native large line ends can extend beyond the SVG marker's nominal size.
ARROW_CLEARANCE = ARROW + 2 * STROKE
_MAX_GUIDE = 2147483647  # bentConnector3/5 handle limits in presetShapeDefinitions.xml


def segment_crosses_box(route: tuple[Point, Point], box: Box, pad: float) -> bool:
    """Test the box against the segment axes and the diagonal's normal."""
    (x, y), (u, v) = route
    dx, dy = u - x, v - y
    if max(x, u) < box.x - pad or min(x, u) > box.right + pad:
        return False
    if max(y, v) < box.y - pad or min(y, v) > box.bottom + pad:
        return False
    dist = abs(dx * (box.y + box.h / 2 - y) - dy * (box.x + box.w / 2 - x))
    return dist <= (abs(dx) * box.h + abs(dy) * box.w) / 2 + pad * math.hypot(dx, dy)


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


def _disc(origin, direction, center, radius):
    """Return the far intersection along a unit ray, including tangencies."""
    x, y = center[0] - origin[0], center[1] - origin[1]
    dx, dy = direction
    chord = radius ** 2 - (x * dy - y * dx) ** 2
    return x * dx + y * dy + math.sqrt(chord) if chord >= 0 else -math.inf


def _panel(origin, direction, box, radius):
    """Clip to a straight side or the outermost of the four rounded corners."""
    x, y = origin
    dx, dy = direction
    r = min(radius, box.w / 2, box.h / 2)
    if dx:
        t = ((box.right if dx > 0 else box.x) - x) / dx
        if box.y + r <= y + t * dy <= box.bottom - r:
            return t
    if dy:
        t = ((box.bottom if dy > 0 else box.y) - y) / dy
        if box.x + r <= x + t * dx <= box.right - r:
            return t
    return max(_disc(origin, direction, (cx, cy), r)
               for cx in (box.x + r, box.right - r) for cy in (box.y + r, box.bottom - r))


def _preset(origin, direction, placed):
    """Intersect every edge so an oblique ray can re-enter a chevron notch."""
    box = placed.box
    notch = placed.item.metrics.notch
    cut = notch if placed.item.metrics.node.item_style == "chevron" else 0
    x, y, w, h = box
    dx, dy = direction
    if placed.reverse:
        x, w, cut, notch = box.right, -w, -cut, -notch
    corners = [(x, y), (x + w - notch, y), (x + w, y + h / 2),
               (x + w - notch, y + h), (x, y + h), (x + cut, y + h / 2)]
    distance = -math.inf
    for (a, b), (c, d) in zip(corners, corners[1:] + corners[:1]):
        u, v = c - a, d - b
        a -= origin[0]
        b -= origin[1]
        cross = dx * v - dy * u
        if cross and -1e-9 <= (a * dy - b * dx) / cross <= 1 + 1e-9:
            distance = max(distance, (a * v - b * u) / cross)
    return distance


class Placement(NamedTuple):
    item: Item
    box: Box
    reverse: bool = False

    def seal_circle(self) -> tuple[Point, float]:
        """Include the visible rim and any vertical centering within a taller row."""
        x, y = self.content_origin()
        seal = self.item.seal_bounds()
        return (x + seal.x + seal.w / 2, y + seal.y + seal.h / 2), seal.w / 2

    def contact(self, origin: Point, vector: Point) -> Point:
        """Find the outermost visible boundary along a chord or offset stub."""
        length = math.hypot(*vector)
        if not length or not math.isfinite(length):
            raise LayoutError("Cannot resolve distinct connector ports.", nodes=[self.item.metrics.node.id])
        direction = vector[0] / length, vector[1] / length
        metrics, box = self.item.metrics, self.box
        style = metrics.node.item_style
        if metrics.notch:
            distance = _preset(origin, direction, self)
        elif style in ("badge-card", "ribbon-step"):
            center, radius = self.seal_circle()
            left = self.item.seal.x < self.item.safe.x
            panel = (Box(center[0], box.y, box.right - center[0], box.h) if left
                     else box._replace(w=center[0] - box.x))
            distance = max(_panel(origin, direction, panel, 12.5), _disc(origin, direction, center, radius))
        else:
            # Include the outside half of the one-pixel inset stroke.
            radius = metrics.corner_radius + 0.5 if metrics.corner_radius else 0
            if style in ("pill", "capsule"):
                radius = box.h / 2
            elif style in CARD_STYLES:
                radius = 14.5
            distance = _panel(origin, direction, box, radius)
        if not math.isfinite(distance):
            raise LayoutError("Connector misses the visible face. Increase the node width.", nodes=[metrics.node.id])
        return origin[0] + direction[0] * distance, origin[1] + direction[1] * distance

    def port(self, side: str, offset: float = 0) -> Point:
        x, y, w, h = self.box
        if side in ("left", "right"):
            return self.contact((x + w / 2, y + h / 2 + offset), (-1 if side == "left" else 1, 0))
        return self.contact((x + w / 2 + offset, y + h / 2), (0, -1 if side == "top" else 1))

    def entry_ports(self, down: bool, count: int) -> list[Point]:
        """Spread incoming edges across a flat side when their tips fit."""
        side = "top" if down else "left"
        style = self.item.metrics.node.item_style
        span = self.box.w if down else self.box.h
        if style in ("pill", "capsule"):
            span = max(0, self.box.w - self.box.h) if down else 0
        elif style == "chevron" and not down:
            span = 0
        elif down and style in ("badge-card", "ribbon-step"):
            span = 2 * abs(self.seal_circle()[0][0] - self.box.x - self.box.w / 2)
        elif down:
            span -= 2 * self.item.metrics.notch
        step = span / (count + 1)
        if step < ARROW_CLEARANCE:
            return [self.port(side)] * count
        offsets = [(i - (count - 1) / 2) * step for i in range(count)]
        return [self.port(side, d) for d in offsets]

    def exit_port(self, down: bool, end: Point, lane: float) -> Point:
        """Leave room for an outside lane when a long edge returns to its axis."""
        x, y = self.port("bottom" if down else "right")
        across = x if down else y
        if not _needs_offset(across, end[0 if down else 1], lane):
            return x, y
        shift = math.copysign(min(ARROW, (self.box.w if down else self.box.h) / 4), lane - across)
        return self.port("bottom" if down else "right", shift)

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


def arrow_bounds(route: list[Point]) -> Box:
    """Bound the entire triangle on the last leg of an orthogonal connector."""
    (sx, sy), (x, y) = route[-2:]
    if x == sx:
        return Box(x - ARROW / 2, y - (ARROW if y > sy else 0), ARROW, ARROW)
    return Box(x - (ARROW if x > sx else 0), y - ARROW / 2, ARROW, ARROW)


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
