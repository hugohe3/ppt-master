#!/usr/bin/env python3
"""
PPT Master - Data Visual Geometry

Measure text once for SVG labels and native companion boxes.

Usage:
    Import Drawing and Scale from visualization_layout.geometry.

Examples:
    python3 scripts/data_visual_svg.py render --input chart.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from diagram_layout.colors import (
    _luminance,
    contrast_text,
    readable,
    tint_toward,
)
from diagram_layout.geometry import segment_crosses_box
from diagram_layout.spec import Box
from text_measure import _normalize_wrap_whitespace, measure_text, wrap_text

from .spec import ROUND, LayoutError, Visual


def element(parent: ET.Element, tag: str, **attrs) -> ET.Element:
    """Keep visible coordinates compact without rounding the source data."""
    return ET.SubElement(parent, tag, {
        k.replace("_", "-"): v if isinstance(v, str) else fmt(v) for k, v in attrs.items()
    })


def line_path(xs: Iterable[float], ys: Iterable[float]) -> str:
    """Build a straight path through coordinate pairs."""
    return "M " + " L ".join(f"{fmt(x)} {fmt(y)}" for x, y in zip(xs, ys))


def plot_comment(key: str, area: dict[str, float]) -> ET.Element:
    """Write the scoped plot rectangle consumed by chart verification."""
    fields = " ".join(f"{k}={fmt(n)}" for k, n in area.items())
    return ET.Comment(f" chart-plot-area: object={key} {fields} ")


def number_format(values: list, unit: str, *, thousands: bool = False) -> tuple[int, str]:
    if '"' in unit:
        raise ValueError("Units cannot contain double quotes")
    exponents = (Decimal(str(v)).normalize().as_tuple().exponent for v in values)
    digits = max(0, -min(exponents, default=0))
    if digits > 30:
        raise ValueError("Rescale the data to fit Excel's fixed-point decimal precision")
    integer = "#,##0" if thousands else "0"
    return digits, integer + ("." + "0" * digits if digits else "") + (f'"{unit}"' if unit else "")


def format_value(value: Decimal | float | int, digits: int, unit: str, *, thousands: bool = False) -> str:
    """Format a scalar for SVG display matching the native Excel number format."""
    sep = "," if thousands else ""
    return f"{Decimal(str(value)):{sep}.{digits}f}{unit}"


def _nice(value: Decimal) -> Decimal:
    power = Decimal(1).scaleb(value.adjusted())
    steps = (Decimal(f) * power for f in (1, 2, 2.5, 3, 4, 5, 10))
    return next(step for step in steps if step >= value)


@dataclass
class Scale:
    ticks: list
    labels: list[str]
    config: dict

    def fraction(self, value: float) -> float:
        return (value - self.ticks[0]) / (self.ticks[-1] - self.ticks[0])


def _nice_steps(lo: Decimal, hi: Decimal) -> list[Decimal]:
    """Generate ascending nice tick steps covering [lo, hi]."""
    hi = max(hi, lo)
    steps: list[Decimal] = []
    exp = lo.adjusted() - 1
    while True:
        power = Decimal(1).scaleb(exp)
        for factor in (1, 2, Decimal("2.5"), 3, 4, 5):
            step = factor * power
            if step >= lo:
                steps.append(step)
            if step >= hi and steps:
                return steps
        exp += 1


_MAX_REFERENCE_INTERVALS = 20


def _reference_grid_candidates(
    center: Decimal,
    lo: Decimal,
    hi: Decimal,
    low: Decimal,
    high: Decimal,
    *,
    nonnegative: bool,
    bubbles: bool = False,
    max_count: int = 6,
) -> list[tuple[Decimal, Decimal, int]]:
    """Rank compact major grids placing the reference value on a real tick."""
    span = high - low
    if span <= 0:
        span = max(Decimal(1), abs(center) / 5)
    max_step = max(hi - center, center - lo, span) * 2
    candidates: dict[Decimal, bool] = {step: True for step in _nice_steps(span / 8, max_step)}
    if nonnegative and center > 0:
        # Exact terminating divisors of a positive reference guarantee a zero-origin nonnegative grid.
        min_exp = center.normalize().as_tuple().exponent - 3
        for k in range(1, max(7, max_count + 1)):
            step = (center / k).normalize()
            if (step > 0 and step.as_tuple().exponent >= min_exp
                    and step * k == center and Decimal(str(float(step))) == step):
                candidates.setdefault(step, False)
    target_count = min(4, max(2, max_count))
    ranked: list[tuple[tuple, tuple[Decimal, Decimal, int]]] = []
    for step, is_nice in candidates.items():
        below = max(0, math.ceil((center - low) / step))
        above = max(0, math.ceil((high - center) / step))
        if below == 0 and above == 0:
            below = above = 1
        options = [(below, True)]
        if nonnegative and center - below * step < 0:
            tight = max(0, math.ceil((center - lo) / step))
            if tight < below and center - tight * step >= 0:
                options.append((tight, False))
        decimals = max(0, -step.normalize().as_tuple().exponent)
        for b, padded in options:
            start = center - b * step
            if nonnegative and start < 0:
                continue
            count = b + above
            if count < 1 or count > _MAX_REFERENCE_INTERVALS:
                continue
            count_penalty = 0 if 2 <= count <= max_count else (1 if count < 2 else count - max_count)
            nice_penalty = 0 if is_nice else 1
            pad_penalty = 0 if padded else 1
            waste = float(count * step / span)
            priority = (pad_penalty, count_penalty) if bubbles else (count_penalty, pad_penalty)
            key = (*priority, nice_penalty, round(waste, 2),
                   0 if start == 0 else 1, decimals, abs(count - target_count), step)
            ranked.append((key, (start, step, count)))
    if not ranked:
        raise ValueError("Reference guide cannot fit a readable nonnegative scale; adjust the reference value or rescale the data")
    ranked.sort(key=lambda item: item[0])
    # Always try the highest-ranked grid first, then sparser grids (for tight
    # tick label collisions), followed by remaining ranked alternatives (same-count
    # or tighter-fit grids that resolve bubble or reference collisions).
    ordered: list[tuple[Decimal, Decimal, int]] = []
    seen: set[tuple[Decimal, Decimal, int]] = set()

    def add(grid: tuple[Decimal, Decimal, int]) -> None:
        if grid not in seen:
            seen.add(grid)
            ordered.append(grid)

    first = ranked[0][1]
    add(first)
    best_by_count: dict[int, tuple[Decimal, Decimal, int]] = {}
    for _, grid in ranked:
        best_by_count.setdefault(grid[2], grid)
    for count in sorted((c for c in best_by_count if c < first[2]), reverse=True):
        add(best_by_count[count])
    for _, grid in ranked:
        add(grid)
    return ordered


def _finalize_scale(
    start: Decimal,
    step: Decimal,
    count: int,
    lo: Decimal,
    hi: Decimal,
    unit: str,
    center: Decimal | None,
    reference: float | None,
    *,
    thousands: bool = False,
) -> Scale:
    exact = [start + i * step for i in range(count + 1)]
    ticks = [float(n) for n in exact]
    if (not math.isfinite(ticks[-1] - ticks[0]) or float(step) <= 0
            or exact[0] > lo or hi > exact[-1]
            or ticks[0] > float(lo) or float(hi) > ticks[-1]
            or (center is not None and (center not in exact or float(reference) not in ticks))
            or any(not math.isclose(b - a, float(step)) for a, b in zip(ticks, ticks[1:]))
            or any(Decimal(str(n)) != target for n, target in zip(ticks, exact))):
        raise ValueError("Rescale the data to keep axis ticks representable")
    digits, code = number_format(ticks, unit, thousands=thousands)
    labels = [format_value(n, digits, unit, thousands=thousands) for n in exact]
    return Scale(ticks, labels, dict(minimum=ticks[0], maximum=ticks[-1], major_unit=float(step),
                                     number_format=code, label_position="low"))


def scale_candidates(
    values: list,
    unit: str,
    *,
    zero: bool,
    reference: float | None = None,
    bubbles: bool = False,
    bars: bool = False,
    max_count: int = 6,
    thousands: bool = False,
) -> list[Scale]:
    """Return preferred scale followed by sparser reference-anchored fallbacks."""
    lo, hi = Decimal(str(min(values))), Decimal(str(max(values)))
    if not lo.is_finite() or not hi.is_finite():
        raise ValueError("Rescale the data to keep axis limits finite")
    if zero:
        lo, hi = min(lo, Decimal(0)), max(hi, Decimal(0))
    if hi == lo:
        hi += max(1, abs(lo) / 5)
    center = Decimal(str(reference)) if reference is not None else None
    span = (max(hi, center) - min(lo, center)) if center is not None else (hi - lo)
    if span == 0:
        span = max(Decimal(1), abs(lo) / 5)
    # Bubbles need room for a radius when an extreme sits at zero, but strictly
    # positive bubble or reference scales should not expand into negative ticks.
    pad = span * Decimal("0.14" if bubbles else "0.06")
    low = lo - (pad if bubbles or lo != 0 else 0)
    high = hi + (pad if bubbles or hi != 0 else 0)
    if lo > 0 and (bubbles or center is not None):
        low = max(Decimal(0), low)
    if center is not None:
        low = min(low, center)
        high = max(high, center)
        grids = _reference_grid_candidates(
            center, lo, hi, low, high,
            nonnegative=lo > 0 and center >= 0, bubbles=bubbles, max_count=max_count,
        )
        scales: list[Scale] = []
        last_err: ValueError | None = None
        for start, step, count in grids:
            try:
                scales.append(_finalize_scale(
                    start, step, count, lo, hi, unit, center, reference, thousands=thousands,
                ))
            except ValueError as exc:
                last_err = exc
        if scales:
            return scales
        assert last_err is not None
        raise last_err
    # A small margin above a 95% bar would otherwise force a 125% top tick.
    # Signed growth and values above 100 retain the full data-driven scale.
    if bars and unit in ("%", "％") and lo == 0 and hi <= 100:
        high = min(high, Decimal(100))
    step = _nice((high - low) / 5)
    first = math.floor(low / step)
    start, count = first * step, math.ceil(high / step) - first
    return [_finalize_scale(start, step, count, lo, hi, unit, center, reference, thousands=thousands)]


def scale(values: list, unit: str, *, zero: bool, reference: float | None = None,
          bubbles: bool = False, bars: bool = False, max_count: int = 6,
          thousands: bool = False) -> Scale:
    """Anchor an optional quadrant guide on a real native major gridline."""
    return scale_candidates(
        values, unit, zero=zero, reference=reference,
        bubbles=bubbles, bars=bars, max_count=max_count, thousands=thousands,
    )[0]


def circle_hits_box(cx: float, cy: float, r: float, box: tuple[float, float, float, float]) -> bool:
    """Return whether a circle of radius r intersects an axis-aligned box."""
    x, y, w, h = box
    nx = min(max(cx, x), x + w)
    ny = min(max(cy, y), y + h)
    return (cx - nx) ** 2 + (cy - ny) ** 2 < r * r


def _series_colors(v: Visual, count: int) -> list[str]:
    """Share resolved paints between visible marks and the native chart payload."""
    if palette := v.theme.get("palette"):
        return [palette[i % len(palette)] for i in range(count)]
    base, bg, ink = (v.theme[key] for key in ("accent", "bg", "text"))
    if count <= 1:
        return [base] * count

    def ramp(start, end, steps, span):
        return [tint_toward(start, end, span * i / max(1, steps - 1)) for i in range(steps)]

    # Tint a strong accent toward the ground. Move a faint one toward the ink instead.
    ink = readable(ink, bg)
    strong = readable(base, bg) == base
    target = bg if strong else ink
    if v.kind == "funnel_chart":
        return ramp(base, target, count, 0.6)

    # Lead with the gray farther from the accent, including for neutral themes.
    neutral = tint_toward(ink, contrast_text(bg), 0.65)
    level = _luminance(base)
    comparison, other = sorted(
        (tint_toward(neutral, bg, t) for t in (0.48, 0.12)),
        key=lambda color: abs(_luminance(color) - level), reverse=True,
    )
    if v.kind == "waterfall_chart":
        total = ink if ink != base else tint_toward(ink, bg, 0.24)
        return [base, comparison, total]

    # Interleave the two ramps so adjacent categories separate even on a closed ring.
    span = 0.62 if v.kind in ROUND else 0.4
    colors = [base] * count
    colors[::2] = ramp(base, target, (count + 1) // 2, span)
    colors[1::2] = ramp(comparison, other, count // 2, 1)
    # A grayscale accent can land on the neutral ramp itself.
    if len(set(colors)) < count:
        return ramp(base, target, count, 0.6)
    return colors


class Drawing:
    """Collect native chrome and measured editable labels for one chart."""

    def __init__(self, v: Visual, colors: int):
        self.v = v
        self.colors = _series_colors(v, colors)
        self.style = dict(colors=self.colors, font_family=v.theme["font_family"],
                          axis_font_size=v.size, axis_title_font_size=v.size, legend_font_size=v.size)
        self.payload = {"style": self.style}
        self.root = element(v.group, "g", id=v.key + "-chartArea")
        self.bounds = []
        self.markers = []
        self.circles = []
        self.segments = []

    def width(self, text: str, bold: bool = False, size: float | None = None) -> float:
        return measure_text(text, size=size or self.v.size, family=self.v.theme["font_family"],
                            weight="bold" if bold else "normal")

    def categories(self, values: list[str], width: float, horizontal: bool) -> list[list[str]]:
        """Apply the widest unbreakable unit to every equal-width category slot."""
        rows, minimum = [], 0
        for value in values:
            lines, _, large = wrap_text(value, size=self.v.size, family=self.v.theme["font_family"],
                                        max_width=max(0, width + 0.01))
            rows.append(lines)
            for _, measured in large:
                minimum = max(minimum, measured)
        if minimum:
            needed = minimum / 0.32 if horizontal else self.v.width + (minimum - width) * len(values)
            raise LayoutError("Widen category labels", needed, self.v.height)
        return rows

    def legend(self, names: list[str], *, paired: bool = False) -> float:
        """Reserve a measured row for the series key or paired area labels."""
        v, s = self.v, self.v.size
        if len(names) < 2:
            return 0
        # Paired area/line plots would produce duplicate native legend entries.
        widths = [self.width(name, paired) + (0 if paired else 1.25 * s) for name in names]
        width = sum(widths) + (len(names) - 1) * 1.6 * s
        if width > v.width:
            raise LayoutError("Extend the legend row", width, v.height)
        if not paired:
            self.payload.update(show_legend=True, legend_position="top")
        group = element(self.root, "g", id=v.key + "-legend")
        x, y = v.x + (v.width - width) / 2, v.y + 0.75 * s
        for name, color, w in zip(names, self.colors, widths):
            if paired:
                self.label(group, name, x, y, "start", bold=True, color=readable(color, v.theme["bg"]), note=True)
            else:
                element(group, "rect", x=x, y=y - 0.33 * s, width=0.8 * s, height=0.66 * s, fill=color)
                self.label(group, name, x + 1.25 * s, y, "start", color=v.theme["text"])
            x += w + 1.6 * s
        return 2 * s

    def category_label(self, parent: ET.Element, value: str, lines: list[str], x: float, y: float,
                       horizontal: bool = False, *, color: str | None = None) -> None:
        """Keep wrapped categories as a single text record for native attribution."""
        s = self.v.size
        anchor = "start" if horizontal else "middle"
        y -= (len(lines) - 1) * s * 0.67 if horizontal else 0
        for i, line in enumerate(lines):
            self.label(parent, line, x, y + i * 1.34 * s, anchor, color=color or self.v.theme["text"])
        if len(lines) == 1:
            return
        label = parent[-len(lines)]
        for child in list(parent)[1 - len(lines):]:
            parent.remove(child)
        label.text = None
        value = _normalize_wrap_whitespace(value)
        cursor = 0
        for i, line in enumerate(lines):
            end = value.index(line, cursor) + len(line)
            span = element(label, "tspan", x=x, dy=1.34 * s if i else 0)
            span.text = value[cursor:end]
            if i:
                span.set("data-paragraph-join-space", "1" if span.text.startswith(" ") else "0")
            cursor = end

    def plot(self, x: float, y: float, width: float, height: float) -> None:
        v = self.v
        if width < 5 * v.size or height < 4 * v.size:
            raise LayoutError("Increase plot space", v.width + max(0, 5 * v.size - width),
                              v.height + max(0, 4 * v.size - height))
        self.x, self.y, self.w, self.h = x, y, width, height
        area = dict(x=x, y=y, width=width, height=height)
        self.payload["plot_area"] = {k: float(fmt(n)) for k, n in area.items()}
        self.root.insert(0, plot_comment(v.key, area))

    def fits(self, box: tuple, *, area: tuple[float, float, float, float] | None = None) -> bool:
        x, y, w, h = box
        v = self.v
        ax, ay, aw, ah = area if area is not None else (v.x, v.y, v.width, v.height)
        if x < ax - 0.01 or y < ay - 0.01 or x + w > ax + aw + 0.01 or y + h > ay + ah + 0.01:
            return False
        if any(circle_hits_box(cx, cy, r, box) for cx, cy, r in self.circles):
            return False
        return (all(x + w <= a or x >= a + c or y + h <= b or y >= b + d
                    for a, b, c, d in self.bounds + self.markers)
                and not any(segment_crosses_box(seg, Box(*box), 2) for seg in self.segments))

    def label(self, parent: ET.Element, text: str, x: float, y: float, anchor: str = "middle",
              *, color: str | None = None, bold: bool = False, size: float | None = None,
              note: bool = False, optional: bool = False,
              area: tuple[float, float, float, float] | None = None) -> bool:
        """Use centerline coordinates. Try alternate point positions before failing."""
        v = self.v
        size = size or v.size
        color = color or v.theme["secondary_text"]
        width = self.width(text, bold, size)
        left = x - {"start": 0, "middle": width / 2, "end": width}[anchor]
        box = (left, y - 0.6 * size, width, 1.2 * size)
        if not self.fits(box, area=area):
            if optional:
                return False
            raise LayoutError(f"Label {text!r} needs more space in {v.key}",
                              max(v.width * 1.2, width + size), v.height * 1.2)
        self.bounds.append(box)
        line = element(parent, "text", x=x, y=y + size * 0.25, text_anchor=anchor, fill=color,
                       font_size=size, font_weight="bold" if bold else "normal")
        line.text = text
        if note:
            self.payload.setdefault("notes", []).append(dict(
                text=text, x=left, y=box[1], width=width, height=box[3], color=color,
                font_size=size, bold=bold, align={"start": "l", "middle": "ctr", "end": "r"}[anchor],
            ))
        return True
