#!/usr/bin/env python3
"""PPT Master - Vertical alignment advisories

Compare text stacks, accent bars and simple backplates using visible ink in slide coordinates.
See scripts/docs/svg-pipeline.md for the warning contract.

Usage:
    Import from svg_quality.checker after resolving text lines and painted frames.

Examples:
    from svg_quality.vertical_alignment import Item, check_alignment

Dependencies:
    Standard library and local SVG geometry helpers.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
from xml.etree import ElementTree as ET

from pptx_shapes.registry import get_preset_registry
from text_measure import FRAME_ASCENT_EM, FRAME_DESCENT_EM, VISUAL_DESCENT_EM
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
    text_size: float = 0.0
    preset: str | None = None
    is_rect: bool = False
    is_scrim: bool = False
    top_cuts: tuple[float, float] = (0.0, 0.0)


# Horizontal insets of the left and right cuts in presetShapeDefinitions.xml.
# The rounded corner of snipRoundRect is not a cut.
_TOP_CHAMFERED_PRESETS = {
    'snip1Rect': (None, 'dx1'),
    'snip2SameRect': ('tx1', 'tx1'),
    'snip2DiagRect': ('lx1', 'rx1'),
    'snipRoundRect': (None, 'dx2'),
    'plaque': ('x1', 'x1'),
    'bevel': ('x1', 'x1'),
    'octagon': ('x1', 'x1'),
}


def top_cuts(
    node: ET.Element, tag: str, preset: str | None, bounds: Bounds, matrix: tuple,
) -> tuple[float, float]:
    """Measure top cuts in slide coordinates, independently of the text-panel classifier."""
    width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
    if width < 80 or height < 36:
        return 0, 0
    if preset in _TOP_CHAMFERED_PRESETS:
        adjustments = {k.removeprefix('data-pptx-av-'): v for k, v in node.attrib.items()
                       if k.startswith('data-pptx-av-')}
        guides = get_preset_registry().evaluate(
            preset, width / matrix[0], height / matrix[3], adjustments=adjustments,
        ).guides
        left, right = _TOP_CHAMFERED_PRESETS[preset]
        return guides.get(left, 0) * matrix[0], guides[right] * matrix[0]
    if preset or tag not in {'path', 'polygon'}:
        return 0, 0

    # Only infer cuts on a closed plate with four axis-aligned outer edges.
    points = _plate_points(node, tag, linear_only=True)
    if not 5 <= len(points) <= 9:
        return 0, 0
    xs, ys = zip(*points)
    l, t, r, b = min(xs), min(ys), max(xs), max(ys)
    horizontal, vertical = set(), set()
    for (x, y), (u, v) in zip(points, points[1:] + points[:1]):
        if x == u and y == v:
            continue
        if y == v and y in {t, b} and abs(u - x) >= (r - l) / 2:
            horizontal.add(y)
        elif x == u and x in {l, r}:
            vertical.add(x)
        elif not (((x in {l, r} and v in {t, b}) or (u in {l, r} and y in {t, b}))
                  and abs(abs(u - x) - abs(v - y)) <= 0.1):
            return 0, 0
    if len(horizontal) != 2 or len(vertical) != 2:
        return 0, 0
    top = [x for x, y in points if y == t]
    return (min(top) - l) * matrix[0], (r - max(top)) * matrix[0]


def _plate_points(node: ET.Element, tag: str, *, linear_only=False) -> list:
    if tag == 'polygon':
        return parse_svg_points(node.get('points', ''), min_points=3)
    if tag == 'path':
        commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(node.get('d', ''))))
        if not commands or commands[-1].cmd != 'Z' or sum(c.cmd == 'M' for c in commands) != 1:
            return []
        if linear_only and any(c.cmd == 'C' for c in commands):
            return []
        return [c.args[-2:] for c in commands if c.cmd != 'Z']
    return []


def box_like(node: ET.Element, tag: str, preset: str | None) -> bool:
    """Accept known plates and simple closed contours with two long horizontal edges."""
    if preset:
        return preset.endswith('Rect') or preset in {'rect', 'homePlate', 'chevron'}
    if tag == 'rect':
        return True
    points = _plate_points(node, tag)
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
    # A photo in the neighboring column can share the copy's top edge.
    sides = [
        side for side in (before, after)
        if any(-12 <= i.bounds[1] - top <= 28 and (i.kind != 'graphic' or i.group_id == bar.group_id)
               for i in side)
    ]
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
    if bar.kind == 'bar' and height >= 60 and bottom - content_bottom >= max(32.0, 0.22 * height):
        diagnostics.dangling_accent_bar(result, bar.bounds, bar.group_id, bar.element_id, content_bottom)
        return

    # Only infer a common center for a local text stack, never a border or a column rule.
    copy = [i for i in stack if i.lines]
    if (not copy or any(i.group_id != bar.group_id for i in copy)
            or (any(i.lines for i in before) and any(i.lines for i in after))):
        return
    content_top = min(i.bounds[1] for i in copy)
    content_bottom = max(i.bounds[3] for i in copy)
    span = content_bottom - content_top
    offset = (top + bottom - content_top - content_bottom) / 2
    if not height / 2 <= span <= height * 2 or abs(offset) < FRAME_DESCENT_EM * max(i.text_size for i in copy):
        return
    hint = 'Fit the stripe with g.accent_bar() or center text with valign="middle" and box_h.'
    diagnostics.record(
        result, 'warning',
        f'Accent at ({left:g}, {top:g}) is centered {abs(offset):.1f}px '
        f'{"below" if offset > 0 else "above"} adjacent text. {hint}',
        rule='misaligned_accent_bar', repair_kind='layout_decision', fix_hint=hint,
        group_id=bar.group_id, element_id=bar.element_id,
        metrics=dict(bar_bounds=[left, top, right - left, height], content_top=content_top,
                     content_bottom=content_bottom, offset_px=offset),
    )


def _check_prose_spacing(result: dict, items: list[Item]) -> None:
    """Compare aligned prose with its own line rhythm, excluding compact label pairs."""
    groups = defaultdict(list)
    for item in items:
        if item.lines and item.group_id:
            groups[item.group_id].append(item)
    for a, b in (pair for group in groups.values() for pair in combinations(group, 2)):
        if max(a.lines, b.lines) < 2 or abs(a.bounds[0] - b.bounds[0]) > 1:
            continue
        first, second = sorted((a, b), key=lambda item: item.bounds[1])
        gap = second.bounds[1] - first.bounds[3]
        # g.text returns the full frame. Starting inside the reserved descent
        # consumes the gap even when the overlap is below collision tolerance.
        reserve = (FRAME_DESCENT_EM - VISUAL_DESCENT_EM) * min(first.text_size, second.text_size)
        if gap < -reserve:
            continue  # Substantial collisions belong to text_overlap.
        metrics = dict(gap_px=gap, next_top=second.bounds[1])
        if gap > reserve:
            if min(first.lines, second.lines) < 2 or abs(first.text_size - second.text_size) > 0.01:
                continue
            line_ink = (FRAME_ASCENT_EM + VISUAL_DESCENT_EM) * first.text_size
            inner = min((i.bounds[3] - i.bounds[1] - i.lines * line_ink) / (i.lines - 1)
                        for i in (first, second))
            if inner <= 0 or gap - inner > reserve:
                continue
            metrics.update(extra_leading_px=gap - inner)
        if any(i.kind == 'rule' and i.bounds[0] <= first.bounds[0] < i.bounds[2]
               and first.bounds[3] <= i.bounds[1] <= i.bounds[3] <= second.bounds[1] for i in items):
            continue  # A horizontal rule distinguishes separate rows.
        hint = 'Stack from the last row bottom and separate paragraphs more than wrapped lines.'
        if 'extra_leading_px' in metrics:
            message = f'Paragraph break adds {metrics["extra_leading_px"]:.1f}px over line spacing'
        elif gap < 0:
            message = f'Prose overlaps by {-gap:.1f}px'
        else:
            message = f'Only {gap:.1f}px before prose'
        diagnostics.record(
            result, 'warning',
            f'[{first.group_id}] {message} at y={second.bounds[1]:g}. {hint}',
            rule='crowded_text_blocks', repair_kind='layout_decision', fix_hint=hint,
            group_id=first.group_id, element_id=second.element_id, metrics=metrics,
        )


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
            if item.is_scrim:
                continue
            if item.kind == 'graphic':
                return
            if all(abs(a - b) <= 2 for a, b in zip(box.bounds, item.bounds)):
                continue  # A separate outline on the same frame.
            if ((h <= 8 and abs(y - top) <= 1)
                    or (item.kind in {'bar', 'thin_bar'} and _side_border(item.bounds, box.bounds))):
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


def _check_chamfered_top_band(result: dict, box: Item, items: list[Item]) -> None:
    """Warn when a rectangular strip/header band sits flush along a top-chamfered frame."""
    left, top, right, bottom = box.bounds
    bw, bh = right - left, bottom - top
    left_cut, right_cut = box.top_cuts
    for item in items:
        if item is box or not item.is_rect or item.is_scrim:
            continue
        x, y, end_x, end_y = item.bounds
        w, h = end_x - x, end_y - y
        if not (-2 <= y - top <= 6 and 1 <= h <= min(72.0, 0.42 * bh)):
            continue
        if not (x >= left - 4 and end_x <= right + 4 and w >= 0.45 * bw):
            continue
        if not ((left_cut > 0 and x <= left + left_cut + 1)
                or (right_cut > 0 and end_x >= right - right_cut - 1)):
            continue
        hint = (
            'Avoid rectangular top strips or header bands on top-chamfered frames; '
            'use a plain rectangle for top bands, or style chamfered frames with borders, '
            'inset badges, or a non-chamfered side accent.'
        )
        diagnostics.record(
            result, 'warning',
            f'Rectangular top band ({w:g} × {h:g}px) sits on top-chamfered '
            f"{box.preset or 'path'} at ({left:g}, {top:g}). {hint}",
            rule='chamfered_top_rect_band', repair_kind='layout_decision', fix_hint=hint,
            group_id=item.group_id or box.group_id, element_id=item.element_id or box.element_id,
            metrics=dict(
                preset=box.preset,
                box_bounds=[left, top, bw, bh],
                band_bounds=[x, y, w, h],
            ),
        )
        return


def check_alignment(result: dict, items: list[Item], canvas: Bounds) -> None:
    """Review prose and local accents, skipping backgrounds and full-height stripes."""
    width, height = canvas[2] - canvas[0], canvas[3] - canvas[1]
    _check_prose_spacing(result, items)
    seen = set()
    for index, item in enumerate(items):
        x, y, right, bottom = item.bounds
        w, h = right - x, bottom - y
        if item.kind in {'bar', 'thin_bar'} and 6 * w <= h < 0.65 * height:
            _check_bar(result, item, items)
        elif (item.kind == 'box' and not item.is_scrim and 80 <= w <= 0.92 * width
              and 36 <= h <= min(360, 0.52 * height) and item.bounds not in seen):
            seen.add(item.bounds)
            _check_box(result, item, items)
        if any(item.top_cuts):
            _check_chamfered_top_band(result, item, items[index + 1:])
