#!/usr/bin/env python3
"""
PPT Master - Native Source Reconciliation

Compare the exporter's resolved data with the frames, chart caches and worksheet
cells in a finished presentation. Chart inputs come from the delivery inventory.

Usage:
    Import reconcile_source_expectations from pptx_delivery.source_reconcile.

Examples:
    python3 scripts/pptx_delivery_check.py draft.pptx --source-report draft.report.json

Dependencies:
    Standard library and repository OOXML helpers.
"""

from __future__ import annotations

import json
import math
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx_ooxml.chart_read import _cache_values, _chart_types_with_series, chart_range_cells
from pptx_ooxml.ooxml import (
    CHART_REL_TYPE,
    NS,
    _paragraph_texts,
    _parse_slide_refs,
    _read_xml,
)
from pptx_to_svg import chartex_to_svg as cx
from pptx_to_svg.ooxml_loader import _parse_rels, parse_ooxml_boolean
from svg_to_pptx.native_objects.marker_common import CHARTEX_REL_TYPE, _normalized_fallback_text

from . import issue
from .parts import ChartInputs


_NS = {**NS, "cx": cx.CHARTEX_URI}
_Sheets = dict[str, dict[str, str]]


def source_summary() -> dict:
    """Start with a skipped check, including when package inspection stops early."""
    return {
        "status": "skipped", "charts_expected": 0, "charts_matched": 0,
        "tables_expected": 0, "tables_matched": 0,
        "data_points_checked": 0, "data_points_matched": 0,
        "table_cells_checked": 0, "table_cells_matched": 0, "mismatches": 0,
    }


def format_source_summary(result: dict) -> str:
    """Format the optional human-readable check alongside typography."""
    return (
        f"Source reconciliation: {result['status']}, "
        f"charts {result['charts_matched']}/{result['charts_expected']} "
        f"({result['data_points_matched']}/{result['data_points_checked']} pts), "
        f"tables {result['tables_matched']}/{result['tables_expected']} "
        f"({result['table_cells_matched']}/{result['table_cells_checked']} cells)"
    )


def _workbook_values(sheets: _Sheets, formula: str) -> list[str]:
    """Follow the actual formula, including quoted sheet names and sparse cells."""
    name, sep, address = formula.strip().removeprefix("=").rpartition("!")
    try:
        sheet, cells = chart_range_cells(name + sep + address.upper())
        values = sheets[sheet.casefold()]
    except (KeyError, RuntimeError, ValueError):
        return []
    return [values.get(cell, "") for cell in cells]


def _category_columns(sheets: _Sheets, formula: str, width: int) -> list[list[str]]:
    """Split the rectangular ChartEx hierarchy into bounded Excel columns."""
    if width == 1:
        return [_workbook_values(sheets, formula)]
    sheet, _, address = formula.strip().removeprefix("=").rpartition("!")
    match = re.fullmatch(r"([A-Z]+)([0-9]+):([A-Z]+)([0-9]+)", address.upper().replace("$", ""))
    if match:
        left, top, right, bottom = match.groups()
        try:
            _, headers = chart_range_cells(f"{sheet}!{left}{top}:{right}{top}")
        except (RuntimeError, ValueError):
            headers = []
        if len(headers) == width:
            return [
                _workbook_values(sheets, f"{sheet}!{cell}:{cell[:-len(top)]}{bottom}")
                for cell in headers
            ]
    return [[] for _ in range(width)]


@dataclass
class _Dimension:
    field: str
    source: list
    cache: list
    workbook: list | None
    numeric: bool = False


def _classic_dimensions(
    series: ET.Element, item: dict, labels: list, sheets: _Sheets, preserved: bool, position: int,
) -> list[_Dimension]:
    fields = [("name", "tx", [item["name"]])]
    if labels:
        fields.append(("categories", "cat", labels))
    if "x_values" in item:
        fields.extend([("x_values", "xVal", item["x_values"]), ("y_values", "yVal", item["y_values"])])
        if "sizes" in item:
            fields.append(("sizes", "bubbleSize", item["sizes"]))
    else:
        fields.append(("values", "val", item["values"]))

    dimensions = []
    for field, tag, source in fields:
        owner = series.find(f"c:{tag}", NS)
        cache = _cache_values(owner)
        numeric = field not in {"name", "categories"}
        cells: list[str] | None = []
        if owner is not None:
            numeric = numeric or owner.find("c:numRef", NS) is not None
            cells = _workbook_values(sheets, owner.findtext(".//c:f", "", NS))
            # Only literal data in preserved charts has no worksheet counterpart.
            if preserved and (owner.find("c:numLit", NS) is not None or owner.find("c:strLit", NS) is not None):
                cells = None
            if tag == "tx" and owner.find("c:v", NS) is not None:
                cache = [owner.findtext("c:v", "", NS)]
                if preserved:
                    cells = None
        elif preserved and tag == "tx":
            cache, cells = [f"Series {position + 1}"], None
        dimensions.append(_Dimension(field, source, cache, cells, numeric))
    return dimensions


def _level_values(level: ET.Element, count: int) -> list:
    """Keep sparse or malformed ChartEx values at their source indices for diagnostics."""
    if int(level.get("ptCount", "-1")) != count:
        raise ValueError("ChartEx point count changed")
    values = [None] * count
    for point in level.findall("cx:pt", _NS):
        index = int(point.get("idx", "-1"))
        if not 0 <= index < count or values[index] is not None:
            raise ValueError("Invalid ChartEx point index")
        values[index] = point.text or ""
    return values


def _chartex_dimensions(
    series: ET.Element, data: ET.Element, item: dict, labels: list, sheets: _Sheets,
) -> list[_Dimension]:
    title = "cx:tx/cx:txData/"
    dimensions = [_Dimension(
        "name", [item["name"]], [series.findtext(title + "cx:v", "", _NS)],
        _workbook_values(sheets, series.findtext(title + "cx:f", "", _NS)),
    )]
    hierarchy = bool(labels) and isinstance(labels[0], list)
    levels = labels if hierarchy or not labels else [labels]
    categories = data.findall("cx:strDim", _NS)
    numbers = data.findall("cx:numDim", _NS)
    dim_type = "size" if hierarchy else "val"
    if len(categories) != (1 if labels else 0) or len(numbers) != 1 or numbers[0].get("type") != dim_type:
        raise ValueError("ChartEx dimensions changed")
    numeric = numbers[0].findall("cx:lvl", _NS)
    if len(numeric) != 1:
        raise ValueError("Expected one numeric ChartEx level")
    if labels:
        # OOXML stores the innermost level first, Excel starts at the outermost.
        caches = categories[0].findall("cx:lvl", _NS)
        if categories[0].get("type") != "cat" or len(caches) != len(levels):
            raise ValueError("ChartEx category levels changed")
        columns = _category_columns(sheets, categories[0].findtext("cx:f", "", _NS), len(levels))
        for level, (expected, cache, cells) in enumerate(zip(levels, reversed(caches), columns)):
            field = f"categories[{level}]" if hierarchy else "categories"
            dimensions.append(_Dimension(field, expected, _level_values(cache, len(expected)), cells))
    dimensions.append(_Dimension(
        "values", item["values"], _level_values(numeric[0], len(item["values"])),
        _workbook_values(sheets, numbers[0].findtext("cx:f", "", _NS)), numeric=True,
    ))
    if "subtotals" in item:
        # Subtotal membership is chart metadata, without a worksheet column.
        dimensions.append(_Dimension(
            "subtotals", sorted(item["subtotals"]), sorted(cx._waterfall_subtotals(series)), None,
        ))
    return dimensions


def _value(value: object, numeric: bool) -> object:
    if not numeric:
        return value
    if value in ("", None):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return value
    return number if math.isfinite(number) else str(value)


def _matches(expected: object, actual: object, numeric: bool) -> bool:
    if numeric and isinstance(expected, float) and isinstance(actual, float):
        return math.isclose(expected, actual, rel_tol=1e-6, abs_tol=1e-6)
    return expected == actual


def _compare_series(
    dimensions: list[_Dimension], count: int, where: dict, summary: dict, errors: list[dict],
) -> None:
    """Count a point once, even when several coordinates or both copies differ."""
    failed = set()
    for dim in dimensions:
        field = dim.field
        category = field.startswith("categories")
        metadata = field in {"name", "subtotals"}
        reason = "series" if metadata else "category" if category else "value"
        length = len(dim.source)
        # One diagnostic for a trailing range is sufficient, even for a whole column.
        extra = max(len(dim.cache), len(dim.workbook or [])) > length
        for index in range(length + int(extra)):
            source = _value(dim.source[index], dim.numeric) if index < length else None
            cache = _value(dim.cache[index], dim.numeric) if index < len(dim.cache) else None
            cells = dim.workbook
            book = _value(cells[index], dim.numeric) if cells is not None and index < len(cells) else None
            cache_ok = index < len(dim.cache) and _matches(source, cache, dim.numeric)
            workbook_ok = cells is None or (index < len(cells) and _matches(source, book, dim.numeric))
            if index < length and cache_ok and workbook_ok:
                continue
            if not metadata and index < count:
                failed.add(index)
            errors.append(issue(
                f"source_chart_{reason}_mismatch",
                f"Restore {field} for {where['element_id']} on slide {where['slide']} at index {index}.",
                **where, field=field, index=index, source=source, chart_cache=cache, workbook=book,
            ))
    summary["data_points_checked"] += count
    summary["data_points_matched"] += count - len(failed)


def _classic_series(root: ET.Element, entry: dict) -> list[ET.Element]:
    """Resolve combo plots by series ID independently of their stacking order."""
    pairs = []
    for plot in _chart_types_with_series(root):
        kind = plot.tag.rsplit("}", 1)[-1].removesuffix("Chart")
        if kind == "bar":
            direction = plot.find("c:barDir", NS)
            if direction is not None and direction.get("val") == "col":
                kind = "column"
        elif kind == "ofPie":
            kind = "of_pie"
        pairs.extend((kind, node) for node in plot.findall("c:ser", NS))
    items = entry["series"]
    if entry["chart_type"] == "combo" and not entry.get("preserved") and len(pairs) == len(items):
        by_index = {}
        for kind, node in pairs:
            index = node.find("c:idx", NS)
            if index is None:
                raise ValueError("Missing combination series index")
            by_index[int(index.get("val", "-1"))] = (kind, node)
        indices = [item.get("series_index", i) for i, item in enumerate(items)]
        if sorted(by_index) != sorted(indices):
            raise ValueError("Combination series indices changed")
        pairs = [by_index[index] for index in indices]
    if len(pairs) == len(items):
        for (kind, _), item in zip(pairs, items):
            if kind != item.get("plot_type", entry["chart_type"]):
                raise ValueError(f"Unexpected {kind} plot")
    return [node for _, node in pairs]


def _check_chart(
    root: ET.Element, sheets: _Sheets, entry: dict, where: dict, summary: dict, errors: list[dict],
) -> None:
    extended = entry["chart_family"] == "chartex"
    expected = entry["series"]
    if extended:
        nodes = root.findall("cx:chart/cx:plotArea/cx:plotAreaRegion/cx:series", _NS)
        kind = cx._chart_type(nodes)
        chart_data = root.find("cx:chartData", _NS)
        if chart_data is None:
            raise ValueError("Missing ChartEx data")
        data = cx._data_parts(chart_data)
        nodes = [node for node in nodes if node.find("cx:dataId", _NS) is not None]
        if kind != entry["chart_type"] or sorted(cx._series_data_id(node) for node in nodes) != sorted(data):
            raise ValueError("ChartEx layout or data IDs changed")
    else:
        nodes = _classic_series(root, entry)
    if len(nodes) != len(expected):
        errors.append(issue(
            "source_chart_series_mismatch", "Restore all source chart series.", **where,
            field="series_count", source=len(expected), chart_cache=len(nodes), workbook=None,
        ))
        return
    for position, (node, item) in enumerate(zip(nodes, expected)):
        labels = item.get("categories", entry.get("categories", []))
        if extended:
            dimensions = _chartex_dimensions(node, data[cx._series_data_id(node)], item, labels, sheets)
        else:
            dimensions = _classic_dimensions(node, item, labels, sheets, entry.get("preserved", False), position)
        count = len(item["y_values"] if "y_values" in item else item["values"])
        _compare_series(dimensions, count, dict(where, series=item["name"], series_index=position), summary, errors)


def _merge_grid(entry: dict) -> dict[tuple[int, int], tuple[int, int, bool, bool]]:
    """Expand one-based anchor rectangles into expected attributes on every tile."""
    grid = {}
    for merge in entry["merges"]:
        top, left = merge["row"], merge["col"]
        height, width = merge["row_span"], merge["col_span"]
        if not (1 <= top <= top + height - 1 <= entry["row_count"]
                and 1 <= left <= left + width - 1 <= entry["col_count"]):
            raise ValueError("Source merge outside table")
        for row in range(top, top + height):
            for col in range(left, left + width):
                if (row, col) in grid:
                    raise ValueError("Overlapping source merges")
                grid[row, col] = (
                    width if col == left else 1, height if row == top else 1, col > left, row > top,
                )
    return grid


def _check_table(table: ET.Element, entry: dict, where: dict, summary: dict, errors: list[dict]) -> None:
    rows = [row.findall("a:tc", NS) for row in table.findall("a:tr", NS)]
    cols = len(table.findall("a:tblGrid/a:gridCol", NS))
    height, width = entry["row_count"], entry["col_count"]
    if height != len(entry["rows"]) or not height or not width or any(len(r) != width for r in entry["rows"]):
        raise ValueError("Inconsistent source table dimensions")
    if len(rows) != height or cols != width or any(len(row) != width for row in rows):
        errors.append(issue(
            "source_table_dimensions_mismatch", "Restore the source table grid.", **where,
            expected=[height, width], actual=[len(rows), cols], row_widths=[len(row) for row in rows],
        ))
    grid = _merge_grid(entry)
    keys = ("gridSpan", "rowSpan", "hMerge", "vMerge")
    for row, (expected_row, cells) in enumerate(zip(entry["rows"], rows), 1):
        for col, (expected, cell) in enumerate(zip(expected_row, cells), 1):
            topology = grid.get((row, col), (1, 1, False, False))
            try:
                actual = (
                    int(cell.get("gridSpan", "1")), int(cell.get("rowSpan", "1")),
                    parse_ooxml_boolean(cell.get("hMerge"), default=False, context="hMerge"),
                    parse_ooxml_boolean(cell.get("vMerge"), default=False, context="vMerge"),
                )
            except (RuntimeError, ValueError):
                actual = tuple(cell.get(key) for key in keys)
            if topology != actual:
                errors.append(issue(
                    "source_table_merge_mismatch", "Restore the merged cell boundaries.", **where,
                    row=row, col=col, expected=dict(zip(keys, topology)), actual=dict(zip(keys, actual)),
                ))
            if topology[2] or topology[3]:
                continue
            summary["table_cells_checked"] += 1
            text = _normalized_fallback_text(" ".join(_paragraph_texts(cell)))
            if text == _normalized_fallback_text(expected):
                summary["table_cells_matched"] += 1
            else:
                errors.append(issue(
                    "source_table_cell_mismatch", f"Restore the text at R{row}C{col} on slide {where['slide']}.",
                    **where, row=row, col=col, expected=expected, actual=text,
                ))


def _slide_frames(archive: zipfile.ZipFile, wanted: set[int]) -> dict:
    """Index actual graphic frames, including frames nested under companion groups."""
    frames = {}
    for slide in _parse_slide_refs(archive):
        if slide.index not in wanted:
            continue
        try:
            root = _read_xml(archive, slide.part_name)
            rels = _parse_rels(archive, slide.rels_name)
        except (ET.ParseError, RuntimeError):
            continue
        for frame in root.findall("p:cSld/p:spTree//p:graphicFrame", NS):
            identity = frame.find("p:nvGraphicFramePr/p:cNvPr", NS)
            data = frame.find("a:graphic/a:graphicData", NS)
            if identity is not None and data is not None:
                frames[slide.index, identity.get("id")] = (data, rels)
    return frames


def _linked_chart(data: ET.Element, rels: dict, entry: dict, charts: ChartInputs) -> str | None:
    """Require the frame relationship to reach the expected chart part and family."""
    prefix, rel_type = {
        "classic": ("c", CHART_REL_TYPE), "chartex": ("cx", CHARTEX_REL_TYPE),
    }[entry["chart_family"]]
    ref = data.find(f"{prefix}:chart", _NS)
    if ref is None:
        return None
    rel = rels.get(ref.get(f"{{{NS['r']}}}id"), {})
    part = rel.get("target")
    if rel.get("type") != rel_type or rel.get("external") or part not in charts:
        return None
    if entry.get("chart_part", part) != part or charts[part][0].tag != f"{{{_NS[prefix]}}}chartSpace":
        return None
    return part


def _check_object(
    entry: dict, frames: dict, charts: ChartInputs, summary: dict, errors: list[dict],
) -> None:
    kind, slide, shape = entry["kind"], entry["slide_index"], entry["shape_id"]
    where = dict(slide=slide, element_id=entry["element_id"], kind=kind, shape_id=shape)
    data, rels = frames.get((slide, str(shape)), (None, {}))
    if kind == "table" and data is not None:
        table = data.find("a:tbl", NS)
        if table is not None:
            _check_table(table, entry, where, summary, errors)
            return
    elif kind == "chart" and data is not None:
        part = _linked_chart(data, rels, entry, charts)
        where["chart_part"] = entry.get("chart_part", part)
        if part is not None:
            root, sheets = charts[part]
            try:
                _check_chart(root, sheets, entry, where, summary, errors)
            except (cx.UnsupportedChartEx, ValueError) as exc:
                errors.append(issue(
                    "source_chart_series_mismatch", f"Restore the source chart series ({exc}).", **where,
                ))
            return
    errors.append(issue(
        "source_native_object_missing", f"Restore {kind} {entry['element_id']} on slide {slide}.", **where,
    ))


def reconcile_source_expectations(
    archive: zipfile.ZipFile, source_report: str | Path, *, charts: ChartInputs, errors: list[dict],
) -> dict:
    """Audit only native frames claimed by the export report, in presentation order."""
    summary = source_summary()
    start = len(errors)
    try:
        report = json.loads(Path(source_report).expanduser().read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise ValueError("Expected an export report object")
        entries = report.get("native_expectations")
        if "native_expectations" not in report and report.get("schema") == "ppt-master.pptx-postflight-report.v1":
            return summary  # An earlier exporter did not capture source data.
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            raise ValueError("native_expectations must be a list of objects")
        if not entries:
            return summary
        frames = _slide_frames(archive, {entry["slide_index"] for entry in entries})
        for entry in entries:
            key = {"chart": "charts", "table": "tables"}[entry["kind"]]
            summary[key + "_expected"] += 1
            before = len(errors)
            _check_object(entry, frames, charts, summary, errors)
            if len(errors) == before:
                summary[key + "_matched"] += 1
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError) as exc:
        errors.append(issue("source_report_invalid", f"Provide a valid export report ({exc})."))
    except (ET.ParseError, RuntimeError) as exc:
        errors.append(issue("source_native_object_missing", f"Restore the slide roster ({exc})."))
    summary["mismatches"] = len(errors) - start
    summary["status"] = "failed" if summary["mismatches"] else "passed"
    return summary
