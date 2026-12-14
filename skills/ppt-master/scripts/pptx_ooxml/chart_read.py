"""Read native PowerPoint chart display caches for PPTX intake.

This module reads the data currently visible in a chart XML part while keeping
workbook parsing out of the slide-library analyzer.
"""

from __future__ import annotations

from typing import Any
from xml.etree import ElementTree as ET

from .ooxml import NS, _paragraph_texts


# A chart dimension can reference a full Excel column. Reject larger sparse
# declarations before expanding them into a JSON-compatible list.
_MAX_CACHE_POINTS = 1_048_576


def empty_chart_data() -> dict[str, Any]:
    return {
        "chart_type": None,
        "category_count": 0,
        "series_count": 0,
        "categories": [],
        "series": [],
        "title": "",
        "axis_titles": [],
    }


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _chart_types_with_series(chart_root: ET.Element) -> list[ET.Element]:
    plot_area = chart_root.find(".//c:plotArea", NS)
    if plot_area is None:
        return []
    chart_types: list[ET.Element] = []
    for child in list(plot_area):
        if _local_name(child.tag).endswith("Chart") and child.findall("c:ser", NS):
            chart_types.append(child)
    return chart_types


def _coerce_number(value: str) -> int | float | str:
    try:
        number = float(value)
    except ValueError:
        return value
    if number.is_integer():
        return int(number)
    return number


def _cache_values(parent: ET.Element | None, *, numeric: bool = False) -> list[Any]:
    if parent is None:
        return []
    multi = parent.find(".//c:multiLvlStrCache", NS)
    if multi is not None and not numeric:
        levels = multi.findall("c:lvl", NS)
        parsed_levels: list[dict[int, str]] = []
        max_idx = -1
        try:
            for lvl in levels:
                lvl_points: dict[int, str] = {}
                for order, point in enumerate(lvl.findall("c:pt", NS)):
                    index = int(point.get("idx", order))
                    if index < 0 or index in lvl_points:
                        return []
                    lvl_points[index] = point.findtext("c:v", default="", namespaces=NS)
                    if index > max_idx:
                        max_idx = index
                parsed_levels.append(lvl_points)
            minimum = max_idx + 1
            declared = multi.find("c:ptCount", NS)
            count = int(declared.get("val", "")) if declared is not None else minimum
        except ValueError:
            return []
        if not minimum <= count <= _MAX_CACHE_POINTS:
            return []
        result: list[Any] = []
        last_outer: list[str] = [""] * len(parsed_levels)
        for index in range(count):
            parts: list[str] = []
            for lvl_pos in range(len(parsed_levels) - 1, -1, -1):
                val = parsed_levels[lvl_pos].get(index)
                if val is not None:
                    last_outer[lvl_pos] = val
                elif lvl_pos > 0:
                    val = last_outer[lvl_pos]
                if val:
                    parts.append(val)
            result.append(" ".join(parts) if parts else None)
        return result
    for tag in ("strCache", "numCache", "strLit", "numLit"):
        cache = parent.find(f".//c:{tag}", NS)
        if cache is not None:
            break
    else:
        return []
    points: dict[int, Any] = {}
    try:
        for order, point in enumerate(cache.findall("c:pt", NS)):
            index = int(point.get("idx", order))
            if index < 0 or index in points:
                return []
            value = point.findtext("c:v", default="", namespaces=NS)
            points[index] = _coerce_number(value) if numeric else value
        minimum = max(points, default=-1) + 1
        declared = cache.find("c:ptCount", NS)
        count = int(declared.get("val", "")) if declared is not None else minimum
    except ValueError:
        return []
    if not minimum <= count <= _MAX_CACHE_POINTS:
        return []
    return [points.get(index) for index in range(count)]


def _series_name(series: ET.Element, fallback: str) -> str:
    tx = series.find("c:tx", NS)
    if tx is None:
        return fallback
    values = _cache_values(tx)
    if values and values[0] is not None:
        return str(values[0])
    direct = tx.findtext("c:v", default="", namespaces=NS)
    return direct or fallback


def _title_text(title_node: ET.Element | None) -> str:
    if title_node is None:
        return ""
    rich = title_node.find("c:rich", NS)
    if rich is not None:
        return "\n".join(_paragraph_texts(rich))
    return "\n".join(str(value) for value in _cache_values(title_node) if value is not None)


def read_chart_data(chart_root: ET.Element) -> dict[str, Any]:
    """Return the visible chart and axis titles, type, categories, and series data."""
    title = _title_text(chart_root.find("c:chart/c:title/c:tx", NS))
    axis_titles = []
    for axis in chart_root.findall("c:chart/c:plotArea/*", NS):
        if _local_name(axis.tag) not in {"catAx", "valAx", "dateAx", "serAx"}:
            continue
        deleted = axis.find("c:delete", NS)
        if deleted is not None and deleted.get("val", "1") in {"1", "true"}:
            continue
        if axis_title := _title_text(axis.find("c:title/c:tx", NS)):
            axis_titles.append(axis_title)
    chart_types = _chart_types_with_series(chart_root)
    if not chart_types:
        return {**empty_chart_data(), "title": title, "axis_titles": axis_titles}

    categories: list[Any] = []
    series_payload: list[dict[str, Any]] = []
    plot_types: list[str] = []
    for chart_type in chart_types:
        plot_name = _local_name(chart_type.tag)
        plot_types.append(plot_name)
        for series in chart_type.findall("c:ser", NS):
            index = len(series_payload) + 1
            item = {
                "name": _series_name(series, f"系列{index}"),
                "values": _cache_values(series.find("c:val", NS), numeric=True),
                "chart_type": plot_name,
            }
            category_node = series.find("c:cat", NS)
            if category_node is not None:
                labels = _cache_values(category_node)
                if not categories:
                    categories = labels
                elif labels != categories:
                    item["categories"] = labels
            if plot_name in {"scatterChart", "bubbleChart"}:
                item["x"] = _cache_values(series.find("c:xVal", NS), numeric=True)
                item["y"] = _cache_values(series.find("c:yVal", NS), numeric=True)
            if plot_name == "bubbleChart":
                item["sizes"] = _cache_values(series.find("c:bubbleSize", NS), numeric=True)
            series_payload.append(item)

    return {
        "chart_type": plot_types[0] if len(set(plot_types)) == 1 else "comboChart",
        "plot_types": plot_types,
        "category_count": len(categories),
        "series_count": len(series_payload),
        "categories": categories,
        "series": series_payload,
        "title": title,
        "axis_titles": axis_titles,
    }
