#!/usr/bin/env python3
"""
PPT Master - Chart Dispatch and Cartesian Layout

Solve plot space from the legend, axis titles, measured categories and scales.
Each plot consumes the same numeric arrays as the native chart writer.

Usage:
    Import chart from visualization_layout.charts.

Examples:
    python3 scripts/data_visual_svg.py render --input chart.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
from decimal import Decimal
from itertools import accumulate, groupby

from compact_svg_coordinates import format_coordinate as fmt
from diagram_layout.colors import contrast_text, readable, tint_toward
from diagram_layout.geometry import segment_crosses_box
from diagram_layout.spec import Box

from .geometry import (
    Drawing,
    circle_hits_box,
    element,
    format_value,
    line_path,
    number_format,
    scale,
    scale_candidates,
)
from .spec import (
    AREAS,
    BARS,
    BUBBLE,
    CHARTEX,
    DUAL,
    ROUND,
    SVG_ONLY_CHARTS,
    XY,
    LayoutError,
    Visual,
    native_enabled,
)


def _annotation_axis_values(data: dict, role: str) -> list[float]:
    """Collect numeric coordinates from narrative annotations targeting ``role``."""
    vals: list[float] = []
    for line in data.get("reference_lines", []):
        if line.get("axis", "y") == role:
            vals.append(float(line["value"]))
    for band in data.get("highlight_bands", []):
        if band.get("axis", "y") == role:
            vals.extend((float(band["start"]), float(band["end"])))
    for callout in data.get("callouts", []):
        if role == "x" and "x" in callout:
            vals.append(float(callout["x"]))
        elif role == "y" and callout.get("axis", "primary") == "primary":
            vals.append(float(callout["value"]))
        elif role == "secondary_y" and callout.get("axis", "primary") == "secondary":
            vals.append(float(callout["value"]))
    return vals


def _draw_annotations(d, left, other, horizontal: bool) -> None:
    """Render data-coordinate highlight bands, reference lines, and callouts."""
    v, data = d.v, d.v.data
    bands = data.get("highlight_bands") or []
    ref_lines = data.get("reference_lines") or []
    callouts = data.get("callouts") or []
    if not (bands or ref_lines or callouts):
        return

    s = max(10.0, v.size * 0.82)
    bg = v.theme["bg"]
    accent = data.get("theme", {}).get("accent", d.colors[0])
    scatter = v.kind in (XY, BUBBLE)
    categories = data.get("categories", [])
    layer = element(d.root, "g", id=v.key + "-annotations")
    band_fills = []

    def _axis_for(role: str):
        if role == "y":
            return left, horizontal
        if role == "x":
            return other, True
        return other, False  # secondary_y

    def _project_value(sc, val: float, along_x: bool) -> float:
        frac = sc.fraction(val)
        return d.x + frac * d.w if along_x else d.y + (1.0 - frac) * d.h

    def _label_ink(color: str, x: float, y: float) -> str:
        ground = bg
        for x1, y1, x2, y2, fill, opacity in band_fills:
            if x1 <= x <= x2 and y1 <= y <= y2:
                ground = tint_toward(ground, fill, opacity)
        return readable(color, ground)

    def _place_ann_text(text: str, candidates: list[tuple[float, float, str]], color: str) -> tuple[float, float, str]:
        """Try collision-free label placements first, falling back to the first in-frame slot."""
        for cx, cy, anchor in candidates:
            if d.label(layer, text, cx, cy, anchor, size=s, bold=True, color=_label_ink(color, cx, cy), optional=True):
                return cx, cy, anchor
        cx, cy, anchor = candidates[0]
        width = d.width(text, True, s)
        left = cx - {"start": 0, "middle": width / 2, "end": width}[anchor]
        if left < v.x + 2:
            cx, anchor = v.x + 4, "start"
        elif left + width > v.x + v.width - 2:
            cx, anchor = v.x + v.width - 4, "end"
        cy = max(v.y + s * 0.7, min(v.y + v.height - s * 0.5, cy))
        node = element(layer, "text", x=cx, y=cy + s * 0.25, text_anchor=anchor,
                       fill=_label_ink(color, cx, cy), font_size=s, font_weight="bold")
        node.text = text
        return cx, cy, anchor

    # 1. Shaded target / threshold bands
    for band in bands:
        sc, along_x = _axis_for(band.get("axis", "y"))
        color = band.get("color", accent)
        opacity = band.get("opacity", 0.12)
        p0 = _project_value(sc, float(band["start"]), along_x)
        p1 = _project_value(sc, float(band["end"]), along_x)
        if along_x:
            bx, bw = min(p0, p1), abs(p1 - p0)
            by, bh = d.y, d.h
        else:
            bx, bw = d.x, d.w
            by, bh = min(p0, p1), abs(p1 - p0)
        element(layer, "rect", x=bx, y=by, width=bw, height=bh, fill=color, fill_opacity=opacity)
        band_fills.append((bx, by, bx + bw, by + bh, color, opacity))
        if band.get("label"):
            inside = [
                (bx + 6, by + s * 0.85, "start"),
                (bx + bw - 6, by + s * 0.85, "end"),
                (bx + 6, by + bh - s * 0.7, "start"),
                (bx + bw - 6, by + bh - s * 0.7, "end"),
            ]
            if not along_x and bh < s * 1.8:
                outside = [
                    (bx + bw - 4, by - s * 0.55, "end"),
                    (bx + 6, by - s * 0.55, "start"),
                    (bx + bw - 4, by + bh + s * 0.9, "end"),
                    (bx + 6, by + bh + s * 0.9, "start"),
                ]
                cands = outside + inside
            elif along_x and bw < d.width(band["label"], True, s) + 12:
                outside = [
                    (bx + bw + 6, by + s * 0.85, "start"),
                    (bx - 6, by + s * 0.85, "end"),
                ]
                cands = outside + inside
            else:
                cands = inside
            _place_ann_text(band["label"], cands, color)

    # 2. Data-coordinate reference / threshold lines
    for line in ref_lines:
        sc, along_x = _axis_for(line.get("axis", "y"))
        color = line.get("color", accent)
        pos = _project_value(sc, float(line["value"]), along_x)
        attrs = dict(stroke=color, stroke_width=1.6)
        if line.get("dashed", True):
            attrs["stroke_dasharray"] = "6 4"
        if along_x:
            element(layer, "line", x1=pos, x2=pos, y1=d.y, y2=d.y + d.h, **attrs)
            if line.get("label"):
                cands = [
                    (pos + 6, d.y + s * 0.85, "start"),
                    (pos - 6, d.y + s * 0.85, "end"),
                    (pos + 6, d.y + d.h - s * 0.7, "start"),
                    (pos - 6, d.y + d.h - s * 0.7, "end"),
                ]
                _place_ann_text(line["label"], cands, color)
        else:
            element(layer, "line", x1=d.x, x2=d.x + d.w, y1=pos, y2=pos, **attrs)
            if line.get("label"):
                cands = [
                    (d.x + d.w - 4, pos - s * 0.75, "end"),
                    (d.x + 6, pos - s * 0.75, "start"),
                    (d.x + d.w - 4, pos + s * 0.85, "end"),
                    (d.x + 6, pos + s * 0.85, "start"),
                ]
                _place_ann_text(line["label"], cands, color)

    # 3. Data-coordinate callouts (dot + leader + crisp label inside chart frame)
    for item in callouts:
        color = item.get("color", accent)
        use_sec = item.get("axis", "primary") == "secondary"
        if scatter:
            px = _project_value(other, float(item["x"]), True)
            py = _project_value(left, float(item["value"]), False)
        else:
            cat = item["category"]
            cat_idx = cat if isinstance(cat, int) else categories.index(cat)
            if horizontal:
                px = _project_value(left, float(item["value"]), True)
                py = d.y + (cat_idx + 0.5) * d.h / max(1, len(categories))
            else:
                px = d.x + (cat_idx + 0.5) * d.w / max(1, len(categories))
                sc = other if use_sec else left
                py = _project_value(sc, float(item["value"]), False)
        element(layer, "circle", cx=px, cy=py, r=4.2, fill=color, stroke=v.theme["bg"], stroke_width=1.5)
        if horizontal:
            offsets = [
                (16, -24, "start"), (-16, -24, "end"),
                (16, 24, "start"), (-16, 24, "end"),
                (0, -30, "middle"), (0, 30, "middle"),
                (28, -36, "start"), (-28, -36, "end"),
            ]
        else:
            offsets = [
                (22, -26, "start"), (-22, -26, "end"),
                (26, -42, "start"), (-26, -42, "end"),
                (0, -40, "middle"), (34, -18, "start"), (-34, -18, "end"),
                (22, 24, "start"), (-22, 24, "end"),
                (0, -54, "middle"),
            ]
        y_min = max(v.y + s * 0.8, d.y - s * 1.4)
        y_max = d.y + d.h - s * 0.6

        def _try_callout(avoid_leader_crossing: bool) -> tuple[float, float] | None:
            for dx, dy, anchor in offsets:
                tx = max(v.x + 4, min(v.x + v.width - 4, px + dx))
                ty = max(y_min, min(y_max, py + dy))
                lx = tx + 4 if anchor == "start" else (tx - 4 if anchor == "end" else tx)
                if avoid_leader_crossing and any(
                    segment_crosses_box(((px, py), (tx, ty)), Box(*b), 1) for b in d.bounds
                ):
                    continue
                ink = _label_ink(color, lx, ty)
                if d.label(layer, item["label"], lx, ty, anchor, size=s, bold=True, color=ink, optional=True):
                    return tx, ty
            return None

        placed = _try_callout(True) or _try_callout(False)
        if placed is None:
            dx, dy, anchor = offsets[3] if px > d.x + d.w * 0.6 else offsets[2]
            tx = max(v.x + 4, min(v.x + v.width - 4, px + dx))
            ty = max(y_min, min(y_max, py + dy))
            lx = tx + 4 if anchor == "start" else (tx - 4 if anchor == "end" else tx)
            _place_ann_text(item["label"], [(lx, ty, anchor)], color)
            placed = (tx, ty)
        element(layer, "line", x1=px, y1=py, x2=placed[0], y2=placed[1], stroke=color, stroke_width=1.4)


def _bar_data(v, rows):
    """Resolve the domain, outside labels in category order and native value format."""
    unit = v.data.get("unit", "")
    thousands = bool(v.data.get("thousands", False))
    if v.kind != "stacked_bar_chart":
        values = [value for row in zip(*rows) for value in row]
        default = "all" if v.kind in BARS[:2] else "none"
        if v.data.get("labels", default) == "none":
            return values, [], None
        digits, code = number_format(values, unit, thousands=thousands)
        return values, [(n, format_value(n, digits, unit, thousands=thousands)) for n in values], code

    limits, totals = [], []
    for row in zip(*rows):
        amounts = [Decimal(str(n)) for n in row]
        pos = sum(n for n in amounts if n >= 0)
        neg = sum(n for n in amounts if n < 0)
        limits.extend((pos, neg))
        if v.data.get("show_totals"):
            # Position the net total beyond its stack, with zero on the positive side.
            total = pos + neg
            totals.append((float(pos if total >= 0 else neg), total))
    digits, _ = number_format([total for _, total in totals], unit, thousands=thousands)
    return limits, [(end, format_value(total, digits, unit, thousands=thousands)) for end, total in totals], None


def _horizontal_plot(d, axis, category_width, labels):
    """Find the widest plot that clears both end ticks and all outside labels."""
    v, s = d.v, d.v.size
    gutter = category_width + s
    left = {max(gutter, d.width(axis.labels[0]) / 2): 0}
    right = {v.width - d.width(axis.labels[-1]) / 2 - s: 1}
    for end, text in labels:
        # For equal widths only the outermost endpoint can limit the plot.
        fraction = axis.fraction(end)
        reach = d.width(text, bold=True) + 0.5 * s
        if end < 0:
            edge = gutter + reach
            left[edge] = min(left.get(edge, fraction), fraction)
        else:
            edge = v.width - reach
            right[edge] = max(right.get(edge, fraction), fraction)

    # For each pair, a <= margin + f * width and margin + g * width <= b.
    # Subtract to bound width, then recover the smallest feasible left margin.
    width = min((b - a) / (g - f) for a, f in left.items() for b, g in right.items() if g > f)
    margin = max(a - f * width for a, f in left.items())
    return margin, width


def _axes(d, left, other, horizontal, *, bar_labels):
    v, s, data = d.v, d.v.size, d.v.data
    categories = data.get("categories", [])
    scatter = v.kind in (XY, BUBBLE)
    top = d.legend([a["name"] for a in data["series"]], paired=v.kind in AREAS)
    axis = element(d.root, "g", id=v.key + "-value-axis")
    grid = element(d.root, "g", id=v.key + "-grid")
    pale = v.theme.get("grid") or tint_toward(v.theme["secondary_text"], v.theme["bg"], 0.76)
    ink = v.theme["secondary_text"]
    titles = {}
    primary = data.get("value_title")
    secondary = data.get("secondary_title")
    if primary:
        titles["y" if scatter else "value"] = primary
    if not horizontal and (primary or secondary):
        if primary:
            d.label(axis, primary, v.x, v.y + top + s * 0.7, "start",
                    bold=True, color=readable(d.colors[0], v.theme["bg"]))
        if secondary:
            titles["secondary_value"] = secondary
            d.label(axis, secondary, v.x + v.width, v.y + top + s * 0.7, "end",
                    bold=True, color=readable(d.colors[1], v.theme["bg"]))
        top += 1.9 * s
    bottom = 2.25 * s
    if data.get("x_title"):
        titles["x"] = data["x_title"]
    # The native bar value axis shares the bottom edge with the scatter X axis.
    bottom_title = primary if horizontal else titles.get("x")
    if bottom_title:
        d.label(axis, bottom_title, v.x + v.width / 2, v.y + v.height - 0.7 * s,
                bold=True, color=readable(d.colors[0], v.theme["bg"]) if horizontal else None)
        bottom += 1.8 * s
    if titles:
        d.payload["axis_titles"] = titles
    if horizontal:
        wrap = min(max(map(d.width, categories)), v.width * 0.32)
        margin, width = _horizontal_plot(d, left, wrap, bar_labels)
    else:
        if (bar_labels and data.get("unit") in ("%", "％")
                and left.ticks[0] == 0 and left.ticks[-1] == 100):
            # Keep labels above the marks without adding another interval to the scale.
            top += s
        # Native Y titles rotate outside the ticks, even with a manual plot.
        margin = max(map(d.width, left.labels)) + (3 * s if primary else s)
        right = 3 * s if secondary else s
        if other is not None:
            right += max(map(d.width, other.labels)) * (0.5 if scatter else 1)
            if scatter:
                margin = max(margin, d.width(other.labels[0]) / 2 + s)
        width = v.width - margin - right
        slot = width / max(1, len(categories))
        wrap = slot - s * 0.45
    lines = d.categories(categories, wrap, horizontal)
    line_count = max((len(row) for row in lines), default=1)
    if not horizontal:
        bottom += (line_count - 1) * 1.34 * s
    top += s * 0.9
    height = v.height - bottom - top
    d.plot(v.x + margin, v.y + top, width, height)
    x, y, w, h = d.x, d.y, d.w, d.h
    row_height = (line_count * 1.34 + 0.4) * s
    if horizontal and h / len(categories) < row_height:
        raise LayoutError("Increase row spacing", v.width, top + bottom + len(categories) * row_height)
    axes = {}
    if not scatter:
        cats = element(d.root, "g", id=v.key + "-categories")
        axes["category"] = dict(label_position="low", color=v.theme["text"])
        for i, (cat, row) in enumerate(zip(categories, lines)):
            cx = v.x if horizontal else x + (i + 0.5) * slot
            cy = y + (i + 0.5) * h / len(categories) if horizontal else y + h + s * 1.35
            d.category_label(cats, cat, row, cx, cy, horizontal)
    for side, sc in enumerate((left, other)):
        if sc is None:
            continue
        along_x = horizontal or (scatter and side == 1)
        role = ("y", "x")[side] if scatter else ("value", "secondary_value")[side]
        guides = (not along_x and side == 0) or (scatter and "reference_x" in data)
        config = {**sc.config, "major_gridlines": guides, "color": ink}
        if horizontal:
            config["label_position"] = "high"
        if not scatter:
            config["cross_between"] = "between"
        if side and not scatter:
            config.update(position="right", label_position="high")
        axes[role] = config
        for index, (n, text) in enumerate(zip(sc.ticks, sc.labels)):
            offset = index / (len(sc.ticks) - 1)
            if along_x:
                px = x + offset * w
                ends = dict(x1=px, x2=px, y1=y, y2=y + h)
                d.label(axis, text, px, y + h + 1.35 * s)
            else:
                py = y + (1 - offset) * h
                ends = dict(x1=x, x2=x + w, y1=py, y2=py)
                d.label(axis, text, x + w + s * 0.65 if side else x - s * 0.65, py, "start" if side else "end")
            guide = n == data.get("reference_" + role)
            if guide:
                element(grid, "line", **ends, stroke=ink, stroke_width=1.5, stroke_dasharray="6 4")
            elif n == 0 and not side:
                element(axis, "line", **ends, stroke=ink, stroke_width=1.35)
            elif guides:
                if "grid" in v.theme:
                    d.style["grid_color"] = pale
                element(grid, "line", **ends, stroke=pale, stroke_width=1,
                        stroke_opacity=1 if "grid" in v.theme else 0.14)
        # Protect scatter/bubble labels from crossing native autoZero axes even when 0 is not a major tick.
        if scatter and sc.ticks[0] < 0 < sc.ticks[-1]:
            f0 = sc.fraction(0)
            if along_x:
                px0 = x + f0 * w
                d.segments.append(((px0, y), (px0, y + h)))
            else:
                py0 = y + (1 - f0) * h
                d.segments.append(((x, py0), (x + w, py0)))
    d.payload["axes"] = axes


def _bar_plot(d, series, axis, horizontal, labels=(), code=None):
    v, s = d.v, d.v.size
    # Materialize every bar override once for both SVG and native dPt fills.
    series = [dict(row) for row in series]
    for j, row in enumerate(series):
        if "point_colors" in row:
            row["point_colors"] = [color or d.colors[j] for color in row["point_colors"]]
    stacked = v.kind == "stacked_bar_chart"
    count = len(series[0]["values"])
    n = 1 if stacked else len(series)
    slot = (d.h if horizontal else d.w) / count
    gap = 80 if n == 1 else 100
    thickness = slot / (n + 0.12 * (n - 1) + gap / 100)
    if thickness < 4:
        need = count * 4 * (n + 0.12 * (n - 1) + gap / 100)
        raise LayoutError("Bars need more plot space", v.width if horizontal else v.width - d.w + need,
                          v.height - d.h + need if horizontal else v.height)
    plot = dict(type="bar" if horizontal else "column", grouping="stacked" if stacked else "clustered",
                gap_width=gap, overlap=100 if stacked else -12, series=series)
    if labels and n > 1 and not horizontal:
        # Preserve the 12% separation within each cluster. Borrow space from
        # the category gutter before allowing adjacent labels to touch.
        widest = max(d.width(text, bold=True) for _, text in labels)
        if widest > thickness * 1.12:
            available = slot * 1.12 / (widest + .12 * s) - n - .12 * (n - 1)
            gap = max(36, min(gap, math.floor(100 * available)))
            thickness = slot / (n + .12 * (n - 1) + gap / 100)
            plot["gap_width"] = gap
    segments = v.data.get("segment_labels", False)
    thousands = bool(v.data.get("thousands", False))
    outside_ink = readable(v.theme["text"], v.theme["bg"])
    if segments:
        unit = v.data.get("unit", "")
        values = [n for item in series for n in item["values"]]
        segment_digits, segment_code = number_format(values, unit, thousands=thousands)
    if code:
        plot["data_labels"] = dict(show_value=True, number_format=code, position="outside_end",
                                   font_size=s, color=outside_ink, bold=True)
    group = element(d.root, "g", id=v.key + "-bars")

    def position(value):
        fraction = axis.fraction(value)
        return d.x + fraction * d.w if horizontal else d.y + (1 - fraction) * d.h

    def midpoint(index, j):
        center = (d.y if horizontal else d.x) + (index + 0.5) * slot
        return center if stacked else center + (j - (n - 1) / 2) * thickness * 1.12

    rows = zip(*(item["values"] for item in series))
    for index, row in enumerate(rows):
        pos = neg = 0
        for j, value in enumerate(row):
            start = (pos if value >= 0 else neg) if stacked else 0
            if value >= 0:
                pos += value
            else:
                neg += value
            a, b = position(start), position(start + value)
            cross, length = midpoint(index, j) - thickness / 2, abs(a - b)
            if value and fmt(length) == "0":
                raise LayoutError("Bar below SVG precision", v.width * 2, v.height * 2)
            if value:
                box = ((min(a, b), cross, length, thickness) if horizontal
                       else (cross, min(a, b), thickness, length))
                pcolors = series[j].get("point_colors")
                bar_fill = pcolors[index] if pcolors else d.colors[j]
                element(group, "rect", x=box[0], y=box[1], width=box[2], height=box[3], fill=bar_fill)
                if segments:
                    text = format_value(value, segment_digits, unit, thousands=thousands)
                    x, y, w, h = box
                    color = contrast_text(bar_fill)
                    # Check the inset before registering this bar as a collision obstacle.
                    if (h >= 1.5 * s and w >= d.width(text, bold=True) + 0.5 * s
                            and d.label(group, text, x + w / 2, y + h / 2, color=color, bold=True, optional=True)):
                        config = series[j].setdefault("data_labels", dict(
                            number_format=segment_code, font_size=s, bold=True, points=[]))
                        config["points"].append(dict(idx=index, position="center", show_value=True, color=color))
                d.markers.append(box)
    # Test labels against the entire cluster, including later, taller bars.
    for i, (end, text) in enumerate(labels):
        mid = midpoint(*divmod(i, n))
        sign = 1 if end >= 0 else -1
        if horizontal:
            cx, cy, anchor = position(end) + sign * s * 0.5, mid, "start" if sign > 0 else "end"
        else:
            cx, cy, anchor = mid, position(end) - sign * s, "middle"
        d.label(group, text, cx, cy, anchor, bold=True, note=stacked, color=outside_ink)
    return plot


def _line_plot(d, series, axis, color_index=0):
    v, s = d.v, d.v.size
    rows = []
    group = element(d.root, "g", id=v.key + ("-secondary-lines" if color_index else "-lines"))
    mode = v.data.get("labels", "end" if v.kind == "line_chart" else "none")
    unit = v.data.get("unit", "")
    thousands = bool(v.data.get("thousands", False))
    pending = []
    for j, row in enumerate(series):
        color, values = d.colors[color_index + j], row["values"]
        pcolors = row.get("point_colors")
        points = [(d.x + (i + 0.5) * d.w / len(values), d.y + d.h * (1 - axis.fraction(a)))
                  if a is not None else None for i, a in enumerate(values)]
        for visible, run in groupby(points, key=lambda p: p is not None):
            if visible:
                segment = list(run)
                if len(segment) > 1:
                    d.segments.extend(zip(segment, segment[1:]))
                    element(group, "path", d=line_path(*zip(*segment)), stroke=color, fill="none",
                            stroke_width=3, stroke_linejoin="round")
        item = dict(row, line_width=3)
        rows.append(item)
        end = max(i for i, a in enumerate(values) if a is not None)
        if mode != "none":
            digits, code = number_format([a for a in values if a is not None], unit, thousands=thousands)
        for i, point in enumerate(points):
            if point is None:
                continue
            x, y = point
            dot_color = pcolors[i] if pcolors else color
            if dot_color is not None:
                element(group, "circle", cx=x, cy=y, r=4, fill=dot_color)
                d.markers.append((x - 5, y - 5, 10, 10))
            if mode == "all" or (mode == "end" and i == end):
                text = format_value(values[i], digits, unit, thousands=thousands)
                ink = readable(dot_color or color, v.theme["bg"])
                pending.append((item, i, x, y, ink, text, code))
    # Keep the measured half-height plus a quarter em clear of the category axis.
    lowest = d.y + d.h - (0.6 + 0.25) * s
    for item, i, x, y, color, text, code in pending:
        for direction, offset in (("above", -1), ("below", 1), ("above", -1.3), ("below", 1.3)):
            cy = min(y + offset * (s + 4), lowest)
            if direction == "below" and cy <= y:
                continue
            if d.label(group, text, x, cy, color=color, bold=True, optional=True):
                config = item.setdefault("data_labels", dict(font_size=s, number_format=code, bold=True, points=[]))
                config["points"].append(dict(idx=i, position=direction, show_value=True, color=color))
                break
        else:
            raise LayoutError(f"No free label position for {text}", v.width * 1.2, v.height * 1.25)
    return dict(type="line", series=rows, line_style="lineMarker", marker_size=8)


def _area_plot(d, series, axis, stacked):
    group = element(d.root, "g", id=d.v.key + "-areas")
    opacity = 0.62 if stacked else 0.24
    count = len(series[0]["values"])
    xs = [d.x + d.w * (i + 0.5) / count for i in range(count)]
    bases = [0] * count
    strokes = []
    for color, row in zip(d.colors, series):
        tops = [x + y for x, y in zip(bases, row["values"])]
        bottom = [d.y + d.h * (1 - axis.fraction(a)) for a in bases]
        top = [d.y + d.h * (1 - axis.fraction(a)) for a in tops]
        edge = line_path(xs, top)
        path = edge + " L " + line_path(reversed(xs), reversed(bottom))[2:] + " Z"
        element(group, "path", d=path, fill=color, fill_opacity=opacity)
        strokes.append((edge, color))
        if stacked:
            bases = tops
    for path, color in strokes:
        element(group, "path", d=path, stroke=color, fill="none", stroke_width=2, stroke_linejoin="round")
    d.style["colors"] = d.colors * 2
    grouping = "stacked" if stacked else "standard"
    return dict(type="combo", share_area_data=True, plots=[
        dict(type="area", grouping=grouping, series=[dict(r, fill_opacity=opacity) for r in series]),
        dict(type="line", grouping=grouping, series=[dict(r, line_width=2) for r in series]),
    ])


def _scatter(d, series, x_scale, y_scale):
    group = element(d.root, "g", id=d.v.key + "-points")
    labels = []
    bubbles = d.v.kind == BUBBLE
    if bubbles:
        opacity = 0.52
        largest = max(max(row["size"]) for row in series)
        max_radius = min(d.w, d.h) * 0.08
        # At bubbleScale=100 the LibreOffice preview draws the largest bubble
        # about a quarter of the short plot dimension across. Use that
        # footprint for native axis clearance as well as point labels.
        label_radius = min(d.w, d.h) / 8
        native = native_enabled(d.v.data)
    for row, color in zip(series, d.colors):
        for i, (a, b) in enumerate(zip(row["x"], row["y"])):
            x, y = d.x + d.w * x_scale.fraction(a), d.y + d.h * (1 - y_scale.fraction(b))
            radius = 5
            if bubbles:
                factor = math.sqrt(row["size"][i] / largest)
                radius = max_radius * factor
                if fmt(radius) == "0":
                    raise LayoutError("Bubble below SVG precision", d.v.width * 2, d.v.height * 2)
                edge = label_radius * factor + 1
                outer = edge if native else radius + 0.75  # Half of the SVG stroke.
                if (x - outer < d.v.x - 0.01 or x + outer > d.v.x + d.v.width + 0.01
                        or y - outer < d.v.y - 0.01 or y + outer > d.v.y + d.v.height + 0.01
                        or any(circle_hits_box(x, y, outer, b) for b in d.bounds)):
                    raise LayoutError(
                        "Bubble overlaps axis labels or exceeds chart bounds; enlarge the chart or adjust the scale",
                        d.v.width * 1.3, d.v.height * 1.3,
                    )
                element(group, "circle", cx=x, cy=y, r=radius, fill=color, fill_opacity=opacity,
                        stroke=color, stroke_width=1.5)
            else:
                element(group, "circle", cx=x, cy=y, r=radius, fill=color)
                edge = radius + 1
            d.circles.append((x, y, edge))
            if "labels" in row:
                labels.append((row["labels"][i], x, y, edge))
    label_area = (d.x + 2, d.y + 2, d.w - 4, d.h - 4)
    nudge = 0.75 * d.v.size
    for name, x, y, edge in labels:
        offset = 0.8 * d.v.size + edge
        gap = edge + 4
        right_first = x + gap + d.width(name) <= d.x + d.w
        order = ((gap, "start"), (-gap, "end")) if right_first else ((-gap, "end"), (gap, "start"))
        candidates = [
            *((dx, 0, anchor) for dx, anchor in order),
            (0, -offset, "middle"),
            (0, offset, "middle"),
            *((dx, dy, anchor) for dx, anchor in order for dy in (-nudge, nudge)),
            *((dx, dy, anchor) for dx, anchor in order for dy in (-offset, offset)),
        ]
        for dx, dy, anchor in candidates:
            if d.label(group, name, x + dx, y + dy, anchor, note=True, optional=True,
                       color=d.v.theme["text"], area=label_area):
                break
        else:
            raise LayoutError(
                f"No free label position for {name}; shorten labels, reduce nearby points, or enlarge the chart",
                d.v.width * 1.3, d.v.height * 1.3,
            )
    if bubbles:
        return dict(type="bubble", series=[
            dict(name=r["name"], x=r["x"], y=r["y"], size=r["size"], fill_opacity=opacity) for r in series
        ])
    return dict(type="scatter", scatter_style="marker",
                series=[dict(name=r["name"], x=r["x"], y=r["y"]) for r in series])


def chart(v: Visual) -> dict:
    """Resolve one or two domains before painting marks in the same plot area."""
    kind, data = v.kind, v.data
    if kind in SVG_ONLY_CHARTS:
        from .comparison_charts import bullet, dumbbell, heatmap
        from .flow_charts import gantt, sankey

        draw = {"bullet_chart": bullet, "dumbbell_chart": dumbbell, "heatmap_chart": heatmap,
                "gantt_chart": gantt, "sankey_chart": sankey}
        draw[kind](v)
        return {}
    if v.width < 4 * v.size or v.height < 2 * v.size:
        raise LayoutError("Increase the visual frame", max(v.width, 12 * v.size), max(v.height, 12 * v.size))
    if kind == "radar_chart":
        from .radar import radar
        return radar(v)
    if kind == "treemap_chart":
        from .treemap import treemap
        return treemap(v)
    if kind in CHARTEX:
        from .advanced_charts import chart_ex
        return chart_ex(v)
    if kind in ROUND:
        from .pie import pie
        return pie(v)
    series = data["series"]
    d = Drawing(v, len(series))
    horizontal = kind == BARS[1] or data.get("orientation") == "horizontal"
    secondary = None
    bar_labels, code = (), None
    thousands = bool(data.get("thousands", False))
    if kind in (XY, BUBBLE):
        xs = [n for r in series for n in r["x"]] + _annotation_axis_values(data, "x")
        values = [n for r in series for n in r["y"]] + _annotation_axis_values(data, "y")
        x_unit = data.get("x_unit", "")
    else:
        d.payload["categories"] = data["categories"]
        rows = [r["values"] for r in series]
        if kind == DUAL:
            rows = rows[:1]
            sec_vals = list(series[1]["values"]) + _annotation_axis_values(data, "secondary_y")
            secondary = scale(sec_vals, data.get("secondary_unit", ""), zero=False, thousands=thousands)
        if kind == "stacked_area_chart":
            values = [val for row in zip(*rows) for val in accumulate(row)]
        elif kind in BARS:
            values, bar_labels, code = _bar_data(v, rows)
        else:
            values = [a for row in rows for a in row if a is not None]
        values = list(values) + _annotation_axis_values(data, "y")
    unit = data.get("unit", "")
    if kind in (XY, BUBBLE):
        y_scales = scale_candidates(
            values, unit, zero=False, reference=data.get("reference_y"),
            bubbles=kind == BUBBLE, bars=False, thousands=thousands,
        )
        x_scales = scale_candidates(
            xs, x_unit, zero=False, reference=data.get("reference_x"),
            bubbles=kind == BUBBLE, bars=False, thousands=thousands,
        )
        # Prefer the top-ranked grids, then progressively sparser candidates across
        # either reference-anchored axis if tight ticks or bubbles collide.
        pairs = sorted(
            ((yi, xi) for yi in range(len(y_scales)) for xi in range(len(x_scales))),
            key=lambda pair: (pair[0] + pair[1], max(pair), pair[0], pair[1]),
        )
        first_error: LayoutError | None = None
        marks = None
        for yi, xi in pairs:
            axis, secondary = y_scales[yi], x_scales[xi]
            try:
                _axes(d, axis, secondary, horizontal, bar_labels=bar_labels)
                marks = _scatter(d, series, secondary, axis)
                break
            except LayoutError as exc:
                if first_error is None:
                    first_error = exc
                v.group.remove(d.root)
                d = Drawing(v, len(series))
        if marks is None:
            assert first_error is not None
            raise first_error
        _draw_annotations(d, axis, secondary, horizontal)
        return {**d.payload, **marks}
    axis = scale(values, unit, zero=kind not in (XY, BUBBLE, "line_chart"),
                 reference=data.get("reference_y"), bubbles=kind == BUBBLE, bars=kind in BARS,
                 thousands=thousands)
    _axes(d, axis, secondary, horizontal, bar_labels=bar_labels)
    if kind in BARS:
        marks = _bar_plot(d, series, axis, horizontal, bar_labels, code)
    elif kind in AREAS:
        marks = _area_plot(d, series, axis, kind == "stacked_area_chart")
    elif kind == DUAL:
        primary = (_line_plot(d, series[:1], axis) if data.get("primary_type") == "line"
                   else _bar_plot(d, series[:1], axis, False))
        other = _line_plot(d, series[1:], secondary, 1)
        marks = dict(type="combo", plots=[dict(primary, axis="primary"), dict(other, axis="secondary")])
    else:
        marks = _line_plot(d, series, axis)
    _draw_annotations(d, axis, secondary, horizontal)
    return {**d.payload, **marks}
