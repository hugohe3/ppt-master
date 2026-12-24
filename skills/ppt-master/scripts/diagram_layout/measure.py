#!/usr/bin/env python3
"""
PPT Master - Diagram Text Measurement

Size each label using the native text estimator and position its checker envelope.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input diagram.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from compact_svg_coordinates import format_coordinate
from text_measure import measure_text, text_box, wrap_text_with_joins

from . import medallion
from .spec import (
    CARD_STYLES,
    PRESETS,
    RICH_STYLES,
    Box,
    Node,
    Theme,
)


_RULE_HEIGHT = 3


@dataclass
class Block:
    role: str
    lines: list[str]
    width: float
    size: float
    dy: float
    x: float = 0
    baseline: float = 0
    anchor: str = "start"
    joins: tuple[bool | None, ...] = ()

    @property
    def paragraph_starts(self) -> frozenset[int]:
        """Return the continuation rows that begin authored paragraphs."""
        return frozenset(i for i, join in enumerate(self.joins, 1) if join is None)

    def envelope(self) -> Box:
        """Use the checker's line ascent, descent and full measured width."""
        rect = text_box(x=self.x, baseline_y=self.baseline, size=self.size,
                        lines=len(self.lines), dy=self.dy, width=self.width, anchor=self.anchor)
        return Box(rect["x"], rect["y"], rect["width"], rect["height"])


@dataclass
class Metrics:
    node: Node
    minimum: int
    preferred: int
    left: float
    right: float
    notch: float
    diameter: float = 0
    corner_radius: float = 0


@dataclass
class Item:
    metrics: Metrics
    width: float
    height: float
    safe: Box
    blocks: list[Block]
    icon: Box | None
    seal: Box | None = None
    divider: float = 0
    indicator: Box | None = None

    def underline(self) -> Box:
        """Use the same local rule for measurement, verification and painting."""
        return Box(self.safe.x, self.divider, min(80, self.safe.w), _RULE_HEIGHT)

    def seal_bounds(self) -> Box:
        """Include concentric halos in the collision test."""
        seal = self.seal
        style = self.metrics.node.item_style
        pad = 0
        if style == "icon-medallion":
            pad = seal.w * 0.1
        elif style in ("badge-card", "ribbon-step"):
            pad = min(4, seal.y, seal.x, self.width - seal.right)
        return Box(seal.x - pad, seal.y - pad, seal.w + 2 * pad, seal.h + 2 * pad)

    def tight_width(self) -> int:
        """Find the smallest width preserving these lines and header decorations."""
        content = math.ceil(max(block.width for block in self.blocks) * 1.05)
        return max(self.metrics.minimum, content + self.metrics.left + self.metrics.right)


def _style(role, theme):
    title = role == "title"
    return dict(size=theme.title_size if title else theme.body_size,
                family=theme.title_font_family if title else theme.font_family,
                weight="normal" if role == "body" else "bold")


def measure_word(metrics: Metrics, theme: Theme, size: float, bold: bool) -> Item:
    """Measure one unwrapped term, keeping the same envelope for SVG and Office."""
    text = metrics.node.title
    width = measure_text(text, size=size, family=theme.font_family, weight="bold" if bold else "normal")
    if not math.isfinite(width) or width <= 0 or float(format_coordinate(width)) <= 0:
        from .geometry import LayoutError

        raise LayoutError(f"{metrics.node.id}: {text!r} has no measurable width. Supply a visible word.",
                          nodes=[metrics.node.id])
    block = Block("title", [text], width, size, 0, width / 2, 0.85 * size, "middle")
    box = block.envelope()
    return Item(metrics, box.w, box.h, box, [block], None)


def wrap_label(
    value: str, max_width: float, *, size: float, family: str, weight: str,
) -> tuple[list[str], float, tuple[bool | None, ...]]:
    """Wrap each authored paragraph and keep its boundary distinct from soft wraps."""
    lines, widths, joins = [], [], []
    for paragraph in value.splitlines():
        if lines:
            joins.append(None)
        wrapped, sizes, _, spaces = wrap_text_with_joins(
            paragraph, max_width=max_width, size=size, family=family, weight=weight,
        )
        lines.extend(wrapped)
        widths.extend(sizes)
        joins.extend(spaces)
    return lines, max(widths, default=0), tuple(joins)


def _block(role, value, theme, width, *, size=None):
    style = _style(role, theme)
    if size is not None:
        style["size"] = size
    lines, measured, joins = wrap_label(value, width / 1.05, **style)
    size = style["size"]
    return Block(role=role, lines=lines, width=measured, size=size,
                 dy=round(size * 1.4, 2), joins=joins)


def _header(node, theme):
    if node.item_style in RICH_STYLES:
        # The disc takes the icon first. Preserve a second, explicit badge as text.
        node = replace(node, icon="", badge=node.badge if node.icon else "")
    badge = _block("badge", node.badge, theme, math.inf) if node.badge else None
    icon = math.ceil(theme.body_size * 1.8) if node.icon else 0
    space = math.ceil(theme.body_size * 0.6) if icon and badge else 0
    return badge, icon, space


def _widths(node, role, theme):
    value = getattr(node, role)
    if not value:
        return 0, 0
    # A zero budget exposes exactly the indivisible units used by wrap_text.
    minimum = _block(role, value, theme, 0).width
    preferred = max(measure_text(line, **_style(role, theme)) for line in value.splitlines())
    return minimum, preferred


def measure(node: Node, theme: Theme) -> Metrics:
    """Find unbreakable and single-line widths, including decorations and cutouts."""
    if node.item_style in CARD_STYLES:
        from .item_cards import measure_card

        return measure_card(node, theme)
    badge, icon, space = _header(node, theme)
    header = icon + space + (badge.width if badge else 0)
    title, body = (_widths(node, role, theme) for role in ("title", "body"))
    minimum, preferred = (max(header, t, b) for t, b in zip(title, body))

    pad = math.ceil(theme.body_size)
    notch = pad if node.item_style in PRESETS else 0
    left = pad + (notch if node.item_style == "chevron" else 0)
    right = pad + notch
    diameter = 0
    style = node.item_style
    if style in RICH_STYLES:
        scale = {"icon-medallion": 3.6, "ribbon-step": 3, "underline": 1.7}.get(style, 2.6)
        diameter = math.ceil(scale * pad)
        if style == "underline" and not (node.icon or node.badge):
            diameter = math.ceil(pad / 2)
        else:
            diameter = medallion.diameter(node, theme, 1, diameter)
        if style == "icon-medallion":
            minimum = max(minimum, diameter * 1.2)
            preferred = max(minimum, preferred)
        else:
            left = diameter + pad
            if style in ("badge-card", "ribbon-step"):
                left += math.ceil(pad * 0.6)
            if style == "capsule":
                minimum = max(minimum, min(preferred, 8 * pad))
                height = _content(node, theme, math.ceil(minimum * 1.05))[2]
                right = max(diameter // 2, math.ceil(height * 0.53)) + pad
                left = max(left, right + diameter // 2)
    if node.item_style == "pill":
        # Reserve the caps for the tallest permitted wrap of this capsule.
        minimum = max(minimum, min(preferred, 8 * theme.body_size))
        height = _content(node, theme, math.ceil(minimum * 1.05))[2]
        left = right = math.ceil(height / 2 + theme.body_size * 0.7)
    # Keep even a tiny label large enough for a centered arrowhead on either axis.
    return Metrics(node=node, minimum=max(10, math.ceil(minimum * 1.05) + left + right),
                   preferred=max(10, math.ceil(preferred * 1.05) + left + right),
                   left=left, right=right, notch=notch, diameter=diameter,
                   corner_radius=theme.body_size * 0.4 if style == "card" else 0)


def _content(node, theme, width, center=None):
    """Stack the header, title and body in local padded coordinates."""
    if center is None:
        center = node.item_style in ("pill", *PRESETS)
    badge, size, space = _header(node, theme)
    header_width = size + space + (badge.width if badge else 0)
    y = max(size, badge.envelope().h if badge else 0)
    x = (width - header_width) / 2 if center else 0
    icon = Box(x, (y - size) / 2, size, size) if size else None
    blocks = []
    if badge:
        badge.x = x + size + space
        if center and not icon:
            badge.anchor = "middle"
            badge.x = width / 2
        badge.baseline = (y - badge.envelope().h) / 2 + 0.85 * badge.size
        blocks.append(badge)
    for role in ("title", "body"):
        value = getattr(node, role)
        if not value:
            continue
        if y:
            y += math.ceil(theme.body_size * 0.4)
        block = _block(role, value, theme, width)
        if center:
            block.anchor = "middle"
            block.x = width / 2
        block.baseline = y + 0.85 * block.size
        y += block.envelope().h
        blocks.append(block)
    return blocks, icon, y


def _rich_item(metrics, theme, width, available):
    node, d = metrics.node, metrics.diameter
    style = node.item_style
    stacked = style == "icon-medallion"
    blocks, _, height = _content(node, theme, available, center=stacked)
    pad = math.ceil(theme.body_size * 0.8)
    sx = (width - d) / 2 if stacked else metrics.left - d - pad / 2
    divider = 0
    if stacked:
        sy = max(pad / 2, d * 0.1)
        shift = sy + d * 1.1 + pad
        h = shift + height + pad / 2
    elif style == "ribbon-step":
        sx = pad / 2
        body = blocks[-1] if blocks[-1].role == "body" and len(blocks) > 1 else None
        head = blocks[-2].envelope().bottom if body else height
        divider = max(d + pad, head + 2 * pad)
        shift = (divider - head) / 2
        sy = (divider - d) / 2
        h = divider
        if body:
            body.baseline = divider + pad + 0.85 * body.size - shift
            h += body.envelope().h + 2 * pad
    else:
        if style == "badge-card":
            sx = pad / 2
        if style == "underline":
            divider = next((b.envelope().bottom for b in blocks if b.role == "title"), height) + pad / 3
            space = max(pad * 0.7, pad / 3 + _RULE_HEIGHT)
            if blocks[-1].role == "body" and node.title:
                blocks[-1].baseline += space
            height += space
            pad /= 2
        h = max(height + 2 * pad, d + pad)
        shift = (h - height) / 2
        sy = (h - d) / 2
        if style == "underline":
            divider += shift
            if node.body:
                sy = max(0, min(h - d, divider - pad - d / 2 - blocks[0].size / 2))
    for block in blocks:
        block.x += metrics.left
        block.baseline += shift
    return Item(metrics, width, h, Box(metrics.left, 0, available, h), blocks, None,
                Box(sx, sy, d, d), divider)


def fit(metrics: Metrics, theme: Theme, width: float, *, center: bool | None = None,
        padding: float | None = None) -> Item:
    """Wrap without scaling and keep a five percent allowance around the line stack."""
    if metrics.node.item_style in CARD_STYLES:
        from .item_cards import fit_card

        return fit_card(metrics, theme, width)
    available = width - metrics.left - metrics.right
    if metrics.diameter:
        return _rich_item(metrics, theme, width, available)
    blocks, icon, height = _content(metrics.node, theme, available, center)
    pad = math.ceil(theme.body_size * 0.7) if padding is None else padding
    h = max(10, math.ceil(height * 1.05) + 2 * pad)
    safe = Box(metrics.left, pad, available, h - 2 * pad)
    shift = (h - height) / 2
    for block in blocks:
        block.x += metrics.left
        block.baseline += shift
    if icon:
        icon = Box(icon.x + metrics.left, icon.y + shift, icon.w, icon.h)
    return Item(metrics=metrics, width=width, height=h, safe=safe, blocks=blocks, icon=icon)
