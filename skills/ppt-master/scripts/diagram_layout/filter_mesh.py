#!/usr/bin/env python3
"""
PPT Master - Filter Mesh

Converge input badges through perforated gates and fan out to outcome cards.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input filters.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from dataclasses import replace
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt

from . import medallion
from .colors import contrast_text, readable, tint_toward
from .geometry import (
    ARROW_CLEARANCE,
    Layout,
    Placement,
    centered,
    projected_route,
)
from .measure import Metrics, fit
from .spec import (
    Box,
    Spec,
    _fields,
    _node,
    _string,
)


def _groups(spec, items):
    stop = spec.split_at + spec.filter_count
    return items[:spec.split_at], items[spec.split_at:stop], items[stop:]


def parse(spec: Spec, raw: dict, default_style: str) -> None:
    """Normalize each bank and connect neighboring gates in input order."""
    if spec.direction != "horizontal":
        raise ValueError("filter-mesh requires a horizontal sequence")
    for key, low, high, style in (("inputs", 3, 6, "badge-card"), ("filters", 1, 3, "icon-medallion"),
                                   ("outputs", 1, 3, "card")):
        rows = raw.get(key)
        if not isinstance(rows, list) or not low <= len(rows) <= high:
            raise ValueError(f"Supply {low} to {high} {key}")
        for i, row in enumerate(rows):
            path = f"{key}[{i}]"
            _fields(row, ("id", "title", "body", "badge", "icon", "stroke_width", "accent", "alt"), path)
            _string(row.get("title"), path + ".title")
            node = _node(row, len(spec.nodes), spec, style)
            if key != "outputs" and not (node.icon or node.badge):
                node.badge = f"{i + 1:02d}"
            if key == "filters":
                node.fill = node.accent
                node.text_color = contrast_text(node.fill)
            spec.nodes.append(node)
    spec.split_at = len(raw["inputs"])
    spec.filter_count = len(raw["filters"])
    inputs, gates, outputs = _groups(spec, spec.nodes)
    for a, b in ([(n, gates[0]) for n in inputs] + list(zip(gates, gates[1:]))
                 + [(gates[-1], n) for n in outputs]):
        edge = (a.id, b.id)
        spec.edges.append(edge)
        spec.edge_options[edge] = dict(accent=b.accent if b in outputs else a.accent)


def _widths(spec, columns):
    """Spend the available width on unwrapped captions before extending the rails."""
    rails = len(columns) - 1
    minima = [max(m.minimum for m in col) for col in columns]
    preferred = [max(m.preferred for m in col) for col in columns]
    free = (spec.frame.w - sum(preferred)) / rails
    gap = max(spec.gap, 2 * ARROW_CLEARANCE + 20, min(spec.frame.w * 0.085, free))
    available = max(0, spec.frame.w - rails * gap - sum(minima))
    # Wrapping a whole bank costs more height than wrapping a single gate.
    # Share space by item count, handing each saturated column's surplus on.
    weights = [len(col) for col in columns]
    remaining = sum(weights)
    widths = minima.copy()
    wants = [(p - m) / n for p, m, n in zip(preferred, minima, weights)]
    for i in sorted(range(len(columns)), key=wants.__getitem__):
        add = min(wants[i], available / remaining) * weights[i]
        widths[i] += add
        available -= add
        remaining -= weights[i]
    return [w + available / len(columns) for w in widths], gap


def _stack(layout, items, x, extent, minimum_gap):
    """Center a bank of unequal cards around the axis of the pipeline."""
    count = len(items)
    total = sum(item.height for item in items)
    gap = max(minimum_gap, (extent - total) / max(1, count - 1))
    y = layout.bounds.y + (layout.bounds.h - total - (count - 1) * gap) / 2
    for item in items:
        box = Box(x, y, item.width, item.height)
        layout.nodes[item.metrics.node.id] = Placement(item, box)
        y = box.bottom + gap


def _branches(layout, items, gate, entering):
    """Assign outer routes the rails nearest the gate to avoid shared trunks."""
    cx, cy = gate.port("left" if entering else "right")
    count = len(items)
    for i, item in enumerate(items):
        node = item.metrics.node
        x, y = layout.nodes[node.id].port("right" if entering else "left")
        offset = i - (count - 1) / 2
        port_y = cy + offset * gate.box.h * 0.62 / count
        # Order by actual travel direction. Unequal cards can shift the
        # center of a bank far enough to put both middle bends on one side.
        inset = abs(cx - x) / 2 + (offset if y < port_y else -offset) * 4
        rail = cx - inset if entering else cx + inset
        points = [(x, y), (rail, y), (rail, port_y), (cx, port_y)]
        key = (node.id, gate.item.metrics.node.id)
        layout.routes[key if entering else key[::-1]] = points if entering else points[::-1]


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Reserve both banks, then fit the decreasing gate heights around their text."""
    inputs, gates, outputs = _groups(spec, metrics)
    columns = [inputs, *[[g] for g in gates], outputs]
    widths, gap = _widths(spec, columns)
    theme, frame = spec.theme, spec.frame
    unit = theme.body_size
    left = [fit(m, theme, widths[0]) for m in inputs]
    middle = [fit(m, theme, width) for m, width in zip(gates, widths[1:-1])]
    right = [fit(m, theme, widths[-1], center=True, padding=1.25 * unit) for m in outputs]
    row_gap = max(3, unit * 0.6)
    left_h = sum(m.height for m in left) + row_gap * (len(left) - 1)
    right_h = sum(m.height for m in right) + row_gap * (len(right) - 1)
    gate_h = max(m.height for m in middle) + 5 * unit
    area = centered(frame, sum(widths) + gap * (len(columns) - 1), max(frame.h, left_h, right_h, gate_h))
    layout = Layout(area, {}, {})
    _stack(layout, left, area.x, area.h, row_gap)
    _stack(layout, right, area.right - widths[-1], area.h * 0.74, row_gap)
    x = area.x + widths[0] + gap
    for i, item in enumerate(middle):
        height = max(gate_h, area.h * (0.88 - i * 0.11))
        box = Box(x, area.y + (area.h - height) / 2, item.width, height)
        layout.nodes[item.metrics.node.id] = Placement(item, box)
        x = box.right + gap
    panels = [layout.nodes[m.node.id] for m in gates]
    _branches(layout, left, panels[0], True)
    for a, b in zip(panels, panels[1:]):
        edge = (a.item.metrics.node.id, b.item.metrics.node.id)
        layout.routes[edge] = [a.port("right"), b.port("left")]
    _branches(layout, right, panels[-1], False)
    return layout


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Check native rails against all other cards and the reserved mesh strips."""
    from .verify import _conflicts, _path_issues

    routes = {edge: projected_route(path) for edge, path in layout.routes.items()}
    issues = list(_conflicts(spec, routes, {}))
    for edge, path in routes.items():
        issues.extend({"edge": edge, "message": msg} for msg in _path_issues(spec, layout, edge, path))
    for node in _groups(spec, spec.nodes)[1]:
        placed = layout.nodes[node.id]
        if placed.box.h - placed.item.height < 5 * spec.theme.body_size - 1e-6:
            issues.append({"node": node.id, "message": "gate content crosses perforations"})
    return issues


def _mesh(group, spec, placed, index):
    from .items import _rect_attrs, _shadow, paint_content

    item, box, _ = placed
    node, theme = item.metrics.node, spec.theme
    ink = node.text_color
    unit = theme.body_size
    radius = fmt(min(box.w / 4, 1.2 * unit))
    base = tint_toward(node.fill, "#000000", 0.17)
    panel = ET.SubElement(group, "rect", _rect_attrs(box), rx=radius, fill=base)
    _shadow(panel, spec)
    face = box._replace(h=box.h - unit * 0.4)
    ET.SubElement(group, "rect", _rect_attrs(face), rx=radius, fill=node.fill)
    # Mirror two staggered rows of perforations above and below the label.
    pitch = box.w / 9
    for y, sign in ((face.y, 1), (face.bottom, -1)):
        for row in range(2):
            cy = y + sign * unit * (0.84 + row * 0.64)
            for i in range(7 - row):
                cx = box.x + pitch * (i + 1.5 + row / 2)
                tick = Box(cx - pitch * 0.24, cy - unit * 0.1, pitch * 0.48, unit * 0.2)
                ET.SubElement(group, "rect", _rect_attrs(tick), rx=fmt(unit * 0.1),
                              fill=tint_toward(ink, node.fill, 0.53))
    x, y = placed.content_origin()
    seal = item.seal
    r = seal.w / 2
    medallion.paint(group, node, theme, index, x + seal.x + r, y + seal.y + r, seal.w,
                    ink, readable(node.accent, ink))
    # The optional badge alongside an icon also sits on the colored gate.
    paint_content(group, placed, replace(theme, surface=node.fill))


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Group the mesh and all of its editable content into one gate."""
    from .items import _item, _rect_attrs, _shadow, paint_content

    for index, node in enumerate(spec.nodes, 1):
        placed = layout.nodes[node.id]
        if index <= spec.split_at:
            _item(group, placed, index, spec)
            continue
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{index}")
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        if index <= spec.split_at + spec.filter_count:
            _mesh(part, spec, placed, index)
            continue
        box = placed.box
        inset = Box(box.x + 1, box.y + 1, box.w - 2, box.h - 2)
        card = ET.SubElement(part, "rect", _rect_attrs(inset), fill=node.fill, rx="14", stroke=node.accent)
        card.set("stroke-width", "2")
        _shadow(card, spec)
        paint_content(part, placed, spec.theme, title_color=node.accent, ensure_contrast=True)
