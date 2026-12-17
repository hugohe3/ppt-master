#!/usr/bin/env python3
"""
PPT Master - Structured Diagram Inputs

Normalize repeated columns, grouped comparisons, milestones and ring labels
before the common node, paint and icon checks.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input board.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from .colors import contrast_text, surface
from .spec import (
    CARD_STYLES,
    RING_LABEL_MODES,
    STYLES,
    VERTICAL_TRACKS,
    Node,
    Spec,
    _choice,
    _color,
    _fields,
    _number,
    _string,
)


def grid(spec: Spec, raw: dict) -> None:
    """Pick a balanced column count when the caller omits it."""
    nodes = raw.get("nodes")
    if not isinstance(nodes, list) or not 2 <= len(nodes) <= 12:
        raise ValueError("Supply 2 to 12 grid nodes")
    count = len(nodes)
    # Prefer two rows through ten items, keeping nine in a square.
    default = count if count <= 3 else (count + 1) // 2
    if count >= 9 and count != 10:
        default = 3 if count == 9 else 4
    columns = raw.get("columns", default)
    if type(columns) is not int or not 2 <= columns <= 5:
        raise ValueError("grid.columns must be an integer from 2 to 5")
    spec.per_row = columns
    spec.gap = _number(raw.get("col_gap", spec.gap), "col_gap")


def architecture(spec: Spec, raw: dict) -> list[dict]:
    """Flatten named layers and optional module groups in display order."""
    if raw.keys() & {"tree", "edges", "root", "level_styles"} or spec.direction != "top-down":
        raise ValueError("architecture uses top-down layers with nested children")
    layers = raw.get("layers", raw.get("nodes"))
    if "layers" in raw and "nodes" in raw or not isinstance(layers, list) or not 2 <= len(layers) <= 6:
        raise ValueError("Supply 2 to 6 layers (or nodes) for architecture")
    nodes = []

    def append(item, parent, accent, depth):
        _fields(item, {*Node.__annotations__, "children"}, "architecture node")
        node = dict(item)
        key = _string(node.get("id"), "architecture node id")
        children = node.pop("children", [])
        if not isinstance(children, list) or len(children) > 8 or (depth == 2 and children):
            raise ValueError(f"{key}: use up to 8 children and at most one module group level")
        if not depth and not children:
            raise ValueError(f"{key}: each layer needs 1 to 8 children")
        accent = _color(node.setdefault("accent", accent), f"{key}.accent")
        if children:
            _string(node.get("title"), f"{key}.title")
            _choice(node.get("item_style", "card"), STYLES, f"{key}.item_style")
            node["item_style"] = "card"
        if depth:
            spec.edges.append((parent, key))
            node.setdefault("fill", spec.theme.surface)
        else:
            fill = _color(node.setdefault("fill", accent), f"{key}.fill")
            node.setdefault("text_color", contrast_text(fill))
        spec.depth[key] = depth
        nodes.append(node)
        for child in children:
            append(child, key, accent, depth + 1)

    for i, layer in enumerate(layers):
        append(layer, None, spec.theme.primary(i), 0)
    return nodes


def _intersection(spec, raw, nodes):
    if spec.variant != "venn":
        if "intersection" in raw:
            raise ValueError("intersection requires the venn variant")
        if spec.variant == "opposing-arrows" and "center_label" in raw:
            raise ValueError("Omit center_label for opposing-arrows")
        spec.center_label = _string(raw.get("center_label", "VS"), "center_label")
        return
    if "intersection" not in raw and "center_label" not in raw:
        return
    if "intersection" in raw and "center_label" in raw:
        raise ValueError("Supply intersection or center_label, not both")
    center = raw.get("intersection", {"title": raw.get("center_label")})
    _fields(center, ("title", "body", "icon"), "intersection")
    _string(center.get("title"), "intersection.title")
    spec.center = "intersection"
    while any(n.get("id") == spec.center for n in nodes):
        spec.center += "_"
    nodes.append(dict(center, id=spec.center, item_style="card"))


def boards(spec: Spec, raw: dict) -> list[dict]:
    """Flatten each heading followed by its own ordered rows."""
    columns = spec.kind == "columns"
    key = "columns" if columns else "sides"
    groups = raw.get(key)
    if not isinstance(groups, list) or not 2 <= len(groups) <= (5 if columns else 2):
        raise ValueError("Supply 2 to 5 columns" if columns else "Supply exactly two comparison sides")
    fields = {"id", "title", "subtitle", "accent", "fill", "icon", "badge", "items"}
    row_fields = {"id", "title", "body", "icon", "badge", "alt"}
    styled_rows = columns or spec.variant in ("paired-cards", "hierarchy-left-right")
    if styled_rows:
        row_fields.update({"item_style", "value", "value_label", "done"})
    if columns:
        fields.add("emblem")
    nodes = []
    for i, group in enumerate(groups):
        path = f"{key}[{i}]"
        _fields(group, fields, path)
        _string(group.get("title"), path + ".title")
        header = dict(group)
        rows = header.pop("items", None)
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{path}.items must be a nonempty array")
        if "subtitle" in header:
            header["body"] = header.pop("subtitle")
        accent = _color(header.get("accent", spec.theme.primary(i)), path + ".accent")
        fill = group.get("fill", surface(accent, spec.theme.surface))
        if columns:
            spec.column_starts.append(len(nodes))
            if "emblem" in header and "badge" in header:
                raise ValueError(f"{path}: supply emblem or badge, not both")
            if "emblem" in header:
                header["badge"] = header.pop("emblem")
            if spec.variant == "banner-columns" or "icon" not in header:
                header.setdefault("badge", f"{i + 1:02d}")
            header.update(accent=accent, fill=fill, item_style="card")
        else:
            style = "capsule" if "icon" in header or "badge" in header else "card"
            header.update(accent=accent, fill=accent, text_color=contrast_text(accent), item_style=style)
        nodes.append(header)
        for j, row in enumerate(rows):
            field = f"{path}.items[{j}]"
            _fields(row, row_fields, field)
            _string(row.get("title"), field + ".title")
            node = dict(row, accent=accent, fill=fill)
            style = _choice(row.get("item_style", raw["item_style"]), STYLES, field + ".item_style")
            if styled_rows and style in CARD_STYLES:
                if columns:
                    node["fill"] = spec.theme.surface
                if style == "indexed-card":
                    node.setdefault("badge", f"{j + 1:02d}")
            elif spec.variant == "mirror-bars":
                node["item_style"] = "homePlate"
            elif columns or spec.variant in ("opposing-arrows", "venn", "hierarchy-left-right"):
                node["item_style"] = "card"
            numbered = (spec.variant == "opposing-arrows"
                        or spec.variant == "hierarchy-left-right" and style not in CARD_STYLES
                        or spec.variant == "paired-cards" and style == "badge-card")
            if numbered and not ("icon" in row or "badge" in row):
                node["badge"] = f"{j + 1:02d}"
            nodes.append(node)
        if not i and not columns:
            spec.split_at = len(nodes)
    if not columns:
        _intersection(spec, raw, nodes)
    return nodes


def milestones(spec: Spec, raw: dict) -> None:
    """Reject row-layout options that cannot apply to a track."""
    variant = spec.variant
    low = 2 if variant == "roadmap" else 3
    high = {"roadmap": 8, "winding-road": 8, "color-snake": 8, "zigzag-vertical": 8,
            "waterfall": 6, "ribbon-overlap": 6, "cylinders-3d": 6, "ascending-stairs-3d": 6,
            "mountain": 6}.get(variant, 7)
    if not low <= len(raw["nodes"]) <= high:
        raise ValueError(f"{variant} requires {low} to {high} nodes")
    allowed = ("horizontal", "vertical") if variant == "roadmap" else (
        ("vertical",) if variant in VERTICAL_TRACKS else ("horizontal",)
    )
    if spec.direction not in allowed:
        raise ValueError(f"Unsupported {variant} direction: {spec.direction}")
    if raw.keys() & {"row_gap", "sizing", "per_row"}:
        raise ValueError("row_gap, per_row and sizing require a standard sequence")


def _subtitle(item, path):
    _fields(item, {*Node.__annotations__, "subtitle"}, path)
    _string(item.get("title"), path + ".title")
    node = dict(item)
    if "subtitle" in node:
        if "body" in node:
            raise ValueError(f"Supply {path}.subtitle or {path}.body, not both")
        node["body"] = node.pop("subtitle")
    return node


def cycle(spec: Spec, raw: dict) -> list[dict]:
    """Keep the optional center last, outside the peer count."""
    items = raw.get("nodes")
    if not isinstance(items, list) or not 3 <= len(items) <= 8:
        raise ValueError("Supply 3 to 8 cycle nodes")
    if spec.variant == "circle-arrows" and len(items) > 6:
        raise ValueError("circle-arrows requires 3 to 6 peers")
    if spec.variant == "segmented-ring":
        spec.label_mode = _choice(raw.get("label_mode", "outside"), RING_LABEL_MODES, "label_mode")
        if spec.label_mode == "inside":
            items = [_subtitle(item, f"nodes[{i}]") for i, item in enumerate(items)]
    elif "label_mode" in raw:
        raise ValueError("cycle.label_mode requires segmented-ring")
    if "center" in raw or spec.variant == "radial":
        center = _subtitle(raw.get("center"), "center")
        center.setdefault("accent", spec.theme.accent)
        if spec.variant == "circle-arrows":
            _choice(center.get("item_style", "card"), STYLES, "center.item_style")
            center["item_style"] = "card"
        items = [*items, center]
    return items
