#!/usr/bin/env python3
"""
PPT Master - Classic Chart Layout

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

from decimal import Decimal
from itertools import accumulate, groupby

from compact_svg_coordinates import format_coordinate as fmt
from diagram_layout.colors import contrast_text, tint_toward

from .geometry import Drawing, element, number_format, scale
from .spec import AREAS, BARS, DUAL, ROUND, XY, LayoutError, Visual


def _legend(d, names):
    v, s = d.v, d.v.size
    if len(names) < 2:
        return 0
    # Paired area/line plots would produce duplicate native legend entries.
    paired = v.kind in AREAS
    widths = [d.width(name, paired) + (0 if paired else 1.25 * s) for name in names]
    width = sum(widths) + (len(names) - 1) * 1.6 * s
    if width > v.width:
        raise LayoutError("Extend the legend row", width, v.height)
    if not paired:
        d.payload.update(show_legend=True, legend_position="top")
    group = element(d.root, "g", id=v.key + "-legend")
    x, y = v.x + (v.width - width) / 2, v.y + 0.75 * s
    for name, color, w in zip(names, d.colors, widths):
        if paired:
            d.label(group, name, x, y, "start", bold=True, color=color, note=True)
        else:
            element(group, "rect", x=x, y=y - 0.33 * s, width=0.8 * s, height=0.66 * s, fill=color)
            d.label(group, name, x + 1.25 * s, y, "start", color=v.theme["text"])
        x += w + 1.6 * s
    return 2 * s


def _category_label(d, parent, value, lines, x, y, horizontal):
    """Keep wrapped categories as a single text record for native attribution."""
    s = d.v.size
    anchor = "start" if horizontal else "middle"
    y -= (len(lines) - 1) * s * 0.67 if horizontal else 0
    for i, line in enumerate(lines):
        d.label(parent, line, x, y + i * 1.34 * s, anchor, color=d.v.theme["text"])
    if len(lines) == 1:
        return
    label = parent[-len(lines)]
    for child in list(parent)[1 - len(lines):]:
        parent.remove(child)
    label.text = None
    cursor = 0
    for i, line in enumerate(lines):
        end = value.index(line, cursor) + len(line)
        element(label, "tspan", x=x, dy=1.34 * s if i else 0).text = value[cursor:end]
        cursor = end


def _axes(d, left, other, horizontal):
    v, s, data = d.v, d.v.size, d.v.data
    categories = data.get("categories", [])
    scatter = v.kind == XY
    top = _legend(d, [a["name"] for a in data["series"]])
    axis = element(d.root, "g", id=v.key + "-value-axis")
    grid = element(d.root, "g", id=v.key + "-grid")
    pale = tint_toward(v.theme["secondary_text"], v.theme["bg"], 0.76)
    ink = v.theme["secondary_text"]
    titles = {}
    primary = data.get("value_title")
    secondary = data.get("secondary_title")
    if primary:
        titles["y" if scatter else "value"] = primary
    if not horizontal and (primary or secondary):
        if primary:
            d.label(axis, primary, v.x, v.y + top + s * 0.7, "start", bold=True, color=d.colors[0])
        if secondary:
            titles["secondary_value"] = secondary
            d.label(axis, secondary, v.x + v.width, v.y + top + s * 0.7, "end", bold=True, color=d.colors[1])
        top += 1.9 * s
    bottom = 2.25 * s
    if data.get("x_title"):
        titles["x"] = data["x_title"]
    # The native bar value axis shares the bottom edge with the scatter X axis.
    bottom_title = primary if horizontal else titles.get("x")
    if bottom_title:
        d.label(axis, bottom_title, v.x + v.width / 2, v.y + v.height - 0.7 * s,
                bold=True, color=d.colors[0] if horizontal else None)
        bottom += 1.8 * s
    if titles:
        d.payload["axis_titles"] = titles
    if horizontal:
        margin = min(max(map(d.width, categories)), v.width * 0.32)
        right = max(map(d.width, left.labels)) / 2 + s
        if data.get("labels", "all") != "none" or data.get("show_totals"):
            right += s
        margin += right + s
    else:
        # Native Y titles rotate outside the ticks, even with a manual plot.
        margin = max(map(d.width, left.labels)) + (3 * s if primary else s)
        right = 3 * s if secondary else s
        if other is not None:
            right += max(map(d.width, other.labels)) * (0.5 if scatter else 1)
    width = v.width - margin - right
    slot = width / max(1, len(categories))
    wrap = min(max(map(d.width, categories)), v.width * 0.32) if horizontal else slot - s * 0.45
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
            _category_label(d, cats, cat, row, cx, cy, horizontal)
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
            if n == 0 and not side:
                element(axis, "line", **ends, stroke=ink, stroke_width=1.35)
            elif guides:
                guide = n == data.get("reference_" + role)
                element(grid, "line", **ends, stroke=pale, stroke_width=2 if guide else 1,
                        stroke_opacity=1 if guide else 0.14)
    d.payload["axes"] = axes


def _bar_plot(d, series, axis, horizontal, stacked=False):
    v, s = d.v, d.v.size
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
    show = v.data.get("labels", "all" if v.kind in BARS[:2] else "none") == "all"
    totals = v.data.get("show_totals", False)
    rows = list(zip(*(item["values"] for item in series)))
    unit = v.data.get("unit", "")
    sums = [sum(Decimal(str(a)) for a in row) for row in rows] if totals else []
    values = [a for row in rows for a in row]
    digits, code = number_format(sums or values, unit)
    segments = v.data.get("segment_labels", False)
    if segments:
        segment_digits, segment_code = number_format(values, unit) if totals else (digits, code)
        series = plot["series"] = [dict(item) for item in series]
    if show:
        plot["data_labels"] = dict(show_value=True, number_format=code, position="outside_end",
                                   font_size=s, color=v.theme["text"], bold=True)
    group = element(d.root, "g", id=v.key + "-bars")
    labels = []

    def position(value):
        fraction = axis.fraction(value)
        return d.x + fraction * d.w if horizontal else d.y + (1 - fraction) * d.h

    for index, row in enumerate(rows):
        center = (d.y if horizontal else d.x) + (index + 0.5) * slot
        pos = neg = 0
        for j, value in enumerate(row):
            start = (pos if value >= 0 else neg) if stacked else 0
            if value >= 0:
                pos += value
            else:
                neg += value
            a, b = position(start), position(start + value)
            mid = center if stacked else center + (j - (n - 1) / 2) * thickness * 1.12
            cross, length = mid - thickness / 2, abs(a - b)
            if value and fmt(length) == "0":
                raise LayoutError("Bar below SVG precision", v.width * 2, v.height * 2)
            if value:
                box = ((min(a, b), cross, length, thickness) if horizontal
                       else (cross, min(a, b), thickness, length))
                element(group, "rect", x=box[0], y=box[1], width=box[2], height=box[3], fill=d.colors[j])
                if segments:
                    text = f"{Decimal(str(value)):.{segment_digits}f}{unit}"
                    x, y, w, h = box
                    color = contrast_text(d.colors[j])
                    # Check the inset before registering this bar as a collision obstacle.
                    if (h >= 1.5 * s and w >= d.width(text, bold=True) + 0.5 * s
                            and d.label(group, text, x + w / 2, y + h / 2, color=color, bold=True, optional=True)):
                        config = series[j].setdefault("data_labels", dict(
                            number_format=segment_code, font_size=s, bold=True, color=color, points=[]))
                        config["points"].append(dict(idx=index, position="center", show_value=True))
                d.markers.append(box)
            if show or (totals and j == len(row) - 1):
                number = sums[index] if totals else Decimal(str(value))
                if totals:
                    b = position(pos if number >= 0 else neg)
                sign = 1 if number >= 0 else -1
                # Distinguish a stack total from an individual segment label,
                # including when another category happens to contain that value.
                text = ("Σ " if totals else "") + f"{number:.{digits}f}{unit}"
                if horizontal:
                    cx, cy, anchor = b + sign * s * 0.5, mid, "start" if sign > 0 else "end"
                else:
                    cx, cy, anchor = mid, b - sign * s, "middle"
                labels.append((text, cx, cy, anchor))
    # Test labels against the entire cluster, including later, taller bars.
    for text, cx, cy, anchor in labels:
        d.label(group, text, cx, cy, anchor, bold=True, note=totals, color=v.theme["text"])
    return plot


def _path(xs, ys):
    return "M " + " L ".join(f"{fmt(x)} {fmt(y)}" for x, y in zip(xs, ys))


def _line_plot(d, series, axis, color_index=0):
    v, s = d.v, d.v.size
    rows = []
    group = element(d.root, "g", id=v.key + ("-secondary-lines" if color_index else "-lines"))
    mode = v.data.get("labels", "end" if v.kind == "line_chart" else "none")
    unit = v.data.get("unit", "")
    pending = []
    for j, row in enumerate(series):
        color, values = d.colors[color_index + j], row["values"]
        points = [(d.x + (i + 0.5) * d.w / len(values), d.y + d.h * (1 - axis.fraction(a)))
                  if a is not None else None for i, a in enumerate(values)]
        for visible, run in groupby(points, key=lambda p: p is not None):
            if visible:
                segment = list(run)
                if len(segment) > 1:
                    d.segments.extend(zip(segment, segment[1:]))
                    element(group, "path", d=_path(*zip(*segment)), stroke=color, fill="none",
                            stroke_width=3, stroke_linejoin="round")
        item = dict(row, line_width=3)
        rows.append(item)
        end = max(i for i, a in enumerate(values) if a is not None)
        if mode != "none":
            digits, code = number_format([a for a in values if a is not None], unit)
        for i, point in enumerate(points):
            if point is None:
                continue
            x, y = point
            element(group, "circle", cx=x, cy=y, r=4, fill=color)
            d.markers.append((x - 5, y - 5, 10, 10))
            if mode == "all" or (mode == "end" and i == end):
                text = f"{Decimal(str(values[i])):.{digits}f}{unit}"
                pending.append((item, i, x, y, color, text, code))
    # Keep the measured half-height plus a quarter em clear of the category axis.
    lowest = d.y + d.h - (0.6 + 0.25) * s
    for item, i, x, y, color, text, code in pending:
        for direction, offset in (("above", -1), ("below", 1), ("above", -1.3), ("below", 1.3)):
            cy = min(y + offset * (s + 4), lowest)
            if direction == "below" and cy <= y:
                continue
            if d.label(group, text, x, cy, color=color, bold=True, optional=True):
                config = item.setdefault("data_labels", dict(font_size=s, number_format=code,
                                                             bold=True, color=color, points=[]))
                config["points"].append(dict(idx=i, position=direction, show_value=True))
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
        path = _path(xs, top) + " L " + _path(reversed(xs), reversed(bottom))[2:] + " Z"
        element(group, "path", d=path, fill=color, fill_opacity=opacity)
        strokes.append((_path(xs, top), color))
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
    for row, color in zip(series, d.colors):
        for i, (a, b) in enumerate(zip(row["x"], row["y"])):
            x, y = d.x + d.w * x_scale.fraction(a), d.y + d.h * (1 - y_scale.fraction(b))
            element(group, "circle", cx=x, cy=y, r=5, fill=color)
            d.markers.append((x - 6, y - 6, 12, 12))
            if "labels" in row:
                labels.append((row["labels"][i], x, y))
    for name, x, y in labels:
        offset = 0.8 * d.v.size + 6
        sides = [(10, 0, "start"), (-10, 0, "end")]
        if x + 10 + d.width(name) > d.x + d.w:
            sides.reverse()
        for dx, dy, anchor in [*sides, (0, -offset, "middle"), (0, offset, "middle")]:
            if d.label(group, name, x + dx, y + dy, anchor, note=True, optional=True, color=d.v.theme["text"]):
                break
        else:
            raise LayoutError(f"No free label position for {name}", d.v.width * 1.3, d.v.height * 1.3)
    return dict(type="scatter", scatter_style="marker",
                series=[dict(name=r["name"], x=r["x"], y=r["y"]) for r in series])


def chart(v: Visual) -> dict:
    """Resolve one or two domains before painting marks in the same plot area."""
    if v.width < 4 * v.size or v.height < 2 * v.size:
        raise LayoutError("Increase the visual frame", max(v.width, 12 * v.size), max(v.height, 12 * v.size))
    kind, data = v.kind, v.data
    series = data["series"]
    if kind in ROUND:
        from .pie import pie
        return pie(v)
    d = Drawing(v, len(series))
    horizontal = kind == BARS[1] or data.get("orientation") == "horizontal"
    secondary = None
    if kind == XY:
        values = [n for r in series for n in r["y"]]
        secondary = scale([n for r in series for n in r["x"]], data.get("x_unit", ""),
                          zero=False, reference=data.get("reference_x"))
    else:
        d.payload["categories"] = data["categories"]
        rows = [r["values"] for r in series]
        if kind == DUAL:
            rows = rows[:1]
            secondary = scale(series[1]["values"], data.get("secondary_unit", ""), zero=False)
        if kind == "stacked_area_chart":
            values = [val for row in zip(*rows) for val in accumulate(row)]
        elif kind == "stacked_bar_chart":
            values = [sum(max(a, 0) for a in row) for row in zip(*rows)]
            values += [sum(min(a, 0) for a in row) for row in zip(*rows)]
        else:
            values = [a for row in rows for a in row if a is not None]
    axis = scale(values, data.get("unit", ""), zero=kind not in (XY, "line_chart"),
                 reference=data.get("reference_y"))
    _axes(d, axis, secondary, horizontal)
    if kind in BARS:
        marks = _bar_plot(d, series, axis, horizontal, kind == "stacked_bar_chart")
    elif kind in AREAS:
        marks = _area_plot(d, series, axis, kind == "stacked_area_chart")
    elif kind == DUAL:
        primary = (_line_plot(d, series[:1], axis) if data.get("primary_type") == "line"
                   else _bar_plot(d, series[:1], axis, False))
        other = _line_plot(d, series[1:], secondary, 1)
        marks = dict(type="combo", plots=[dict(primary, axis="primary"), dict(other, axis="secondary")])
    elif kind == XY:
        marks = _scatter(d, series, secondary, axis)
    else:
        marks = _line_plot(d, series, axis)
    return {**d.payload, **marks}
