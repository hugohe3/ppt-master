#!/usr/bin/env python3
"""PPT Master - Vertical alignment advisories

Compare accent bars and simple backplates with visible ink in slide coordinates.
See scripts/docs/svg-pipeline.md for the warning contract.

Usage:
    Import from svg_quality.checker after resolving text lines and painted frames.

Examples:
    from svg_quality.vertical_alignment import Item, check_alignment

Dependencies:
    Standard library and local SVG geometry helpers.
"""

from __future__ import annotations

from dataclasses import dataclass
from xml.etree import ElementTree as ET

from svg_to_pptx.drawingml.paths import (
    normalize_path_commands,
    parse_svg_path,
    parse_svg_points,
    svg_path_to_absolute,
)

from . import diagnostics
from .text_containers import Bounds


@dataclass
class Item:
    """One painted frame or a complete text element, including all positioned lines."""

    bounds: Bounds
    kind: str
    group_id: str | None
    element_id: str | None
    lines: int = 0


def box_like(node: ET.Element, tag: str, preset: str | None) -> bool:
    """Accept known plates and simple closed contours with two long horizontal edges."""
    if preset:
        return preset.endswith('Rect') or preset in {'rect', 'homePlate', 'chevron'}
    if tag == 'rect':
        return True
    if tag == 'polygon':
        points = parse_svg_points(node.get('points', ''), min_points=3)
    elif tag == 'path':
        commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(node.get('d', ''))))
        if not commands or commands[-1].cmd != 'Z' or sum(c.cmd == 'M' for c in commands) != 1:
            return False
        points = [c.args[-2:] for c in commands if c.cmd != 'Z']
    else:
        return False
    if not 4 <= len(points) <= 12:
        return False
    xs, ys = zip(*points)
    width = max(xs) - min(xs)
    edges = {
        y for (x, y), (u, v) in zip(points, points[1:] + points[:1])
        if y == v and abs(u - x) >= width / 2
    }
    return min(ys) in edges and max(ys) in edges


def _side_border(bar: Bounds, box: Bounds) -> bool:
    """A stripe covering a panel edge belongs to that panel, not the adjacent text."""
    return (abs(bar[1] - box[1]) <= 1 and abs(bar[3] - box[3]) <= 1
            and (abs(bar[0] - box[0]) <= 1 or abs(bar[2] - box[2]) <= 1))


def _check_bar(result: dict, bar: Item, items: list[Item]) -> None:
    left, top, right, bottom = bar.bounds
    height = bottom - top
    if any(item.kind == 'box' and _side_border(bar.bounds, item.bounds) for item in items):
        return
    nearby = [item for item in items if item.bounds[1] < bottom and item.bounds[3] > top]
    before = [item for item in nearby if 4 <= left - item.bounds[2] <= 56]
    after = [item for item in nearby if 4 <= item.bounds[0] - right <= 56]
    sides = [side for side in (before, after) if any(-12 <= i.bounds[1] - top <= 28 for i in side)]
    if len(sides) != 1:
        return  # A divider between two columns has no unambiguous owner.
    # Include indented lines and lower illustrations under the adjacent copy.
    start = min(item.bounds[0] for item in sides[0])
    end = max(item.bounds[2] for item in sides[0])
    stack = [
        item for item in nearby
        if (item.bounds[0] >= right or item.bounds[2] <= left) and item.bounds[0] < end and item.bounds[2] > start
    ]
    if any(not item.lines and item.bounds[3] > top + height / 2 and item.bounds[1] > top + 28 for item in stack):
        return
    content_bottom = max(item.bounds[3] for item in stack)
    if bottom - content_bottom >= max(32.0, 0.22 * height):
        diagnostics.dangling_accent_bar(result, bar.bounds, bar.group_id, bar.element_id, content_bottom)


def _inside(frame: Bounds, bounds: Bounds) -> bool:
    left, top, right, bottom = frame
    x, y, end_x, end_y = bounds
    if not (left < (x + end_x) / 2 < right and top < (y + end_y) / 2 < bottom):
        return False
    overlap = (min(right, end_x) - max(left, x)) * (min(bottom, end_y) - max(top, y))
    return overlap >= 0.80 * (end_x - x) * (end_y - y)


def _check_box(result: dict, box: Item, items: list[Item]) -> None:
    _, top, _, bottom = box.bounds
    content_top, content_bottom = bottom, top
    lines = 0
    for item in items:
        if item is box or not _inside(box.bounds, item.bounds):
            continue
        x, y, end_x, end_y = item.bounds
        w, h = end_x - x, end_y - y
        if not item.lines:
            if item.kind == 'graphic':
                return
            if all(abs(a - b) <= 2 for a, b in zip(box.bounds, item.bounds)):
                continue  # A separate outline on the same frame.
            if (h <= 8 and abs(y - top) <= 1) or (item.kind == 'bar' and _side_border(item.bounds, box.bounds)):
                continue
            if item.kind == 'box' or (min(w, h) > 8 and max(w, h) > 80):
                return  # Nested panel or standalone illustration.
        lines += item.lines
        content_top = min(content_top, y)
        content_bottom = max(content_bottom, end_y)

    top_pad, bottom_pad = content_top - top, bottom - content_bottom
    if not lines or top_pad < 0:
        return
    single = bottom - top <= 90 and lines == 1
    if not single and bottom_pad < 32:
        return
    if (bottom_pad - top_pad >= (8 if single else 18)
            and top_pad / max(bottom_pad, 1) <= (0.65 if single else 0.60)):
        diagnostics.top_heavy_box_content(
            result, box.bounds, box.group_id, box.element_id, top_pad, bottom_pad, lines, single,
        )


def check_alignment(result: dict, items: list[Item], canvas: Bounds) -> None:
    """Review only local bars and cards, never page backgrounds or full-height stripes."""
    width, height = canvas[2] - canvas[0], canvas[3] - canvas[1]
    seen = set()
    for item in items:
        x, y, right, bottom = item.bounds
        w, h = right - x, bottom - y
        if item.kind == 'bar' and 60 <= h < 0.65 * height and h >= 6 * w:
            _check_bar(result, item, items)
        elif (item.kind == 'box' and 80 <= w <= 0.92 * width and 36 <= h <= min(360, 0.52 * height)
              and item.bounds not in seen):
            seen.add(item.bounds)
            _check_box(result, item, items)
