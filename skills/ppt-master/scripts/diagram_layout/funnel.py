#!/usr/bin/env python3
"""
PPT Master - Conversion Funnel

Place upright metrics on an inverted taper and link them to measured callout cards.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input funnel.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

from dataclasses import replace
from xml.etree import ElementTree as ET

from . import pyramid
from .colors import readable
from .geometry import Layout
from .measure import Metrics, measure
from .spec import RICH_STYLES, Spec


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Reserve a quarter of the initial width at the base of the funnel."""
    inner, outer = [], []
    for index, metric in enumerate(metrics, 1):
        node = metric.node
        # Each field belongs to one side. Card metrics and editorial numbers
        # stay on their own cards, even if no separate stage metric was given.
        progress = node.item_style in ("circular-progress", "progress-card")
        value = "" if progress else node.value_label
        keep_badge = bool(value) or node.item_style == "indexed-card"
        if not keep_badge:
            value = node.badge
        use_title = not value and node.title and (spec.label_mode == "inside" or node.body)
        caption = node.title if use_title else value or f"{index:02d}"
        fill = readable(node.accent, "#FFFFFF")
        label = replace(node, item_style="card", title=caption, body="", icon="", badge="",
                        fill=fill, text_color="#FFFFFF")
        m = measure(label, spec.theme)
        inner.append(replace(m, minimum=m.preferred) if value else m)
        if spec.label_mode == "side":
            detail = replace(node, title="" if use_title else node.title, badge=node.badge if keep_badge else "")
            if detail.item_style in RICH_STYLES and detail.item_style != "underline" and not (
                detail.icon or detail.badge
            ):
                detail.badge = f"{index:02d}"
            outer.append(measure(detail, spec.theme))
    return pyramid.solve_tiers(spec, inner, outer, [0] * len(inner), share=0.55, cap=0.25)


def verify(spec: Spec, layout: Layout) -> list[dict]:
    """Check the recomputed Office chords and leader ports."""
    return list(pyramid.verify_tiers(spec, layout))


def render(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Keep metrics and callouts upright and independently editable."""
    from .items import _item, paint_content

    for index, (node, tier) in enumerate(zip(spec.nodes, layout.tiers), 1):
        stage = ET.SubElement(group, "g", id=f"{spec.id}--node-{index + len(spec.nodes)}")
        if node.alt:
            stage.set("data-pptx-alt", node.alt)
        pyramid.paint_tier(stage, spec, tier, index + len(spec.nodes), tier.label.item.metrics.node.fill)
        paint_content(stage, tier.label, spec.theme)
        if spec.label_mode == "side":
            _item(stage, layout.nodes[node.id], index, spec)
