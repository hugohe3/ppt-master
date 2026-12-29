#!/usr/bin/env python3
"""
PPT Master - Editorial Tables

Measure one text grid and project it into SVG and semantic-table.v2.

Usage:
    Internal module for data_visual_svg.py. See scripts/docs/data-visual.md.

Examples:
    python3 scripts/data_visual_svg.py describe hierarchical_table

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
import re
from itertools import accumulate, groupby
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from diagram_layout.colors import contrast_text, readable, tint_toward
from semantic_table import compact_semantic_table_payload
from svg_to_pptx.native_objects.table import _resolve_table_merge_layout
from text_measure import (
    measure_text,
    wrap_text,
    wrap_text_with_joins,
    write_wrapped_text,
)

from .spec import LayoutError, Visual


_NUMBER_RE = re.compile(r"[+−-]?[$€£¥￥]?(?:\d+(?:,\d{3})*(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?[%％]?")
_ANCHORS = {"l": "start", "r": "end", "ctr": "middle"}
_CELL_WIDTH_FACTOR = 1.05


def schema() -> dict:
    """Describe the input grid. Merge indices include the first header row."""
    index = {"type": "integer", "minimum": 0}
    span = {"type": "integer", "minimum": 1}
    merge = {
        "type": "object", "required": ["row", "col"], "additionalProperties": False,
        "properties": {"row": index, "col": index, "row_span": span, "col_span": span},
        "anyOf": [{"required": [key], "properties": {key: {"minimum": 2}}}
                  for key in ("row_span", "col_span")],
    }
    row = {"type": "array", "minItems": 1, "maxItems": 1000, "items": {"type": ["string", "number"]}}
    return {
        "headers": {**row, "items": {"type": "string"}},
        "rows": {"type": "array", "minItems": 1, "maxItems": 999, "items": row},
        "header_rows": {**span, "default": 1, "description": "Total including headers, leave at least one body row."},
        "merges": {"type": "array", "items": merge, "description": "Zero-based grid, use empty covered cells."},
        "column_widths": {"type": "array", "items": {"type": "number", "exclusiveMinimum": 0},
                          "description": "One relative weight per column."},
        "indents": {"type": "array", "items": index, "description": "One first-column level per body row."},
        "highlight_row": {**index, "description": "Zero-based body row."},
        "highlight_column": index,
    }


def _index(value, limit, name):
    if value >= limit:
        raise ValueError(f"{name} must be an integer from 0 to {limit - 1}")
    return value


def _merge_owners(grid, merges):
    for merge in merges:
        r = _index(merge["row"], len(grid), "merge row")
        c = _index(merge["col"], len(grid[0]), "merge col")
        anchor = grid[r][c]
        if "row_span" in anchor or "col_span" in anchor:
            raise ValueError("Duplicate merge anchor")
        for key in ("row_span", "col_span"):
            if key in merge:
                anchor[key] = merge[key]
        if anchor.get("row_span", 1) == anchor.get("col_span", 1) == 1:
            raise ValueError("A merge must span at least two cells")
    # Share the exporter's rectangular span, overlap and covered-cell checks.
    try:
        return _resolve_table_merge_layout({}, grid, len(grid[0]))
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc


def _grid(v, header_rows):
    data = v.data
    headers, rows = data["headers"], data["rows"]
    if header_rows > len(rows):
        raise ValueError("header_rows must include headers and leave a body row")
    cols, body = len(headers), 1 + len(rows) - header_rows
    if any(len(row) != cols for row in rows):
        raise ValueError("Every row must match the header width")
    for name, limit in (("highlight_row", body), ("highlight_column", cols)):
        if name in data:
            _index(data[name], limit, name)
    indents = data.get("indents", [0] * body)
    if len(indents) != body:
        raise ValueError("Supply one non-negative integer indent per body row")
    grid = [[{"text": str(value)} for value in row] for row in [headers, *rows]]
    return grid, indents


def _style(v, grid, indents, header_rows, pad):
    data = v.data
    owners = _merge_owners(grid, data.get("merges", []))
    # Empty cells (including merge continuations) do not vote on the column type.
    alignment = []
    for column in zip(*grid[header_rows:]):
        values = [value for cell in column if (value := cell["text"].strip())]
        alignment.append("r" if values and all(_NUMBER_RE.fullmatch(value) for value in values) else "l")
    bg, ink, accent = (v.theme[k] for k in ("surface", "text", "accent"))
    indented = any(indents)
    if indented:
        alignment[0] = "l"
    for r, row in enumerate(grid):
        header = r < header_rows
        level = 0 if header else indents[r - header_rows]
        parent = v.kind == "hierarchical_table" and indented and not level and not header
        band = tint_toward(ink, bg, 0.96) if (r - header_rows) % 2 and not header else bg
        rule = {"style": "solid", "color": v.theme.get("border") or tint_toward(ink, bg, 0.86), "width": 1}
        if r == header_rows - 1:
            rule.update(color=accent, width=1.6)
        for c, cell in enumerate(row):
            owner = owners.get((r, c))
            if owner and (owner.row, owner.col) != (r, c):
                cell.update(merge_continuation=True, fill=grid[owner.row][owner.col]["fill"])
            else:
                criterion = v.kind == "comparison_matrix" and c == 0
                highlight = data.get("highlight_column") == c or data.get("highlight_row") == r - header_rows
                fill = band
                if header or parent or highlight:
                    fill = tint_toward(accent, bg, 0.87 if highlight else 0.94)
                if header and highlight:
                    fill = accent
                align = "ctr" if header and cell.get("col_span", 1) > 1 else alignment[c]
                color = (
                    contrast_text(fill)
                    if header and highlight
                    else readable(accent if highlight and not header else ink, fill)
                )
                cell.update(fill=fill, color=color, align=align,
                            bold=header or highlight or parent or criterion)
                if c == 0 and level:
                    cell["padding_left"] = pad + v.size * level
            # A rule belongs to the last physical row in each span.
            if not owner or r == owner.row + owner.row_span - 1:
                cell["borders"] = {"bottom": rule}


def _anchors(grid):
    for r, row in enumerate(grid):
        for c, cell in enumerate(row):
            if not cell.get("merge_continuation"):
                yield r, c, cell


def _grow(sizes, start, count, required):
    extra = required - sum(sizes[start:start + count])
    if extra > 0:
        for index in range(start, start + count):
            sizes[index] += extra / count


def _font(v, cell):
    return {"size": v.size, "family": v.theme["font_family"], "weight": "bold" if cell["bold"] else "normal"}


def _wrap_cell_line(source, width, font):
    return wrap_text_with_joins(source, max_width=width / _CELL_WIDTH_FACTOR, balance_short_cjk=True, **font)


def _fit_cjk_columns(v, grid, pad, widths, minimum, targets):
    """Use spare space between word breaks to finish near-fitting Han labels."""
    occupied = minimum.copy()
    for _, c, cell in _anchors(grid):
        span = cell.get("col_span", 1)
        if span > 1:
            # The space under a shared heading cannot be donated independently.
            occupied[c:c + span] = widths[c:c + span]
            continue
        if occupied[c] >= widths[c]:
            continue
        margin = pad + cell.get("padding_left", pad)
        width = widths[c] - margin
        font = _font(v, cell)
        for source in cell["text"].split("\n"):
            _, advances, _, _ = _wrap_cell_line(source, width, font)
            used = math.ceil(margin + _CELL_WIDTH_FACTOR * max(advances))
            if len(advances) > 1:
                # A native table may already fit this text without the SVG safety margin.
                raw = measure_text(source, include_headroom=False, **font)
                if raw <= width:
                    used = max(used, math.ceil(margin + raw))
            occupied[c] = max(occupied[c], min(widths[c], used))

    # Fund the smallest deficits first. A recipient cannot also be a donor.
    spare = sum(w - used for w, used in zip(widths, occupied))
    for extra, c in sorted(targets):
        need = widths[c] + extra - occupied[c]
        if 0 < need <= spare:
            occupied[c] += need
            spare -= need
    unused = [max(0, w - used) for w, used in zip(widths, occupied)]
    total = sum(unused)
    if not total or spare >= total:
        return widths
    return [used + slack * spare / total for used, slack in zip(occupied, unused)]


def _columns(v, grid, pad, width):
    """Interpolate between unbreakable and single-line widths, or honor exact weights."""
    cols = len(grid[0])
    minimum = [2 * pad] * cols
    preferred = minimum.copy()
    weights = v.data.get("column_widths", [1] * cols)
    if len(weights) != cols:
        raise ValueError("Supply one positive finite column_widths weight per column")
    largest = max(weights)
    weights = [w / largest for w in weights]
    if min(weights) == 0:
        raise ValueError("Reduce the range of column_widths weights")
    total = sum(weights)
    required = 0
    labels = []
    for _, c, cell in sorted(_anchors(grid), key=lambda a: a[2].get("col_span", 1)):
        span = cell.get("col_span", 1)
        font = _font(v, cell)
        margin = pad + cell.get("padding_left", pad)
        for line in cell["text"].split("\n"):
            full = measure_text(line, **font)
            unit = max(wrap_text(line, max_width=0, **font)[1])
            need = math.ceil(margin + _CELL_WIDTH_FACTOR * unit)
            _grow(minimum, c, span, need)
            target = math.ceil(margin + _CELL_WIDTH_FACTOR * full)
            _grow(preferred, c, span, target)
            if "column_widths" not in v.data and span == 1 and re.search(r"[\u4e00-\u9fff]$", line):
                labels.append((c, target, margin, line, font))
            required = max(required, need * total / sum(weights[c:c + span]))
    if "column_widths" in v.data:
        required = max(required, 2 * pad * total / min(weights))
        if not math.isfinite(required):
            raise ValueError("Reduce the range of column_widths weights")
        return [max(required, width) * w / total for w in weights]
    space = max(0, width - sum(minimum))
    gaps = [max(0, p - m) for p, m in zip(preferred, minimum)]
    spare = max(0, space - sum(gaps)) / cols
    ratio = min(1, space / sum(gaps)) if sum(gaps) else 0
    widths = [m + ratio * gap + spare for m, gap in zip(minimum, gaps)]
    if not 0 < ratio < 1:
        return widths
    # Native cells reflow from the full source. Check the unpadded advance
    # for a possible one-glyph tail, but retain normal headroom when fitting.
    targets = [
        (target - widths[c], c) for c, target, margin, line, font in labels
        if widths[c] < target and measure_text(line[:-1], include_headroom=False, **font) <= widths[c] - margin
    ]
    if targets:
        return _fit_cjk_columns(v, grid, pad, widths, minimum, targets)
    return widths


def _measure(v, grid, pad, frame_width):
    """Keep source cells intact until the chosen widths and wrapping fit."""
    widths = _columns(v, grid, pad, frame_width)
    heights = [2.2 * v.size] * len(grid)
    wrapped = {}
    for r, c, cell in sorted(_anchors(grid), key=lambda a: a[2].get("row_span", 1)):
        width = sum(widths[c:c + cell.get("col_span", 1)]) - pad - cell.get("padding_left", pad)
        paragraphs = []
        for source in cell["text"].split("\n"):
            lines, _, _, joins = _wrap_cell_line(source, width, _font(v, cell))
            paragraphs.append((lines, joins))
        wrapped[r, c] = paragraphs
        line_count = sum(len(lines) for lines, _ in paragraphs)
        _grow(heights, r, cell.get("row_span", 1), (1.4 * line_count + 0.8) * v.size)
    return widths, heights, wrapped


def _layout(v, grid, pad):
    widths, heights, wrapped = _measure(v, grid, pad, v.width)
    too_wide = sum(widths) > v.width + 1e-6
    if too_wide or sum(heights) > v.height + 1e-6:
        hint = ""
        if too_wide and "column_widths" in v.data:
            hint = ". Remove column_widths to let the table auto-size columns."
        # Widen within the page when wrapping at the minimum width is too tall.
        # Re-solve at the exact integer width a caller will receive.
        limit = math.floor(v.available_width)
        width = min(limit, math.ceil(sum(widths) - 1e-6))
        while width > 0:
            retry_widths, retry_heights, _ = _measure(v, grid, pad, width)
            height = math.ceil(sum(retry_heights))
            if sum(retry_widths) <= width + 1e-6 and height <= v.available_height:
                raise LayoutError("Enlarge the table frame or rebalance column widths" + hint, width, height)
            if width == limit:
                break
            width = min(limit, 2 * width)
        raise ValueError(f"{v.key}: table cannot fit the remaining page space. Move it or split the table{hint}")
    _grow(heights, 0, len(grid), v.height)
    return widths, heights, wrapped


def _runs(row, key):
    """Coalesce adjacent identical fills and rules into editable row strips."""
    start = 0
    for value, cells in groupby(row, key=lambda cell: cell.get(key)):
        end = start + len(list(cells))
        if value:
            yield start, end, value
        start = end


def _draw_paragraph(group, attrs, baseline, dy, lines, joins):
    """Keep one fallback text record per authored paragraph for native attribution."""
    if not lines[0]:
        return
    text = ET.SubElement(group, "text", attrs, y=fmt(baseline))
    # Native attribution reads itertext(). Keep consumed spaces on the
    # unanchored side even though the exporter trims each visual line.
    visible = lines.copy()
    for i, space in enumerate(joins):
        if space:
            if "text-anchor" in attrs:
                visible[i + 1] = " " + visible[i + 1]
            else:
                visible[i] += " "
    write_wrapped_text(text, visible, joins, fmt(dy))


def _draw(v, grid, widths, heights, wrapped, pad):
    xs = list(accumulate(widths, initial=v.x))
    ys = list(accumulate(heights, initial=v.y))
    for r, row in enumerate(grid):
        for start, end, fill in _runs(row, "fill"):
            ET.SubElement(v.group, "rect", x=fmt(xs[start]), y=fmt(ys[r]), width=fmt(xs[end] - xs[start]),
                          height=fmt(heights[r]), fill=fill)
    for r, row in enumerate(grid):
        for start, end, borders in _runs(row, "borders"):
            rule = borders["bottom"]
            line = ET.SubElement(v.group, "line", stroke=rule["color"], x1=fmt(xs[start]), x2=fmt(xs[end]),
                                 y1=fmt(ys[r + 1]), y2=fmt(ys[r + 1]))
            if rule["width"] != 1:
                line.set("stroke-width", fmt(rule["width"]))
    for r, c, cell in _anchors(grid):
        left, right = xs[c], xs[c + cell.get("col_span", 1)]
        center = (ys[r] + ys[r + cell.get("row_span", 1)]) / 2
        x = {"l": left + cell.get("padding_left", pad), "r": right - pad, "ctr": (left + right) / 2}
        attrs = {"x": fmt(x[cell["align"]])}
        if cell["color"] != v.theme["text"]:
            attrs["fill"] = cell["color"]
        if cell["bold"]:
            attrs["font-weight"] = "bold"
        if cell["align"] != "l":
            attrs["text-anchor"] = _ANCHORS[cell["align"]]
        paragraphs = wrapped[r, c]
        dy = 1.4 * v.size
        line_count = sum(len(lines) for lines, _ in paragraphs)
        baseline = center - (line_count - 1) / 2 * dy + 0.33 * v.size
        for lines, joins in paragraphs:
            _draw_paragraph(v.group, attrs, baseline, dy, lines, joins)
            baseline += len(lines) * dy


def _native_cells(grid):
    """Keep hard breaks only and mirror the shared edges of each cell."""
    for above, below in zip(grid, grid[1:]):
        for previous, cell in zip(above, below):
            rule = previous.get("borders", {}).get("bottom")
            if rule:
                cell.setdefault("borders", {})["top"] = rule
    for r, c, cell in _anchors(grid):
        if "\n" in cell["text"]:
            cell["paragraphs"] = cell.pop("text").split("\n")
        end = r + cell.get("row_span", 1) - 1
        if end > r:
            cell.setdefault("borders", {})["bottom"] = grid[end][c]["borders"]["bottom"]


def table(v: Visual) -> dict:
    """Draw an editorial grid and return the matching compact native payload."""
    header_rows = v.data.get("header_rows", 1)
    pad = round(0.8 * v.size, 2)
    grid, indents = _grid(v, header_rows)
    _style(v, grid, indents, header_rows, pad)
    widths, heights, wrapped = _layout(v, grid, pad)
    _draw(v, grid, widths, heights, wrapped, pad)
    _native_cells(grid)
    vertical = round(0.4 * v.size, 2)
    return compact_semantic_table_payload({
        "header_rows": header_rows, "strict_grid": True,
        "column_widths": [round(w, 4) for w in widths], "row_heights": [round(h, 4) for h in heights],
        "style": {
            "font_family": v.theme["font_family"], "font_size": v.size, "band_row": False,
            "padding": {"top": vertical, "bottom": vertical, "left": pad, "right": pad},
        },
        "columns": grid[0], "rows": grid[1:],
    })
