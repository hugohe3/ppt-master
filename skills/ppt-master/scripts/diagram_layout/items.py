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

import math
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from pptx_to_svg.preset_authoring import render_preset_shape_fragment
from svg_authoring_contract import normalize_compact_authoring_tree
from svg_to_pptx.drawingml.connectors import connection_sites, connection_tolerance
from svg_to_pptx.drawingml.utils import transform_point

from . import medallion
from .colors import contrast_text, readable, tint_toward
from .geometry import (
    ARROW,
    STROKE,
    Layout,
    Placement,
    connector_geometry,
)
from .spec import (
    CARD_STYLES,
    PRESETS,
    Box,
    Spec,
    Theme,
)
from .variants import VARIANT_ENGINES


def _rect_attrs(box):
    return dict(zip(("x", "y", "width", "height"), map(fmt, box)))


def _shadow(rect, spec):
    if spec.theme.shadow:
        rect.set("filter", f"url(#{spec.id}--shadow)")


def _rich_surface(group, placed, spec, index):
    item, box = placed.item, placed.box
    seal, theme = item.seal, spec.theme
    node = item.metrics.node
    style = node.item_style
    x, y = placed.content_origin()
    r = seal.w / 2
    cx, cy = x + seal.x + r, y + seal.y + r
    halo = tint_toward(node.accent, theme.surface, 0.7)
    ring, face = theme.surface, node.accent
    ink = contrast_text(face)
    if style == "icon-medallion":
        medallion.disc(group, cx, cy, item.seal_bounds().w / 2, halo)
        medallion.disc(group, cx, cy, r * 1.07, ring)
    elif style == "underline":
        local = item.underline()
        rule = local._replace(x=x + local.x, y=y + local.y)
        ET.SubElement(group, "rect", _rect_attrs(rule), fill=face)
        if not node.icon and not node.badge:
            medallion.disc(group, cx, cy, r, face)
            return
    elif style == "capsule":
        rect = ET.SubElement(group, "rect", _rect_attrs(box), rx=fmt(box.h / 2), fill=node.fill)
        _shadow(rect, spec)
        face = contrast_text(node.fill)
        ink = readable(node.accent, face)
    else:
        left = seal.x < item.safe.x
        inset = seal.x + r if left else box.w - seal.x - r
        card = Box(box.x + (inset if left else 0) + 0.5, box.y + 0.5, box.w - inset - 1, box.h - 1)
        rect = ET.SubElement(group, "rect", _rect_attrs(card), rx="12", fill=node.fill, stroke=halo)
        _shadow(rect, spec)
        if style == "ribbon-step":
            band = Box(card.x, box.y, card.w, y + item.divider - box.y)
            ET.SubElement(group, "rect", _rect_attrs(band), fill=node.accent, rx="12")
            face, ink = ink, readable(node.accent, ink)
            ring = node.accent
        medallion.disc(group, cx, cy, item.seal_bounds().w / 2, ring)
    medallion.paint(group, node, theme, index, cx, cy, seal.w, face, ink)


def _surface(group, placed, ident, spec):
    theme = spec.theme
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
        border = tint_toward(node.accent, theme.surface, 0.7) if theme.palette else theme.border
        rect = ET.SubElement(group, "rect", _rect_attrs(shape), fill=node.fill, stroke=border)
        if style == "card":
            _shadow(rect, spec)
        if style != "minimal-line":
            rect.set("rx", fmt(shape.h / 2 if style == "pill" else item.metrics.corner_radius))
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
    if node.item_style in CARD_STYLES:
        from .item_cards import paint_card

        paint_card(group, placed, index, spec)
    elif placed.item.seal:
        _rich_surface(group, placed, spec, index)
    else:
        _surface(group, placed, f"{spec.id}--shape-{index}", spec)
    adaptive = spec.kind in ("compare", "grid", "relation") or spec.variant in ("mindmap", "architecture")
    paint_content(group, placed, spec.theme, ensure_contrast=adaptive)


def paint_content(group: ET.Element, placed: Placement, theme: Theme, *, title_color: str | None = None,
                  ensure_contrast: bool = False) -> None:
    """Paint measured text and icons independently of the enclosing surface."""
    item = placed.item
    node = item.metrics.node
    x, y = placed.content_origin()
    bg = theme.surface if node.fill == "none" or node.item_style in ("icon-medallion", "underline") else node.fill
    card = node.item_style in CARD_STYLES
    adaptive = item.seal or theme.palette or ensure_contrast or card
    accent = readable(node.accent, bg) if adaptive else node.accent
    heading = "#FFFFFF" if node.item_style == "candy-card" else accent
    if item.icon:
        icon = item.icon
        attrs = _rect_attrs(Box(x + icon.x, y + icon.y, icon.w, icon.h))
        attrs["data-icon"] = node.icon
        if node.stroke_width:
            attrs["stroke-width"] = fmt(node.stroke_width)
        ET.SubElement(group, "use", attrs, fill=heading)
    colors = {"title": node.text_color or title_color or theme.text, "body": node.text_color or theme.secondary_text,
              "badge": heading, "value_label": accent}
    if adaptive:
        if not node.text_color or card:
            colors["title"] = readable(colors["title"], bg)
            colors["body"] = readable(colors["body"], bg)
        if node.item_style == "candy-card":
            colors["title"] = heading
        if node.item_style == "ribbon-step":
            colors["title"] = colors["badge"] = contrast_text(node.accent)
            if len(item.blocks) == 1:
                colors["body"] = colors["title"]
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
        if block.paragraph_starts:
            # Headers can share a row with icons or values. Only body text
            # has the full safe span, clipped symmetrically for a middle anchor.
            width = block.width
            if block.role == "body":
                left, right = block.x - item.safe.x, item.safe.right - block.x
                width = {"start": right, "end": left, "middle": 2 * min(left, right)}[block.anchor]
            text.set("data-pptx-reflow-width", fmt(width))
        text.text = block.lines[0]
        for index, line in enumerate(block.lines[1:], 1):
            span = ET.SubElement(text, "tspan", x=tx, dy=fmt(block.dy))
            if index in block.paragraph_starts:
                span.set("data-paragraph-soft-break", "0")
                span.set("data-paragraph-line-break", "1")
            span.text = line


def _node_sites(group, spec, layout):
    """Index actual node surfaces only for routes that connect two nodes."""
    if spec.kind not in ("hierarchy", "relation", "swimlane") and spec.variant not in (
            "standard", "waterfall", "filter-mesh", "hierarchy-left-right", "ring", "radial"):
        return {}
    groups = {child.get("id"): child for child in group.findall("g")}
    targets = {}
    for index, node in enumerate(spec.nodes, 1):
        style = layout.nodes[node.id].item.metrics.node.item_style
        if style == "underline":
            continue
        # Node painters draw the backing surface first. A projecting seal may
        # be the actual contact on a badge card, independently of the panel.
        part_id = f"{spec.id}--node-{index}"
        part = groups[part_id]
        surfaces = [part[0]]
        seal = part.find("circle")
        if style in ("badge-card", "ribbon-step") and seal is not None:
            surfaces.append(seal)
        targets[node.id] = []
        for layer, shape in enumerate(surfaces, 1):
            # The progress arc already owns the diagram-level shape id.
            ident = f"{spec.id}--shape-{index}"
            if layer > 1 or style == "circular-progress":
                ident = f"{part_id}--shape-{layer}"
            ident = shape.attrib.setdefault("id", ident)
            targets[node.id].append((ident, connection_sites(shape), connection_tolerance(shape)))
    return targets


def _endpoint(targets, key, point):
    """Allow the stroke overhang but never snap a spread port to a side midpoint."""
    for ident, sites, tolerance in targets.get(key, ()):
        for index, (x, y) in enumerate(sites):
            dx, dy = abs(point[0] - x), abs(point[1] - y)
            if min(dx, dy) <= 0.02 and math.hypot(dx, dy) <= tolerance:
                return ident, index
    return None


def _connectors(group, spec, layout, offset=None):
    targets = _node_sites(group, spec, layout)
    if not spec.edges or spec.connector in ("none", "interlock"):
        return
    layer = ET.Element("g")
    tips = {}
    arrowed = spec.connector in ("arrow", "elbow-arrow", "inward", "bidirectional")
    reverse = spec.connector == "bidirectional" or any(o.get("bidirectional") for o in spec.edge_options.values())
    markers = {}

    def marker_ref(color):
        if color in markers:
            return markers[color]
        marker_id = f"{spec.id}--arrow" + (f"-{len(markers)}" if markers else "")
        size, half = fmt(ARROW / STROKE), fmt(ARROW / (2 * STROKE))
        orient = "auto-start-reverse" if reverse else "auto"
        marker = ET.SubElement(ET.SubElement(layer, "defs"), "marker", id=marker_id,
                               orient=orient, markerWidth=size, markerHeight=size, refX=size, refY=half)
        ET.SubElement(marker, "path", d=f"M 0 0 L {size} {half} L 0 {size} Z", fill=color)
        markers[color] = f"url(#{marker_id})"
        return markers[color]

    if arrowed and spec.kind == "hierarchy":
        # Give a shared tip to the straight branch, or the closest elbow.
        axis = 0 if spec.direction == "top-down" else 1
        for edge, route in layout.routes.items():
            tip = route[-1]
            distance = abs(tip[axis] - route[0][axis])
            if tip not in tips or distance < tips[tip][0]:
                tips[tip] = (distance, edge)

    leader = spec.kind == "pyramid" or spec.variant == "funnel"
    for index, (edge, route) in enumerate(layout.routes.items(), 1):
        options = spec.edge_options.get(edge, {})
        color = options.get("accent", spec.theme.connector)
        if spec.variant == "circle-arrows":
            color = layout.nodes[edge[0]].item.metrics.node.accent
        elif (spec.theme.palette and spec.kind in ("hierarchy", "pyramid")) or spec.variant in (
                "mindmap", "hierarchy-left-right", "waterfall", "zigzag-vertical", "funnel"):
            color = layout.nodes[edge[1]].item.metrics.node.accent
        style = {"fill": "none", "stroke": color, "stroke-width": "1" if leader else fmt(STROKE)}
        if spec.variant == "circle-arrows":
            style["stroke-width"] = fmt(layout.radius * 0.026)
        if spec.variant in ("zigzag-diamonds", "zigzag-pucks-3d") or options.get("dashed"):
            style.update({"stroke-dasharray": "8 6", "stroke-linecap": "round"})
        if arrowed and (not tips or tips[route[-1]][1] == edge):
            style["marker-end"] = marker_ref(color)
        if spec.connector == "bidirectional" or options.get("bidirectional"):
            style["marker-start"] = style["marker-end"]
        preset, frame, matrix, guides = connector_geometry(route)
        name = f"{edge[0]} leader" if leader else f"{edge[0]} → {edge[1]}"
        start = _endpoint(targets, edge[0], transform_point(matrix, frame.x, frame.y))
        end = _endpoint(targets, edge[1], transform_point(matrix, frame.right, frame.bottom))
        fragment = render_preset_shape_fragment(
            preset, tuple(frame), object_kind="connector", element_id=f"{spec.id}--edge-{index}",
            name=name, adjustments=guides, style=style,
            start_target=start, end_target=end,
            fixed_route=preset.startswith("bentConnector") and start is None and end is None,
        )
        connector = ET.fromstring(fragment)
        connector.set("transform", "matrix(" + " ".join(map(fmt, matrix)) + ")")
        layer.append(connector)
    # Keep the original stacking order, above lane backgrounds and below cards.
    if offset is None:
        offset = len(group)
    group[offset:offset] = layer


def _draw(group, spec, layout):
    engine = VARIANT_ENGINES.get(spec.variant or spec.kind)
    if spec.variant in ("zigzag-diamonds", "winding-road"):
        from . import winding_road, zigzag

        engine = zigzag if spec.variant == "zigzag-diamonds" else winding_road
    if engine:
        offset = len(group)
        engine.render(group, spec, layout)
        return _connectors(group, spec, layout, offset)
    if spec.kind in ("grid", "columns"):
        from . import columns, grid

        engine = grid if spec.kind == "grid" else columns
        return engine.render(group, spec, layout)
    if spec.variant in ("opposing-arrows", "venn"):
        from . import compare

        return compare.render(group, spec, layout)
    if spec.variant in ("segmented-ring", "quarter-circular"):
        from . import circular

        return circular.render(group, spec, layout)
    if spec.variant in ("roadmap", "ascending-steps"):
        from .milestones import render_milestones

        return render_milestones(group, spec, layout)
    if spec.kind == "compare":
        from .compare import render_divider

        render_divider(group, spec, layout)
    if spec.variant == "radial":
        from .cycle import render_halo

        render_halo(group, spec, layout)
    for box, color, opacity in layout.rects:
        rect = ET.SubElement(group, "rect", _rect_attrs(box), fill=color)
        if opacity != 1:
            rect.set("fill-opacity", fmt(opacity))
    offset = len(group)
    for label in layout.labels:
        paint_content(group, label, spec.theme)
    if spec.kind == "pyramid":
        from .pyramid import render_tiers

        render_tiers(group, spec, layout)
    else:
        for index, node in enumerate(spec.nodes, 1):
            _item(group, layout.nodes[node.id], index, spec)
    _connectors(group, spec, layout, offset)


def render(spec: Spec, layout: Layout) -> str:
    """Compact against the host slide's required default family and return just the group."""
    host = ET.Element("svg", {"font-family": spec.theme.font_family})
    group = ET.SubElement(host, "g", id=spec.id)
    group.set("data-pptx-bounds", " ".join(map(fmt, spec.frame)))
    # Isolate the measured outlines and text from the host group's defaults.
    group.attrib.update({"stroke": "none", "stroke-width": "1", "text-anchor": "start", "font-weight": "normal",
                         "font-style": "normal", "letter-spacing": "0"})
    if spec.theme.shadow:
        effect = ET.SubElement(ET.SubElement(group, "defs"), "filter", id=f"{spec.id}--shadow")
        ET.SubElement(effect, "feDropShadow", dx="0", dy="3", stdDeviation="4",
                      **{"flood-color": "#000000", "flood-opacity": "0.12"})
    _draw(group, spec, layout)
    normalize_compact_authoring_tree(host, compact_native_frames=False)
    return ET.tostring(group, encoding="unicode")
