#!/usr/bin/env python3
"""
PPT Master - Overlapping Ribbons

Keep the upright index, icon and caption in the exposed core of each parallelogram.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input ribbons.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from xml.etree import ElementTree as ET

from pptx_to_svg.emu_units import PERCENT_UNIT
from pptx_to_svg.preset_authoring import render_preset_shape_fragment
from svg_to_pptx.drawingml.utils import font_px_to_hpt

from .colors import readable, tint_toward
from .geometry import Layout, Placement, centered
from .measure import Metrics, fit, measure
from .spec import Box, Spec


@dataclass
class Ribbons(Layout):
    adj: int = 0


def _content(spec, metrics):
    """Split the icon and index from the copy so each can be measured at its own size."""
    theme = spec.theme
    size = round(theme.title_size * 1.5, 2)
    font_px_to_hpt(size)
    large = replace(theme, body_size=size)
    headers, captions = [], []
    for i, metric in enumerate(metrics, 1):
        source = metric.node
        face = readable(source.accent, "#FFFFFF")
        node = replace(source, item_style="card", fill=face, accent="#FFFFFF", text_color="#FFFFFF")
        captions.append(measure(replace(node, badge="", icon=""), theme))
        badge = replace(node, title="", body="", badge=source.badge or f"{i:02d}")
        m = measure(badge, large)
        # The index and icon already have clearance from both slanted edges.
        width = m.preferred - m.left - m.right + theme.body_size
        m = replace(m, left=theme.body_size / 2, right=theme.body_size / 2)
        headers.append(fit(m, large, width, center=True, padding=0))
    return headers, captions


def solve(spec: Spec, metrics: list[Metrics]) -> Ribbons:
    """Allocate one extra slant and half a slant of overlap beyond the last pitch."""
    headers, captions = _content(spec, metrics)
    n, body = len(metrics), spec.theme.body_size
    minimum = max(max(h.width for h in headers), max(m.minimum for m in captions))
    available = (spec.frame.w - n * (minimum + 2)) / (n + 1.5)
    slant = max(body, min(4 * body, spec.frame.w / (4.5 * n), available))
    pitch = max(minimum + slant + 2, (spec.frame.w - 1.5 * slant) / n)
    width = pitch - slant - 2
    items = [fit(m, spec.theme, width, center=True, padding=0) for m in captions]
    head, text = max(h.height for h in headers), max(item.height for item in items)
    gap = max(body, spec.gap)
    content = head + 2 * gap + text
    step = min(body, max(0, (spec.frame.h - content - 2 * body) / (n - 1)))
    height = max(content + 2 * body, min(content + 7 * body, spec.frame.h - step * (n - 1)))
    area = centered(spec.frame, n * pitch + 1.5 * slant, height + step * (n - 1))
    shape_width = pitch + 1.5 * slant
    adj = math.floor(PERCENT_UNIT * slant / min(shape_width, height))
    layout = Ribbons(bounds=area, nodes={}, routes={}, adj=adj)
    for i, (header, item) in enumerate(zip(headers, items)):
        x, y = area.x + i * pitch, area.y + (n - 1 - i) * step
        node = item.metrics.node
        layout.rects.append((Box(x, y, shape_width, height), node.fill, 1))
        top = y + (height - content) / 2
        center = x + (pitch + slant) / 2
        zone = Box(center - width / 2, top, width, head)
        layout.labels.append(Placement(header, centered(zone, header.width, header.height)))
        item.height = text
        layout.nodes[node.id] = Placement(item, Box(zone.x, zone.bottom + 2 * gap, width, text))
    return layout


def verify(spec: Spec, layout: Ribbons) -> list[dict]:
    """Intersect the full-height Office chord with the next panel's leftmost edge."""
    from .verify import _contains

    issues = []
    for i, (panel, _, _) in enumerate(layout.rects):
        inset = min(panel.w, panel.h) * layout.adj / PERCENT_UNIT
        left, right = panel.x + inset, panel.right - inset
        if i + 1 < len(layout.rects):
            following = layout.rects[i + 1][0]
            right = min(right, following.x)
            if panel.right - following.x <= inset:
                issues.append({"message": "adjacent ribbons do not overlap"})
        safe = Box(left, panel.y, right - left, panel.h)
        key = spec.nodes[i].id
        if not all(_contains(safe, b) for b in (layout.labels[i].box, layout.nodes[key].box)):
            issues.append({"node": key, "message": "content crosses a ribbon edge"})
    return issues


def render(group: ET.Element, spec: Spec, layout: Ribbons) -> None:
    """Paint each panel over the previous panel's empty trailing edge."""
    from .items import _rect_attrs, paint_content

    for i, (node, header, panel) in enumerate(zip(spec.nodes, layout.labels, layout.rects), 1):
        part = ET.SubElement(group, "g", id=f"{spec.id}--node-{i}")
        if node.alt:
            part.set("data-pptx-alt", node.alt)
        box, fill, _ = panel
        fragment = render_preset_shape_fragment(
            "parallelogram", tuple(box), element_id=f"{spec.id}--shape-{i}",
            adjustments={"adj": layout.adj}, style={"fill": fill, "stroke": "none"},
            filter_id=f"{spec.id}--shadow" if spec.theme.shadow else None,
        )
        part.append(ET.fromstring(fragment))
        caption = layout.nodes[node.id]
        y = caption.box.y - max(spec.theme.body_size, spec.gap)
        rule = centered(Box(caption.box.x, y, caption.box.w, 0), caption.box.w * 0.35, 2)
        ET.SubElement(part, "rect", _rect_attrs(rule), fill=tint_toward(fill, "#FFFFFF", 0.55))
        paint_content(part, header, spec.theme)
        paint_content(part, caption, spec.theme)
