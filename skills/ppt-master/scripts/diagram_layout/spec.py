#!/usr/bin/env python3
"""
PPT Master - Diagram Specification

Validate the caller's theme, nodes and topology before measuring any text.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input diagram.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from compact_svg_styles import is_canonical_presentation_value
from svg_finalize.embed_icons import resolve_icon_path
from svg_to_pptx.drawingml.utils import font_px_to_hpt


STYLES = ("card", "top-rule", "left-accent", "pill", "chevron", "homePlate", "minimal-line")
DIRECTIONS = {"sequence": ("horizontal", "vertical", "switchback"),
              "hierarchy": ("top-down", "left-right")}
CONNECTORS = {"sequence": ("arrow", "line", "interlock", "none"),
              "hierarchy": ("elbow", "elbow-arrow")}
SIZINGS = ("content", "equal")
PRESETS = ("chevron", "homePlate")
_ICONS = Path(__file__).resolve().parents[2] / "templates" / "icons"
_XML_INVALID_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
Edge = tuple[str, str]


class Box(NamedTuple):
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h


@dataclass
class Theme:
    font_family: str
    title_font_family: str
    title_size: float
    body_size: float
    surface: str
    accent: str
    text: str
    secondary_text: str
    border: str
    connector: str


@dataclass
class Node:
    id: str
    item_style: str
    accent: str
    fill: str
    title: str = ""
    body: str = ""
    badge: str = ""
    icon: str = ""
    stroke_width: float | None = None
    text_color: str = ""
    alt: str = ""


@dataclass
class Spec:
    id: str
    kind: str
    frame: Box
    theme: Theme
    nodes: list[Node]
    edges: list[Edge]
    depth: dict[str, int]
    direction: str
    connector: str
    sizing: str
    per_row: int | None
    gap: float
    row_gap: float
    level_gap: float


def _fields(raw, allowed, path):
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be an object")
    extra = raw.keys() - set(allowed)
    if extra:
        raise ValueError(f"{path}: unknown fields {sorted(extra)}")


def _string(value, path):
    if not isinstance(value, str) or not value.strip() or _XML_INVALID_RE.search(value):
        raise ValueError(f"{path} must be a nonempty XML-safe string")
    return value


def _choice(value, choices, path):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{path} must be one of {', '.join(choices)}")
    return value


def _number(value, path, *, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{path} must be a finite number")
    if value < 0 or (positive and not value):
        raise ValueError(f"{path} must be {'positive' if positive else 'nonnegative'}")
    return value


def _color(value, path):
    if not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
        raise ValueError(f"{path} must be a #RRGGBB color")
    return value


def _theme(raw):
    _fields(raw, {*Theme.__annotations__, "bg"}, "theme")
    values = dict(raw)
    for key, fallback in (("surface", "bg"), ("connector", "border"), ("border", "connector"),
                          ("title_font_family", "font_family")):
        values.setdefault(key, raw.get(fallback))
    for key, value in values.items():
        path = "theme." + key
        if key.endswith("_family"):
            _string(value, path)
            if not is_canonical_presentation_value(value, property_name="font-family"):
                raise ValueError(f"{path} must be a literal font family")
        elif key.endswith("_size"):
            font_px_to_hpt(_number(value, path, positive=True))
        else:
            _color(value, path)
    values.pop("bg", None)
    for key in Theme.__annotations__:
        if key not in values:
            raise ValueError(f"Missing theme.{key}")
    return Theme(**values)


def _node(raw, index, theme, default_style):
    path = f"nodes[{index}]"
    _fields(raw, Node.__annotations__, path)
    key = _string(raw.get("id"), path + ".id")
    path += f" ({key})"
    if key != key.strip():
        raise ValueError(f"{path}.id must not have surrounding whitespace")
    style = _choice(raw.get("item_style", default_style), STYLES, path + ".item_style")
    if not ("title" in raw or "body" in raw):
        raise ValueError(f"{path} needs a title or body")
    for name in ("title", "body", "badge", "alt", "icon"):
        if name in raw:
            _string(raw[name], path + "." + name)
    for name in ("accent", "fill", "text_color"):
        if name in raw:
            _color(raw[name], path + "." + name)
    if "icon" in raw:
        icon, _ = resolve_icon_path(raw["icon"], _ICONS)
        if not icon.is_file():
            raise ValueError(f"{path}: unknown bundled icon {raw['icon']!r}")
    if "stroke_width" in raw:
        width = _number(raw["stroke_width"], path + ".stroke_width")
        if not raw.get("icon", "").startswith("tabler-outline/") or width not in (1.5, 2, 3):
            raise ValueError(f"{path}: stroke_width requires tabler-outline and 1.5, 2 or 3")
    defaults = dict(item_style=style, accent=theme.accent,
                    fill="none" if style == "minimal-line" else theme.surface)
    return Node(**{**defaults, **raw})


def _flatten(tree):
    nodes, edges = [], []
    stack = [(None, tree)]
    while stack:
        parent, item = stack.pop()
        if not isinstance(item, dict) or not isinstance(item.get("children", []), list):
            raise ValueError("tree requires node objects with optional children arrays")
        node = dict(item)
        children = node.pop("children", [])
        key = _string(node.get("id"), "tree node id")
        nodes.append(node)
        if parent is not None:
            edges.append([parent, key])
        stack.extend((key, child) for child in reversed(children))
    return nodes, edges


def _hierarchy_edges(raw, ids, root):
    if not isinstance(raw, list) or (len(ids) > 1 and not raw):
        raise ValueError("hierarchy requires edges between nodes")
    children = {key: [] for key in ids}
    parents = {key: [] for key in ids}
    edges = []
    for i, pair in enumerate(raw):
        if isinstance(pair, dict):
            names = ("from", "to") if "from" in pair else ("source", "target")
            _fields(pair, names, f"edges[{i}]")
            pair = [pair.get(name) for name in names]
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(s, str) for s in pair):
            raise ValueError(f"edges[{i}] must be a pair of node ids")
        a, b = pair
        if a not in ids or b not in ids:
            raise ValueError(f"edges[{i}] {a} -> {b} references an unknown node")
        if b in children[a]:
            raise ValueError(f"Duplicate edge {a} -> {b}")
        children[a].append(b)
        parents[b].append(a)
        edges.append((a, b))

    # Kahn's algorithm also accepts several upstream sources sharing one outcome.
    degree = {key: len(values) for key, values in parents.items()}
    queue = deque(key for key in ids if not degree[key])
    depth = dict.fromkeys(ids, 0)
    while queue:
        parent = queue.popleft()
        for key in children[parent]:
            depth[key] = max(depth[key], depth[parent] + 1)
            degree[key] -= 1
            if not degree[key]:
                queue.append(key)
    if any(degree.values()):
        raise ValueError(f"Cycle in hierarchy involving {[k for k in ids if degree[k]]}")
    if root is not None and [k for k in ids if not parents[k]] != [root]:
        raise ValueError(f"root {root!r} must be the unique source")
    seen = set()
    queue.append(ids[0])
    while queue:
        key = queue.popleft()
        if key not in seen:
            seen.add(key)
            queue.extend(children[key] + parents[key])
    if len(seen) != len(ids):
        raise ValueError(f"Disconnected nodes: {sorted(set(ids) - seen)}")
    return edges, depth


def parse_spec(raw: dict) -> Spec:
    """Normalize nested trees and implicit sequence edges without changing node order."""
    if not isinstance(raw, dict):
        raise ValueError("Expected a diagram object")
    kind = _choice(raw.get("kind"), DIRECTIONS, "kind")
    sequence = kind == "sequence"
    options = {"sizing", "per_row", "row_gap"} if sequence else {"edges", "root", "tree", "level_gap"}
    _fields(raw, options | {"kind", "id", "theme", "frame", "nodes", "connector", "item_style",
                            "gap", "direction"}, "diagram")
    key = _string(raw.get("id"), "id")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:-]*", key):
        raise ValueError("id must be a valid SVG identifier")
    if re.search(r"--(?:(?:node|shape|edge)-[0-9]+|arrow)$", key):
        raise ValueError("id uses a reserved diagram suffix")
    frame = raw.get("frame")
    if not isinstance(frame, list) or len(frame) != 4:
        raise ValueError("frame must be [x, y, width, height]")
    box = Box(*(_number(n, f"frame[{i}]", positive=i >= 2) for i, n in enumerate(frame)))
    theme = _theme(raw.get("theme"))
    style = _choice(raw.get("item_style"), STYLES, "item_style")
    direction = _choice(raw.get("direction", DIRECTIONS[kind][0]), DIRECTIONS[kind], "direction")
    connector = _choice(raw.get("connector", CONNECTORS[kind][0]), CONNECTORS[kind], "connector")
    sizing = _choice(raw.get("sizing", "content"), SIZINGS, "sizing")
    per_row = raw.get("per_row")
    if "per_row" in raw and (direction != "switchback" or type(per_row) is not int or per_row < 2):
        raise ValueError("per_row requires switchback and an integer >= 2")

    items, pairs = raw.get("nodes"), raw.get("edges", [])
    if "tree" in raw:
        if raw.keys() & {"nodes", "edges", "root"}:
            raise ValueError("Use tree alone or nodes + edges with optional root")
        items, pairs = _flatten(raw["tree"])
    if not isinstance(items, list) or not items:
        raise ValueError("nodes must be a nonempty array")
    nodes = [_node(item, i, theme, style) for i, item in enumerate(items)]
    ids = [node.id for node in nodes]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Duplicate node id: {next(k for k in ids if ids.count(k) > 1)}")
    root = _string(raw["root"], "root") if "root" in raw else None
    if sequence:
        edges, depth = list(zip(ids, ids[1:])), {}
    else:
        edges, depth = _hierarchy_edges(pairs, ids, root)
    if connector == "interlock" and (
        direction != "horizontal" or any(n.item_style not in PRESETS for n in nodes)
    ):
        raise ValueError("interlock requires horizontal chevron or homePlate nodes")
    gap = _number(raw.get("gap", 6 if connector == "interlock" else 28), "gap")
    return Spec(id=key, kind=kind, frame=box, theme=theme, nodes=nodes, edges=edges, depth=depth,
                direction=direction, connector=connector, sizing=sizing, per_row=per_row,
                gap=gap, row_gap=_number(raw.get("row_gap", 36), "row_gap"),
                level_gap=_number(raw.get("level_gap", 48), "level_gap"))
