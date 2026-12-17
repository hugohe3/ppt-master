#!/usr/bin/env python3
"""
PPT Master - Relation Labels

Fit editable pills on measured connector paths without obscuring neighboring routes.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input network.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt

from .colors import readable, tint_toward
from .cycle import _center, _segment_scale
from .geometry import ARROW_CLEARANCE, Layout, Placement
from .measure import Item, fit, measure
from .spec import (
    Box,
    Edge,
    Node,
    Spec,
)


def measure_labels(spec: Spec) -> dict[Edge, Item]:
    """Keep a short edge label on one line at the theme body size."""
    result = {}
    for i, edge in enumerate(spec.edges):
        options = spec.edge_options[edge]
        if "label" not in options:
            continue
        theme = spec.theme
        accent = options.get("accent", theme.connector)
        node = Node(id=f"edge-{i}", item_style="pill", accent=accent, fill=theme.surface,
                    body=options["label"], text_color=readable(accent, theme.surface))
        metrics = measure(node, theme)
        width = metrics.preferred - metrics.left - metrics.right
        metrics.left = metrics.right = 0.65 * theme.body_size
        result[edge] = fit(metrics, theme, width + 2 * metrics.left, padding=0.25 * theme.body_size)
    return result


def _candidates(route, item):
    # Prefer a midpoint on the longest leg, then shift without detaching the pill.
    segments = list(zip(route, route[1:]))
    for a, b in sorted(segments, key=lambda ends: -math.dist(*ends)):
        for t in (0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8):
            x, y = (p + (q - p) * t for p, q in zip(a, b))
            yield Placement(item, Box(x - item.width / 2, y - item.height / 2, item.width, item.height))


def _clear(layout, edge, label):
    from .verify import _contains, _overlap

    box = label.box
    if not _contains(layout.bounds, box):
        return False
    if any(_overlap(box, n.box, margin=4) for n in layout.nodes.values()):
        return False
    if any(_overlap(box, n.box, margin=5) for n in layout.labels if n is not label):
        return False
    for other, path in layout.routes.items():
        if other == edge:
            for point in (path[0], path[-1]):
                tip = Box(*point, 0, 0)
                if _overlap(box, tip, margin=ARROW_CLEARANCE):
                    return False
            continue
        if any(_segment_scale(a, b, _center(box), label.item) > 1 for a, b in zip(path, path[1:])):
            return False
    return True


def place(layout: Layout, labels: dict[Edge, Item]) -> bool:
    """Assign the most constrained pills first, then restore input order."""
    result = {}

    def slack(edge):
        return math.dist(layout.routes[edge][0], layout.routes[edge][-1]) - labels[edge].width

    for edge in sorted(labels, key=slack):
        for label in _candidates(layout.routes[edge], labels[edge]):
            if _clear(layout, edge, label):
                result[edge] = label
                layout.labels.append(label)
                break
        else:
            return False
    layout.labels = [result[edge] for edge in labels]
    return True


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Check the final native path against every other edge's caption."""
    edges = [e for e in spec.edges if "label" in spec.edge_options[e]]
    if len(layout.labels) != len(edges):
        return [{"message": "No room for all edge labels. Shorten labels or enlarge the frame."}]
    return [{"edge": e, "message": "Edge label obscures a connector or node"}
            for e, pill in zip(edges, layout.labels) if not _clear(layout, e, pill)]


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Paint all labels above the connectors on the slide surface."""
    from .items import _rect_attrs, paint_content

    for label in layout.labels:
        node = label.item.metrics.node
        border = tint_toward(node.accent, node.fill, 0.67)
        ET.SubElement(group, "rect", _rect_attrs(label.box), rx=fmt(label.box.h / 2),
                      fill=node.fill, stroke=border)
        paint_content(group, label, spec.theme)
