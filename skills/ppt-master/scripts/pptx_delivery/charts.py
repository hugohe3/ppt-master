#!/usr/bin/env python3
"""
PPT Master - Chart Delivery Checks

Check classic chart markup and compare cached series data against the
embedded Excel workbook. See scripts/docs/svg-pipeline.md.

Usage:
    Import check_charts from the delivery checker.

Examples:
    check_charts(archive, part, root, relationships, errors)

Dependencies:
    Standard library and repository OOXML helpers.
"""

from __future__ import annotations

import math
import re
import zipfile
import zlib
from collections.abc import Mapping
from xml.etree import ElementTree as ET

from pptx_ooxml.chart_read import chart_range_cells
from pptx_ooxml.ooxml import NS
from pptx_transitions import MAX_OOXML_UNSIGNED_INT

from . import issue
from .workbook import read_workbook


_C = f"{{{NS['c']}}}"
_CX = "{http://schemas.microsoft.com/office/drawing/2014/chartex}"
_CHART_SPACE = (
    "date1904", "lang", "roundedCorners", "style", "clrMapOvr", "pivotSource",
    "protection", "chart", "spPr", "txPr", "externalData", "printSettings",
    "userShapes", "extLst",
)


def _unsigned(value: str) -> int | None:
    value = value.strip()
    if not re.fullmatch(r"\+?[0-9]+", value):
        return None
    digits = value.lstrip("+0") or "0"
    if len(digits) > 10:
        return None
    number = int(digits)
    return number if number <= MAX_OOXML_UNSIGNED_INT else None


def _check_markup(root: ET.Element, part: str, errors: list[dict[str, object]]) -> None:
    children = [node.tag[len(_C):] for node in root if node.tag.startswith(_C)]
    if "chart" not in children or children != [tag for tag in _CHART_SPACE if tag in children]:
        errors.append(issue(
            "chart_space_order", "Restore the c:chartSpace child sequence with one c:chart.",
            part=part, children=children,
        ))
    for parent in root.iter():
        if parent.tag in {_C + "axId", _C + "crossAx"}:
            value = parent.get("val", "")
            if _unsigned(value) is None:
                tag = parent.tag[len(_C):]
                errors.append(issue(
                    "chart_invalid_axis_id", f"Use an unsigned 32-bit integer for c:{tag}/@val.",
                    part=part, element=tag, value=value,
                ))
        if parent.tag.startswith(_C) and parent.find("a:spPr", NS) is not None:
            tag = parent.tag[len(_C):]
            errors.append(issue(
                "chart_invalid_sppr_namespace", f"Replace a:spPr under c:{tag} with c:spPr.",
                part=part, parent=tag,
            ))


def _matches(value: str, cached: str, numeric: bool) -> bool:
    if not numeric or not value or not cached:
        return value == cached
    try:
        a, b = float(value), float(cached)
    except ValueError:
        return False
    return math.isfinite(a) and math.isfinite(b) and math.isclose(a, b, rel_tol=0, abs_tol=1e-6)


def _check_reference(
    ref: ET.Element,
    sheets: dict[str, dict[str, str]],
    part: str,
    workbook: str,
    errors: list[dict[str, object]],
) -> None:
    formula = ref.findtext("c:f", "", NS).strip()
    location = {"part": part, "workbook": workbook, "formula": formula}
    name, sep, address = formula.removeprefix("=").rpartition("!")
    try:
        sheet, addresses = chart_range_cells(name + sep + address.upper())
        cells = sheets[sheet.casefold()]
    except (KeyError, RuntimeError, ValueError):
        errors.append(issue(
            "chart_invalid_range", "Reference an existing worksheet and a single A1 row or column.",
            **location,
        ))
        return

    numeric = ref.tag == _C + "numRef"
    cache = ref.find("c:numCache" if numeric else "c:strCache", NS)
    if cache is None:
        errors.append(issue("chart_cache_length", "Refresh the missing chart cache.", **location))
        return
    count = cache.find("c:ptCount", NS)
    if count is not None and _unsigned(count.get("val", "")) != len(addresses):
        errors.append(issue(
            "chart_cache_length", "Set c:ptCount to the size of the workbook range.",
            expected=len(addresses), actual=count.get("val"), **location,
        ))
        return

    # A blank source cell may have no c:pt. Keep indices rather than shifting later data.
    points = {}
    for point in cache.iterfind("c:pt", NS):
        index = _unsigned(point.get("idx", ""))
        if index is None or index >= len(addresses) or index in points:
            errors.append(issue(
                "chart_cache_index", "Use unique c:pt indices within the workbook range.",
                index=point.get("idx"), **location,
            ))
            return
        points[index] = point.findtext("c:v", "", NS)
    for index, address in enumerate(addresses):
        value, cached = cells.get(address, ""), points.get(index, "")
        if not _matches(value, cached, numeric):
            errors.append(issue(
                "chart_cache_mismatch", f"Refresh the chart cache from {sheet}!{address}.",
                cell=address, expected=value, actual=cached, **location,
            ))


def check_charts(
    archive: zipfile.ZipFile,
    part: str,
    root: ET.Element,
    relationships: Mapping[str, str],
    errors: list[dict[str, object]],
) -> dict[str, dict[str, str]] | None:
    """Validate one chart and return its worksheet cells for optional source checks."""
    if root.tag == _C + "chartSpace":
        _check_markup(root, part, errors)
        external = root.find("c:externalData", NS)
    elif root.tag == _CX + "chartSpace":
        # ChartEx has its own structure and no classic c:strRef / c:numRef caches.
        external = root.find(f"{_CX}chartData/{_CX}externalData")
    else:
        errors.append(issue(
            "chart_invalid_root", "Restore the chartSpace root and its namespace.", part=part,
        ))
        return
    if external is None:
        if relationships and any(node.tag in {_C + "strRef", _C + "numRef"} for node in root.iter()):
            errors.append(issue(
                "chart_invalid_external_data", "Link the chart references to the embedded workbook.",
                part=part,
            ))
        return
    rid = external.get(f"{{{NS['r']}}}id", "")
    workbook = relationships.get(rid)
    if not rid or not workbook or not workbook.lower().endswith(".xlsx"):
        errors.append(issue(
            "chart_invalid_external_data", "Point externalData at an embedded XLSX package.",
            part=part, relationship_id=rid, workbook=workbook,
        ))
        return
    try:
        sheets = read_workbook(archive.read(workbook))
    except (ET.ParseError, EOFError, LookupError, OSError, RuntimeError, ValueError,
            zipfile.BadZipFile, zlib.error) as exc:
        errors.append(issue(
            "chart_invalid_workbook", f"Repair the unreadable embedded workbook ({exc}).",
            part=part, workbook=workbook,
        ))
        return
    for ref in root.iter():
        if ref.tag in {_C + "strRef", _C + "numRef"}:
            _check_reference(ref, sheets, part, workbook, errors)
    return sheets
