#!/usr/bin/env python3
"""
PPT Master - Diagram Item Cards

Measure one shared header row, an optional description and a native indicator.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input cards.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from typing import NamedTuple
from xml.etree import ElementTree as ET

from compact_svg_coordinates import COORDINATE_DECIMAL_PLACES, format_coordinate as fmt
from pptx_shapes import validate_ooxml_line_width
from pptx_to_svg.emu_units import ANGLE_UNIT, PERCENT_UNIT
from pptx_to_svg.preset_authoring import render_preset_shape_fragment
from svg_to_pptx.drawingml.utils import font_px_to_hpt, px_to_emu

from .colors import contrast_text, readable, tint_toward
from .geometry import Placement
from .measure import (
    Block,
    Item,
    Metrics,
    _block,
    _widths,
)
from .medallion import disc
from .spec import (
    Box,
    Node,
    Spec,
    Theme,
)


class _Header(NamedTuple):
    badge: Block | None
    icon: int
    value: Block | None
    diameter: int
    gap: int

    def reserve(self) -> int:
        """Leave the title between the leading badge/icon and trailing metric."""
        widths = [self.icon] if self.icon else []
        if self.badge:
            widths.append(self.badge.width * 1.05)
        if self.value and not self.diameter:
            widths.append(self.value.width * 1.05)
        return math.ceil(sum(widths) + self.gap * len(widths))


def _header(node, theme):
    style = node.item_style
    badge = value = None
    icon = math.ceil(theme.body_size * 1.7) if node.icon else 0
    diameter = math.ceil(theme.body_size * 2) if style == "done-list" else 0
    if node.badge:
        size = round(1.5 * theme.title_size, 2) if style == "indexed-card" else theme.body_size
        font_px_to_hpt(size)
        badge = _block("badge", node.badge, theme, math.inf, size=size)
    if style in ("progress-card", "circular-progress"):
        value = _block("value_label", node.value_label, theme, math.inf, size=theme.title_size)
        if style == "circular-progress":
            # The hole spans 80% of the disc. Inscribe the entire label rectangle.
            diagonal = math.hypot(value.width, value.envelope().h)
            diameter = math.ceil(max(6 * theme.body_size, 1.1 * diagonal / 0.8))
    return _Header(badge, icon, value, diameter, math.ceil(theme.body_size * 0.65))


def measure_card(node: Node, theme: Theme) -> Metrics:
    """Budget the header ornaments separately from the full-width body."""
    head = _header(node, theme)
    pad = math.ceil(theme.body_size)
    left = pad + (head.diameter + head.gap if head.diameter else 0)
    title, body = (_widths(node, role, theme) for role in ("title", "body"))
    minimum, preferred = (
        left + pad + max(2 * pad, math.ceil(1.05 * b), math.ceil(1.05 * t) + head.reserve())
        for t, b in zip(title, body)
    )
    return Metrics(node, minimum, preferred, left, pad, 0)


def fit_card(metrics: Metrics, theme: Theme, width: float) -> Item:
    """Place the text, track and icons in local coordinates for verification."""
    node, pad = metrics.node, metrics.right
    style = node.item_style
    available = width - metrics.left - pad
    head = _header(node, theme)
    gap, d = head.gap, head.diameter
    title = _block("title", node.title, theme, available - head.reserve()) if node.title else None
    blocks = [b for b in (head.badge, title, head.value if not d else None) if b]
    height = max([head.icon, *(b.envelope().h for b in blocks)])
    x = metrics.left
    if head.badge:
        head.badge.x = x
        x += head.badge.width * 1.05 + gap
    icon = Box(x, (height - head.icon) / 2, head.icon, head.icon) if head.icon else None
    if title:
        title.x = x + (head.icon + gap if icon else 0)
    if head.value and not d:
        head.value.anchor = "end"
        head.value.x = width - pad
    for block in blocks:
        block.baseline = (height - block.envelope().h) / 2 + 0.85 * block.size

    divider = 0
    if style in ("indexed-card", "candy-card"):
        divider = height + gap
        height = divider + (2 if style == "indexed-card" else 0)
    if node.body:
        body = _block("body", node.body, theme, available)
        body.x = metrics.left
        height += gap if height else 0
        body.baseline = height + 0.85 * body.size
        height += body.envelope().h
        blocks.append(body)

    margin = math.ceil(pad * 0.75)
    shift = margin + max(0, d - height) / 2
    for block in blocks:
        block.baseline += shift
    if icon:
        icon = icon._replace(y=icon.y + shift)
    indicator = None
    if d:
        height = max(d, height)
        indicator = Box(pad, margin + (height - d) / 2, d, d)
        if head.value:
            value = head.value
            value.x, value.anchor = pad + d / 2, "middle"
            value.baseline = margin + (height - value.envelope().h) / 2 + 0.85 * value.size
            blocks.append(value)
    if style == "progress-card":
        indicator = Box(pad, shift + height + gap, available, math.ceil(pad / 2))
        height += gap + indicator.h
    safe = Box(pad, margin, width - 2 * pad, height)
    return Item(metrics, width, height + 2 * margin, safe, blocks, icon,
                divider=divider + shift, indicator=indicator)


def _ring(group, spec, index, node, box, track):
    r = box.w / 2
    validate_ooxml_line_width(px_to_emu(r * 0.2))
    ring = disc(group, box.x + r, box.y + r, r * 0.9, "none")
    ring.attrib.update({"stroke": track, "stroke-width": fmt(r * 0.2)})
    # An equal start and end means a complete Office arc. Never emit it for zero.
    turn = 360 * ANGLE_UNIT
    sweep = round(node.value / 100 * turn)
    if sweep:
        start = 270 * ANGLE_UNIT
        fragment = render_preset_shape_fragment(
            "blockArc", tuple(box), element_id=f"{spec.id}--shape-{index}",
            adjustments={"adj1": start, "adj2": (start + sweep) % turn, "adj3": PERCENT_UNIT // 10},
            style={"fill": node.accent, "stroke": "none"},
        )
        group.append(ET.fromstring(fragment))


def _check(group, node, box, track):
    x, y, d, _ = box
    if not node.done:
        ring = disc(group, x + d / 2, y + d / 2, d * 0.46, "none")
        ring.attrib.update({"stroke": track, "stroke-width": fmt(d * 0.08)})
        return
    disc(group, x + d / 2, y + d / 2, d / 2, node.accent)
    points = [(0.25, 0.51), (0.43, 0.69), (0.76, 0.33)]
    path = "M " + " L ".join(f"{fmt(x + a * d)} {fmt(y + b * d)}" for a, b in points)
    ET.SubElement(group, "path", d=path, fill="none", stroke=contrast_text(node.accent),
                  **{"stroke-width": fmt(d * 0.1), "stroke-linecap": "round", "stroke-linejoin": "round"})


def paint_card(group: ET.Element, placed: Placement, index: int, spec: Spec) -> None:
    """Draw the background, header decoration and progress geometry under the text."""
    from .items import _rect_attrs, _shadow

    item, box = placed.item, placed.box
    node = item.metrics.node
    style = node.item_style
    border = tint_toward(node.accent, node.fill, 0.74)
    card = Box(box.x + 0.5, box.y + 0.5, box.w - 1, box.h - 1)
    panel = ET.SubElement(group, "rect", _rect_attrs(card), rx="14", fill=node.fill, stroke=border)
    _shadow(panel, spec)
    x, y = placed.content_origin()
    if style == "candy-card":
        cap = box._replace(h=y + item.divider - box.y) if node.body else box
        ET.SubElement(group, "rect", _rect_attrs(cap), rx="14", fill=readable(node.accent, "#FFFFFF"))
    elif style == "indexed-card":
        rule = Box(x + item.safe.x, y + item.divider, item.safe.w, 2)
        ET.SubElement(group, "rect", _rect_attrs(rule), fill=tint_toward(node.accent, node.fill, 0.35))
    else:
        local = item.indicator
        area = local._replace(x=x + local.x, y=y + local.y)
        track = tint_toward(node.accent, node.fill, 0.78)
        if style == "circular-progress":
            _ring(group, spec, index, node, area, track)
        elif style == "done-list":
            _check(group, node, area, tint_toward(node.accent, node.fill, 0.5))
        else:
            ET.SubElement(group, "rect", _rect_attrs(area), fill=track, rx=fmt(area.h / 2))
            fill = area._replace(w=area.w * node.value / 100)
            if fmt(fill.w) != "0":
                # Floor half the serialized short side. Rounding up makes Office
                # clamp just one radius and converts the bar to a freeform.
                units = 10 ** COORDINATE_DECIMAL_PLACES
                short = round(float(fmt(min(fill.w, fill.h))) * units)
                rx = fmt((short // 2) / units)
                ET.SubElement(group, "rect", _rect_attrs(fill), fill=node.accent, rx=rx)
