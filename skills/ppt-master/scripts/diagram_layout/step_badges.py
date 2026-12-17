#!/usr/bin/env python3
"""
PPT Master - Sequence Step Badges

Share the measured discs and captions of ribbon and staircase stops.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input steps.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import replace
from xml.etree import ElementTree as ET

from . import medallion
from .colors import contrast_text, readable
from .measure import Metrics, measure
from .milestones import Milestones, _RIM
from .spec import CARD_STYLES, Box, Spec


def diameter(spec: Spec, scale: float) -> int:
    """Reserve a common rim around the largest supplied badge or icon."""
    body = spec.theme.body_size
    face = max(medallion.diameter(n, spec.theme, i, scale * body)
               for i, n in enumerate(spec.nodes, 1))
    return math.ceil(face + 2 * _RIM * body)


def captions(spec: Spec, metrics: list[Metrics]) -> list[Metrics]:
    """Keep a second explicit badge in the caption when the disc carries an icon."""
    result = []
    for m in metrics:
        source = m.node
        badge = source.badge if source.icon else ""
        node = replace(source, icon="", badge=badge)
        if node.item_style not in CARD_STYLES:
            node = replace(node, item_style="card", fill=spec.theme.surface)
        result.append(measure(node, spec.theme))
    return result


def paint_disc(group: ET.Element, spec: Spec, disc: Box, index: int, *, plain: bool = False) -> None:
    """Keep the white rim and optional shadow outside the measured face."""
    from .items import _shadow

    node = spec.nodes[index - 1]
    r = disc.w / 2
    cx, cy = disc.x + r, disc.y + r
    _shadow(medallion.disc(group, cx, cy, r, "#FFFFFF"), spec)
    face = 2 * (r - _RIM * spec.theme.body_size)
    if plain:
        medallion.disc(group, cx, cy, face / 2, node.accent)
        return
    medallion.paint(group, node, spec.theme, index, cx, cy, face, node.accent, contrast_text(node.accent))


def render(group: ET.Element, spec: Spec, layout: Milestones) -> None:
    """Pair each disc with its own independently editable caption."""
    from .items import _item, paint_content

    for i, (node, disc) in enumerate(zip(spec.nodes, layout.discs), 1):
        if node.item_style in CARD_STYLES:
            paint_disc(group, spec, disc, i)
            _item(group, layout.nodes[node.id], i, spec)
            continue
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{i}")
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        paint_disc(part, spec, disc, i)
        paint_content(part, layout.nodes[node.id], spec.theme, ensure_contrast=True,
                      title_color=readable(node.accent, spec.theme.surface))
