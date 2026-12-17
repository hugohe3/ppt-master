#!/usr/bin/env python3
"""
PPT Master - Diagram SVG Items

Paint solved boxes and native text without recalculating layout or acquiring assets.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input diagram.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from pptx_to_svg.preset_authoring import render_preset_shape_fragment
from svg_authoring_contract import normalize_compact_authoring_tree

from .geometry import (
    ARROW,
    STROKE,
    Layout,
    Placement,
    connector_geometry,
)
from .spec import (
    PRESETS,
    Box,
    Spec,
    Theme,
)


def _rect_attrs(box):
    return dict(zip(("x", "y", "width", "height"), map(fmt, box)))


def _surface(group, placed, ident, theme):
    item, box = placed.item, placed.box
    node = item.metrics.node
    style = node.item_style
    if style in PRESETS:
        adj = round(100000 * item.metrics.notch / min(box.w, box.h))
        fragment = render_preset_shape_fragment(
            style, tuple(box), element_id=ident,
            rotate=180 if placed.reverse else None,
            adjustments={"adj": f"val {adj}"}, style={"fill": node.fill, "stroke": "none"},
        )
        group.append(ET.fromstring(fragment))
        return
    if style in ("card", "pill", "minimal-line"):
        # Inset the center line so the full stroke belongs to the measured box.
        shape = Box(box.x + 0.5, box.y + 0.5, box.w - 1, box.h - 1)
        rect = ET.SubElement(group, "rect", _rect_attrs(shape), fill=node.fill, stroke=theme.border)
        if style != "minimal-line":
            rect.set("rx", fmt(shape.h / 2 if style == "pill" else theme.body_size * 0.4))
        return
    ET.SubElement(group, "rect", _rect_attrs(box), fill=node.fill)
    thickness = max(1, round(theme.body_size * 0.22))
    stripe = box._replace(h=thickness) if style == "top-rule" else box._replace(w=thickness)
    ET.SubElement(group, "rect", _rect_attrs(stripe), fill=node.accent)


def _item(parent, placed, index, spec):
    node = placed.item.metrics.node
    group = ET.SubElement(parent, "g", id=f"{spec.id}--node-{index}")
    if node.alt:
        group.set("data-pptx-alt", node.alt)
    _surface(group, placed, f"{spec.id}--shape-{index}", spec.theme)
    paint_content(group, placed, spec.theme)


def paint_content(group: ET.Element, placed: Placement, theme: Theme) -> None:
    """Paint measured text and icons independently of the enclosing surface."""
    item = placed.item
    node = item.metrics.node
    x, y = placed.content_origin()
    if item.icon:
        icon = item.icon
        attrs = _rect_attrs(Box(x + icon.x, y + icon.y, icon.w, icon.h))
        attrs["data-icon"] = node.icon
        if node.stroke_width:
            attrs["stroke-width"] = fmt(node.stroke_width)
        ET.SubElement(group, "use", attrs, fill=node.accent)
    colors = {"title": node.text_color or theme.text, "body": node.text_color or theme.secondary_text,
              "badge": node.accent}
    for block in item.blocks:
        tx = fmt(x + block.x)
        text = ET.SubElement(group, "text", x=tx, y=fmt(y + block.baseline), fill=colors[block.role])
        text.set("font-size", str(block.size))
        if block.role == "title":
            text.set("font-family", theme.title_font_family)
        if block.role != "body":
            text.set("font-weight", "bold")
        if block.anchor != "start":
            text.set("text-anchor", block.anchor)
        text.text = block.lines[0]
        for line in block.lines[1:]:
            ET.SubElement(text, "tspan", x=tx, dy=fmt(block.dy)).text = line


def _connectors(group, spec, layout):
    if not spec.edges or spec.connector in ("none", "interlock"):
        return
    marker_id = f"{spec.id}--arrow"
    tips = {}
    arrowed = spec.connector in ("arrow", "elbow-arrow", "inward", "bidirectional")
    if arrowed:
        size, half = fmt(ARROW / STROKE), fmt(ARROW / (2 * STROKE))
        orient = "auto-start-reverse" if spec.connector == "bidirectional" else "auto"
        marker = ET.SubElement(ET.SubElement(group, "defs"), "marker", id=marker_id,
                               orient=orient, markerWidth=size, markerHeight=size, refX=size, refY=half)
        ET.SubElement(marker, "path", d=f"M 0 0 L {size} {half} L 0 {size} Z", fill=spec.theme.connector)
    if arrowed and spec.kind == "hierarchy":
        # Give a shared tip to the straight branch, or the closest elbow.
        axis = 0 if spec.direction == "top-down" else 1
        for edge, route in layout.routes.items():
            tip = route[-1]
            distance = abs(tip[axis] - route[0][axis])
            if tip not in tips or distance < tips[tip][0]:
                tips[tip] = (distance, edge)

    leader = spec.kind == "pyramid"
    for index, (edge, route) in enumerate(layout.routes.items(), 1):
        style = {"fill": "none", "stroke": spec.theme.connector, "stroke-width": "1" if leader else fmt(STROKE)}
        if arrowed and (not tips or tips[route[-1]][1] == edge):
            style["marker-end"] = f"url(#{marker_id})"
        if spec.connector == "bidirectional":
            style["marker-start"] = style["marker-end"]
        preset, frame, matrix, guides = connector_geometry(route)
        name = f"{edge[0]} leader" if leader else f"{edge[0]} → {edge[1]}"
        fragment = render_preset_shape_fragment(
            preset, tuple(frame), object_kind="connector", element_id=f"{spec.id}--edge-{index}",
            name=name, adjustments=guides, style=style,
            fixed_route=preset.startswith("bentConnector"),
        )
        connector = ET.fromstring(fragment)
        connector.set("transform", "matrix(" + " ".join(map(fmt, matrix)) + ")")
        group.append(connector)


def render(spec: Spec, layout: Layout) -> str:
    """Compact against the host slide's required default family and return just the group."""
    host = ET.Element("svg", {"font-family": spec.theme.font_family})
    group = ET.SubElement(host, "g", id=spec.id)
    group.set("data-pptx-bounds", " ".join(map(fmt, spec.frame)))
    # The host may set typography defaults that differ from the measured text.
    group.attrib.update({"text-anchor": "start", "font-weight": "normal",
                         "font-style": "normal", "letter-spacing": "0"})
    for box, color, opacity in layout.rects:
        rect = ET.SubElement(group, "rect", _rect_attrs(box), fill=color)
        if opacity != 1:
            rect.set("fill-opacity", fmt(opacity))
    _connectors(group, spec, layout)
    for label in layout.labels:
        paint_content(group, label, spec.theme)
    if spec.kind == "pyramid":
        from .pyramid import render_tiers

        render_tiers(group, spec, layout)
    else:
        for index, node in enumerate(spec.nodes, 1):
            _item(group, layout.nodes[node.id], index, spec)
    normalize_compact_authoring_tree(host, compact_native_frames=False)
    return ET.tostring(group, encoding="unicode")
