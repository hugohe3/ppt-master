#!/usr/bin/env python3
"""PPT Master - Line geometry checks

Detect unintended near-axis slanted rules and opaque horizontal rules cutting
through text lines in root SVG coordinates. See scripts/docs/svg-pipeline.md
for the advisory contract.

Usage:
    Import from svg_quality.checker after resolving visible text polygons.

Examples:
    from svg_quality.line_geometry import RuleSegment, TextSpan, check_lines

Dependencies:
    Standard library and local SVG diagnostics.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from . import diagnostics
from .text_containers import Bounds


@dataclass
class RuleSegment:
    """A visible non-marker <line> resolved in root SVG coordinates."""

    x1: float
    y1: float
    x2: float
    y2: float
    opacity: float
    decoration: bool
    group_id: str | None
    element_id: str | None


@dataclass
class TextSpan:
    """One axis-aligned visible text line box in root SVG coordinates."""

    left: float
    top: float
    right: float
    bottom: float
    font_size: float
    text: str
    group_id: str | None
    element_id: str | None


@dataclass
class MapPin:
    """Opaque map marker and the number of text spans painted before it."""

    x: float
    y: float
    radius: float
    prior_spans: int

    def contains(self, x: float, y: float) -> bool:
        return math.hypot(self.x - x, self.y - y) <= self.radius


def check_map_callouts(
    result: dict, pins: list[MapPin], labels: list[TextSpan], lines: list[RuleSegment],
) -> None:
    """Review occluded text, coincident pins and isolated leader endpoints."""
    issues = []
    # Concentric circles often form a single pin and its outline.
    pins = list({(pin.x, pin.y): pin for pin in pins}.values())
    for i, pin in enumerate(pins):
        for label in labels[:pin.prior_spans]:
            if label.left < pin.x < label.right and label.top < pin.y < label.bottom:
                issues.append(f'pin at ({pin.x:.0f}, {pin.y:.0f}) over "{label.text[:32]}"')
                break
        if any(other.contains(pin.x, pin.y) or pin.contains(other.x, other.y) for other in pins[:i]):
            issues.append(f'overlaid pins at ({pin.x:.0f}, {pin.y:.0f})')

    # Skip routes between pins and joints of multi-segment leaders.
    segments = [((s.x1, s.y1), (s.x2, s.y2)) for s in lines if not s.decoration]
    ends = Counter(point for pair in segments for point in pair)
    anchored = {point for point in ends if any(pin.contains(*point) for pin in pins)}
    for start, end in segments:
        if (start in anchored) == (end in anchored):
            continue
        x, y = point = end if start in anchored else start
        if ends[point] == 1 and all(
            math.hypot(max(t.left - x, 0, x - t.right), max(t.top - y, 0, y - t.bottom)) > t.font_size
            for t in labels
        ):
            issues.append(f'leader ends away from text at ({x:.0f}, {y:.0f})')
    if issues:
        diagnostics.record(
            result, 'warning', 'Check map callouts: ' + ', '.join(issues[:4]) + '.',
            rule='map_callout', repair_kind='layout_decision',
            metrics={'count': len(issues), 'samples': issues[:4]},
            fix_hint='Trace labels to pins, paint text last and group adjacent locations or use an inset.',
        )


def check_lines(
    result: dict,
    lines: list[RuleSegment],
    text_spans: list[TextSpan],
    canvas: Bounds,
) -> None:
    """Record non-blocking advisories for accidental slanted lines or text-crossing rules."""
    canvas_w = canvas[2] - canvas[0]
    scale = min(canvas_w / 1280, (canvas[3] - canvas[1]) / 720)
    if scale <= 0:
        return

    slanted: list[tuple[str, float, RuleSegment]] = []
    horizontal_rules: list[tuple[float, float, float, RuleSegment]] = []

    for seg in lines:
        dx = abs(seg.x2 - seg.x1)
        dy = abs(seg.y2 - seg.y1)
        if (
            0.5 * scale <= dx <= 10.0 * scale
            and dy >= 24.0 * scale
            and dx / dy <= 0.25
        ):
            slanted.append(('near-vertical', dx, seg))
        elif (
            0.5 * scale <= dy <= 10.0 * scale
            and dx >= 120.0 * scale
            and dy / dx <= 0.12
        ):
            slanted.append(('near-horizontal', dy, seg))
        elif (
            not seg.decoration
            and seg.opacity >= 0.6
            and dy < 0.5 * scale
            and 80.0 * scale <= dx < 0.95 * canvas_w
        ):
            horizontal_rules.append((min(seg.x1, seg.x2), max(seg.x1, seg.x2), (seg.y1 + seg.y2) / 2, seg))

    if slanted:
        orient, offset, first = slanted[0]
        hint = 'Keep x1==x2 for vertical bars (or use rect) and y1==y2 for horizontal rules.'
        diagnostics.record(
            result,
            'warning',
            (
                f'{len(slanted)} {orient} slanted line(s) '
                f'(first: {first.x1:g},{first.y1:g} -> {first.x2:g},{first.y2:g}, '
                f'offset={offset:.1f}px). {hint}'
            ),
            rule='near_axis_slanted_line',
            repair_kind='layout_decision',
            fix_hint=hint,
            group_id=first.group_id,
            element_id=first.element_id,
            metrics={
                'count': len(slanted),
                'orientation': orient,
                'offset_px': round(offset, 2),
                'sample': [round(first.x1, 1), round(first.y1, 1), round(first.x2, 1), round(first.y2, 1)],
            },
        )

    crossings: list[tuple[float, RuleSegment, TextSpan]] = []
    for lx1, lx2, ly, seg in horizontal_rules:
        for span in text_spans:
            span_w = span.right - span.left
            if span_w <= 0 or span.font_size <= 0:
                continue
            overlap_x = min(lx2, span.right) - max(lx1, span.left)
            if overlap_x < min(20.0 * scale, 0.5 * span_w) or overlap_x <= 0:
                continue
            # CJK glyphs reach the top of the box. Leave more room for underlines below.
            top_margin = 0.04 * span.font_size
            bottom_margin = 0.15 * span.font_size
            if span.top + top_margin < ly < span.bottom - bottom_margin:
                crossings.append((ly, seg, span))

    if crossings:
        ly, seg, span = crossings[0]
        snippet = span.text[:28]
        hint = 'Move the divider line or text apart so the rule clears the text box.'
        diagnostics.record(
            result,
            'warning',
            f'{len(crossings)} horizontal rule(s) cross text (first: y={ly:g} cuts {snippet!r}). {hint}',
            rule='rule_crosses_text',
            repair_kind='layout_decision',
            fix_hint=hint,
            group_id=span.group_id or seg.group_id,
            element_id=seg.element_id or span.element_id,
            metrics={
                'count': len(crossings),
                'rule_y': round(ly, 1),
                'text': snippet,
            },
        )
