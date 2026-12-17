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


def axis_labels(axes: dict) -> dict[str, str]:
    """Keep the axis name with its high endpoint, outside the matrix."""
    labels = {}
    for key in ("x_low", "x_high", "y_low", "y_high"):
        name = axes.get(key[0] + "_label") if key.endswith("_high") else None
        words = [s for s in (name, axes.get(key)) if s]
        if not words:
            continue
        # Stack horizontal captions in the margin. Keep vertical captions on one line.
        labels[key] = ("\n" if key.startswith("x") else "  ").join(words)
    return labels


def _captions(spec):
    theme = spec.theme
    captions = {}
    for key, value in axis_labels(spec.axes or {}).items():
        node = Node(key, "minimal-line", theme.accent, "none", body=value, text_color=theme.text)
        metrics = measure(node, theme)
        captions[key] = fit(metrics, theme, metrics.preferred, center=True)
    return captions


def _grid(spec, metrics, frame):
    axes = spec.axes is not None
    gap = max(spec.gap, 2 * ARROW_CLEARANCE if axes else 1)
    grid_w = max(frame.w, 2 * max(m.minimum for m in metrics) + gap)
    col = (grid_w - gap) / 2
    items = [fit(m, spec.theme, col) for m in metrics]
    top, bottom = (max(i.height for i in row) for row in (items[:2], items[2:]))
    if axes:
        # Cross at the frame center even if only one quadrant needs more lines.
        top = bottom = max(top, bottom)
    extra = max(0, frame.h - top - bottom - gap) / 2
    top, bottom = top + extra, bottom + extra
    grid_h = top + bottom + gap
    grid = centered(frame, grid_w, grid_h)
    layout = Layout(grid, {}, {})
    for index, item in enumerate(items):
        x = grid.x if index % 2 == 0 else grid.right - col
        y, h = (grid.y, top) if index < 2 else (grid.bottom - bottom, bottom)
        layout.nodes[item.metrics.node.id] = Placement(item, Box(x, y, col, h))
    return layout


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Keep both the rectangular grid and the disc centered between axis labels."""
    captions = _captions(spec)
    horizontal = [v for k, v in captions.items() if k.startswith("x")]
    vertical = [v for k, v in captions.items() if k.startswith("y")]
    margin_x = max((v.width for v in horizontal), default=0)
    margin_y = max((v.height for v in vertical), default=0)
    width = max([spec.frame.w - 2 * margin_x, *(v.width for v in vertical)])
    height = max([spec.frame.h - 2 * margin_y, *(v.height for v in horizontal)])
    frame = centered(spec.frame, width, height)
    if spec.variant == "quarter-circular":
        from . import circular

        layout = circular.solve(spec, frame)
    else:
        layout = _grid(spec, metrics, frame)
    if spec.axes is not None:
        grid = layout.bounds
        layout.bounds = centered(grid, grid.w + 2 * margin_x, grid.h + 2 * margin_y)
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
