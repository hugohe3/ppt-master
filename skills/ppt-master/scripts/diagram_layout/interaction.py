#!/usr/bin/env python3
"""
PPT Master - Interaction Sequence

Place numbered messages on native arrows between two or three actor lifelines.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input interaction.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from dataclasses import replace
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt

from . import medallion
from .colors import contrast_text, tint_toward
from .geometry import (
    ARROW_CLEARANCE,
    Layout,
    Placement,
    centered,
    projected_route,
)
from .measure import (
    Item,
    Metrics,
    _block,
    fit,
)
from .milestones import _connector
from .spec import (
    Box,
    Spec,
    _fields,
    _node,
    _string,
)
from .spec_inputs import _subtitle


def parse(spec: Spec, raw: dict, default_style: str) -> None:
    """Key routes by step so repeated messages between the same actors survive."""
    actors = raw.get("actors")
    if spec.direction != "horizontal":
        raise ValueError("interaction requires horizontal messages")
    if not isinstance(actors, list) or not 2 <= len(actors) <= 3:
        raise ValueError("Supply 2 to 3 actors")
    if "steps" in raw and "interactions" in raw:
        raise ValueError("Supply steps or interactions, not both")
    steps = raw.get("steps", raw.get("interactions"))
    if not isinstance(steps, list) or not 2 <= len(steps) <= 7:
        raise ValueError("Supply 2 to 7 steps (or interactions)")

    spec.actor_count = len(actors)
    for i, actor in enumerate(actors):
        path = f"actors[{i}]"
        _fields(actor, ("id", "title", "subtitle", "icon", "stroke_width", "accent", "alt"), path)
        header = _subtitle(actor, path)
        if "icon" not in header:
            header["badge"] = chr(ord("A") + i)
        spec.nodes.append(_node(header, i, spec, "badge-card"))
    accents = {n.id: n.accent for n in spec.nodes}
    for i, step in enumerate(steps):
        path = f"steps[{i}]"
        _fields(step, ("id", "from", "to", "title", "body", "badge", "bidirectional", "alt"), path)
        row = dict(step)
        _string(row.get("title"), path + ".title")
        a, b = (_string(row.pop(k, None), f"{path}.{k}") for k in ("from", "to"))
        if a not in accents or b not in accents or a == b:
            raise ValueError(f"{path}: from and to must name two distinct actors")
        both = row.pop("bidirectional", False)
        if type(both) is not bool:
            raise ValueError(f"{path}.bidirectional must be a boolean")
        row.setdefault("badge", f"{i + 1:02d}")
        row.update(accent=accents[a], fill=spec.theme.surface)
        node = _node(row, len(spec.nodes), spec, "badge-card")
        spec.nodes.append(node)
        spec.messages.append((a, b, both))
        edge = (node.id, b)
        spec.edges.append(edge)
        spec.edge_options[edge] = dict(accent=node.accent, bidirectional=both)


def _message_metrics(m, theme):
    """Replace the card's title-sized seal with a compact numbered cap."""
    size = theme.body_size
    small = replace(theme, title_size=size)
    d = medallion.diameter(m.node, small, 1, max(ARROW_CLEARANCE, 1.9 * size))
    left, right = d + size * 0.6, d / 2
    minimum = m.minimum - m.left - m.right + left + right
    return replace(m, minimum=minimum, left=left, right=right, diameter=d)


def _callout(m, theme, limit):
    """Wrap the description independently of the smaller title pill."""
    node = m.node
    size = theme.body_size
    d = m.diameter
    inset = m.left + m.right
    title = _block("title", node.title, theme, limit - inset)
    body = _block("body", node.body, theme, limit) if node.body else None
    pill_w = inset + title.width * 1.05
    pill_h = max(d, title.envelope().h + size * 0.4)
    width = max(pill_w, body.width * 1.05 if body else 0)
    seal = Box((width - pill_w) / 2, (pill_h - d) / 2, d, d)
    title.x = seal.x + m.left
    title.baseline = (pill_h - title.envelope().h) / 2 + 0.85 * title.size
    blocks = [title]
    height = pill_h
    if body:
        body.anchor = "middle"
        body.x = width / 2
        body.baseline = height + size * 0.35 + 0.85 * size
        height = body.envelope().bottom
        blocks.append(body)
    return Item(m, width, height, Box(0, 0, width, height), blocks, None, seal, pill_h)


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Reserve one lane interval for each pill, including cross-lane messages."""
    count, theme, frame = spec.actor_count, spec.theme, spec.frame
    heads = metrics[:count]
    rows = [_message_metrics(m, theme) for m in metrics[count:]]
    clearance = max(2 * ARROW_CLEARANCE, spec.gap)
    min_pitch = max(m.minimum for m in rows) + 2 * clearance
    limit = min((frame.w - (count - 1) * clearance) / count, frame.w - (count - 1) * min_pitch)
    target = max(frame.w / (count + 1.5), max(m.preferred for m in heads))
    width = max(max(m.minimum for m in heads), min(target, limit))
    actors = [fit(m, theme, width) for m in heads]
    head_h = max(item.height for item in actors)
    pitch = max(min_pitch, width + clearance, (frame.w - width) / (count - 1))
    calls = [_callout(m, theme, pitch - 2 * clearance) for m in rows]
    height = head_h + sum(item.height for item in calls)
    spaces = len(rows) + 1
    gap = max(4, theme.body_size * 0.34, (frame.h - height) / spaces)
    area = centered(frame, width + (count - 1) * pitch, height + spaces * gap)
    layout = Layout(area, {}, {})
    for i, item in enumerate(actors):
        # Center the heading on its lifeline, yielding to the icon on long lines.
        span = max(block.width for block in item.blocks)
        for block in item.blocks:
            block.anchor = "middle"
            block.x = max(width / 2, item.safe.x + span / 2)
        box = Box(area.x + i * pitch, area.y, width, head_h)
        layout.nodes[item.metrics.node.id] = Placement(item, box)
    y = area.y + head_h + gap
    for item, edge, (a, b, _) in zip(calls, spec.edges, spec.messages):
        start, end = (layout.nodes[key].port("bottom")[0] for key in (a, b))
        sign = 1 if start < end else -1
        cx = start + sign * pitch / 2
        box = Box(cx - item.width / 2, y, item.width, item.height)
        layout.nodes[item.metrics.node.id] = Placement(item, box)
        line = y + item.divider / 2
        layout.routes[edge] = [(start + sign * 4, line), (end - sign * 4, line)]
        y = box.bottom + gap
    return layout


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Keep native arrowheads and dashed lifelines outside every callout."""
    from .verify import _path_issues

    issues = []
    axes = {n.id: layout.nodes[n.id].port("bottom")[0] for n in spec.nodes[:spec.actor_count]}
    for edge, (a, b, _) in zip(spec.edges, spec.messages):
        item, box, _ = layout.nodes[edge[0]]
        route = projected_route(layout.routes[edge])
        (start, y), (end, _) = route
        if (abs(start - axes[a]) > 5 or abs(end - axes[b]) > 5
                or abs(y - box.y - item.divider / 2) > 0.01
                or box.x - min(start, end) < ARROW_CLEARANCE
                or max(start, end) - box.right < ARROW_CLEARANCE
                or any(box.x - 2 < x < box.right + 2 for x in axes.values())):
            issues.append({"edge": edge, "message": "message misses its lane or obscures an arrowhead"})
        issues.extend({"edge": edge, "message": msg} for msg in _path_issues(spec, layout, edge, route))
    return issues


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Paint one continuous lifeline per actor and one opaque pill per arrow."""
    from .items import _item, _rect_attrs, paint_content

    theme = spec.theme
    small = replace(theme, title_size=theme.body_size)
    for i, node in enumerate(spec.nodes, 1):
        placed = layout.nodes[node.id]
        if i <= spec.actor_count:
            x, y = placed.port("bottom")
            color = tint_toward(node.accent, theme.surface, 0.55)
            _connector(group, f"{spec.id}--shape-{i}", f"{node.id} lifeline", x, y, x,
                       layout.bounds.bottom, color, **{"stroke-dasharray": "7 6"})
            _item(group, placed, i, spec)
            continue
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{i}")
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        item, box, _ = placed
        seal = item.seal
        r = seal.w / 2
        pill = Box(box.x + seal.x, box.y + 0.5, box.w - 2 * seal.x - 0.5, item.divider - 1)
        ET.SubElement(part, "rect", _rect_attrs(pill), rx=fmt(r), fill=node.fill, stroke=node.accent)
        medallion.paint(part, node, small, i, pill.x + r, box.y + item.divider / 2, seal.w,
                        node.accent, contrast_text(node.accent))
        paint_content(part, placed, theme, ensure_contrast=True)
