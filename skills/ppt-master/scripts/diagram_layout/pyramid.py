#!/usr/bin/env python3
"""
PPT Master - Native Pyramid and Funnel Layout

Slice one tapered envelope into Office presets with horizontal text and optional leaders.

Usage:
    Internal module for diagram_fragment_svg.py. See docs/diagram-fragment.md.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input pyramid.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Iterable
from xml.etree import ElementTree as ET

from pptx_to_svg.preset_authoring import render_preset_shape_fragment

from . import medallion
from .colors import contrast_text, readable
from .geometry import Layout, Placement, centered
from .measure import Metrics, fit, measure
from .spec import Box, Spec


@dataclass
class Tier:
    box: Box
    preset: str
    adj: int
    label: Placement
    diameter: float = 0

    def chord(self, y: float, down: bool) -> float:
        """Return the rendered width at page y, including Office guide quantization."""
        _, top, w, h = self.box
        # presetShapeDefinitions.xml: trapezoid x2 = ss * pin(0, adj, maxAdj) / 100000.
        inset = w / 2 if self.preset == "triangle" else min(w / 2, min(w, h) * self.adj / 100000)
        from_base = y - top if down else self.box.bottom - y
        return w - 2 * inset * from_base / h


def _labels(spec, metrics):
    """Keep the full callout and transfer its badge into the shape in side mode."""
    inner, outer, sizes = [], [], []
    for index, m in enumerate(metrics, 1):
        # These labels need symmetric padding, independent of the node style's cutouts.
        node = replace(m.node, item_style="card")
        size = 0
        if spec.label_mode == "side":
            if spec.theme.palette:
                size = medallion.diameter(node, spec.theme, index, 2.8 * spec.theme.body_size)
                outer.append(measure(replace(node, icon="", badge=node.badge if node.icon else "",
                                             fill=spec.theme.surface), spec.theme))
                node = replace(node, title="", body="", badge="" if node.icon else node.badge or f"{index:02d}")
            else:
                outer.append(measure(replace(node, badge=""), spec.theme))
                node = replace(node, title="", body="", icon="", badge=node.badge or f"{index:02d}")
        elif spec.theme.palette:
            node = replace(node, text_color=node.text_color or contrast_text(node.fill),
                           accent=contrast_text(node.fill))
        metric = measure(node, spec.theme)
        inner.append(replace(metric, minimum=max(metric.minimum, size)))
        sizes.append(size)
    return inner, outer, sizes


def solve(spec: Spec, metrics: list[Metrics]) -> Layout:
    """Compute conservative chord widths before wrapping, then solve the common pitch."""
    inner, outer, sizes = _labels(spec, metrics)
    return solve_tiers(spec, inner, outer, sizes, share=0.45, cap=0 if spec.apex == "triangle" else 0.30)


def solve_tiers(spec: Spec, inner: list[Metrics], outer: list[Metrics], sizes: list[float],
                *, share: float, cap: float) -> Layout:
    """Slice a single tapered envelope, accounting for the gaps between tiers."""
    down = spec.direction == "down" or spec.variant == "funnel"
    triangle = spec.apex == "triangle"
    share = share if outer else 1
    gap = max(1, spec.gap)
    count = len(inner)
    ranks = list(reversed(range(count))) if down else range(count)
    # A triangle takes two pitches, with content centered in the wider pitch.
    # At pitch k the distance from the tip is k * (H + gap) / slots >= k * H / slots.
    # This lower bound decouples wrap widths from the resulting tier heights.
    slots = count + int(triangle)
    fractions = [cap + (1 - cap) * (rank + int(triangle)) / slots for rank in ranks]
    minimum = max(m.minimum / (share * fraction) for m, fraction in zip(inner, fractions))
    leader = max(10, math.ceil(1.5 * spec.theme.body_size))
    if outer:
        minimum = max(minimum, (leader + max(m.minimum for m in outer)) / (1 - share))
    width = max(spec.frame.w, math.ceil(minimum - 1e-8))
    base = width * share
    labels = [fit(m, spec.theme, base * f, center=True) for m, f in zip(inner, fractions)]
    for label, size in zip(labels, sizes):
        label.height = max(label.height, size)
    callouts = [fit(m, spec.theme, width - base - leader, center=False) for m in outer]
    height = max(spec.frame.h, slots * max(it.height for it in labels + callouts) + (slots - 1) * gap)
    area = centered(spec.frame, width, height)
    pitch = (height + gap) / slots
    cx = area.x + base / 2
    slope = base * (1 - cap) / (2 * height)
    nodes, routes, tiers = {}, {}, []
    for i, (rank, label) in enumerate(zip(ranks, labels)):
        apex = triangle and rank == 0
        far = (rank + int(triangle) + 1) * pitch - gap
        w = base * cap + 2 * slope * far
        h = (2 if apex else 1) * pitch - gap
        y = area.bottom - far if down else area.y + far - h
        box = Box(cx - w / 2, y, w, h)
        cy = y + h / 2
        if apex:
            cy += (-1 if down else 1) * pitch / 2
        placed = Placement(label, Box(cx - label.width / 2, cy - label.height / 2, label.width, label.height))
        adj = 50000 if apex else round(100000 * slope * h / min(w, h))
        tier = Tier(box, "triangle" if apex else "trapezoid", adj, placed, sizes[i])
        tiers.append(tier)
        key = label.metrics.node.id
        if outer:
            item = callouts[i]
            x = area.x + base + leader
            placed = Placement(item, Box(x, cy - item.height / 2, item.width, item.height))
            routes[key, key] = [(cx + tier.chord(cy, down) / 2, cy), (x, cy)]
        nodes[key] = placed
    return Layout(bounds=area, nodes=nodes, routes=routes, tiers=tiers)


def verify_tiers(spec: Spec, layout: Layout) -> Iterable[dict]:
    """Check the actual preset chord at the narrow end of each padded text stack."""
    if len(layout.tiers) != len(spec.nodes):
        yield {"message": "missing or extra tier"}
        return
    down = spec.direction == "down" or spec.variant == "funnel"
    for node, tier in zip(spec.nodes, layout.tiers):
        box, label = tier.box, tier.label.box
        cx = box.x + box.w / 2
        chord = tier.chord(label.bottom if down else label.y, down)
        if (label.y < box.y - 1e-6 or label.bottom > box.bottom + 1e-6
                or label.x < cx - chord / 2 - 0.01 or label.right > cx + chord / 2 + 0.01):
            yield {"node": node.id, "message": "label exceeds the narrow tier chord"}
        if spec.label_mode == "side":
            item = tier.label.item
            if tier.diameter:
                if tier.diameter > min(label.w, label.h) + 1e-6:
                    yield {"node": node.id, "message": "medallion exceeds tier"}
            elif len(item.blocks) != 1 or item.blocks[0].width > item.safe.w + 1e-6:
                yield {"node": node.id, "message": "badge exceeds tier"}
            callout = layout.nodes[node.id].box
            cy = callout.y + callout.h / 2
            start = cx + tier.chord(cy, down) / 2
            route = layout.routes[node.id, node.id]
            if (len(route) != 2 or start >= callout.x or math.dist(route[0], (start, cy)) > 1e-6
                    or math.dist(route[1], (callout.x, cy)) > 1e-6):
                yield {"node": node.id, "message": "leader misses the tier or its callout"}


def paint_tier(parent: ET.Element, spec: Spec, tier: Tier, index: int, fill: str) -> None:
    """Rotate the native shape independently of all text."""
    fragment = render_preset_shape_fragment(
        tier.preset, tuple(tier.box), element_id=f"{spec.id}--shape-{index}",
        rotate=180 if spec.direction == "down" or spec.variant == "funnel" else None,
        adjustments={"adj": tier.adj},
        filter_id=f"{spec.id}--shadow" if spec.theme.shadow else None,
        style={"fill": spec.theme.surface if fill == "none" else fill, "stroke": "none"},
    )
    parent.append(ET.fromstring(fragment))


def render_tiers(group: ET.Element, spec: Spec, layout: Layout) -> None:
    """Group the preset, its horizontal label and any callout into one editable tier."""
    from .items import paint_content

    for index, (node, tier) in enumerate(zip(spec.nodes, layout.tiers), 1):
        parent = ET.SubElement(group, "g", id=f"{spec.id}--node-{index}")
        if node.alt:
            parent.set("data-pptx-alt", node.alt)
        paint_tier(parent, spec, tier, index, node.fill)
        if tier.diameter:
            box = tier.label.box
            face = contrast_text(node.fill)
            medallion.paint(parent, node, spec.theme, index, box.x + box.w / 2, box.y + box.h / 2,
                            tier.diameter, face, readable(node.accent, face))
        else:
            paint_content(parent, tier.label, spec.theme, ensure_contrast=True)
        if spec.label_mode == "side":
            title = readable(node.accent, spec.theme.surface) if spec.theme.palette else None
            paint_content(parent, layout.nodes[node.id], spec.theme, title_color=title)
