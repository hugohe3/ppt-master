#!/usr/bin/env python3
"""
PPT Master - Native Word Cloud

Pack editable terms on an elliptical Archimedean spiral in page coordinates.

Usage:
    Internal module for diagram_fragment_svg.py.

Examples:
    python3 scripts/diagram_fragment_svg.py render --input words.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from svg_to_pptx.drawingml.utils import (
    DRAWINGML_TEXT_FONT_SIZE_MIN,
    FONT_PX_TO_HUNDREDTHS_PT,
    font_px_to_hpt,
    is_cjk_char,
)

from .colors import readable, tint_toward
from .geometry import Layout, Placement, centered
from .measure import Metrics, measure_word
from .spec import (
    Box,
    Node,
    Spec,
    _choice,
    _color,
    _fields,
    _number,
    _string,
)

_MIN_SIZE = math.ceil(100 * DRAWINGML_TEXT_FONT_SIZE_MIN / FONT_PX_TO_HUNDREDTHS_PT) / 100
_GOLDEN_ANGLE = math.pi * (3 - math.sqrt(5))
_BOLD_THRESHOLD = 0.65
_MIN_GAP = 1.1  # Preserve one pixel of clearance after coordinate rounding.


@dataclass
class Cloud(Layout):
    rotated: set[str] = field(default_factory=set)


def parse(spec: Spec, raw: dict, default_style: str) -> None:
    """Assign stable input IDs and normalize weights independently of shape coordinates."""
    words = raw.get("words")
    if not isinstance(words, list) or not 6 <= len(words) <= 45:
        raise ValueError("words requires 6 to 45 entries")
    spec.orientation = _choice(raw.get("orientation", "horizontal"), ("horizontal", "mixed"), "orientation")
    low = _number(raw.get("min_font_size", spec.theme.body_size), "min_font_size", positive=True)
    high = _number(raw.get("max_font_size", 3 * spec.theme.title_size), "max_font_size", positive=True)
    spec.min_font_size = low if "min_font_size" in raw else min(low, high)
    spec.max_font_size = high if "max_font_size" in raw else max(low, high)
    font_px_to_hpt(spec.min_font_size)
    font_px_to_hpt(spec.max_font_size)
    if spec.min_font_size > spec.max_font_size:
        raise ValueError("min_font_size must be at most max_font_size")
    for i, word in enumerate(words):
        path = f"words[{i}]"
        _fields(word, {"text", "weight", "accent", "alt"}, path)
        text = _string(word.get("text"), path + ".text")
        if text != text.strip() or len(text.splitlines()) != 1 or "\t" in text:
            raise ValueError(f"{path}.text must be a single trimmed line")
        weight = word.get("weight")
        if type(weight) not in (int, float) or not math.isfinite(weight) or weight <= 0:
            raise ValueError(f"{path}.weight must be positive and finite")
        color = _color(word["accent"], path + ".accent") if "accent" in word else ""
        alt = _string(word["alt"], path + ".alt") if "alt" in word else ""
        spec.nodes.append(Node(f"word-{i + 1}", "card", color, "none", title=text, value=float(weight), alt=alt))
    low, high = min(n.value for n in spec.nodes), max(n.value for n in spec.nodes)
    span = high - low
    distinct = math.isfinite(span) and span > 0
    for i, node in enumerate(spec.nodes):
        node.value = (node.value - low) / span if distinct else 0.5
        ink = node.accent or tint_toward(spec.theme.primary(i), spec.theme.secondary_text, 0.6 * (1 - node.value))
        node.accent = readable(ink, spec.theme.surface)


def _position(frame, width, height, occupied, gap, phase):
    """Try the center first, then equal angular steps with linearly increasing radius."""
    free_x, free_y = (frame.w - width) / 2, (frame.h - height) / 2
    if min(free_x, free_y) < 0:
        return None
    cx, cy = frame.x + free_x, frame.y + free_y
    # Expand each obstacle once to exclude illegal upper-left corners.
    blocked = [(b.x - width - gap, b.y - height - gap, b.right + gap, b.bottom + gap) for b in occupied]
    for i in range(1800):
        angle, radius = i * 0.23 + phase, i / 1250
        x, y = cx + free_x * radius * math.cos(angle), cy + free_y * radius * math.sin(angle)
        if abs(x - cx) > free_x or abs(y - cy) > free_y:
            continue
        if not any(l < x < r and t < y < b for l, t, r, b in blocked):
            return Box(x, y, width, height)
    # A thin remaining pocket can fall between spiral samples. A free box can
    # always slide up and left until it reaches two obstacle or frame edges.
    xs = [frame.x] + [r for _, _, r, _ in blocked if r + width <= frame.right]
    ys = [frame.y] + [b for _, _, _, b in blocked if b + height <= frame.bottom]
    for y in sorted(ys, key=lambda v: abs(v - cy)):
        row = [(l, r) for l, t, r, b in blocked if t < y < b]
        for x in xs:
            if not any(l < x < r for l, r in row):
                return Box(x, y, width, height)
    return None


def _pack(spec, items, gap):
    cloud = Cloud(bounds=spec.frame, nodes={}, routes={})
    occupied = []
    mixed = spec.orientation == "mixed"
    # Prefer rotating Latin terms. Keep the largest term and CJK phrases upright
    # when both scripts are present.
    turns = set()
    if mixed:
        latin = [i for i, item in enumerate(items) if i and not any(map(is_cjk_char, item.metrics.node.title))]
        candidates = latin or list(range(1, len(items)))
        stride = max(2, round(4 * len(candidates) / len(items)))
        turns.update(candidates[min(2, len(candidates) - 1)::stride])
    for i, item in enumerate(items):
        key = item.metrics.node.id
        vertical = mixed and i in turns
        for turn in ((vertical, not vertical) if mixed else (False,)):
            w, h = (item.height, item.width) if turn else (item.width, item.height)
            box = _position(spec.frame, w, h, occupied, gap, i * _GOLDEN_ANGLE)
            if box is not None:
                occupied.append(box)
                cloud.nodes[key] = Placement(item, box)
                if turn:
                    cloud.rotated.add(key)
                break
        else:
            return None
    left, top = min(b.x for b in occupied), min(b.y for b in occupied)
    cloud.bounds = Box(left, top, max(b.right for b in occupied) - left, max(b.bottom for b in occupied) - top)
    return cloud


def _minimum_rows(frame, items):
    """Recover narrow pockets lost to the center-first seed at the Office size floor."""
    rows = []
    width = max(frame.w, max(item.width for item in items))
    for item in sorted(items, key=lambda it: -it.width):
        for row in rows:
            if row[-1].box.right + _MIN_GAP + item.width <= width:
                break
        else:
            row = []
            rows.append(row)
        x = row[-1].box.right + _MIN_GAP if row else 0
        row.append(Placement(item, Box(x, 0, item.width, item.height)))
    step = items[0].height + _MIN_GAP
    area = centered(frame, max(r[-1].box.right for r in rows), len(rows) * step - _MIN_GAP)
    cloud = Cloud(bounds=area, nodes={}, routes={})
    for i, row in enumerate(rows):
        x = area.x + (area.w - row[-1].box.right) / 2
        for item, box, _ in row:
            box = box._replace(x=x + box.x, y=area.y + i * step)
            cloud.nodes[item.metrics.node.id] = Placement(item, box)
    return cloud


def solve(spec: Spec, metrics: list[Metrics]) -> Cloud:
    """Restart the entire cloud on crowding, keeping relative sizes and every term."""
    ordered = sorted(metrics, key=lambda m: -m.node.value)
    span = spec.max_font_size - spec.min_font_size
    scale = 1.0
    while True:
        items = []
        for m in ordered:
            requested = spec.min_font_size + span * m.node.value
            size = max(_MIN_SIZE, round(scale * requested, 2))
            items.append(measure_word(m, spec.theme, size, m.node.value >= _BOLD_THRESHOLD))
        gap = max(_MIN_GAP, spec.gap * scale)
        cloud = _pack(spec, items, gap)
        if cloud:
            return cloud
        if items[0].blocks[0].size <= _MIN_SIZE and gap <= _MIN_GAP:
            return _minimum_rows(spec.frame, items)
        area = sum(i.width * i.height for i in items)
        if not math.isfinite(area) or area <= 0:
            raise ValueError("Word area must be positive and finite. Check the words and font sizes.")
        scale *= min(0.9, math.sqrt(spec.frame.w * spec.frame.h / area))


def verify(spec: Spec, layout: Cloud) -> list[dict]:
    """The shared verifier checks every rotated envelope and item."""
    if not layout.rotated.issubset(layout.nodes) or (layout.rotated and spec.orientation != "mixed"):
        return [{"message": "unexpected word rotation"}]
    return []


def render(group: ET.Element, spec: Spec, layout: Cloud) -> None:
    """Match the editable textbox to the measured area before rotating about its center."""
    for index, (key, (item, box, _)) in enumerate(layout.nodes.items(), 1):
        node, block = item.metrics.node, item.blocks[0]
        cx, cy = box.x + box.w / 2, box.y + box.h / 2
        frame = centered(box, item.width, item.height)
        parent = group
        if node.alt:
            # The native exporter preserves alternative text on groups.
            parent = ET.SubElement(group, "g", id=f"{spec.id}--node-{index}")
            parent.set("data-pptx-alt", node.alt)
        text = ET.SubElement(parent, "text", id=f"{spec.id}--shape-{index}", fill=node.accent,
                             x=fmt(cx), y=fmt(frame.y + block.baseline))
        text.attrib.update({"font-size": fmt(block.size), "text-anchor": "middle",
                            "data-pptx-frame": " ".join(map(fmt, frame)), "data-pptx-text-baseline": "metrics-v1"})
        if node.value >= _BOLD_THRESHOLD:
            text.set("font-weight", "bold")
        if key in layout.rotated:
            text.set("transform", f"rotate(-90 {fmt(cx)} {fmt(cy)})")
        text.text = node.title
