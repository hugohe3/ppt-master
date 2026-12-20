#!/usr/bin/env python3
"""
PPT Master - Data Visual Input Contract

Describe and validate the shared object, theme and chart data.

Usage:
    Import parse or describe from visualization_layout.spec.

Examples:
    python3 scripts/data_visual_svg.py describe chart

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from compact_svg_coordinates import format_coordinate as fmt
from fragment_batch import FRAME_FIELDS, frame_values
from svg_to_pptx.canvas_contract import PPTX_SLIDE_EMU_MAX
from svg_to_pptx.drawingml.utils import EMU_PER_PX

BARS = ("column_chart", "horizontal_bar_chart", "grouped_bar_chart", "stacked_bar_chart")
AREAS = ("area_chart", "stacked_area_chart")
ROUND = ("pie_chart", "donut_chart")
DUAL = "dual_axis_line_chart"
XY = "scatter_chart"
CHARTS = (*BARS, "line_chart", *AREAS, DUAL, *ROUND, XY)
TABLES = ("record_table", "comparison_matrix", "hierarchical_table")
THEME = {
    "bg": "#FFFFFF", "surface": "#F1F5F8", "text": "#132D42", "secondary_text": "#506578",
    "accent": "#006F75", "font_family": "Arial, Microsoft YaHei, sans-serif",
    "palette": ["#006F75", "#DD683B", "#35669B", "#E6AC46", "#7559A5", "#69AEA0"],
}
_COLOR = {"type": "string", "pattern": "^#[0-9A-F]{6}$"}
_STRING = {"type": "string", "pattern": r"^\S(?:.*\S)?$"}
_NUMBER = {"type": "number"}
_BOOL = {"type": "boolean"}
_MAX_SIDE = PPTX_SLIDE_EMU_MAX // EMU_PER_PX


class LayoutError(ValueError):
    """Give the caller a concrete frame to retry."""

    def __init__(self, message: str, width: float, height: float):
        super().__init__(message)
        self.min_required = {"width": math.ceil(width), "height": math.ceil(height)}


@dataclass
class Visual:
    key: str
    kind: str
    data: dict
    group: ET.Element
    theme: dict
    size: float
    x: float
    y: float
    width: float
    height: float
    available_width: float
    available_height: float


def _array(items, count=1):
    return {"type": "array", "items": items, "minItems": count}


def _object(fields, required=()):
    return {"type": "object", "properties": fields, "additionalProperties": False,
            "required": list(required)}


def _common():
    origin = {**_NUMBER, "minimum": 0, "maximum": _MAX_SIDE}
    extent = {**_NUMBER, "exclusiveMinimum": 0, "maximum": _MAX_SIDE}
    frame = {"x": origin, "y": origin, "width": extent, "height": extent}
    theme = dict.fromkeys(THEME, _COLOR)
    theme.update(palette=_array(_COLOR), font_family=_STRING)
    return {
        "key": {"type": "string", "pattern": "^[a-z][a-z0-9]*(-[a-z0-9]+)*$"},
        "frame": _object(frame, frame),
        "native": {**_BOOL, "default": True}, "theme": _object(theme),
        "font_size": {"type": "number", "minimum": 8, "default": 16},
    }


def _chart_fields(kind):
    fields = {}
    if kind == XY:
        points = {"name": _STRING, "x": _array(_NUMBER), "y": _array(_NUMBER),
                  "labels": _array(_STRING)}
        series = _array(_object(points, ("name", "x", "y")))
        fields.update(x_title=_STRING, x_unit=_STRING, reference_x=_NUMBER, reference_y=_NUMBER)
    else:
        fields["categories"] = _array(_STRING, 2 if kind in AREAS else 1)
        nullable = kind == "line_chart"
        measure = {"type": ["number", "null"]} if nullable else _NUMBER
        if kind in ROUND:
            measure = {**measure, "exclusiveMinimum": 0}
        values = {"name": _STRING, "values": _array(measure)}
        minimum = 2 if kind in (*BARS[2:], DUAL, "stacked_area_chart") else 1
        series = _array(_object(values, values), minimum)
        if kind in (*BARS[:2], *ROUND, DUAL):
            series["maxItems"] = minimum
    fields["series"] = series
    if kind not in ROUND:
        fields.update(value_title=_STRING, unit=_STRING)
    if kind in BARS[2:]:
        fields["orientation"] = {"enum": ["vertical", "horizontal"]}
    if kind in BARS[:3] or kind == "line_chart":
        fields["labels"] = {"enum": ["all", "none", "end"] if kind == "line_chart" else ["all", "none"]}
    if kind == "stacked_bar_chart":
        fields["show_totals"] = _BOOL
        fields["segment_labels"] = {**_BOOL, "default": False}
    if kind == DUAL:
        fields.update(primary_type={"enum": ["column", "line"]},
                      secondary_title=_STRING, secondary_unit=_STRING)
    if kind == "donut_chart":
        fields.update(center=_STRING, center_title=_STRING,
                      hole_size={"type": "integer", "minimum": 10, "maximum": 90})
    return fields


def _specific(kind):
    required = ["type"]
    if kind in TABLES:
        from .tables import schema
        fields = schema()
        required.extend(("headers", "rows"))
    else:
        fields = _chart_fields(kind)
        required.append("series")
        if kind != XY:
            required.append("categories")
    return {"type": {"const": kind}, **fields}, required


def describe(scope: str | None = None) -> dict:
    """Return a closed schema, factoring common fields out of family views."""
    common = _common()
    if scope in CHARTS + TABLES:
        fields, required = _specific(scope)
        return _object({**common, **fields}, ["key", "frame", *required])
    kinds = {"chart": CHARTS, "table": TABLES, None: CHARTS + TABLES}[scope]
    options = []
    for kind in kinds:
        fields, required = _specific(kind)
        options.append({"properties": fields, "required": required})
    return {"type": "object", "properties": common, "required": ["key", "frame"],
            "oneOf": options, "unevaluatedProperties": False}


def _example(kind, fields):
    example = dict(type=kind, key=kind.replace("_", "-"), frame=dict(x=0, y=0, width=640, height=360))
    if kind in TABLES:
        return dict(example, headers=["Region", "Sales"], rows=[["West", 10]])
    if kind == XY:
        return dict(example, series=[dict(name="A", x=[1, 2], y=[3, 5])])
    series = [dict(name="A", values=[10, 20]), dict(name="B", values=[5, 8])]
    return dict(example, categories=["Q1", "Q2"], series=series[:fields["series"]["minItems"]])


def describe_compact(kinds: list[str]) -> dict:
    """Factor identical field rules across the requested concrete types."""
    schemas = {kind: describe(kind) for kind in kinds}
    first = schemas[kinds[0]]
    candidates = first["properties"] if len(schemas) > 1 else _common()
    shared = {key: rule for key, rule in candidates.items()
              if key != "type" and all(s["properties"].get(key) == rule for s in schemas.values())}
    types = {}
    for kind, schema in schemas.items():
        fields = schema["properties"]
        types[kind] = {
            "fields": {k: rule for k, rule in fields.items() if k not in shared and k != "type"},
            "required": [k for k in schema["required"] if k not in shared],
            "example": _example(kind, fields),
        }
    return {"shared": {"fields": shared, "required": [k for k in first["required"] if k in shared]},
            "types": types}


def _validate(value, rule, path):
    """Check the small field vocabulary used by the common and chart schemas."""
    if "enum" in rule:
        if value not in rule["enum"]:
            raise ValueError(f"{path} must be one of {rule['enum']}")
        return
    if "const" in rule:
        if value != rule["const"]:
            raise ValueError(f"Expected {path}={rule['const']}")
        return
    kind = rule["type"]
    if isinstance(kind, list):
        if value is None and "null" in kind:
            return
        kind = "string" if "string" in kind and isinstance(value, str) else "number"
    if kind == "object":
        if not isinstance(value, dict):
            raise ValueError(f"{path} must be an object")
        fields = rule["properties"]
        if set(value) - fields.keys() or set(rule["required"]) - value.keys():
            raise ValueError(f"{path}: missing {sorted(set(rule['required']) - value.keys())}, "
                             f"unknown {sorted(set(value) - fields.keys())}")
        for name, item in value.items():
            _validate(item, fields[name], f"{path}.{name}")
    elif kind == "array":
        minimum = rule.get("minItems", 0)
        if not isinstance(value, list) or not minimum <= len(value) <= rule.get("maxItems", math.inf):
            raise ValueError(f"{path}: expected array of length {minimum}..{rule.get('maxItems', 'n')}")
        for index, item in enumerate(value):
            _validate(item, rule["items"], f"{path}[{index}]")
    elif kind == "string":
        if path in ("input.unit", "input.x_unit", "input.secondary_unit") and isinstance(value, str):
            if value != value.strip():
                raise ValueError(f'{path}: omit leading/trailing spaces. Use a literal suffix like "km", "t" or "%".')
        if not isinstance(value, str) or ("pattern" in rule and not re.fullmatch(rule["pattern"], value)):
            raise ValueError(f"{path} must be a string matching {rule.get('pattern', 'text')}")
        if value and rule.get("pattern") in (None, _STRING["pattern"]):
            from text_measure import measure_text

            if not value.strip() or any(measure_text(line.strip(), size=16) <= 0 for line in value.split("\n") if line):
                raise ValueError(f"{path} needs visible text with measurable width")
    elif kind == "boolean":
        if type(value) is not bool:
            raise ValueError(f"{path} must be boolean")
    elif type(value) is int and abs(value) > 2**53:
        raise ValueError(f"{path}: integer exceeds safe Excel precision. Adjust the units or scale")
    elif (type(value) not in (int, float) or not math.isfinite(value)
          or (kind == "integer" and type(value) is not int)
          or not rule.get("minimum", -math.inf) <= value <= rule.get("maximum", math.inf)
          or value <= rule.get("exclusiveMinimum", -math.inf)):
        raise ValueError(f"{path}: expected finite {kind} within {rule}")


def _validate_series(data):
    for series in data["series"]:
        if data["type"] == XY:
            if len(series["x"]) != len(series["y"]) or len(series.get("labels", series["x"])) != len(series["x"]):
                raise ValueError("Each scatter series needs matching x, y and optional labels")
        elif len(series["values"]) != len(data["categories"]) or all(n is None for n in series["values"]):
            raise ValueError("Match values to categories and provide at least one number per series")


def parse(data: dict, *, canvas: tuple[float, float] | None = None) -> Visual:
    """Validate before measuring and isolate each group from page typography."""
    if not isinstance(data, dict) or data.get("type") not in CHARTS + TABLES:
        raise ValueError("Expected a supported type. Run data_visual_svg.py describe")
    kind = data["type"]
    rule = describe(kind)
    if isinstance(data.get("frame"), list):
        coordinates = frame_values(data["frame"])
        data = dict(data, frame=dict(zip(FRAME_FIELDS, coordinates)))
    _validate(data, rule, "input")
    if kind in CHARTS:
        _validate_series(data)
    frame, key = data["frame"], data["key"]
    width, height = canvas or (_MAX_SIDE, _MAX_SIDE)
    width, height = min(width, _MAX_SIDE), min(height, _MAX_SIDE)
    if frame["x"] + frame["width"] > width or frame["y"] + frame["height"] > height:
        raise ValueError(f"{key}: move or resize the frame inside the {width} × {height} page")
    size = data.get("font_size", 16)
    theme = {**THEME, **data.get("theme", {})}
    if "palette" not in data.get("theme", {}):
        theme["palette"] = [theme["accent"], *THEME["palette"][1:]]
    group = ET.Element("g", {
        "id": key, "data-pptx-bounds": " ".join(fmt(frame[k]) for k in FRAME_FIELDS),
        "font-family": theme["font_family"], "font-size": fmt(size), "fill": theme["text"],
        "text-anchor": "start", "font-weight": "normal", "font-style": "normal",
        "letter-spacing": "0", "stroke": "none", "stroke-width": "1",
        "fill-opacity": "1", "stroke-opacity": "1",
    })
    return Visual(key, kind, data, group, theme, size, **frame,
                  available_width=width - frame["x"], available_height=height - frame["y"])
