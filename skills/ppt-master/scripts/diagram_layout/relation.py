#!/usr/bin/env python3
"""
PPT Master - Relation Networks

Normalize graph inputs and clip directed chords to measured nodes on a ring or force layout.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input network.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import replace
from itertools import combinations
from xml.etree import ElementTree as ET

from . import cycle, relation_labels
from .geometry import (
    ARROW_CLEARANCE,
    Layout,
    LayoutError,
    centered,
    projected_route,
)
from .measure import Metrics
from .spec import (
    STYLES,
    Spec,
    _choice,
    _color,
    _dag,
    _fields,
    _node,
    _string,
)


NETWORK_STYLES = ("icon-medallion", "badge-card", "pill", "card")


def _edges(spec, raw, ids):
    if not isinstance(raw, list) or not raw:
        raise ValueError("Provide a nonempty edges array")
    network = spec.variant == "network"
    for i, edge in enumerate(raw):
        path = f"edges[{i}]"
        if isinstance(edge, list) and len(edge) == 2:
            edge = {"from": edge[0], "to": edge[1]}
        fields = {"from", "to", "label"}
        if network:
            fields.update(("bidirectional", "dashed", "accent"))
        _fields(edge, fields, path)
        a, b = (_string(edge.get(k), f"{path}.{k}") for k in ("from", "to"))
        if a not in ids or b not in ids:
            raise ValueError(f"{path} references an unknown node")
        if a == b or (a, b) in spec.edge_options:
            raise ValueError(f"{path} is a self-loop or duplicate edge")
        if network and (b, a) in spec.edge_options:
            raise ValueError(f"Combine opposite edges between {a} and {b} with bidirectional=true")
        options = {k: v for k, v in edge.items() if k not in ("from", "to")}
        for flag in ("bidirectional", "dashed"):
            if flag in options and type(options[flag]) is not bool:
                raise ValueError(f"{path}.{flag} must be a boolean")
        if "accent" in options:
            options["accent"] = _color(options["accent"], f"{path}.accent")
        if "label" in options and len(_string(options["label"], f"{path}.label").splitlines()) != 1:
            raise ValueError(f"{path}.label must fit on one line")
        spec.edge_options[a, b] = options
    spec.edges = list(spec.edge_options)
    if not network:
        spec.edges, spec.depth = _dag([list(edge) for edge in spec.edges], ids, hierarchy=False)


def parse(spec: Spec, raw: dict, default_style: str) -> None:
    """Resolve optional hub flags and reuse the longest-path DAG ranker."""
    network = spec.variant == "network"
    limit = 12 if network else 14
    nodes = raw.get("nodes")
    if not isinstance(nodes, list) or not 3 <= len(nodes) <= limit:
        raise ValueError(f"{spec.variant} needs 3 to {limit} nodes")
    if network and "direction" in raw:
        raise ValueError("direction requires dagre-flow")
    if not network and raw.keys() & {"center", "layout"}:
        raise ValueError("center and layout require a network")
    spec.connector = "arrow" if network else "elbow-arrow"
    if "center" in raw:
        spec.center = _string(raw["center"], "center")
    for i, source in enumerate(nodes):
        path = f"nodes[{i}]"
        if not isinstance(source, dict) or "title" not in source:
            raise ValueError(f"{path} needs a title")
        item = source.copy()
        key = _string(item.get("id"), f"{path}.id")
        if network:
            _choice(item.get("item_style", default_style), NETWORK_STYLES, path + ".item_style")
            for flag in ("hub", "center"):
                value = item.pop(flag, False)
                if type(value) is not bool:
                    raise ValueError(f"{path}.{flag} must be a boolean")
                if value:
                    if spec.center is not None and key != spec.center:
                        raise ValueError("Choose only one network hub")
                    spec.center = key
        elif "shape" in item:
            _choice(item.pop("shape"), ("diamond",), path + ".shape")
            _choice(item.get("item_style", default_style), STYLES, path + ".item_style")
            spec.diamonds.add(key)
            item["item_style"] = "card"
        spec.nodes.append(_node(item, i, spec, default_style))
    ids = [node.id for node in spec.nodes]
    _edges(spec, raw.get("edges"), ids)
    if network:
        default = "hub" if spec.center else "ring"
        spec.layout = _choice(raw.get("layout", default), ("ring", "hub", "force"), "layout")
        if spec.center and spec.center not in ids:
            raise ValueError("center must reference an existing node")
        if spec.layout == "hub" and spec.center is None:
            degree = Counter(key for edge in spec.edges for key in edge)
            spec.center = max(ids, key=lambda k: degree[k])


def _relax(spec, points):
    """Relax a fixed seed with spring attraction and pairwise repulsion."""
    points = points.copy()
    for step in range(60):
        delta = {k: [0.0, 0.0] for k in points}
        for a, b in combinations(points, 2):
            dx, dy = (p - q for p, q in zip(points[a], points[b]))
            distance = max(0.01, math.hypot(dx, dy))
            linked = (a, b) in spec.edge_options or (b, a) in spec.edge_options
            force = 0.15 / distance ** 2 - (0.55 if linked else 0.08)
            for i, value in enumerate((dx, dy)):
                delta[a][i] += value * force
                delta[b][i] -= value * force
        for key, vector in delta.items():
            if key != spec.center:
                scale = min(0.1, (60 - step) * 0.002 / max(0.01, math.hypot(*vector)))
                points[key] = tuple(v + scale * d for v, d in zip(points[key], vector))
    return points


def _seeds(spec):
    hub = spec.center if spec.layout != "ring" else None
    keys = [node.id for node in spec.nodes if node.id != hub]
    # An edge between antipodal peers can hit the central node at every scale.
    # Also try local transpositions before reporting an obstructed network.
    orders = [keys]
    if hub and len(keys) > 2:
        for i in range(len(keys)):
            order = keys.copy()
            order[i - 1], order[i] = order[i], order[i - 1]
            orders.append(order)
    for order in orders:
        for phase in (0, 0.5, 0.25):
            points = {}
            for i, key in enumerate(order):
                angle = (i + phase) * math.tau / len(order)
                if len(order) == 2:
                    # Leave the hub off the chord between the two outer peers.
                    angle = math.radians(75 + i * 150 + phase * 90)
                points[key] = (math.sin(angle), -math.cos(angle))
            if hub:
                points[hub] = (0, 0)
            if spec.layout == "force" and order is keys:
                yield _relax(spec, points)
            yield points
            if spec.layout == "ring" and order is keys:
                # Bias angular spacing toward dense neighborhoods on congested rings.
                relaxed = _relax(spec, points)
                yield {k: tuple(0.5 * (a + b) for a, b in zip(p, relaxed[k])) for k, p in points.items()}
            elif hub and len(keys) % 2 == 0 and order is keys:
                # Reordering a complete rim leaves antipodal chords. Keep the
                # hub centered and shift the rim off its diameters.
                yield {k: (x + 0.22, y + 0.18) if k != hub else (0, 0) for k, (x, y) in points.items()}


def _stretch(seed, items, frame):
    """Scale each axis to the available space before exact collision resolution."""
    unit = {k: [] for k in seed}
    for axis, extent in enumerate((frame.w, frame.h)):
        size = max(item.width if axis == 0 else item.height for item in items.values())
        span = max(size, extent - size - 12) / 2
        scale = max(abs(p[axis]) for p in seed.values())
        for key, point in seed.items():
            unit[key].append(span * point[axis] / max(0.01, scale))
    return unit


def _badge_port(placed, point):
    """Clip a ray to the outer union of the inset card and its projecting seal."""
    item, box = placed.item, placed.box
    if item.metrics.node.item_style != "badge-card":
        return point
    cx, cy = cycle._center(box)
    left = box.x + item.seal.x + item.seal.w / 2
    radius = min(12.5, (box.right - left) / 2, box.h / 2)
    dx, dy = point[0] - cx, point[1] - cy
    # The measured center lies inside the rounded card. Find the last point
    # on the ray inside its straight sides or a quarter-circle corner.
    low, high = 0.0, 1.0
    for _ in range(20):
        t = (low + high) / 2
        x = cx + t * dx
        u = max(0, left + radius - x, x - box.right + radius)
        v = max(0, abs(t * dy) - box.h / 2 + radius)
        if math.hypot(u, v) <= radius:
            low = t
        else:
            high = t
    if dx < 0:
        # A tangent to the seal can exit the card and enter the disc again.
        distance = cx - left
        length = math.hypot(dx, dy)
        chord = (item.seal_bounds().w / 2) ** 2 - (distance * dy / length) ** 2
        if chord >= 0:
            low = max(low, (math.sqrt(chord) - distance * dx / length) / length)
    return cx + dx * low, cy + dy * low


def _clip(layout):
    for edge, route in layout.routes.items():
        layout.routes[edge] = [_badge_port(layout.nodes[k], p) for k, p in zip(edge, route)]


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Try alternate clock positions and wraps before enlarging the required frame."""
    labels = relation_labels.measure_labels(spec)
    seeds = list(_seeds(spec))
    best, cost = None, math.inf
    heads = 2 if any(o.get("bidirectional") for o in spec.edge_options.values()) else 1
    clearance = heads * ARROW_CLEARANCE
    trial = replace(spec, gap=max(spec.gap, clearance))
    for items in cycle._wraps(spec, metrics):
        for seed in seeds:
            unit = _stretch(seed, items, spec.frame)
            radius = cycle._minimum_radius(trial, items, unit)
            if not math.isfinite(radius):
                continue
            layout = cycle._arrange(trial, items, unit)
            for _ in range(4):
                width, height = layout.bounds.w, layout.bounds.h
                scale = max(width / spec.frame.w, height / spec.frame.h)
                if scale >= cost:
                    break
                _clip(layout)
                if relation_labels.place(layout, labels):
                    if scale <= 1 + 1e-9:
                        return layout
                    best, cost = layout, scale
                    break
                frame = centered(spec.frame, width * 1.35, height * 1.35)
                layout = cycle._arrange(replace(trial, frame=frame), items, unit)
    if best:
        return best
    raise LayoutError("No unobstructed chord or label placement. Enlarge the frame or reorder the nodes.",
                      nodes=[node.id for node in spec.nodes])


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Validate each chord with its own arrow count and measured obstacles."""
    routes = {edge: projected_route(route) for edge, route in layout.routes.items()}
    issues = relation_labels.verify(spec, replace(layout, routes=routes))
    for edge, route in layout.routes.items():
        both = spec.edge_options[edge].get("bidirectional")
        trial = replace(spec, connector="bidirectional" if both else "arrow")
        a, b = (layout.nodes[k] for k in edge)
        chord = cycle._chord(a, b, spec.theme)
        if route != [_badge_port(a, chord[0]), _badge_port(b, chord[1])]:
            issues.append({"edge": edge, "message": "Connector misses node boundary"})
        # The extra distance to the seal lies entirely inside its own node box.
        for message in cycle.route_issues(trial, layout, edge, chord):
            issues.append({"edge": edge, "message": message})
    return issues


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Keep the central node and peripheral labels individually editable."""
    from .items import _item

    relation_labels.render(group, spec, layout)
    for index, node in enumerate(spec.nodes, 1):
        _item(group, layout.nodes[node.id], index, spec)
