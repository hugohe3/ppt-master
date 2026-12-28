#!/usr/bin/env python3
"""
PPT Master - Native Chart Geometry Verification

Reproject workbook values onto the declared axes and compare the actual SVG marks.
See scripts/docs/data-visual.md for the verification contract.

Usage:
    Import verify_charts from visualization_layout.verify_charts.

Examples:
    python3 scripts/data_visual_svg.py verify projects/demo --json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict, deque
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx_to_svg.preset_shorthand import resolve_expand_targets
from slide_roster import sort_slide_paths
from svg_position_calculator import ChartArea, CoordinateSystem
from svg_to_pptx.drawingml.paths import parse_svg_path, parse_svg_points, svg_path_to_absolute
from svg_to_pptx.drawingml.utils import accumulated_transform_matrix, svg_hidden_reason, transform_point
from svg_to_pptx.native_objects.chart_data import _category_axis_reversed, _chart_data
from svg_to_pptx.native_objects.chart_style import _series_palette
from svg_to_pptx.native_objects.chart_xml import _chart_data_with_fallback_geometry
from svg_to_pptx.native_objects.marker_attributes import native_json_is_authoritative, native_replacement_kind
from svg_to_pptx.native_objects.marker_common import (
    _load_payload,
    radar_color_mismatches,
    radar_contour_layer_signature,
    radar_layers_color_compatible,
    radar_ring_alignment,
    radar_series_vertices,
)
from svg_xml import is_svg_element

from .expand import STUB, load_spec
from .spec import TABLES


def _payload(marker):
    # Native readers consume comment-free XML. Only missing SVG-first slot settings
    # (gap, overlap, tick crossing) follow the exporter. Recompute every data mark.
    source = ET.fromstring(ET.tostring(marker, encoding="utf-8"))
    payload = _load_payload(source, "chart")
    data = _chart_data(payload)
    if data["type"] == "radar":
        data["series_colors"] = _series_palette(payload, len(data["series"]))
    if not native_json_is_authoritative(marker):
        data = _chart_data_with_fallback_geometry(source, data)
    return data


def _number(value):
    if value is None or not math.isfinite(result := float(value)):
        raise ValueError(f"Expected a finite SVG coordinate, got {value!r}")
    return result


def _plot_comment(text, key):
    body = text.split(":", 1)[1].strip()
    if body.startswith("object="):
        name, body = body.split(maxsplit=1)
        if name != f"object={key}":
            raise ValueError(f"Plot marker {name} does not match {key}")
    body = body.strip(" |")
    if body.startswith("x="):
        fields = dict(token.split("=", 1) for token in body.split())
        if set(fields) != {"x", "y", "width", "height"}:
            raise ValueError("Expected plot x, y, width and height")
        return tuple(_number(fields[k]) for k in ("x", "y", "width", "height"))
    if "|" in body:
        # Hand-authored radial marker, with an absolute center and outer radius.
        _, *parts = body.split("|")
        fields = dict(part.strip().split(":", 1) for part in parts)
        x, y = map(_number, fields.get("center", "").split(","))
        radius = _number(fields.get("outer-radius", fields.get("radius")))
        return x - radius, y - radius, radius * 2, radius * 2
    x, y, right, bottom = map(_number, body.split(","))
    return x, y, right - x, bottom - y


def _plot_comments(group):
    return [node.text.strip() for node in group.iter(ET.Comment)
            if node.text and node.text.strip().startswith("chart-plot-area:")]


def _plot_area(marker, data, tolerance):
    comments = _plot_comments(marker)
    area = data.get("plot_area")
    if len(comments) > 1 or not (comments or area):
        raise ValueError("Supply one scoped chart-plot-area marker or JSON plot_area, or verify manually")
    box = tuple(area[k] for k in ("x", "y", "width", "height")) if area else None
    if comments:
        drawn = _plot_comment(comments[0], marker.get("id"))
        if box:
            drift = max(abs(a - b) for a, b in zip(box, drawn))
            if drift > tolerance:
                raise ValueError(f"Plot marker and plot_area differ by {drift:g} px")
        box = drawn
    x, y, width, height = box
    if width <= 0 or height <= 0:
        raise ValueError("Plot dimensions must be positive")
    return ChartArea(x, y, x + width, y + height)


def _marks(group):
    """Preserve paint order within each mark family and exclude chart chrome."""
    for child in group:
        if not is_svg_element(child):
            continue
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "g":
            if not child.get("id", "").endswith(("-legend", "-grid", "-axis", "-categories", "-annotations")):
                yield from _marks(child)
        elif tag in ("circle", "ellipse", "rect", "path", "polygon", "polyline"):
            yield tag, child


class _Comparison:
    """Keep the worst discrepancy per series without returning coordinate dumps."""

    def __init__(self, marker, parents, area):
        self.parents = parents
        self.coord = CoordinateSystem(chart_area=area)
        self.pending = defaultdict(deque)
        scope_id = f"{marker.get('id')}-chartArea"
        scope = next((node for node in marker.iter() if node.get("id") == scope_id), marker)
        for tag, node in _marks(scope):
            family = {"ellipse": "circle", "polyline": "path", "polygon": "path"}.get(tag, tag)
            self.pending[family].append(node)
        self.worst = {}

    def take(self, tag, name):
        if not self.pending[tag]:
            raise ValueError(f"{name}: missing {tag} mark")
        node = self.pending[tag].popleft()
        hidden = svg_hidden_reason(node, self.parents)
        if hidden:
            raise ValueError(f"{name}: hidden {tag} mark ({hidden})")
        matrix = accumulated_transform_matrix(node, self.parents)
        a, b, c, d = matrix[:4]
        if a * d == b * c:
            raise ValueError(f"{name}: collapsed {tag} transform")
        return node, matrix

    def compare(self, name, point, actual, expected):
        deltas = [abs(a - b) for a, b in zip(actual, expected)]
        if not all(map(math.isfinite, deltas)):
            raise ValueError(f"{name}: non-finite projection")
        drift = max(deltas)
        if name not in self.worst or drift > self.worst[name]["drift_px"]:
            self.worst[name] = dict(series=name, point=point, drift_px=drift)

    def dot(self, name, index, expected, radius=None):
        node, matrix = self.take("circle", name)
        radii = ("r",) if is_svg_element(node, "circle") else ("rx", "ry")
        if any(_number(node.get(attr, 0)) <= 0 for attr in radii):
            raise ValueError(f"{name}: non-positive radius at point {index}")
        actual = transform_point(matrix, _number(node.get("cx", 0)), _number(node.get("cy", 0)))
        self.compare(name, index, actual, expected)
        if radius is not None:
            a, b, c, d = matrix[:4]
            rx, ry = (_number(node.get(key)) for key in (radii[0], radii[-1]))
            self.compare(name, index, (rx * math.hypot(a, b), ry * math.hypot(c, d)), (radius, radius))

    def rectangle(self, name, index, expected=None):
        node, matrix = self.take("rect", name)
        x, y = (_number(node.get(attr, 0)) for attr in ("x", "y"))
        w, h = (_number(node.get(attr)) for attr in ("width", "height"))
        if w <= 0 or h <= 0:
            raise ValueError(f"{name}: non-positive bar dimensions")
        corners = [transform_point(matrix, px, py) for px in (x, x + w) for py in (y, y + h)]
        if expected is not None:
            left, top, right, bottom = expected
            for actual, target in zip(corners, ((left, top), (left, bottom), (right, top), (right, bottom))):
                self.compare(name, index, actual, target)
        return corners

    def _check_path_node(self, node, matrix, name, points, closed, *, allow_filled_polyline=False):
        if is_svg_element(node, "path"):
            commands = svg_path_to_absolute(parse_svg_path(node.get("d", "")))
            pattern = "".join(c.cmd for c in commands)
            if pattern != "M" + "L" * (len(points) - 1) + ("Z" if closed else ""):
                raise ValueError(f"{name}: expected {len(points)} connected vertices, check gaps and closure")
            vertices = [c.args for c in commands if c.cmd != "Z"]
        else:
            vertices = parse_svg_points(node.get("points", ""))
            node_closed = is_svg_element(node, "polygon") or (
                allow_filled_polyline and is_svg_element(node, "polyline")
            )
            if len(vertices) != len(points) or node_closed != closed:
                raise ValueError(f"{name}: wrong vertex count or closure")
        for (index, expected), actual in zip(points, vertices):
            self.compare(name, index, transform_point(matrix, *actual), expected)

    def path(self, name, points, closed):
        node, matrix = self.take("path", name)
        self._check_path_node(node, matrix, name, points, closed)
        return node

    def _extract_radar_ring(self, node, matrix, name, expected_count, *, allow_filled_polyline):
        """Extract transformed closed-ring vertices and optional explicit closing endpoint."""
        if is_svg_element(node, "path"):
            commands = svg_path_to_absolute(parse_svg_path(node.get("d", "")))
            pattern = "".join(c.cmd for c in commands)
            if pattern == "M" + "L" * (expected_count - 1) + "Z":
                vertices = [c.args for c in commands[:-1]]
                closing = None
            elif pattern in (
                "M" + "L" * expected_count + "Z",
                "M" + "L" * expected_count,
            ):
                coords = [c.args for c in commands if c.cmd != "Z"]
                vertices, closing = coords[:-1], coords[-1]
            else:
                raise ValueError(
                    f"{name}: expected {expected_count} connected vertices, check gaps and closure"
                )
        else:
            coords = parse_svg_points(node.get("points", ""))
            if is_svg_element(node, "polygon"):
                if len(coords) == expected_count:
                    vertices, closing = coords, None
                elif len(coords) == expected_count + 1:
                    vertices, closing = coords[:-1], coords[-1]
                else:
                    raise ValueError(f"{name}: wrong vertex count or closure")
            elif is_svg_element(node, "polyline"):
                if len(coords) == expected_count and allow_filled_polyline:
                    vertices, closing = coords, None
                elif len(coords) == expected_count + 1:
                    vertices, closing = coords[:-1], coords[-1]
                else:
                    raise ValueError(f"{name}: wrong vertex count or closure")
            else:
                raise ValueError(f"{name}: wrong vertex count or closure")
        ring = [transform_point(matrix, *pt) for pt in vertices]
        closing_pt = transform_point(matrix, *closing) if closing is not None else None
        return ring, closing_pt

    def _check_radar_ring(self, node, matrix, name, points, *, allow_filled_polyline, measure_only=False):
        """Verify closed radar vertices invariant to cyclic start vertex and winding."""
        ring, closing_pt = self._extract_radar_ring(
            node, matrix, name, len(points), allow_filled_polyline=allow_filled_polyline
        )
        drift, shift, step = radar_ring_alignment(ring, [point for _, point in points], closing_pt)
        if measure_only:
            return drift
        for offset, (index, expected) in enumerate(points):
            self.compare(name, index, ring[(shift + step * offset) % len(ring)], expected)
        if closing_pt is not None:
            index, expected = points[(-shift * step) % len(ring)]
            self.compare(name, index, closing_pt, expected)

    def _validated_matrix(self, node, name, tag="path"):
        matrix = accumulated_transform_matrix(node, self.parents)
        a, b, c, d = matrix[:4]
        if a * d == b * c:
            raise ValueError(f"{name}: collapsed {tag} transform")
        return matrix

    def radar_contour(self, name, points, color, remaining_series=0):
        if not self.pending["path"]:
            raise ValueError(f"{name}: missing path mark")
        signatures = [radar_contour_layer_signature(node, self.parents) for node in self.pending["path"]]

        def priority(index):
            _, fills, strokes, has_fill, has_stroke = signatures[index]
            candidate = self.pending["path"][index]
            drift = self._check_radar_ring(
                candidate, self._validated_matrix(candidate, name), name, points,
                allow_filled_polyline=has_fill, measure_only=True,
            )
            return drift, not (has_fill or has_stroke), len(radar_color_mismatches(color, fills, strokes))

        selected = min(range(len(signatures)), key=priority)
        node = self.pending["path"][selected]
        del self.pending["path"][selected]
        geom, fill_colors, stroke_colors, has_fill, has_stroke = signatures[selected]
        hidden = svg_hidden_reason(node, self.parents)
        if hidden:
            raise ValueError(f"{name}: hidden path mark ({hidden})")
        matrix = self._validated_matrix(node, name)
        self._check_radar_ring(
            node, matrix, name, points, allow_filled_polyline=has_fill
        )
        # Consume matching hidden duplicates and at most one color-compatible
        # complementary fill/stroke companion when surplus paths exist.
        while geom is not None and len(self.pending["path"]) > remaining_series:
            consumed = False
            for idx, candidate in enumerate(self.pending["path"]):
                c_geom, c_fill_colors, c_stroke_colors, c_has_fill, c_has_stroke = (
                    radar_contour_layer_signature(candidate, self.parents)
                )
                if c_geom != geom:
                    continue
                if not c_has_fill and not c_has_stroke:
                    del self.pending["path"][idx]
                    consumed = True
                    break
                if has_fill == has_stroke or c_has_fill == c_has_stroke or c_has_fill == has_fill:
                    continue
                compatible = (
                    (has_fill and c_has_stroke and radar_layers_color_compatible(fill_colors, c_stroke_colors))
                    or (has_stroke and c_has_fill and radar_layers_color_compatible(c_fill_colors, stroke_colors))
                )
                if not compatible:
                    continue
                companion = self.pending["path"][idx]
                del self.pending["path"][idx]
                c_matrix = self._validated_matrix(companion, name)
                self._check_radar_ring(
                    companion, c_matrix, name, points, allow_filled_polyline=c_has_fill
                )
                has_fill = has_fill or c_has_fill
                has_stroke = has_stroke or c_has_stroke
                fill_colors = fill_colors | c_fill_colors
                stroke_colors = stroke_colors | c_stroke_colors
                consumed = True
                break
            if not consumed:
                break
        mismatches = radar_color_mismatches(color, fill_colors, stroke_colors)
        if mismatches:
            raise ValueError(f"{name}: {', '.join(mismatches)}")

    def finish(self, result, tolerance):
        extras = [f"{len(queue)} extra {tag}" for tag, queue in self.pending.items() if queue]
        if extras:
            hint = (" — put legend or annotation shapes in non-plot groups with IDs ending in -legend or -grid"
                    if self.pending.get("rect") else "")
            raise ValueError(", ".join(extras) + hint)
        worst = max((row["drift_px"] for row in self.worst.values()), default=0)
        result["max_drift_px"] = round(worst, 6)
        if worst > tolerance:
            result.update(status="error", error="Geometry drift exceeds tolerance",
                          deviations=[dict(row, drift_px=round(row["drift_px"], 6))
                                      for row in self.worst.values() if row["drift_px"] > tolerance])


def _domain(axes, role):
    config = axes.get(role, {})
    if "minimum" not in config or "maximum" not in config:
        raise ValueError(f"Missing axes.{role} range, verify against the visible ticks")
    limits = config["minimum"], config["maximum"]
    return limits[::-1] if config.get("reverse") else limits


def _bars(check, plot, limits, reverse):
    horizontal = plot["type"] == "bar"
    stacked = plot["grouping"] == "stacked"
    area = check.coord.chart_area
    project = check.coord.data_to_svg_x if horizontal else check.coord.data_to_svg_y
    origin = area.y_min if horizontal else area.x_min
    count = len(plot["categories"])
    slot = (area.height if horizontal else area.width) / count
    gap = 150 if plot["gap_width"] is None else plot["gap_width"]
    spacing = 0 if stacked else 1 - (plot["overlap"] or 0) / 100
    series = plot["series"]
    width = slot / (1 + (len(series) - 1) * spacing + gap / 100)
    for i in range(count):
        j = count - 1 - i if reverse != horizontal else i
        offsets = {True: 0, False: 0}
        for k, row in enumerate(series):
            value = row["values"][i]
            if not value:
                continue
            base = offsets[value > 0]
            if stacked:
                offsets[value > 0] += value
            a, b = sorted(project(v, limits) for v in (base, base + value))
            cross = origin + j * slot + width * (gap / 200 + k * spacing)
            box = (a, cross, b, cross + width) if horizontal else (cross, a, cross + width, b)
            check.rectangle(row["name"], i, box)


def _lines(check, plot, axes, role, reverse):
    xy = plot["type"] in ("scatter", "bubble")
    if plot["type"] == "bubble":
        largest = max(max(row["sizes"]) for row in plot["series"])
        if largest <= 0:
            raise ValueError("Supply positive bubble sizes to verify radii")
        box = check.coord.chart_area
        radius = min(box.width, box.height) * 0.08
    area = plot["type"] == "area"
    style = plot.get("scatter_style") if xy else plot.get("line_style")
    y_range = _domain(axes, "y" if xy else role)
    between = axes.get(role, {}).get("cross_between") != "midCat"
    bases = [0] * len(plot.get("categories", []))
    for row in plot["series"]:
        name = row["name"]
        if xy:
            values, xs, x_range = row["y"], row["x"], _domain(axes, "x")
        else:
            values = row["values"]
            count = len(values)
            xs = [i + 0.5 if between or count == 1 else i for i in range(count)]
            x_range = (0, count if between or count == 1 else count - 1)
            if reverse:
                x_range = x_range[::-1]
        points, lower = [], []
        marked = set()
        for i, (x, value) in enumerate(zip(xs, values)):
            if value is None:
                points.append(None)
                continue
            base = 0 if xy else bases[i]
            point = check.coord.data_to_svg(x, base + value, x_range, y_range)
            points.append((i, point))
            if area:
                lower.append((i, check.coord.data_to_svg(x, base, x_range, y_range)))
            if plot.get("grouping") == "stacked":
                bases[i] += value
            colors = row.get("point_colors")
            if style in ("lineMarker", "marker", "smoothMarker") or (colors and colors[i]):
                size = radius * math.sqrt(row["sizes"][i] / largest) if plot["type"] == "bubble" else None
                check.dot(name, i, point, size)
                marked.add(i)
        if area:
            if None in points:
                raise ValueError(f"{name}: verify area gaps manually")
            check.path(name, points + lower[::-1], True)
        elif style != "marker":
            for visible, group in groupby(points, key=lambda item: item is not None):
                if not visible:
                    continue
                run = list(group)
                if len(run) > 1:
                    check.path(name, run, False)
                elif run[0][0] not in marked:
                    raise ValueError(f"{name}: isolated point {run[0][0]} has no visible marker")


def _sectors(check, data):
    box = check.coord.chart_area
    cx, cy = box.center
    radius = min(box.width, box.height) / 2
    hole = radius * (data["hole_size"] or 0) / 100
    row, = data["series"]
    name, values = row["name"], row["values"]
    if min(values) <= 0:
        raise ValueError(f"{name}: expected positive sector values")
    largest = max(values)
    weights = [value / largest for value in values]
    total = math.fsum(weights)

    def point(r, fraction):
        return cx + r * math.sin(math.tau * fraction), cy - r * math.cos(math.tau * fraction)

    start = 0
    for i, weight in enumerate(weights):
        end = start + weight / total
        node, matrix = check.take("path", name)
        commands = svg_path_to_absolute(parse_svg_path(node.get("d", "")))
        pattern = "".join(c.cmd for c in commands)
        if pattern in ("MLAZ", "MLAAZ"):
            # A pie path may start at the center instead of ending there.
            commands = [*commands[1:-1], commands[0], commands[-1]]
            pattern = "M" + pattern[2:-1] + "LZ"
        elif pattern in ("MLALAZ", "MLAALAAZ"):
            check.compare(name, i, transform_point(matrix, *commands[0].args), point(hole, start))
            commands = commands[1:]
            pattern = "M" + pattern[2:]
        if pattern not in (("MALAZ", "MAALAAZ") if hole else ("MALZ", "MAALZ")):
            raise ValueError(f"{name}: malformed sector {i}, check arcs and closure")
        arcs = pattern.index("L") - 1
        if arcs == 1 and len(values) == 1:
            raise ValueError(f"{name}: a full circle requires two arcs")
        for j, command in enumerate(commands[:-1]):
            inner = j > arcs
            r = hole if inner else radius
            step = j - arcs - 1 if inner else j
            fraction = step / arcs
            t = end - (end - start) * fraction if inner else start + (end - start) * fraction
            if command.cmd == "A":
                rx, ry, _, large, sweep = command.args[:5]
                if sweep != int(not inner) or large != int(weight / total / arcs > 0.5):
                    raise ValueError(f"{name}: wrong sector {i} sweep or large-arc flag")
                a, b, c, d = matrix[:4]
                if a * d <= b * c or not math.isclose(a * c + b * d, 0, abs_tol=1e-9):
                    raise ValueError(f"{name}: reflected or skewed sector {i}")
                check.compare(name, i, (rx * math.hypot(a, b), ry * math.hypot(c, d)), (r, r))
            actual = transform_point(matrix, *command.args[-2:])
            check.compare(name, i, actual, point(r, t))
        start = end


def _radar(check, data):
    box = check.coord.chart_area
    limits = _domain(data["axes"], "value")
    radius = min(box.width, box.height) / 2
    total = len(data["series"])
    for series_idx, row in enumerate(data["series"]):
        points = list(enumerate(radar_series_vertices(row["values"], box.center, radius, limits)))
        if data["radar_marker_style"] == "circle":
            for i, point in points:
                check.dot(row["name"], i, point)
        check.radar_contour(row["name"], points, data["series_colors"][series_idx],
                            remaining_series=total - series_idx - 1)


def _waterfall(check, data):
    area = check.coord.chart_area
    totals = set(data["subtotals"])
    levels = [Decimal(0)]
    for i, value in enumerate(data["values"]):
        levels.append(Decimal(str(value)) + (0 if i in totals else levels[-1]))
    hi, lo = max(levels), min(levels)
    slot = area.width / len(data["values"])
    for i, n in enumerate(data["values"]):
        if not n:
            continue
        a, b = sorted((Decimal(0) if i in totals else levels[i], levels[i + 1]))
        left = area.x_min + (i + 1 / 6) * slot
        top = area.y_min + area.height * float((hi - b) / (hi - lo))
        bottom = area.y_min + area.height * float((hi - a) / (hi - lo))
        check.rectangle("waterfall", i, (left, top, left + slot * 2 / 3, bottom))


def _proportions(check, data):
    """Check positive ChartEx marks against normalized workbook values."""
    box = check.coord.chart_area
    kind, values = data["type"], data["values"]
    if min(values) <= 0:
        raise ValueError(f"{kind}: expected positive values")
    largest = max(values)
    weights = [n / largest for n in values]
    total = math.fsum(weights)
    slot, pitch = box.width / len(values), box.height / len(values)
    points, cumulative = [], 0
    tiles = []
    for i, weight in enumerate(weights):
        if kind == "treemap":
            corners = check.rectangle(kind, i)
            for x, y in corners:
                inside = min(box.x_max, max(box.x_min, x)), min(box.y_max, max(box.y_min, y))
                check.compare(kind, i, (x, y), inside)
            (x, y), (right, bottom) = corners[0], corners[-1]
            for a, b, c, d in tiles:
                overlap = min(min(c, right) - max(x, a), min(d, bottom) - max(y, b))
                if overlap > 0:
                    check.compare(kind, i, (overlap,), (0,))
            tiles.append((x, y, right, bottom))
            w, h = math.dist(corners[0], corners[2]), math.dist(corners[0], corners[1])
            # Express area error as the pixel shift along the shorter dimension.
            check.compare(kind, i, (min(w, h),), (box.width * box.height * weight / total / max(w, h),))
        elif kind == "funnel":
            half = box.width * weight / 2
            cx, cy = box.center[0], box.y_min + (i + 0.5) * pitch
            check.rectangle(kind, i, (cx - half, cy - 0.46 * pitch, cx + half, cy + 0.46 * pitch))
        else:
            if i and weight > weights[i - 1]:
                raise ValueError("Sort Pareto categories by descending contribution")
            x = box.x_min + (i + 0.5) * slot
            top = box.y_max - box.height * weight
            check.rectangle(kind, i, (x - 0.45 * slot, top, x + 0.45 * slot, box.y_max))
            cumulative += weight
            point = x, box.y_max - box.height * (cumulative / total)
            points.append((i, point))
            check.dot(kind, i, point)
    if len(points) > 1:
        check.path(kind, points, False)


def _check_chart(marker, parents, result, tolerance):
    data = _payload(marker)
    result["type"] = data["type"]
    if data["type"] not in ("column", "bar", "line", "area", "scatter", "pie", "doughnut", "combo",
                            "bubble", "radar", "waterfall", "funnel", "pareto", "treemap"):
        raise ValueError(f"Verify {data['type']} manually, no automatic geometry model")
    check = _Comparison(marker, parents, _plot_area(marker, data, tolerance))
    axes = data.get("axes", {})
    for plot in data.get("plots", [data]):
        kind = plot["type"]
        prefix = "secondary_" if plot.get("axis") == "secondary" else ""
        role = prefix + "value"
        category = axes.get(prefix + "category", {})
        reverse = _category_axis_reversed(category, kind)
        if plot.get("grouping") == "percentStacked":
            series = plot["series"]
            totals = [sum(abs(v or 0) for v in values) for values in zip(*(r["values"] for r in series))]
            plot = dict(plot, grouping="stacked", series=[
                dict(row, values=[v / total if v else v for v, total in zip(row["values"], totals)])
                for row in series
            ])
        if kind in ("column", "bar"):
            _bars(check, plot, _domain(axes, role), reverse)
        elif kind in ("line", "area", "scatter", "bubble"):
            _lines(check, plot, axes, role, reverse)
        elif kind == "radar":
            _radar(check, plot)
        elif kind == "waterfall":
            _waterfall(check, plot)
        elif kind in ("funnel", "treemap", "pareto"):
            _proportions(check, plot)
        elif kind in ("pie", "doughnut"):
            _sectors(check, plot)
    check.finish(result, tolerance)


_UNANNOTATED_CHART_TOKENS = frozenset({
    "chart", "charts", "plot", "plots", "graph", "graphs", "scatter", "bar", "bars",
    "histogram", "trend", "curve", "funnel", "radar", "pie", "donut", "doughnut",
    "waterfall", "heatmap", "bubble", "sankey", "treemap",
})
_NON_CHART_ID_TOKENS = frozenset({"table", "legend", "axis", "grid", "title", "header", "footer", "note", "callout"})
_NUMERIC_LABEL_RE = re.compile(r"^\s*[+-]?\d+(?:[.,]\d+)?%?\s*$")


def _unannotated_svg_charts(root: ET.Element, page_name: str, covered_ids: set[str]) -> list[dict]:
    """Identify hand-drawn SVG chart groups lacking native chart payloads or plot markers."""
    found = []
    for child in root:
        if not is_svg_element(child, "g"):
            continue
        key = child.get("id")
        if not key or key in covered_ids:
            continue
        tokens = {tok for tok in re.split(r"[-_.\s]+", key.lower()) if tok}
        if not (tokens & _UNANNOTATED_CHART_TOKENS) or (tokens & _NON_CHART_ID_TOKENS):
            continue
        # Parse optional group bounds to skip a full-container card background rect.
        group_area = None
        raw_bounds = (child.get("data-pptx-bounds") or "").split()
        if len(raw_bounds) == 4:
            try:
                _, _, bw, bh = map(float, raw_bounds)
                if bw > 0 and bh > 0:
                    group_area = bw * bh
            except ValueError:
                pass
        numeric_texts = 0
        marks = 0
        for node in child.iter():
            if not is_svg_element(node):
                continue
            tag = node.tag.rsplit("}", 1)[-1]
            if tag == "text":
                text_val = "".join(node.itertext()).strip()
                if _NUMERIC_LABEL_RE.match(text_val):
                    numeric_texts += 1
            elif tag in ("rect", "circle", "ellipse", "path", "polyline", "polygon"):
                if tag == "rect" and group_area:
                    try:
                        rw, rh = float(node.get("width", 0)), float(node.get("height", 0))
                        if rw * rh >= 0.8 * group_area:
                            continue
                    except ValueError:
                        pass
                marks += 1
        if numeric_texts >= 3 and marks >= 3:
            found.append(dict(page=page_name, key=key, marks=marks))
    return found


def verify_charts(path: Path, tolerance: float) -> dict:
    """Reproject native charts and report SVG-only plot rectangles separately."""
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("--tolerance must be finite and nonnegative")
    pages = sort_slide_paths(resolve_expand_targets([str(path)]))
    if not pages:
        raise ValueError(f"No SVG files in {path}")
    results = []
    svg_plot_areas = []
    unverified_svg_charts = []
    for page in pages:
        try:
            parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
            root = ET.parse(page, parser=parser).getroot()
        except (OSError, ET.ParseError, LookupError, ValueError) as exc:
            results.append(dict(page=page.name, status="error", error=str(exc)))
            continue
        parents = {id(child): parent for parent in root.iter() for child in parent}
        covered_ids: set[str] = set()
        for marker in root.iter():
            if not is_svg_element(marker):
                continue
            row = dict(page=page.name, key=marker.get("id"), status="ok")
            try:
                if STUB in marker.attrib:
                    metadata = marker.find("{*}metadata")
                    try:
                        declaration = load_spec(metadata.text or "") if metadata is not None else {}
                    except ValueError:
                        declaration = {}
                    if declaration.get("type") in TABLES:
                        continue
                    raise ValueError("Unexpanded chart. Run data_visual_svg.py expand before verifying charts.")
                if native_replacement_kind(marker) != "chart":
                    # A scoped SVG-only plot has coordinates but no workbook values to compare.
                    key = marker.get("id")
                    if not key or not is_svg_element(marker, "g"):
                        continue
                    if not any(child.get("id") == key + "-chartArea" and _plot_comments(child) for child in marker):
                        continue
                    area = _plot_area(marker, {}, tolerance)
                    covered_ids.add(key)
                    svg_plot_areas.append(dict(page=page.name, key=key, x=area.x_min, y=area.y_min,
                                               width=area.width, height=area.height))
                    continue
                if marker.get("id"):
                    covered_ids.add(marker.get("id"))
                _check_chart(marker, parents, row, tolerance)
            except (ValueError, RuntimeError, ArithmeticError, ET.ParseError) as exc:
                row.update(status="error", error=str(exc))
            results.append(row)
        unverified_svg_charts.extend(_unannotated_svg_charts(root, page.name, covered_ids))
    failed = sum(row["status"] == "error" for row in results)
    report = dict(ok=not failed, checked=len(results), failed=failed, tolerance_px=tolerance, results=results)
    if svg_plot_areas:
        report["svg_plot_areas"] = svg_plot_areas
    if unverified_svg_charts:
        report["unverified_svg_charts"] = unverified_svg_charts
    return report


def summary(report: dict) -> str:
    """Show a short receipt per chart and identify the affected series."""
    lines = [f"Checked {report['checked']}, failed {report['failed']} (tolerance {report['tolerance_px']:g} px)"]
    for row in report["results"]:
        label = f"{row['page']} {row.get('key') or '-'}"
        info = row.get("error") or f"max drift {row['max_drift_px']:g} px"
        lines.append(f"{label}: {row['status']} {info}")
        for issue in row.get("deviations", []):
            lines.append(f"  {issue['series']}[{issue['point']}]: {issue['drift_px']:g} px")
    for plot in report.get("svg_plot_areas", []):
        lines.append(f"{plot['page']} {plot['key']}: SVG plot only, x={plot['x']:g} y={plot['y']:g} "
                     f"width={plot['width']:g} height={plot['height']:g} (no workbook metadata — verify values manually)")
    for item in report.get("unverified_svg_charts", []):
        lines.append(f"{item['page']} {item['key']}: unannotated SVG chart ({item['marks']} marks, "
                     "no native chart payload or chart-plot-area marker — verify values manually)")
    return "\n".join(lines)
