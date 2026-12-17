#!/usr/bin/env python3
"""
PPT Master - Quadrant Layout

Fit two rows of measured peers around an optional pair of native axes.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input quadrant.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from .geometry import (
    ARROW_CLEARANCE,
    Layout,
    Placement,
    centered,
)
from .measure import Metrics, fit, measure
from .spec import Box, Node, Spec


def _captions(spec):
    """Keep the axis name with its high endpoint, outside the matrix."""
    axes = spec.axes or {}
    theme = spec.theme
    captions = {}
    for key in ("x_low", "x_high", "y_low", "y_high"):
        name = axes.get(key[0] + "_label") if key.endswith("_high") else None
        words = [s for s in (name, axes.get(key)) if s]
        if not words:
            continue
        # Stack horizontal captions in the margin. Keep vertical captions on one line.
        value = ("\n" if key.startswith("x") else "  ").join(words)
        node = Node(key, "minimal-line", theme.accent, "none", body=value, text_color=theme.text)
        metrics = measure(node, theme)
        captions[key] = fit(metrics, theme, metrics.preferred, center=True)
    return captions


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Reserve symmetrical margins, then fit each cell at its final column width."""
    axes = spec.axes is not None
    gap = max(spec.gap, 2 * ARROW_CLEARANCE if axes else 1)
    captions = _captions(spec)
    margin_x = max((v.width for k, v in captions.items() if k.startswith("x")), default=0)
    margin_y = max((v.height for k, v in captions.items() if k.startswith("y")), default=0)
    grid_w = max(spec.frame.w - 2 * margin_x, 2 * max(m.minimum for m in metrics) + gap,
                 max((v.width for k, v in captions.items() if k.startswith("y")), default=0))
    col = (grid_w - gap) / 2
    items = [fit(m, spec.theme, col) for m in metrics]
    top, bottom = (max(i.height for i in row) for row in (items[:2], items[2:]))
    if axes:
        # Cross at the frame center even if only one quadrant needs more lines.
        side = max((v.height for k, v in captions.items() if k.startswith("x")), default=0)
        top = bottom = max(top, bottom, (side - gap) / 2)
    extra = max(0, spec.frame.h - 2 * margin_y - top - bottom - gap) / 2
    top, bottom = top + extra, bottom + extra
    grid_h = top + bottom + gap
    bounds = centered(spec.frame, grid_w + 2 * margin_x, grid_h + 2 * margin_y)
    grid = centered(bounds, grid_w, grid_h)
    layout = Layout(bounds, {}, {})
    for index, item in enumerate(items):
        x = grid.x if index % 2 == 0 else grid.right - col
        y, h = (grid.y, top) if index < 2 else (grid.bottom - bottom, bottom)
        layout.nodes[item.metrics.node.id] = Placement(item, Box(x, y, col, h))
    if axes:
        cx, cy = grid.x + grid.w / 2, grid.y + grid.h / 2
        layout.routes = {
            ("x_low", "x_high"): [(grid.x, cy), (grid.right, cy)],
            ("y_low", "y_high"): [(cx, grid.bottom), (cx, grid.y)],
        }
        for key, item in captions.items():
            x, y = cx - item.width / 2, cy - item.height / 2
            if key.startswith("x"):
                x = grid.x - item.width if key == "x_low" else grid.right
            else:
                y = grid.bottom if key == "y_low" else grid.y - item.height
            layout.labels.append(Placement(item, Box(x, y, item.width, item.height)))
    return layout
