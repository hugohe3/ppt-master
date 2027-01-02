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
from diagram_layout.colors import _luminance, contrast_text, readable
from fragment_batch import FRAME_FIELDS, frame_values
from svg_to_pptx.canvas_contract import PPTX_SLIDE_EMU_MAX
from svg_to_pptx.drawingml.utils import EMU_PER_PX

BARS = ("column_chart", "horizontal_bar_chart", "grouped_bar_chart", "stacked_bar_chart")
AREAS = ("area_chart", "stacked_area_chart")
ROUND = ("pie_chart", "donut_chart")
DUAL = "dual_axis_line_chart"
XY = "scatter_chart"
BUBBLE = "bubble_chart"
CHARTEX = ("waterfall_chart", "funnel_chart", "treemap_chart", "pareto_chart")
SVG_ONLY_CHARTS = ("bullet_chart", "dumbbell_chart", "heatmap_chart", "gantt_chart", "sankey_chart")
CHARTS = (*BARS, "line_chart", *AREAS, DUAL, *ROUND, XY, BUBBLE, "radar_chart", *CHARTEX, *SVG_ONLY_CHARTS)
TABLES = ("record_table", "comparison_matrix", "hierarchical_table")
THEME = {
    "bg": "#FFFFFF", "surface": "#F1F5F8", "text": "#132D42", "secondary_text": "#506578",
    "accent": "#006F75", "font_family": "Arial, Microsoft YaHei, sans-serif",
}
_COLOR = {"type": "string", "pattern": "^#[0-9A-F]{6}$"}
VISUAL_KEY_PATTERN = r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$"
_STRING = {"type": "string", "pattern": r"^\S(?:.*\S)?$"}
_NUMBER = {"type": "number"}
_POSITIVE = {**_NUMBER, "exclusiveMinimum": 0}
_NONNEGATIVE = {**_NUMBER, "minimum": 0}
_INDEX = {"type": "integer", "minimum": 0}
_ORIENTATION = {"enum": ["horizontal", "vertical"], "default": "horizontal"}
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


def native_enabled(data: dict) -> bool:
    """Apply the same native default to inline stubs, standalone fragments and receipts."""
    if not isinstance(data, dict):
        raise ValueError("Supply a JSON object")
    if data.get("type") in SVG_ONLY_CHARTS:
        if data.get("native") is True:
            raise ValueError(f"{data['type']} renders as editable DrawingML vector SVG only. "
                             "Omit native or set native=false.")
        return False
    return data.get("native", True)


def _array(items, count=1, maximum=None):
    rule = {"type": "array", "items": items, "minItems": count}
    if maximum is not None:
        rule["maxItems"] = maximum
    return rule


def _object(fields, required=()):
    return {"type": "object", "properties": fields, "additionalProperties": False,
            "required": list(required)}


def _common():
    origin = {**_NUMBER, "minimum": 0, "maximum": _MAX_SIDE}
    extent = {**_NUMBER, "exclusiveMinimum": 0, "maximum": _MAX_SIDE}
    frame = {"x": origin, "y": origin, "width": extent, "height": extent}
    theme = dict.fromkeys(THEME, _COLOR)
    theme.update(palette=_array(_COLOR), font_family=_STRING, grid=_COLOR, border=_COLOR)
    return {
        "key": {"type": "string", "pattern": VISUAL_KEY_PATTERN},
        "frame": _object(frame, frame),
        "native": {**_BOOL, "default": True}, "theme": _object(theme),
        "font_size": {"type": "number", "minimum": 8, "default": 16},
    }


def _vector_fields(kind):
    if kind == "bullet_chart":
        item = dict(label=_STRING, actual=_NONNEGATIVE, target=_NONNEGATIVE, ranges=_array(_POSITIVE, 3, 3))
        return dict(items=_array(_object(item, item), 1, 10), orientation=_ORIENTATION), ["items"]
    if kind == "heatmap_chart":
        fields = dict(rows=_array(_STRING), columns=_array(_STRING), values=_array(_array(_NUMBER)),
                      show_values={**_BOOL, "default": True}, low_color=_COLOR, high_color=_COLOR)
        return fields, ["rows", "columns", "values"]
    if kind == "gantt_chart":
        time = {"type": ["number", "string"], "pattern": r"^\d{4}-\d{2}-\d{2}$"}
        task = dict(name=_STRING, start=time, end=time, group=_STRING, milestone=_BOOL,
                    progress={**_NONNEGATIVE, "maximum": 1})
        return dict(tasks=_array(_object(task, ("name", "start", "end"))),
                    axis_labels=_array(_STRING, 2), today=time), ["tasks"]
    link = dict(source=_STRING, target=_STRING, value=_POSITIVE)
    node = dict(id=_STRING, label=_STRING, stage=_INDEX)
    return dict(links=_array(_object(link, link)), nodes=_array(_object(node, ("id",)))), ["links"]


def _chart_fields(kind):
    fields = {}
    if kind in (XY, BUBBLE):
        points = {"name": _STRING, "x": _array(_NUMBER), "y": _array(_NUMBER),
                  "labels": _array(_STRING)}
        required = ["name", "x", "y"]
        if kind == BUBBLE:
            points["size"] = _array(_POSITIVE)
            required.append("size")
        series = _array(_object(points, required))
        fields.update(x_title=_STRING, x_unit=_STRING, reference_x=_NUMBER, reference_y=_NUMBER)
    else:
        fields["categories"] = _array(_STRING, 2 if kind in AREAS else 1)
        measure = {"type": ["number", "null"]} if kind == "line_chart" else _NUMBER
        if kind in (*ROUND, "funnel_chart", "treemap_chart", "pareto_chart"):
            measure = _POSITIVE
        if kind == "radar_chart":
            measure = _NONNEGATIVE
            fields.update(categories=_array(_STRING, 3, 10),
                          style={"enum": ["standard", "markers", "filled"], "default": "standard"})
        if kind == "dumbbell_chart":
            fields.update(categories=_array(_STRING, 2, 12), orientation=_ORIENTATION)
        values = {"name": _STRING, "values": _array(measure)}
        required_series = ["name", "values"]
        if kind in (*BARS, "line_chart"):
            values["point_colors"] = _array({**_COLOR, "type": ["string", "null"]})
        minimum = 2 if kind in (*BARS[2:], DUAL, "stacked_area_chart", "dumbbell_chart") else 1
        series = _array(_object(values, required_series), minimum)
        if kind in (*BARS[:2], *ROUND, DUAL, *CHARTEX, "dumbbell_chart"):
            series["maxItems"] = minimum
        if kind == "radar_chart":
            series["maxItems"] = 3
    fields["series"] = series
    if kind in ROUND:
        fields["show_legend"] = {**_BOOL, "default": True}
    else:
        fields["unit"] = _STRING
        if kind in (*BARS, "line_chart", *AREAS, DUAL, XY, BUBBLE):
            fields["thousands"] = {**_BOOL, "default": False}
        if kind not in ("dumbbell_chart", "radar_chart"):
            fields["value_title"] = _STRING
    if kind == "waterfall_chart":
        fields["subtotals"] = {
            **_array(_INDEX, 0), "uniqueItems": True, "default": [0],
            "description": "Zero-based total bars. After the first bar, supply the running balance at each total. "
                           "theme.palette[0..2] maps to [positive, negative, total].",
        }
    if kind == "treemap_chart":
        fields["categories"]["description"] = "Leaf names in series order."
        fields["groups"] = {**_array(_STRING), "description": "One parent name per leaf, repeated for siblings."}
    if kind == "pareto_chart":
        fields["categories"]["uniqueItems"] = True
        fields["show_80"] = {**_BOOL, "default": False, "description": "Draw the 80% guide in SVG."}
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
    if kind in (*BARS, "line_chart", *AREAS, DUAL, XY, BUBBLE):
        axes = ["y"]
        if kind in (XY, BUBBLE):
            axes.append("x")
        elif kind == DUAL:
            axes.append("secondary_y")
        ref_line = dict(
            value=_NUMBER,
            axis={"enum": axes, "default": "y"},
            label=_STRING,
            color=_COLOR,
            dashed={**_BOOL, "default": True},
        )
        band = dict(
            start=_NUMBER,
            end=_NUMBER,
            axis={"enum": axes, "default": "y"},
            label=_STRING,
            color=_COLOR,
            opacity={"type": "number", "exclusiveMinimum": 0, "maximum": 0.5, "default": 0.12},
        )
        callout = dict(
            label=_STRING,
            value=_NUMBER,
            category={"type": ["string", "integer"]},
            x=_NUMBER,
            axis={"enum": ["primary", "secondary"] if kind == DUAL else ["primary"], "default": "primary"},
            color=_COLOR,
        )
        position = "x" if kind in (XY, BUBBLE) else "category"
        fields.update(
            reference_lines=_array(_object(ref_line, ("value",)), 1, 4),
            highlight_bands=_array(_object(band, ("start", "end")), 1, 3),
            callouts=_array(_object(callout, ("label", "value", position)), 1, 4),
        )
    return fields


def _specific(kind):
    required = ["type"]
    if kind in TABLES:
        from .tables import schema
        fields = schema()
        required.extend(("headers", "rows"))
    elif kind in SVG_ONLY_CHARTS and kind != "dumbbell_chart":
        fields, names = _vector_fields(kind)
        fields["unit"] = _STRING
        required.extend(names)
    else:
        fields = _chart_fields(kind)
        required.append("series")
        if kind not in (XY, BUBBLE):
            required.append("categories")
    if kind in SVG_ONLY_CHARTS:
        fields["native"] = {**_BOOL, "const": False, "default": False}
    return {"type": {"const": kind}, **fields}, required


def describe(scope: str | None = None) -> dict:
    """Return a closed schema, factoring common fields out of family views."""
    common = _common()
    if scope in CHARTS + TABLES:
        fields, required = _specific(scope)
        return _object({**common, **fields}, ["key", "frame", *required])
    kinds = {"chart": CHARTS, "table": TABLES, None: CHARTS + TABLES}[scope]
    native = common.pop("native")
    options = []
    for kind in kinds:
        fields, required = _specific(kind)
        fields.setdefault("native", native)
        options.append({"properties": fields, "required": required})
    return {"type": "object", "properties": common, "required": ["key", "frame"],
            "oneOf": options, "unevaluatedProperties": False}


def _example(kind, fields):
    example = dict(type=kind, key=kind.replace("_", "-"), frame=dict(x=0, y=0, width=640, height=360))
    if kind in TABLES:
        return dict(example, headers=["Region", "Sales"], rows=[["West", 10]])
    if kind == XY:
        return dict(example, series=[dict(name="A", x=[1, 2], y=[3, 5])])
    if kind == BUBBLE:
        return dict(example, series=[dict(name="A", x=[1, 2], y=[3, 5], size=[8, 20])])
    if kind == "bullet_chart":
        return dict(example, items=[dict(label="Sales", actual=65, target=75, ranges=[40, 60, 100])])
    if kind == "heatmap_chart":
        return dict(example, rows=["A", "B"], columns=["Q1", "Q2"], values=[[3, 5], [2, 9]])
    if kind == "gantt_chart":
        return dict(example, tasks=[dict(name="Plan", start=0, end=3, progress=0.5)])
    if kind == "sankey_chart":
        return dict(example, links=[dict(source="A", target="B", value=5), dict(source="A", target="C", value=3)])
    if kind == "radar_chart":
        return dict(example, categories=["Speed", "Range", "Load"], series=[dict(name="A", values=[5, 8, 6])])
    if kind == "waterfall_chart":
        return dict(example, categories=["Start", "Gain", "Loss", "End"], subtotals=[0, 3],
                    series=[dict(name="Sales", values=[10, 5, -2, 13])])
    if kind == "treemap_chart":
        return dict(example, categories=["A", "B", "C"], groups=["West", "West", "East"],
                    series=[dict(name="Sales", values=[10, 5, 8])])
    if kind in ("funnel_chart", "pareto_chart"):
        return dict(example, categories=["A", "B", "C"], series=[dict(name="Count", values=[50, 30, 20])])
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
        if value != rule["const"] or type(value) is not type(rule["const"]):
            raise ValueError(f"Expected {path}={rule['const']}")
        return
    kind = rule["type"]
    if isinstance(kind, list):
        if value is None and "null" in kind:
            return
        if isinstance(value, str) and "string" in kind:
            kind = "string"
        elif type(value) is int and "integer" in kind:
            kind = "integer"
        elif type(value) in (int, float) and "number" in kind:
            kind = "number"
        else:
            raise ValueError(f"{path} must be one of {kind}")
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
        if rule.get("uniqueItems") and len(set(value)) != len(value):
            raise ValueError(f"{path}: supply unique entries")
    elif kind == "string":
        if path in ("input.unit", "input.x_unit", "input.secondary_unit") and isinstance(value, str):
            if value != value.strip():
                raise ValueError(f'{path}: omit leading/trailing spaces. Use a literal suffix like "km", "t" or "%".')
        if isinstance(value, str) and rule.get("pattern") == _STRING["pattern"] and "\n" in value:
            raise ValueError(
                f"{path} must be a single-line string (newlines are not allowed; long labels wrap automatically)"
            )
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
    if "groups" in data and len(data["groups"]) != len(data["categories"]):
        raise ValueError("Match each treemap category to one group")
    if any(i >= len(data["categories"]) for i in data.get("subtotals", [])):
        raise ValueError("Use zero-based subtotals within categories")
    for series in data["series"]:
        if data["type"] in (XY, BUBBLE):
            if any(len(series[k]) != len(series["x"]) for k in ("y", "size", "labels") if k in series):
                raise ValueError(f"{data['type']}: match x, y, size and label array lengths")
        elif len(series["values"]) != len(data["categories"]) or all(n is None for n in series["values"]):
            raise ValueError("Match values to categories and provide at least one number per series")
        if "point_colors" in series and len(series["point_colors"]) != len(data["categories"]):
            raise ValueError("Match point_colors length to categories")
    for idx, band in enumerate(data.get("highlight_bands", [])):
        if band["start"] >= band["end"]:
            raise ValueError(f"highlight_bands[{idx}]: start must be less than end")
    if data["type"] in (XY, BUBBLE):
        return
    categories = data.get("categories", [])
    for idx, item in enumerate(data.get("callouts", [])):
        cat = item["category"]
        if isinstance(cat, int) and not isinstance(cat, bool):
            if not 0 <= cat < len(categories):
                raise ValueError(f"callouts[{idx}].category index {cat} out of range 0..{len(categories) - 1}")
        elif isinstance(cat, str):
            if cat not in categories:
                raise ValueError(f"callouts[{idx}].category {cat!r} not in categories")
        else:
            raise ValueError(f"callouts[{idx}].category must be a category string or 0-based integer index")


def parse(data: dict, *, canvas: tuple[float, float] | None = None) -> Visual:
    """Validate before measuring and isolate each group from page typography."""
    if not isinstance(data, dict) or data.get("type") not in CHARTS + TABLES:
        raise ValueError("Expected a supported type. Run data_visual_svg.py describe")
    kind = data["type"]
    native_enabled(data)
    rule = describe(kind)
    if isinstance(data.get("frame"), list):
        coordinates = frame_values(data["frame"])
        data = dict(data, frame=dict(zip(FRAME_FIELDS, coordinates)))
    _validate(data, rule, "input")
    if kind in CHARTS and "series" in data:
        _validate_series(data)
    frame, key = data["frame"], data["key"]
    width, height = canvas or (_MAX_SIDE, _MAX_SIDE)
    width, height = min(width, _MAX_SIDE), min(height, _MAX_SIDE)
    if frame["x"] + frame["width"] > width or frame["y"] + frame["height"] > height:
        raise ValueError(f"{key}: move or resize the frame inside the {width} × {height} page")
    size = data.get("font_size", 16)
    supplied = data.get("theme", {})
    theme = {**THEME, **supplied}
    if kind in CHARTS:
        bg = theme["bg"]
        if _luminance(bg) < 0.18:
            theme["text"] = supplied.get("text", contrast_text(bg))
            theme["surface"] = supplied.get("surface", bg)
        for role in ("text", "secondary_text"):
            if role not in supplied:
                theme[role] = readable(theme[role], bg)
    group = ET.Element("g", {
        "id": key, "data-pptx-bounds": " ".join(fmt(frame[k]) for k in FRAME_FIELDS),
        "font-family": theme["font_family"], "font-size": fmt(size), "fill": theme["text"],
        "text-anchor": "start", "font-weight": "normal", "font-style": "normal",
        "letter-spacing": "0", "stroke": "none", "stroke-width": "1",
        "fill-opacity": "1", "stroke-opacity": "1",
    })
    return Visual(key, kind, data, group, theme, size, **frame,
                  available_width=width - frame["x"], available_height=height - frame["y"])
