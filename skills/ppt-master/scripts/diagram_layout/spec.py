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
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from compact_svg_styles import is_canonical_presentation_value
from fragment_batch import frame_values
from pptx_shapes import OOXML_COORDINATE_MAX
from svg_finalize.embed_icons import resolve_icon_path
from svg_to_pptx.canvas_contract import PPTX_SLIDE_EMU_MAX
from svg_to_pptx.drawingml.utils import EMU_PER_PX, font_px_to_hpt, px_to_emu

from .capabilities import (
    CARD_STYLES,
    INPUTS,
    PROGRESS_STYLES,
    RICH_STYLES,
    SCENES,
    STYLES,
    VARIANTS,
    capability,
)
from .colors import contrast_text, readable, surface


POSITIONS = ("top-left", "top-right", "bottom-left", "bottom-right")
AXIS_LABELS = ("x_low", "x_high", "y_low", "y_high", "x_label", "y_label")
LABEL_MODES = ("side", "inside")
RING_LABEL_MODES = ("outside", "inside")
APEXES = ("flat", "triangle")
SIZINGS = ("content", "equal")
PRESETS = ("chevron", "homePlate")
MAX_PAGE_PX = PPTX_SLIDE_EMU_MAX / EMU_PER_PX
_MAX_PX = OOXML_COORDINATE_MAX / EMU_PER_PX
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
    icon_stroke_width: float
    palette: tuple[str, ...] = ()
    shadow: bool = False

    def primary(self, index: int) -> str:
        return self.palette[index % len(self.palette)] if self.palette else self.accent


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
    value: float = 0
    value_label: str = ""
    done: bool = True
    side: str = ""


@dataclass
class Lane:
    id: str
    label: str
    accent: str
    fill: str
    text_color: str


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
    lanes: list[Lane] = field(default_factory=list)
    lane_of: dict[str, str] = field(default_factory=dict)
    variant: str = ""
    center: str | None = None
    axes: dict[str, str] | None = None
    label_mode: str = ""
    apex: str = ""
    split_at: int = 0
    center_label: str = ""
    column_starts: list[int] = field(default_factory=list)
    layout: str = ""
    edge_options: dict[Edge, dict] = field(default_factory=dict)
    diamonds: set[str] = field(default_factory=set)
    actor_count: int = 0
    messages: list[tuple[str, str, bool]] = field(default_factory=list)
    filter_count: int = 0
    orientation: str = ""
    min_font_size: float = 0
    max_font_size: float = 0


def _fields(raw, allowed, path):
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must be an object")
    extra = raw.keys() - set(allowed)
    if extra:
        raise ValueError(f"{path}: unknown fields {sorted(extra)}")


def _string(value, path):
    if not isinstance(value, str) or not value.strip() or _XML_INVALID_RE.search(value):
        raise ValueError(f"{path} must be a nonempty XML-safe string")
    if (value.endswith(("\r", "\n", "\x85", "\u2028", "\u2029"))
            or any(not line.strip() for line in value.splitlines())):
        raise ValueError(f"{path} cannot contain blank lines")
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
    if value > _MAX_PX:
        raise ValueError(f"{path} exceeds the DrawingML coordinate range")
    return value


def _color(value, path):
    if not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
        raise ValueError(f"{path} must be a #RRGGBB color")
    return value.upper()


def _icon_stroke_width(value, path):
    if _number(value, path) not in (1.5, 2, 3):
        raise ValueError(f"{path} must be 1.5, 2 or 3")
    return value


def _theme(raw):
    _fields(raw, {*Theme.__annotations__, "bg"}, "theme")
    values = dict(raw)
    for key, value in raw.items():
        path = "theme." + key
        if key.endswith("_family"):
            _string(value, path)
            if not is_canonical_presentation_value(value, property_name="font-family"):
                raise ValueError(f"{path} must be a literal font family")
        elif key.endswith("_size"):
            font_px_to_hpt(_number(value, path, positive=True))
        elif key == "icon_stroke_width":
            _icon_stroke_width(value, path)
        elif key == "palette":
            if not isinstance(value, list) or not 2 <= len(value) <= 8:
                raise ValueError("theme.palette must be an array of 2 to 8 colors")
            values[key] = tuple(_color(c, f"{path}[{i}]") for i, c in enumerate(value))
        elif key == "shadow":
            if type(value) is not bool:
                raise ValueError("theme.shadow must be a boolean")
        else:
            values[key] = _color(value, path)
    family = values.setdefault("font_family", "Arial, Microsoft YaHei, sans-serif")
    values.setdefault("title_font_family", family)
    values.setdefault("title_size", 24)
    values.setdefault("body_size", 18)
    values.setdefault("icon_stroke_width", 2)
    bg = values.setdefault("surface", values.pop("bg", "#FFFFFF"))
    dark = contrast_text(bg) == "#FFFFFF"
    values.setdefault("accent", "#38BDF8" if dark else "#097E74")
    values.setdefault("text", readable("#F8FAFC" if dark else "#103145", bg))
    values.setdefault("secondary_text", readable("#CBD5E1" if dark else "#475568", bg))
    border = values.setdefault("border", values.get("connector", "#64748B" if dark else "#B7C7D2"))
    values.setdefault("connector", border)
    return Theme(**values)


def _node(raw, index, spec, default_style):
    theme = spec.theme
    path = f"nodes[{index}]"
    _fields(raw, Node.__annotations__, path)
    key = _string(raw.get("id"), path + ".id")
    path += f" ({key})"
    if key != key.strip():
        raise ValueError(f"{path}.id must not have surrounding whitespace")
    caps = capability(spec.kind, spec.variant)
    style = _choice(raw["item_style"], caps.styles, path + ".item_style") if "item_style" in raw else default_style
    if caps.title_required and "title" not in raw:
        raise ValueError(f"{path} needs a title")
    if not ("title" in raw or "body" in raw):
        raise ValueError(f"{path} needs a title or body")
    for name in ("title", "body", "badge", "alt", "icon", "value_label"):
        if name in raw:
            _string(raw[name], path + "." + name)
    if "value" in raw and _number(raw["value"], path + ".value") > 100:
        raise ValueError(f"{path}.value must be between 0 and 100")
    if "done" in raw and type(raw["done"]) is not bool:
        raise ValueError(f"{path}.done must be a boolean")
    if "value" in raw and style not in PROGRESS_STYLES:
        raise ValueError(f"{path}.value requires progress-card or circular-progress")
    if "value_label" in raw and style not in PROGRESS_STYLES and spec.variant != "funnel":
        raise ValueError(f"{path}.value_label requires progress-card, circular-progress or funnel")
    if "done" in raw and style != "done-list":
        raise ValueError(f"{path}.done requires done-list")
    if "side" in raw:
        if spec.variant != "mindmap" or spec.depth.get(key) != 1:
            raise ValueError(f"{path}.side requires a first-level mindmap branch")
        _choice(raw["side"], ("left", "right"), path + ".side")
    structural = ((spec.kind == "sequence" and spec.variant not in ("standard", "waterfall"))
                  or spec.variant in ("segmented-ring", "quarter-circular"))
    frameless_ok = style in ("top-rule", "left-accent", "minimal-line") and not structural and spec.kind != "pyramid"
    values = {"item_style": style, "accent": theme.primary(index), **raw}
    for name in ("accent", "fill", "text_color"):
        if name in raw:
            if name == "fill" and isinstance(raw[name], str) and raw[name].strip().lower() == "none":
                if not frameless_ok:
                    raise ValueError(
                        f"{path}.fill: 'none' requires item_style in ('top-rule', 'left-accent', 'minimal-line') "
                        f"on a card-based variant, not {spec.kind}/{spec.variant}"
                    )
                values[name] = "none"
            else:
                values[name] = _color(raw[name], path + "." + name)
    accent = values["accent"]
    fill = theme.surface
    if spec.variant == "ascending-steps" or (spec.kind == "pyramid" and theme.palette):
        fill = accent
    elif structural or style in PRESETS or spec.kind == "pyramid":
        fill = surface(accent, theme.surface)
    elif spec.variant == "architecture":
        fill = theme.surface
    elif style == "minimal-line":
        fill = "none"
    elif style == "capsule":
        fill = accent
    elif theme.palette or style in RICH_STYLES or style in CARD_STYLES:
        fill = surface(accent, theme.surface)
    values.setdefault("fill", fill)
    if style == "indexed-card":
        values.setdefault("badge", f"{index + 1:02d}")
    if style in PROGRESS_STYLES:
        values.setdefault("value_label", f"{round(raw.get('value', 0))}%")
    if style == "capsule" and not structural and spec.kind != "pyramid":
        values.setdefault("text_color", contrast_text(values["fill"]))
    if (style in RICH_STYLES and style != "underline" and not ("icon" in raw or "badge" in raw)
            and not structural and spec.kind != "pyramid"):
        values["badge"] = f"{index + 1:02d}"
    if "icon" in raw:
        icon, _ = resolve_icon_path(raw["icon"], _ICONS)
        if not icon.is_file():
            raise ValueError(f"{path}: unknown bundled icon {raw['icon']!r}")
    if raw.get("icon", "").startswith("tabler-outline/"):
        values["stroke_width"] = _icon_stroke_width(
            raw.get("stroke_width", theme.icon_stroke_width), path + ".stroke_width"
        )
    elif "stroke_width" in raw:
        raise ValueError(f"{path}: stroke_width requires a tabler-outline icon")
    return Node(**values)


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


def _dag(raw, ids, *, hierarchy, root=None):
    if not isinstance(raw, list) or (hierarchy and len(ids) > 1 and not raw):
        raise ValueError("Supply an edges array between nodes")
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
        raise ValueError(f"Cycle involving {[k for k in ids if degree[k]]}")
    if not hierarchy:
        return edges, depth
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


def _swimlane(spec, raw, items):
    lanes = raw.get("lanes")
    if not isinstance(lanes, list) or not lanes:
        raise ValueError("lanes must be a nonempty array")
    ids = set()
    for i, lane in enumerate(lanes):
        path = f"lanes[{i}]"
        _fields(lane, Lane.__annotations__, path)
        key = _string(lane.get("id"), path + ".id")
        if key in ids:
            raise ValueError(f"Duplicate lane id {key!r}")
        ids.add(key)
        spec.lanes.append(Lane(
            key, _string(lane.get("label"), path + ".label"),
            _color(lane.get("accent", spec.theme.accent), path + ".accent"),
            _color(lane.get("fill", spec.theme.surface), path + ".fill"),
            _color(lane.get("text_color", spec.theme.text), path + ".text_color"),
        ))
    explicit = {}
    for node, item in zip(spec.nodes, items):
        lane = _string(item.get("lane"), node.id + ".lane")
        if lane not in ids:
            raise ValueError(f"Unknown lane {lane!r} for {node.id}")
        spec.lane_of[node.id] = lane
        if "stage" in item:
            stage = item["stage"]
            if type(stage) is not int or stage < 0:
                raise ValueError(f"{node.id}.stage must be a nonnegative integer")
            explicit[node.id] = stage
    if explicit and len(explicit) != len(items):
        raise ValueError("Supply stage on every node or omit it on all nodes")
    spec.edges, depths = _dag(raw.get("edges"), list(spec.lane_of), hierarchy=False)
    spec.depth = explicit or depths
    for a, b in spec.edges:
        if spec.depth[a] >= spec.depth[b]:
            raise ValueError(f"Edge {a} -> {b} must advance to a later stage")


def _quadrants(spec, raw):
    items = raw.get("quadrants")
    capability(spec.kind, spec.variant).check_count(items, "quadrants")
    explicit = any(isinstance(item, dict) and "position" in item for item in items)
    by_position = {}
    for i, item in enumerate(items):
        path = f"quadrants[{i}]"
        _fields(item, {*Node.__annotations__, "position", "subtitle", "items"}, path)
        node = dict(item)
        _string(node.get("title"), path + ".title")
        position = _choice(node.pop("position", None), POSITIONS, path + ".position") if explicit else POSITIONS[i]
        if position in by_position:
            raise ValueError(f"Duplicate quadrant position {position}")
        paragraphs = [_string(node.pop(k), path + "." + k) for k in ("subtitle", "body") if k in node]
        points = node.pop("items", [])
        if not isinstance(points, list):
            raise ValueError(f"{path}.items must be a list of strings")
        # Keep the bullet and first word together, including at the retry width.
        paragraphs.extend("•\u00a0" + _string(point, path + ".items").lstrip() for point in points)
        if paragraphs:
            node["body"] = "\n".join(paragraphs)
        by_position[position] = node
    if "axes" in raw:
        axes = raw["axes"]
        _fields(axes, (*AXIS_LABELS, "arrows"), "axes")
        if type(axes.get("arrows", False)) is not bool:
            raise ValueError("axes.arrows must be a boolean")
        spec.axes = {k: _string(axes[k], "axes." + k) for k in AXIS_LABELS if k in axes}
        spec.connector = "arrow" if axes.get("arrows") else "line"
        spec.edges = [("x_low", "x_high"), ("y_low", "y_high")]
    return [by_position[p] for p in POSITIONS]


def _validate_nodes(spec):
    libraries = {node.icon.partition("/")[0] for node in spec.nodes if node.icon} - {"simple-icons"}
    if len(libraries) > 1:
        raise ValueError(f"Choose one stylistic icon library, found mixed libraries: {sorted(libraries)}")
    ids = [node.id for node in spec.nodes]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Duplicate node id: {next(k for k in ids if ids.count(k) > 1)}")
    return ids


def parse_spec(raw: dict) -> Spec:
    """Normalize each input into ordered content, directed edges and layout options."""
    from . import spec_inputs
    from .variants import INPUT_PARSERS

    if not isinstance(raw, dict):
        raise ValueError("Expected a diagram object")
    kind = _choice(raw.get("kind"), INPUTS, "kind")
    variants = VARIANTS.get(kind, ("",))
    variant = _choice(raw.get("variant", variants[0]), variants, "variant")
    caps = capability(kind, variant)
    fields = {"kind", "id", "theme", "frame", "item_style", "gap", *caps.options}
    if variant:
        fields.add("variant")
    _fields(raw, fields, "diagram")
    key = _string(raw.get("id"), "id")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:-]*", key):
        raise ValueError("id must be a valid SVG identifier")
    if re.search(r"--(?:(?:node|shape|edge|arrow)-[0-9]+|arrow|shadow)$", key):
        raise ValueError("id uses a reserved diagram suffix")
    frame = frame_values(raw.get("frame"))
    box = Box(*(_number(n, f"frame[{i}]", positive=i >= 2) for i, n in enumerate(frame)))
    if max(box.right, box.bottom) > _MAX_PX:
        raise ValueError("Keep the entire frame within the DrawingML coordinate range")
    if max(box.right, box.bottom) > MAX_PAGE_PX:
        raise ValueError(f"Keep the entire frame within the {MAX_PAGE_PX:g} px PowerPoint page limit")
    if px_to_emu(min(box.w, box.h)) == 0:
        raise ValueError("Each frame dimension must round to at least one DrawingML EMU")
    theme = _theme(raw.get("theme"))
    parser = INPUT_PARSERS.get(kind) or INPUT_PARSERS.get(variant)
    if "item_style" not in raw:
        if caps.default_style is None:
            example = "chevron" if raw.get("connector") == "interlock" else caps.styles[0]
            raise ValueError(f'item_style is required. Try "item_style": "{example}"')
        raw = dict(raw, item_style=caps.default_style)
    style = _choice(raw["item_style"], caps.styles, "item_style")
    directions = caps.directions or ("",)
    direction = _choice(raw.get("direction", directions[0]), directions, "direction")
    connectors = caps.connectors or (caps.fixed_connector,)
    connector = _choice(raw.get("connector", connectors[0]), connectors, "connector")
    sizing = _choice(raw.get("sizing", "content"), SIZINGS, "sizing")
    per_row = raw.get("per_row")
    if "per_row" in raw and (direction != "switchback" or type(per_row) is not int or per_row < 2):
        raise ValueError("per_row requires switchback and an integer >= 2")

    gaps = {"pyramid": 8, "compare": 16, "columns": 16, "grid": 20, "wordcloud": 5}
    variant_gaps = {"funnel": 8, "architecture": 14, "color-snake": 16, "stairs-front": 16,
                    "zigzag-vertical": 20, **dict.fromkeys(SCENES, 16)}
    default_gap = 6 if connector == "interlock" else variant_gaps.get(variant, gaps.get(kind, 28))
    spec = Spec(id=key, kind=kind, frame=box, theme=theme, nodes=[], edges=[], depth={},
                direction=direction, connector=connector, sizing=sizing, per_row=per_row, variant=variant,
                gap=_number(raw.get("gap", default_gap), "gap"),
                row_gap=_number(raw.get("row_gap", 20 if kind == "grid" else 36), "row_gap"),
                level_gap=_number(raw.get("level_gap", 48), "level_gap"))
    if parser:
        parser(spec, raw, style)
        _validate_nodes(spec)
        return spec
    items, pairs = raw.get("nodes"), raw.get("edges", [])
    if variant == "architecture":
        items = spec_inputs.architecture(spec, raw)
    elif "tree" in raw:
        if raw.keys() & {"nodes", "edges", "root"}:
            raise ValueError("Use tree alone or nodes + edges with optional root")
        items, pairs = _flatten(raw["tree"])
    elif kind == "quadrant":
        items = _quadrants(spec, raw)
    elif kind in ("compare", "columns"):
        items = spec_inputs.boards(spec, raw)
    elif kind == "grid":
        spec_inputs.grid(spec, raw)
    elif kind == "pyramid":
        if "tiers" in raw and "nodes" in raw:
            raise ValueError("Supply nodes or tiers, not both")
        items = raw.get("tiers", items)
        spec.label_mode = _choice(raw.get("label_mode", "side"), LABEL_MODES, "label_mode")
        spec.apex = _choice(raw.get("apex", "flat"), APEXES, "apex")
    elif kind == "cycle":
        items = spec_inputs.cycle(spec, raw)
    if kind in ("sequence", "swimlane", "pyramid", "hierarchy") and variant != "architecture":
        caps.check_count(items, variant if variant and variant != "standard" else kind)
    if kind == "hierarchy" and variant != "architecture":
        from .hierarchy import branch_styles

        root = _string(raw["root"], "root") if "root" in raw else None
        ids = [_string(n.get("id") if isinstance(n, dict) else None, "node.id") for n in items]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate node id in hierarchy")
        spec.edges, spec.depth = _dag(pairs, ids, hierarchy=True, root=root)
        levels = raw.get("level_styles", [style])
        if not isinstance(levels, list) or not levels:
            raise ValueError("level_styles must be a nonempty array")
        items = branch_styles(spec, items, [_choice(s, STYLES, "level_styles") for s in levels])
    for i, item in enumerate(items):
        if kind == "swimlane":
            _fields(item, {*Node.__annotations__, "lane", "stage"}, f"nodes[{i}]")
            item = {k: v for k, v in item.items() if k not in ("lane", "stage")}
        spec.nodes.append(_node(item, i, spec, style))
    ids = _validate_nodes(spec)
    if kind == "sequence" and variant in ("standard", "zigzag-diamonds", "waterfall", "zigzag-pucks-3d"):
        spec.edges = list(zip(ids, ids[1:]))
    elif variant == "funnel":
        has_detail = any(n.value_label or n.badge or n.body or n.icon or n.item_style == "done-list"
                         for n in spec.nodes)
        spec.label_mode = "side" if has_detail else "inside"
        if spec.label_mode == "side":
            spec.edges = [(key, key) for key in ids]
    elif variant == "zigzag-vertical":
        spec.edges = [(key, key) for key in ids]
    elif variant == "hierarchy-left-right":
        for side in (ids[:spec.split_at], ids[spec.split_at:]):
            spec.edges.extend((side[0], k) for k in side[1:])
    elif kind == "swimlane":
        _swimlane(spec, raw, items)
    elif kind == "cycle":
        if "center" in raw:
            spec.center = ids.pop()
        if variant in ("ring", "circle-arrows"):
            spec.edges = list(zip(ids, ids[1:] + ids[:1]))
        elif variant == "radial":
            spec.edges = [(k, spec.center) if connector == "inward" else (spec.center, k) for k in ids]
    elif kind == "pyramid" and spec.label_mode == "side":
        spec.connector = "line"
        spec.edges = [(k, k) for k in ids]
    if connector == "interlock" and (
        direction != "horizontal" or any(n.item_style not in PRESETS for n in spec.nodes)
    ):
        raise ValueError("interlock requires horizontal chevron or homePlate nodes")
    return spec
