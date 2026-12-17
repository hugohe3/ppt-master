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
from dataclasses import dataclass

from text_measure import measure_text, text_box, wrap_text

from .spec import (
    PRESETS,
    Box,
    Node,
    Theme,
)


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


@dataclass
class Item:
    metrics: Metrics
    width: float
    height: float
    safe: Box
    blocks: list[Block]
    icon: Box | None

    def tight_width(self) -> int:
        """Find the smallest width preserving these lines and header decorations."""
        content = math.ceil(max(block.width for block in self.blocks) * 1.05)
        return max(self.metrics.minimum, content + self.metrics.left + self.metrics.right)


def _style(role, theme):
    title = role == "title"
    return dict(size=theme.title_size if title else theme.body_size,
                family=theme.title_font_family if title else theme.font_family,
                weight="normal" if role == "body" else "bold")


def _block(role, value, theme, width):
    style = _style(role, theme)
    lines, widths = [], []
    for paragraph in value.splitlines():
        wrapped, sizes, _ = wrap_text(paragraph, max_width=width / 1.05, **style)
        lines.extend(wrapped)
        widths.extend(sizes)
    size = style["size"]
    return Block(role=role, lines=lines, width=max(widths), size=size, dy=round(size * 1.4, 2))


def _header(node, theme):
    badge = _block("badge", node.badge, theme, math.inf) if node.badge else None
    icon = math.ceil(theme.body_size * 1.8) if node.icon else 0
    space = math.ceil(theme.body_size * 0.6) if icon and badge else 0
    return badge, icon, space


def measure(node: Node, theme: Theme) -> Metrics:
    """Find unbreakable and single-line widths, including decorations and cutouts."""
    badge, icon, space = _header(node, theme)
    minimum = preferred = icon + space + (badge.width if badge else 0)
    for role in ("title", "body"):
        value = getattr(node, role)
        if not value:
            continue
        # A zero budget exposes exactly the indivisible units used by wrap_text.
        minimum = max(minimum, _block(role, value, theme, 0).width)
        for line in value.splitlines():
            preferred = max(preferred, measure_text(line, **_style(role, theme)))

    pad = math.ceil(theme.body_size)
    notch = pad if node.item_style in PRESETS else 0
    left = pad + (notch if node.item_style == "chevron" else 0)
    right = pad + notch
    if node.item_style == "pill":
        # Reserve the caps for the tallest permitted wrap of this capsule.
        minimum = max(minimum, min(preferred, 8 * theme.body_size))
        height = _content(node, theme, math.ceil(minimum * 1.05))[2]
        left = right = math.ceil(height / 2 + theme.body_size * 0.7)
    # Keep even a tiny label large enough for a centered arrowhead on either axis.
    return Metrics(node=node, minimum=max(10, math.ceil(minimum * 1.05) + left + right),
                   preferred=max(10, math.ceil(preferred * 1.05) + left + right),
                   left=left, right=right, notch=notch)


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


def fit(metrics: Metrics, theme: Theme, width: float, *, center: bool | None = None) -> Item:
    """Wrap without scaling and keep a five percent allowance around the line stack."""
    available = width - metrics.left - metrics.right
    blocks, icon, height = _content(metrics.node, theme, available, center)
    pad = math.ceil(theme.body_size * 0.7)
    h = max(10, math.ceil(height * 1.05) + 2 * pad)
    safe = Box(metrics.left, pad, available, h - 2 * pad)
    shift = (h - height) / 2
    for block in blocks:
        block.x += metrics.left
        block.baseline += shift
    if icon:
        icon = Box(icon.x + metrics.left, icon.y + shift, icon.w, icon.h)
    return Item(metrics=metrics, width=width, height=h, safe=safe, blocks=blocks, icon=icon)
