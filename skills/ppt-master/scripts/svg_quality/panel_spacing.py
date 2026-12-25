#!/usr/bin/env python3
"""PPT Master - Independent panel spacing

Measure narrow gutters between visible panels in root SVG coordinates.
See scripts/docs/svg-pipeline.md for the advisory contract.

Usage:
    Import from svg_quality.checker after resolving visible frames.

Examples:
    from svg_quality.panel_spacing import Panel, check_gaps

Dependencies:
    Standard library and local SVG diagnostics.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

from . import diagnostics
from .text_containers import Bounds


@dataclass
class Panel:
    """A painted rectangle, a native chart/table frame or an unframed text group."""

    bounds: Bounds
    group_id: str | None
    element_id: str | None
    graphic_id: int | None = None
    parts: tuple[Bounds, ...] = ()


def _outer_panels(panels: list[Panel], canvas: Bounds, scale: float) -> list[Panel]:
    """Ignore backgrounds and nested details, including rows inside wide backplates."""
    width, height = canvas[2] - canvas[0], canvas[3] - canvas[1]
    candidates = []
    for panel in panels:
        left, top, right, bottom = panel.bounds
        if (
            100 * scale <= right - left < width
            and 40 * scale <= bottom - top < height
            and (right - left < 0.92 * width or bottom - top < 0.90 * height)
            and canvas[0] <= left and canvas[1] <= top
            and right <= canvas[2] and bottom <= canvas[3]
        ):
            candidates.append(panel)

    def area(panel: Panel) -> float:
        left, top, right, bottom = panel.bounds
        return (right - left) * (bottom - top)

    outer = []
    # A loose text group must never suppress a painted panel inside its bounds.
    for panel in sorted(candidates, key=lambda p: (bool(p.parts), -area(p))):
        left, top, right, bottom = panel.bounds
        if not any(
            other.bounds[0] <= left and other.bounds[1] <= top
            and right <= other.bounds[2] and bottom <= other.bounds[3]
            for other in outer
        ):
            outer.append(panel)
    # A wide strip can enclose a row of tiles without being a candidate itself.
    return [
        panel for panel in outer
        if panel.bounds[2] - panel.bounds[0] < 0.92 * width
        and panel.bounds[3] - panel.bounds[1] < 0.90 * height
    ]


def _facing_edges(first: Panel, last: Panel, axis: int, cross: int) -> tuple[float, float] | None:
    """Measure the closest facing parts, ignoring a subtitle over a different column."""
    edges = (
        (a[axis + 2], b[axis])
        for a in first.parts or (first.bounds,)
        for b in last.parts or (last.bounds,)
        if max(a[cross], b[cross]) < min(a[cross + 2], b[cross + 2])
    )
    return min(edges, key=lambda pair: pair[1] - pair[0], default=None)


def check_gaps(result: dict, panels: list[Panel], canvas: Bounds) -> None:
    """Report the tightest gap once for a severe gap or repeated narrow gutters."""
    scale = min((canvas[2] - canvas[0]) / 1280, (canvas[3] - canvas[1]) / 720)
    starts, ends = set(), set()
    tightest = None
    for a, b in combinations(_outer_panels(panels, canvas, scale), 2):
        # Anonymous marks within one described illustration are not separate modules.
        if a.graphic_id is not None and a.graphic_id == b.graphic_id:
            continue
        for axis, cross in ((0, 1), (1, 0)):
            first, last = (a, b) if a.bounds[axis] < b.bounds[axis] else (b, a)
            start, end = first.bounds[axis + 2], last.bounds[axis]
            gap = round(end - start, 6)
            if not 0 <= gap < 12 * scale:
                continue
            lo, hi = cross, cross + 2
            overlap = min(a.bounds[hi], b.bounds[hi]) - max(a.bounds[lo], b.bounds[lo])
            shorter = min(a.bounds[hi] - a.bounds[lo], b.bounds[hi] - b.bounds[lo])
            if overlap < 0.40 * shorter:
                continue
            if a.parts or b.parts:
                edges = _facing_edges(first, last, axis, cross)
                if edges is None:
                    continue
                start, end = edges
                gap = round(end - start, 6)
                if gap >= 12 * scale:
                    continue
            elif gap <= 1:
                continue  # Touching plates can form a joined structure.
            # A banner bordering multiple cards shares one edge even when the
            # opposite edges are staggered. Require distinct lines on both sides.
            starts.add((axis, round(start, 6)))
            ends.add((axis, round(end, 6)))
            if tightest is None or gap < tightest[0]:
                tightest = gap, axis, first, last

    if tightest is None:
        return
    gap, axis, first, last = tightest
    if gap > 8 * scale and min(len(starts), len(ends)) < 2:
        return

    def label(panel: Panel) -> str:
        if first.group_id != last.group_id and panel.group_id:
            return panel.group_id
        return panel.element_id or f'{panel.group_id or "rect"}@{panel.bounds[0]:g},{panel.bounds[1]:g}'

    names = [label(first), label(last)]
    hint = f'Widen the gap to {16 * scale:g}-{20 * scale:g}px before shrinking type or padding.'
    diagnostics.record(
        result, 'warning',
        f'Independent panels separated by {gap:.1f}px ({names[0]} -> {names[1]}). {hint}',
        rule='crowded_sibling_panels', repair_kind='layout_decision', fix_hint=hint,
        group_id=first.group_id, element_id=first.element_id,
        metrics={'gap_px': gap, 'axis': 'xy'[axis], 'panels': names},
    )
