#!/usr/bin/env python3
"""PPT Master - Text container inference

Match the first baseline to a unique local backplate, then test the complete
text against it. See scripts/docs/svg-pipeline.md for the advisory contract.

Usage:
    Import from svg_quality.checker with geometry in root SVG coordinates.

Examples:
    from svg_quality.text_containers import infer_host, overflow_metrics

Dependencies:
    Standard library only.
"""

from __future__ import annotations

from collections.abc import Iterable

Bounds = tuple[float, float, float, float]


def infer_host(
    rects: Iterable[Bounds], canvas: Bounds, *, anchor_x: float, baseline: float,
    center_x: float, font_size: float,
) -> Bounds | None:
    """Accept only a single candidate or a chain of nested rectangles."""
    width = canvas[2] - canvas[0]
    height = canvas[3] - canvas[1]
    candidates = []
    for rect in rects:
        left, top, right, bottom = rect
        w, h = right - left, bottom - top
        if not (2 * font_size <= w < 0.92 * width and 1.15 * font_size <= h < 0.90 * height):
            continue
        if top <= canvas[1] + 0.15 * height and w >= 0.70 * width:
            continue
        if not left + 0.10 * font_size <= anchor_x <= right - 0.10 * font_size:
            continue
        if not top + 0.65 * font_size <= baseline <= bottom - 0.12 * font_size:
            continue
        if left <= center_x <= right:
            candidates.append(rect)
    if not candidates:
        return None

    candidates.sort(key=lambda box: (box[2] - box[0]) * (box[3] - box[1]))
    for inner, outer in zip(candidates, candidates[1:]):
        if not (
            outer[0] <= inner[0] and outer[1] <= inner[1]
            and outer[2] >= inner[2] and outer[3] >= inner[3]
        ):
            return None
    return candidates[0]


def overflow_metrics(
    host: Bounds, text: Bounds, *, font_size: float, line_count: int, last_baseline: float,
) -> dict | None:
    """Compare unpadded line extents with the host, preserving subpixel values."""
    left, top, right, bottom = host
    x, y, end_x, end_y = text
    overflow = {
        'overflow_left_px': max(0.0, left - x),
        'overflow_right_px': max(0.0, end_x - right),
        'overflow_top_px': max(0.0, top - y),
        'overflow_bottom_px': max(0.0, end_y - bottom),
    }
    if max(overflow.values()) <= max(2.0, 0.25 * font_size) + 1e-6:
        return None
    return {
        'host_kind': 'rect',
        'host_source': 'inferred',
        'host_bounds': [left, top, right - left, bottom - top],
        'font_size': font_size,
        'line_count': line_count,
        'available_height': min(bottom, end_y) - top if y < top else bottom - y,
        'required_height': end_y - y,
        'available_width': min(right, end_x) - left if x < left else right - x,
        'required_width': end_x - x,
        'last_baseline': last_baseline,
        **overflow,
    }
