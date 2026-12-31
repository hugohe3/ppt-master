"""Native chart metadata normalization."""

from __future__ import annotations

import math
from typing import Any

from language_tags import LanguageTagError, normalize_language_tag

from .marker_common import (
    _chart_bool,
    _clean_hex,
    _compact_key,
    _first_present,
    _hex_or_none,
    _number,
    _powerpoint_emu,
    _powerpoint_line_width_emu,
)


def _chart_number(value: Any) -> int | float:
    if isinstance(value, bool):
        raise RuntimeError("Native PPTX chart values must be numeric")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError("Native PPTX chart value is not numeric") from exc
    if not math.isfinite(number):
        raise RuntimeError(f"Native PPTX chart value must be finite: {value}")
    return int(number) if number.is_integer() else number


def _chart_point_value(value: Any) -> int | float | None:
    """A series point: a finite number, or ``null`` for a gap in the series."""
    if value is None:
        return None
    return _chart_number(value)


def _chart_list(value: Any, field_name: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise RuntimeError(f"Native PPTX chart {field_name} must be a list")
    return value


_GRID_COLOR_KEYS = frozenset({"grid_color", "gridColor", "gridline_color", "gridlineColor"})
_WATERFALL_STYLE_KEYS = frozenset({"series_line_color"})

_CLASSIC_ONLY_STYLE_KEYS = frozenset({
    "axis_titles", "axisTitles",
    "category_axis_title", "categoryAxisTitle",
    *_GRID_COLOR_KEYS,
    "plot_area_fill", "plotAreaFill", "plot_background", "plotBackground",
    "secondary_value_axis_title", "secondaryValueAxisTitle",
    "value_axis_title", "valueAxisTitle",
    "x_axis_title", "xAxisTitle",
    "y_axis_title", "yAxisTitle",
})

_ALLOWED_CHART_STYLE_KEYS = _CLASSIC_ONLY_STYLE_KEYS | frozenset({
    "axis_color", "axisColor", "axis_line_color", "axisLineColor",
    "axis_font_size", "axisFontSize",
    "axis_title_font_size", "axisTitleFontSize",
    "background", "background_color", "backgroundColor",
    "caption_font_size", "captionFontSize",
    "chart_area_fill", "chartAreaFill", "chart_fill", "chartFill",
    "chart_font_size", "chartFontSize",
    "colors", "fill",
    "font_color", "fontColor", "font_face", "fontFace",
    "font_family", "fontFamily", "font_size",
    "label_color", "labelColor",
    "legend_font_size", "legendFontSize", "legend_position",
    "note_font_size", "noteFontSize",
    "show_legend", "show_value_axis_labels", "showValueAxisLabels",
    "subtitle_font_size", "subtitleFontSize",
    "text_color", "textColor",
    "tick_font_size", "tickFontSize",
    "title_font_size", "titleFontSize",
})

_COMMON_CHART_TOP_LEVEL_KEYS = (
    (_ALLOWED_CHART_STYLE_KEYS - frozenset({"caption_font_size", "captionFontSize"}))
    | frozenset({
        "caption",
        "chart_type",
        "footnote",
        "footnotes",
        "height",
        "name",
        "note",
        "notes",
        "source",
        "style",
        "subtitle",
        "title",
        "type",
        "width",
        "x",
        "y",
    })
)

_CATEGORY_SHARED_TOP_LEVEL_KEYS = frozenset({
    "axes",
    "categories",
    "data_labels", "dataLabels",
    "gap_width", "gapWidth",
    "lang",
    "marker_size", "markerSize",
    "overlap",
    "plot_area",
    "point_colors", "pointColors",
    "series",
})

_CHART_TYPE_EXTRA_TOP_LEVEL_KEYS: dict[str, frozenset[str]] = {
    "area": _CATEGORY_SHARED_TOP_LEVEL_KEYS | frozenset({"chart_grouping", "grouping", "stacked"}),
    "bar": _CATEGORY_SHARED_TOP_LEVEL_KEYS | frozenset({"chart_grouping", "grouping", "stacked"}),
    "column": _CATEGORY_SHARED_TOP_LEVEL_KEYS | frozenset({"chart_grouping", "grouping", "stacked"}),
    "line": _CATEGORY_SHARED_TOP_LEVEL_KEYS | frozenset({
        "chart_grouping", "grouping", "line_style", "lineStyle", "markers", "stacked",
    }),
    "pie": _CATEGORY_SHARED_TOP_LEVEL_KEYS | frozenset({"exploded"}),
    "doughnut": _CATEGORY_SHARED_TOP_LEVEL_KEYS | frozenset({"exploded", "hole_size"}),
    "of_pie": _CATEGORY_SHARED_TOP_LEVEL_KEYS | frozenset({
        "exploded", "of_pie_type", "ofPieType", "secondary_type",
    }),
    "radar": _CATEGORY_SHARED_TOP_LEVEL_KEYS | frozenset({"radar_style", "radarStyle"}),
    "combo": frozenset({
        "axes", "categories", "category_numeric", "chart_plots",
        "data_labels", "dataLabels", "lang", "plot_area", "plots", "series", "share_area_data",
    }),
    "stock": frozenset({
        "axes", "categories", "close", "data_labels", "dataLabels",
        "dates", "high", "lang", "low", "open", "plot_area", "series",
    }),
    "scatter": frozenset({
        "axes", "data_labels", "dataLabels", "lang", "plot_area",
        "scatter_style", "series",
    }),
    "bubble": frozenset({
        "axes", "data_labels", "dataLabels", "lang", "plot_area", "series",
    }),
    "histogram": frozenset({"series", "values"}),
    "sunburst": frozenset({"categories", "levels", "series", "values"}),
    "treemap": frozenset({
        "categories", "levels", "parent_label_layout", "parent_labels",
        "series", "values",
    }),
    "funnel": frozenset({"categories", "labels", "series", "values"}),
    "pareto": frozenset({"categories", "labels", "series", "values"}),
    "waterfall": frozenset({
        "axes", *_WATERFALL_STYLE_KEYS,
        "categories", "labels", "series", "subtotal_indices", "subtotals",
        "values",
    }),
    "box_whisker": frozenset({"series"}),
}

_ALLOWED_CHART_TOP_LEVEL_KEYS = _COMMON_CHART_TOP_LEVEL_KEYS.union(
    *_CHART_TYPE_EXTRA_TOP_LEVEL_KEYS.values()
)

_DATA_LABEL_CHART_TYPES = {"area", "bar", "column", "line"}
_DATA_LABEL_FLAGS = (
    ("show_value", "showValue", "value"),
    ("show_category", "showCategory", "category"),
    ("show_series", "showSeries", "series"),
    ("show_percent", "showPercent", "percent"),
)
_DATA_LABEL_ALIASES = _DATA_LABEL_FLAGS + (
    ("number_format", "numberFormat", "format"),
    ("font_size", "fontSize"),
    ("font_face", "fontFace", "font_family", "fontFamily"),
)
_DATA_LABEL_COMMON_KEYS = frozenset(
    key for group in _DATA_LABEL_ALIASES for key in group
) | {"bold", "color", "position"}

_ALLOWED_DATA_LABELS_KEYS = _DATA_LABEL_COMMON_KEYS | {
    "colors",
    "label_colors", "labelColors",
    "points",
    "show_leader_lines", "showLeaderLines",
    "source_ooxml",
}

_ALLOWED_DATA_LABEL_POINT_KEYS = _DATA_LABEL_COMMON_KEYS | {"delete", "idx", "text"}

_ALLOWED_CATEGORY_SERIES_KEYS = frozenset({
    "data_labels", "dataLabels",
    "fill_opacity", "fillOpacity",
    "line_style", "lineStyle",
    "line_width", "lineWidth",
    "marker_size", "markerSize",
    "name",
    "point_colors", "pointColors",
    "values",
})

_ALLOWED_COMBO_PLOT_KEYS = frozenset({
    "area_fill", "areaFill",
    "axis",
    "categories",
    "category_numeric",
    "chart_grouping",
    "chart_type",
    "data_labels", "dataLabels",
    "gap_width", "gapWidth",
    "grouping",
    "line_style", "lineStyle",
    "marker_size", "markerSize",
    "markers",
    "overlap",
    "point_colors", "pointColors",
    "secondary_axis",
    "series",
    "series_indices",
    "stacked",
    "type",
    "value_axis",
})

_ALLOWED_COMBO_TYPED_SERIES_KEYS = (
    _ALLOWED_CATEGORY_SERIES_KEYS | (_ALLOWED_COMBO_PLOT_KEYS - frozenset({"series"}))
)

_SERIES_ALIASES = (
    ("data_labels", "dataLabels"),
    ("line_style", "lineStyle", "markers"),
    ("marker_size", "markerSize"),
    ("point_colors", "pointColors"),
    ("line_width", "lineWidth"),
    ("fill_opacity", "fillOpacity"),
)
_PLOT_ALIASES = (
    ("type", "chart_type"),
    ("grouping", "chart_grouping", "stacked"),
    ("gap_width", "gapWidth"),
    ("axis", "value_axis", "secondary_axis"),
    ("area_fill", "areaFill"),
)

_XY_SERIES_KEYS = frozenset({"name", "points", "values", "x", "xs", "y", "ys"})
_XY_POINT_KEYS = frozenset({"x", "y"})
_BUBBLE_SERIES_KEYS = _XY_SERIES_KEYS | {"bubble_size", "size", "sizes", "fill_opacity", "fillOpacity"}
_BUBBLE_POINT_KEYS = _XY_POINT_KEYS | {"bubble_size", "size"}

_ALLOWED_BOX_WHISKER_SERIES_KEYS = frozenset({"categories", "name", "values"})


def _reject_unknown_chart_keys(
    container: dict[str, Any],
    allowed: frozenset[str],
    context: str,
) -> None:
    unknown = set(container) - allowed
    if unknown:
        fields = ", ".join(sorted(unknown))
        raise RuntimeError(
            f"Native PPTX chart {context} contains unsupported field(s): {fields}"
        )


def _reject_conflicting_aliases(
    container: dict[str, Any],
    alias_groups: tuple[tuple[str, ...], ...],
    context: str,
) -> None:
    for group in alias_groups:
        present = [key for key in group if key in container]
        if len(present) > 1:
            fields = ", ".join(present)
            raise RuntimeError(
                f"Native PPTX chart {context} cannot specify conflicting alias fields together: {fields}"
            )


def _data_labels_config(payload: dict[str, Any]) -> dict[str, Any] | None:
    _reject_conflicting_aliases(
        payload,
        (("data_labels", "dataLabels"),),
        "data_labels",
    )
    raw = _first_present(payload.get("data_labels"), payload.get("dataLabels"))
    if raw is None:
        return None
    if isinstance(raw, bool):
        return {} if raw else None
    if not isinstance(raw, dict):
        raise RuntimeError("Native PPTX chart data_labels must be a boolean or object")
    _reject_unknown_chart_keys(raw, _ALLOWED_DATA_LABELS_KEYS, "data_labels")
    _reject_conflicting_aliases(
        raw,
        _DATA_LABEL_ALIASES + (
            ("colors", "label_colors", "labelColors"),
            ("show_leader_lines", "showLeaderLines"),
        ),
        "data_labels",
    )
    return raw


def _data_label_position(value: Any, chart_type: str, grouping: str | None) -> str | None:
    """Normalize and validate a label position for its chart plot."""
    if chart_type == "area":
        if value is not None:
            raise RuntimeError("Native PPTX area data labels do not support label position")
        return None
    is_stacked = chart_type in {"bar", "column"} and grouping in {
        "percentStacked", "stacked",
    }
    default = "ctr" if is_stacked else (
        "outEnd" if chart_type in {"bar", "column"} else "t"
    )
    if value is None:
        return default
    aliases = {
        "above": "t",
        "b": "b",
        "below": "b",
        "bestfit": "bestFit",
        "bottom": "b",
        "center": "ctr",
        "ctr": "ctr",
        "inbase": "inBase",
        "insidebase": "inBase",
        "insideend": "inEnd",
        "inend": "inEnd",
        "l": "l",
        "left": "l",
        "outend": "outEnd",
        "outsideend": "outEnd",
        "r": "r",
        "right": "r",
        "t": "t",
        "top": "t",
    }
    position = aliases.get(_compact_key(value))
    if not position:
        raise RuntimeError(
            "Native PPTX chart data label position must be one of: "
            "above, below, center, inside_base, inside_end, left, outside_end, right"
        )
    if chart_type in {"bar", "column"}:
        if position not in {"ctr", "inBase", "inEnd", "outEnd"}:
            raise RuntimeError(
                "Native PPTX bar/column data label position must be one of: "
                "center, inside_base, inside_end, outside_end"
            )
        if is_stacked and position == "outEnd":
            raise RuntimeError(
                "Native PPTX stacked bar/column data labels do not support outside_end"
            )
    elif chart_type == "line" and position not in {"b", "ctr", "l", "r", "t"}:
        raise RuntimeError(
            "Native PPTX line data label position must be one of: "
            "above, below, center, left, right"
        )
    return position


def _chart_data_labels(
    payload: dict[str, Any],
    chart_type: str,
    grouping: str | None,
    point_count: int,
) -> dict[str, Any] | None:
    config = _data_labels_config(payload)
    if config is None:
        return None
    if chart_type not in _DATA_LABEL_CHART_TYPES:
        raise RuntimeError(
            f"Native PPTX {chart_type} chart data labels are outside current support"
        )
    _data_label_position(config.get("position"), chart_type, grouping)
    if config.get("color") is not None and _hex_or_none(config["color"]) is None:
        raise RuntimeError("Native PPTX chart data_labels.color must be a color")
    point_items = _data_label_point_items(
        config,
        chart_type,
        grouping,
        point_count,
    )
    for item in point_items:
        if item.get("color") is not None and _hex_or_none(item["color"]) is None:
            raise RuntimeError(
                "Native PPTX chart data_labels.points color must be a color"
            )
    if (
        point_items
        and not data_labels_show_unlisted(config)
        and all(item.get("delete") is True for item in point_items)
    ):
        raise RuntimeError(
            "Native PPTX chart data_labels.points lists the labels to show; "
            "every listed point is delete: true, so no label remains. List the "
            "points to label, or set show_value: true so unlisted points keep "
            "their labels and delete entries hide single points"
        )
    colors = _chart_list(
        _first_present(
            config.get("colors"),
            config.get("label_colors"),
            config.get("labelColors"),
        ),
        "data_labels.colors",
    )
    if colors and len(colors) != point_count:
        raise RuntimeError("Native PPTX chart data_labels.colors must match point count")
    if any(_hex_or_none(color) is None for color in colors):
        raise RuntimeError("Native PPTX chart data_labels.colors entries must be colors")
    source_ooxml = config.get("source_ooxml")
    if source_ooxml is not None:
        if not isinstance(source_ooxml, dict):
            raise RuntimeError(
                "Native PPTX chart data_labels.source_ooxml must be an object"
            )
        if source_ooxml.get("encoding") != "base64":
            raise RuntimeError(
                "Native PPTX chart data_labels.source_ooxml encoding must be base64"
            )
        payload_text = source_ooxml.get("payload")
        checksum = source_ooxml.get("sha256")
        if not isinstance(payload_text, str) or not payload_text:
            raise RuntimeError(
                "Native PPTX chart data_labels.source_ooxml payload must be non-empty"
            )
        if (
            not isinstance(checksum, str)
            or len(checksum) != 64
            or any(char not in "0123456789abcdef" for char in checksum.lower())
        ):
            raise RuntimeError(
                "Native PPTX chart data_labels.source_ooxml sha256 is invalid"
            )
    return config


def _data_label_flags(
    config: dict[str, Any],
    point: dict[str, Any] | None = None,
    *,
    default_value: bool = True,
) -> dict[str, bool]:
    """Resolve each flag by scope before spelling so point aliases override series flags."""
    flags = {}
    for aliases in _DATA_LABEL_FLAGS:
        name = aliases[0]
        value = _first_present(*(source.get(key) for source in (point or {}, config) for key in aliases))
        flags[name] = _chart_bool(value, name == "show_value" and default_value)
    return flags


def _extract_number_format(config: Any, default: str | None = None) -> str | None:
    """Resolve a chart number format, optionally inheriting it from the series."""
    if not isinstance(config, dict):
        return default
    value = _first_present(
        config.get("number_format"), config.get("numberFormat"), config.get("format"), default,
    )
    return str(value) if value else None


def data_labels_show_unlisted(config: dict[str, Any]) -> bool:
    """Return whether points absent from ``points`` keep the series label.

    An explicit truthy ``show_*`` flag makes ``points`` a list of overrides,
    as in OOXML and the PPTX importer; without one ``points`` lists the only
    labels shown.
    """
    return any(_data_label_flags(config, default_value=False).values())


def _data_label_point_items(
    config: dict[str, Any],
    chart_type: str,
    grouping: str | None,
    point_count: int,
) -> list[dict[str, Any]]:
    """Normalize selected point labels and validate their plot semantics."""
    raw_points = config.get("points")
    if raw_points is None:
        return []
    items: list[dict[str, Any]] = []
    seen: set[int] = set()
    for item in _chart_list(raw_points, "data_labels.points"):
        if isinstance(item, dict):
            _reject_unknown_chart_keys(
                item, _ALLOWED_DATA_LABEL_POINT_KEYS, "data_labels.points[]",
            )
            _reject_conflicting_aliases(item, _DATA_LABEL_ALIASES, "data_labels.points[]")
            raw_index = item.get("idx")
            data = dict(item)
        else:
            raw_index = item
            data = {}
        if isinstance(raw_index, bool):
            raise RuntimeError("Native PPTX chart data_labels.points idx must be an integer")
        index_value = _number(raw_index, "data_labels.points idx")
        if not index_value.is_integer():
            raise RuntimeError("Native PPTX chart data_labels.points idx must be an integer")
        index = int(index_value)
        if index < 0 or index >= point_count:
            raise RuntimeError("Native PPTX chart data_labels.points idx is outside point range")
        if index in seen:
            raise RuntimeError("Native PPTX chart data_labels.points idx values must be unique")
        _data_label_position(
            _first_present(data.get("position"), config.get("position")),
            chart_type,
            grouping,
        )
        if data.get("delete") is not None and not isinstance(data["delete"], bool):
            raise RuntimeError(
                "Native PPTX chart data_labels.points delete must be a boolean"
            )
        if data.get("text") is not None and (
            not isinstance(data["text"], str) or not data["text"]
        ):
            raise RuntimeError(
                "Native PPTX chart data_labels.points text must be a non-empty string"
            )
        seen.add(index)
        data["idx"] = index
        items.append(data)
    return items


def _data_label_point_overrides(
    config: dict[str, Any],
    chart_type: str,
    grouping: str | None,
    point_count: int,
) -> dict[int, dict[str, Any]]:
    """Return the overrides written to c:dLbl, including implicit deletions."""
    items = _data_label_point_items(config, chart_type, grouping, point_count)
    overrides = {item["idx"]: item for item in items}
    if items and not data_labels_show_unlisted(config):
        for index in range(point_count):
            overrides.setdefault(index, {"delete": True})
    return overrides


_CATEGORY_CHART_TYPES = {
    "area",
    "bar",
    "column",
    "doughnut",
    "line",
    "of_pie",
    "pie",
    "radar",
}
_XY_CHART_TYPES = {"scatter", "bubble"}
_CHARTEX_CHART_TYPES = {
    "box_whisker",
    "funnel",
    "histogram",
    "pareto",
    "sunburst",
    "treemap",
    "waterfall",
}
_DEFERRED_CHART_TYPES = {
    "bullet",
    "gantt",
    "heatmap",
    "map",
}
_UNSUPPORTED_3D_CHART_TYPES = {
    "area3d",
    "bar3d",
    "column3d",
    "line3d",
    "pie3d",
    "surface",
}
_DEFAULT_CHART_COLORS = [
    "4472C4",
    "ED7D31",
    "A5A5A5",
    "FFC000",
    "5B9BD5",
    "70AD47",
    "264478",
    "9E480E",
]

_AXIS_ROLE_DEFAULTS = {
    "category": ("text", "bottom"),
    "secondary_category": ("text", "bottom"),
    "secondary_value": ("value", "right"),
    "value": ("value", "left"),
    "x": ("value", "bottom"),
    "y": ("value", "left"),
}


def _chart_axes(
    payload: dict[str, Any],
    allowed_roles: set[str],
    *,
    bar_orientation: bool = False,
) -> dict[str, dict[str, Any]]:
    """Normalize the narrow classic-chart axis contract."""
    raw_axes = payload.get("axes")
    if raw_axes is None:
        return {}
    if not isinstance(raw_axes, dict):
        raise RuntimeError("Native PPTX chart axes must be an object")

    unknown_roles = set(raw_axes) - allowed_roles
    if unknown_roles:
        roles = ", ".join(sorted(unknown_roles))
        raise RuntimeError(f"Native PPTX chart axes contains unsupported role(s): {roles}")

    axes: dict[str, dict[str, Any]] = {}
    for role, raw_config in raw_axes.items():
        if not isinstance(raw_config, dict):
            raise RuntimeError(f"Native PPTX chart axes.{role} must be an object")
        allowed_fields = {
            "color", "cross_between", "font_family", "font_size", "kind",
            "label_position", "major_gridlines", "major_unit", "maximum",
            "minimum", "number_format", "position", "reverse", "tick_marks",
            "visible",
        }
        unknown_fields = set(raw_config) - allowed_fields
        if unknown_fields:
            fields = ", ".join(sorted(unknown_fields))
            raise RuntimeError(
                f"Native PPTX chart axes.{role} contains unsupported field(s): {fields}"
            )
        default_kind, default_position = _AXIS_ROLE_DEFAULTS[role]
        if bar_orientation and role == "category":
            default_position = "left"
        elif bar_orientation and role == "value":
            default_position = "bottom"
        kind = _compact_key(raw_config.get("kind") or default_kind)
        if kind not in {"date", "text", "value"}:
            raise RuntimeError(
                f"Native PPTX chart axes.{role}.kind must be date, text, or value"
            )
        if role in {"category", "secondary_category"} and kind not in {"date", "text"}:
            raise RuntimeError(f"Native PPTX chart axes.{role}.kind must be date or text")
        if role in {"value", "secondary_value", "x", "y"} and kind != "value":
            raise RuntimeError(f"Native PPTX chart axes.{role}.kind must be value")

        position_aliases = {
            "b": "bottom",
            "bottom": "bottom",
            "l": "left",
            "left": "left",
            "r": "right",
            "right": "right",
            "t": "top",
            "top": "top",
        }
        position = position_aliases.get(
            _compact_key(raw_config.get("position") or default_position)
        )
        if position is None:
            raise RuntimeError(
                f"Native PPTX chart axes.{role}.position must be bottom, left, right, or top"
            )
        if bar_orientation and role == "category":
            allowed_positions = {"left", "right"}
        elif bar_orientation and role == "value":
            allowed_positions = {"bottom", "top"}
        else:
            allowed_positions = (
                {"bottom", "top"}
                if role in {"category", "secondary_category", "x"}
                else {"left", "right"}
            )
        if position not in allowed_positions:
            choices = ", ".join(sorted(allowed_positions))
            raise RuntimeError(
                f"Native PPTX chart axes.{role}.position must be one of: {choices}"
            )

        config: dict[str, Any] = {"kind": kind, "position": position}
        for field in ("visible", "reverse", "major_gridlines"):
            value = raw_config.get(field)
            if value is None:
                continue
            if not isinstance(value, bool):
                raise RuntimeError(
                    f"Native PPTX chart axes.{role}.{field} must be a boolean"
                )
            config[field] = value

        raw_label_position = raw_config.get("label_position")
        if raw_label_position is not None:
            label_aliases = {
                "high": "high",
                "low": "low",
                "nextto": "next_to",
                "none": "none",
            }
            label_position = label_aliases.get(_compact_key(raw_label_position))
            if label_position is None:
                raise RuntimeError(
                    f"Native PPTX chart axes.{role}.label_position must be one of: "
                    "high, low, next_to, none"
                )
            config["label_position"] = label_position

        raw_color = raw_config.get("color")
        if raw_color is not None:
            color = _hex_or_none(raw_color)
            if color is None:
                raise RuntimeError(f"Native PPTX chart axes.{role}.color must be a colour")
            config["color"] = color
        raw_font_family = raw_config.get("font_family")
        if raw_font_family is not None:
            if not isinstance(raw_font_family, str) or not raw_font_family.strip():
                raise RuntimeError(
                    f"Native PPTX chart axes.{role}.font_family must be a non-empty string"
                )
            config["font_family"] = raw_font_family.strip()
        raw_font_size = raw_config.get("font_size")
        if raw_font_size is not None:
            font_size = _number(raw_font_size, f"chart axes.{role}.font_size")
            if font_size <= 0:
                raise RuntimeError(f"Native PPTX chart axes.{role}.font_size must be positive")
            config["font_size"] = font_size

        raw_tick_marks = raw_config.get("tick_marks")
        if raw_tick_marks is not None:
            tick_marks = _compact_key(raw_tick_marks)
            if tick_marks not in {"cross", "in", "none", "out"}:
                raise RuntimeError(
                    f"Native PPTX chart axes.{role}.tick_marks must be one of: "
                    "cross, in, none, out"
                )
            config["tick_marks"] = tick_marks

        raw_cross_between = raw_config.get("cross_between")
        if raw_cross_between is not None:
            if role not in {"value", "secondary_value"}:
                raise RuntimeError(
                    f"Native PPTX chart axes.{role}.cross_between is unsupported"
                )
            cross_between = {
                "between": "between",
                "midcat": "midCat",
                "midcategory": "midCat",
                "oncategories": "midCat",
                "onticks": "midCat",
            }.get(_compact_key(raw_cross_between))
            if cross_between is None:
                raise RuntimeError(
                    f"Native PPTX chart axes.{role}.cross_between must be between or mid_category"
                )
            config["cross_between"] = cross_between

        raw_number_format = raw_config.get("number_format")
        if raw_number_format is not None:
            if not isinstance(raw_number_format, str):
                raise RuntimeError(
                    f"Native PPTX chart axes.{role}.number_format must be a string"
                )
            if not raw_number_format.strip():
                raise RuntimeError(
                    f"Native PPTX chart axes.{role}.number_format must be non-empty"
                )
            config["number_format"] = raw_number_format

        for field in ("minimum", "maximum", "major_unit"):
            value = raw_config.get(field)
            if value is None:
                continue
            number = _chart_number(value)
            if field == "major_unit":
                if role not in {"value", "secondary_value", "x", "y"}:
                    raise RuntimeError(
                        f"Native PPTX chart axes.{role}.major_unit is unsupported"
                    )
                if number <= 0:
                    raise RuntimeError(
                        f"Native PPTX chart axes.{role}.major_unit must be positive"
                    )
            config[field] = number
        if (
            config.get("minimum") is not None
            and config.get("maximum") is not None
            and config["minimum"] >= config["maximum"]
        ):
            raise RuntimeError(
                f"Native PPTX chart axes.{role}.minimum must be less than maximum"
            )
        axes[role] = config
    return axes


def _category_axis_reversed(config: dict[str, Any], chart_type: str) -> bool:
    """Bar categories read top-down in payload order unless ``reverse`` says otherwise."""
    reverse = config.get("reverse")
    if reverse is None:
        return chart_type == "bar"
    return bool(reverse)


def _category_axis_is_date(axes: dict[str, dict[str, Any]]) -> bool:
    return axes.get("category", {}).get("kind") == "date"


def _chart_plot_area(payload: dict[str, Any]) -> dict[str, float] | None:
    """Normalize an optional absolute slide-local plot-area box."""
    raw = payload.get("plot_area")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise RuntimeError("Native PPTX chart plot_area must be an object")

    box_keys = {"x", "y", "width", "height"}
    unknown_keys = set(raw) - box_keys
    if unknown_keys:
        fields = ", ".join(sorted(unknown_keys))
        raise RuntimeError(
            f"Native PPTX chart plot_area contains unsupported field(s): {fields}"
        )
    missing_keys = box_keys - set(raw)
    if missing_keys:
        fields = ", ".join(sorted(missing_keys))
        raise RuntimeError(
            "Native PPTX chart plot_area requires x/y/width/height together; "
            f"missing: {fields}"
        )

    plot_area = {
        key: _number(raw[key], f"chart plot_area.{key}")
        for key in ("x", "y", "width", "height")
    }
    if plot_area["width"] <= 0 or plot_area["height"] <= 0:
        raise RuntimeError("Native PPTX chart plot_area width/height must be positive")
    return plot_area


def _chart_plot_area_layout(
    chart_data: dict[str, Any],
    chart_bounds: tuple[int, int, int, int],
) -> tuple[float, float, float, float] | None:
    """Resolve an absolute plot-area box to chart-relative manual-layout factors."""
    plot_area = chart_data.get("plot_area")
    if plot_area is None:
        return None

    chart_x, chart_y, chart_width, chart_height = chart_bounds
    plot_x = _powerpoint_emu(plot_area["x"], "chart plot_area.x")
    plot_y = _powerpoint_emu(plot_area["y"], "chart plot_area.y")
    plot_width = _powerpoint_emu(
        plot_area["width"],
        "chart plot_area.width",
        positive=True,
    )
    plot_height = _powerpoint_emu(
        plot_area["height"],
        "chart plot_area.height",
        positive=True,
    )
    if (
        plot_x < chart_x
        or plot_y < chart_y
        or plot_x + plot_width > chart_x + chart_width
        or plot_y + plot_height > chart_y + chart_height
    ):
        raise RuntimeError(
            "Native PPTX chart plot_area must be fully contained within the chart frame"
        )
    return (
        (plot_x - chart_x) / chart_width,
        (plot_y - chart_y) / chart_height,
        plot_width / chart_width,
        plot_height / chart_height,
    )


def _doughnut_hole_size(payload: dict[str, Any], chart_type: str) -> int | None:
    """Normalize the closed doughnut-hole percentage contract."""
    raw = payload.get("hole_size")
    if chart_type != "doughnut":
        if raw is not None:
            raise RuntimeError(
                "Native PPTX chart hole_size is supported for doughnut charts only"
            )
        return None
    if raw is None:
        return 75
    if not isinstance(raw, (int, float)) or isinstance(raw, bool):
        raise RuntimeError("Native PPTX doughnut hole_size must be a numeric integer")
    value = _chart_number(raw)
    if not float(value).is_integer():
        raise RuntimeError("Native PPTX doughnut hole_size must be an integer")
    hole_size = int(value)
    if not 10 <= hole_size <= 90:
        raise RuntimeError(
            "Native PPTX doughnut hole_size must be between 10 and 90"
        )
    return hole_size


def _chart_kind(payload: dict[str, Any]) -> tuple[str, str | None, str | None]:
    raw_type = payload.get("type") or payload.get("chart_type") or "column"
    key = _compact_key(raw_type)
    aliases: dict[str, tuple[str, str | None, str | None]] = {
        "area": ("area", "standard", None),
        "areastacked": ("area", "stacked", None),
        "areastacked100": ("area", "percentStacked", None),
        "area100": ("area", "percentStacked", None),
        "bar": ("bar", "clustered", None),
        "barofpie": ("of_pie", None, "bar"),
        "barclustered": ("bar", "clustered", None),
        "barstacked": ("bar", "stacked", None),
        "barstacked100": ("bar", "percentStacked", None),
        "boxandwhisker": ("box_whisker", None, None),
        "boxplot": ("box_whisker", None, None),
        "boxwhisker": ("box_whisker", None, None),
        "bubble": ("bubble", None, None),
        "bullet": ("bullet", None, None),
        "bulletchart": ("bullet", None, None),
        "combo": ("combo", None, None),
        "combochart": ("combo", None, None),
        "choropleth": ("map", None, None),
        "conebarclustered": ("bar3d", "clustered", "cone"),
        "conebarstacked": ("bar3d", "stacked", "cone"),
        "conebarstacked100": ("bar3d", "percentStacked", "cone"),
        "conecol": ("column3d", "clustered", "cone"),
        "conecolclustered": ("column3d", "clustered", "cone"),
        "conecolstacked": ("column3d", "stacked", "cone"),
        "conecolstacked100": ("column3d", "percentStacked", "cone"),
        "col": ("column", "clustered", None),
        "column": ("column", "clustered", None),
        "columnclustered": ("column", "clustered", None),
        "columnstacked": ("column", "stacked", None),
        "columnstacked100": ("column", "percentStacked", None),
        "contour": ("surface", None, "topView"),
        "contourwireframe": ("surface", None, "topViewWireframe"),
        "cylinderbarclustered": ("bar3d", "clustered", "cylinder"),
        "cylinderbarstacked": ("bar3d", "stacked", "cylinder"),
        "cylinderbarstacked100": ("bar3d", "percentStacked", "cylinder"),
        "cylindercol": ("column3d", "clustered", "cylinder"),
        "cylindercolclustered": ("column3d", "clustered", "cylinder"),
        "cylindercolstacked": ("column3d", "stacked", "cylinder"),
        "cylindercolstacked100": ("column3d", "percentStacked", "cylinder"),
        "doughnut": ("doughnut", None, None),
        "doughnutexploded": ("doughnut", None, "exploded"),
        "donut": ("doughnut", None, None),
        "donutexploded": ("doughnut", None, "exploded"),
        "filledmap": ("map", None, None),
        "funnel": ("funnel", None, None),
        "funnelchart": ("funnel", None, None),
        "gantt": ("gantt", None, None),
        "ganttchart": ("gantt", None, None),
        "geo": ("map", None, None),
        "geomap": ("map", None, None),
        "heatmap": ("heatmap", None, None),
        "heatmapchart": ("heatmap", None, None),
        "histogram": ("histogram", None, None),
        "histogramchart": ("histogram", None, None),
        "line": ("line", "standard", "line"),
        "linemarkers": ("line", "standard", "lineMarker"),
        "linemarkersstacked": ("line", "stacked", "lineMarker"),
        "linemarkersstacked100": ("line", "percentStacked", "lineMarker"),
        "linestacked": ("line", "stacked", "line"),
        "linestacked100": ("line", "percentStacked", "line"),
        "linestackedmarkers": ("line", "stacked", "lineMarker"),
        "linestackedmarkers100": ("line", "percentStacked", "lineMarker"),
        "pie": ("pie", None, None),
        "pieexploded": ("pie", None, "exploded"),
        "ofpie": ("of_pie", None, "pie"),
        "pieofpie": ("of_pie", None, "pie"),
        "pareto": ("pareto", None, None),
        "paretochart": ("pareto", None, None),
        "pyramidbarclustered": ("bar3d", "clustered", "pyramid"),
        "pyramidbarstacked": ("bar3d", "stacked", "pyramid"),
        "pyramidbarstacked100": ("bar3d", "percentStacked", "pyramid"),
        "pyramidcol": ("column3d", "clustered", "pyramid"),
        "pyramidcolclustered": ("column3d", "clustered", "pyramid"),
        "pyramidcolstacked": ("column3d", "stacked", "pyramid"),
        "pyramidcolstacked100": ("column3d", "percentStacked", "pyramid"),
        "radar": ("radar", None, "line"),
        "radarfilled": ("radar", None, "filled"),
        "radarmarkers": ("radar", None, "lineMarker"),
        "scatter": ("scatter", None, "marker"),
        "stock": ("stock", None, "hlc"),
        "stockhlc": ("stock", None, "hlc"),
        "stockohlc": ("stock", None, "ohlc"),
        "stockvhlc": ("stock", None, "vhlc"),
        "stockvohlc": ("stock", None, "vohlc"),
        "surface": ("surface", None, "surface3D"),
        "surface3d": ("surface", None, "surface3D"),
        "surfacewireframe": ("surface", None, "surface3DWireframe"),
        "surfacetopview": ("surface", None, "topView"),
        "surfacetopviewwireframe": ("surface", None, "topViewWireframe"),
        "sunburst": ("sunburst", None, None),
        "sunburstchart": ("sunburst", None, None),
        "map": ("map", None, None),
        "mapchart": ("map", None, None),
        "threedarea": ("area3d", "standard", None),
        "threedareastacked": ("area3d", "stacked", None),
        "threedareastacked100": ("area3d", "percentStacked", None),
        "threedbar": ("bar3d", "clustered", "box"),
        "threedbarclustered": ("bar3d", "clustered", "box"),
        "threedbarstacked": ("bar3d", "stacked", "box"),
        "threedbarstacked100": ("bar3d", "percentStacked", "box"),
        "threedcolumn": ("column3d", "clustered", "box"),
        "threedcolumnclustered": ("column3d", "clustered", "box"),
        "threedcolumnstacked": ("column3d", "stacked", "box"),
        "threedcolumnstacked100": ("column3d", "percentStacked", "box"),
        "threedline": ("line3d", "standard", None),
        "threedpie": ("pie3d", None, None),
        "threedpieexploded": ("pie3d", None, "exploded"),
        "treemap": ("treemap", None, None),
        "treemapchart": ("treemap", None, None),
        "waterfall": ("waterfall", None, None),
        "waterfallchart": ("waterfall", None, None),
        "xy": ("scatter", None, "marker"),
        "xyscatter": ("scatter", None, "marker"),
        "xyscatterlines": ("scatter", None, "lineMarker"),
        "xyscatterlinesnomarkers": ("scatter", None, "line"),
        "xyscattersmooth": ("scatter", None, "smoothMarker"),
        "xyscattersmoothnomarkers": ("scatter", None, "smooth"),
    }
    if key.startswith("100percentstacked"):
        key = key.replace("100percentstacked", "", 1) + "stacked100"
    if key.startswith("percentstacked"):
        key = key.replace("percentstacked", "", 1) + "stacked100"
    if key.startswith("3d"):
        key = "threed" + key[2:]
    chart_type, grouping, style = aliases.get(key, (key, None, None))
    if chart_type in _UNSUPPORTED_3D_CHART_TYPES:
        raise RuntimeError("Native PPTX 3D charts are intentionally unsupported")
    if chart_type in _DEFERRED_CHART_TYPES:
        raise RuntimeError(
            f"Native PPTX {chart_type} chart is outside current basic chart support"
        )

    supported = sorted(_CATEGORY_CHART_TYPES | _XY_CHART_TYPES | _CHARTEX_CHART_TYPES | {"combo", "stock"})
    if chart_type not in supported:
        raise RuntimeError(f"Native PPTX chart type must be one of: {', '.join(supported)}")
    return chart_type, grouping, style


def _chart_grouping(
    chart_type: str,
    payload: dict[str, Any],
    alias_grouping: str | None,
) -> str | None:
    grouping = payload.get("grouping") or payload.get("chart_grouping") or alias_grouping
    if not grouping and payload.get("stacked"):
        grouping = "stacked"
    if not grouping:
        return "clustered" if chart_type in {"bar", "column"} else "standard"

    aliases = {
        "100": "percentStacked",
        "100percent": "percentStacked",
        "100percentstacked": "percentStacked",
        "clustered": "clustered",
        "percent": "percentStacked",
        "percentstacked": "percentStacked",
        "stacked": "stacked",
        "standard": "standard",
    }
    normalized = aliases.get(_compact_key(grouping))
    if chart_type in {"bar", "column"}:
        allowed = {"clustered", "stacked", "percentStacked"}
    elif chart_type in {"area", "line"}:
        allowed = {"standard", "stacked", "percentStacked"}
    else:
        allowed = {"standard"}
    if normalized not in allowed:
        if normalized in {"clustered", "standard"}:
            allowed_text = ", ".join(sorted(allowed))
            raise RuntimeError(f"Native PPTX {chart_type} chart grouping must be one of: {allowed_text}")
        raise RuntimeError(
            f"Native PPTX {grouping} grouping is outside current basic chart support"
        )
    return normalized


def _line_style(payload: dict[str, Any], alias_style: str | None) -> str:
    raw_style = payload.get("line_style") or payload.get("lineStyle") or alias_style
    if raw_style is None:
        raw_style = "lineMarker" if payload.get("markers") else "line"
    aliases = {
        "line": "line",
        "linemarker": "lineMarker",
        "marker": "lineMarker",
        "markers": "lineMarker",
        "none": "line",
        "nomarker": "line",
        "nomarkers": "line",
    }
    style = aliases.get(_compact_key(raw_style))
    if not style:
        raise RuntimeError("Native PPTX line_style must be one of: line, lineMarker")
    return style


def _radar_style(payload: dict[str, Any], alias_style: str | None) -> tuple[str, str | None]:
    raw_style = payload.get("radar_style") or payload.get("radarStyle") or alias_style or "line"
    aliases = {
        "filled": ("filled", None),
        "line": ("marker", "none"),
        "linemarker": ("marker", "circle"),
        "marker": ("marker", "none"),
        "markers": ("marker", "circle"),
        "standard": ("marker", "none"),
    }
    style = aliases.get(_compact_key(raw_style))
    if not style:
        raise RuntimeError(
            f"Native PPTX radar_style {raw_style} is outside current basic chart support"
        )
    return style


def _point_color(color: Any, chart_type: str) -> str | None:
    """Hex per-point colour; line series may leave a point unmarked with ``null``."""
    if chart_type == "line" and (color is None or _compact_key(color) == "none"):
        return None
    if color is None:
        raise RuntimeError(
            f"Native PPTX {chart_type} chart series point_colors entries must be "
            "colours (only a line series may leave a point null)"
        )
    return _clean_hex(color, "#4472C4")


def _marker_size(source: dict[str, Any], chart_type: str) -> float | None:
    """Line marker diameter in SVG px (``marker_size``), validated for the 2..72pt range."""
    raw = _first_present(source.get("marker_size"), source.get("markerSize"))
    if raw is None:
        return None
    if chart_type != "line":
        raise RuntimeError("Native PPTX chart marker_size applies to line series only")
    size = _number(raw, "chart marker_size")
    if not 2 <= size * 0.75 <= 72:
        raise RuntimeError("Native PPTX chart marker_size must resolve to 2..72pt")
    return size


def _gap_width(source: dict[str, Any], chart_type: str) -> int | None:
    """Bar/column gap width as a percentage of one bar (``gap_width``, 0..500)."""
    raw = _first_present(source.get("gap_width"), source.get("gapWidth"))
    if raw is None:
        return None
    if chart_type not in {"bar", "column"}:
        raise RuntimeError("Native PPTX chart gap_width applies to bar and column charts only")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not 0 <= raw <= 500:
        raise RuntimeError("Native PPTX chart gap_width must be a number between 0 and 500")
    return int(round(raw))


def _overlap(source: dict[str, Any], chart_type: str) -> int | None:
    """Bar/column series overlap as a percentage of one bar (``overlap``, -100..100)."""
    raw = source.get("overlap")
    if raw is None:
        return None
    if chart_type not in {"bar", "column"}:
        raise RuntimeError("Native PPTX chart overlap applies to bar and column charts only")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not -100 <= raw <= 100:
        raise RuntimeError("Native PPTX chart overlap must be a number between -100 and 100")
    return int(round(raw))


def _series_fill_opacity(item: dict[str, Any]) -> float | None:
    value = _first_present(item.get("fill_opacity"), item.get("fillOpacity"))
    if value is None:
        return None
    opacity = _number(value, "series fill_opacity")
    if not 0 <= opacity <= 1:
        raise RuntimeError("Native PPTX chart series fill_opacity must be between 0 and 1")
    return opacity


def _category_series(
    payload: dict[str, Any],
    categories: list[Any],
    *,
    chart_type: str,
    grouping: str | None,
    typed_combo: bool = False,
    radar_style: str | None = None,
) -> list[dict[str, Any]]:
    raw_series = payload.get("series", [])
    if not categories or not isinstance(raw_series, list) or not raw_series:
        raise RuntimeError("Native PPTX chart requires non-empty categories and series")
    root_point_colors = _first_present(
        payload.get("point_colors"),
        payload.get("pointColors"),
    )
    if root_point_colors is not None and len(raw_series) != 1:
        raise RuntimeError("Native PPTX chart root point_colors is only valid for one series")

    series: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_series, start=1):
        if not isinstance(item, dict):
            raise RuntimeError("Native PPTX chart series entries must be objects")
        _reject_conflicting_aliases(item, _SERIES_ALIASES, "series[]")
        if (
            _first_present(item.get("line_style"), item.get("lineStyle")) is not None
            and not typed_combo
        ):
            raise RuntimeError(
                "Native PPTX chart series[].line_style is not a series option; "
                "set line_style on the chart root (combo: on the plot or typed series)"
            )
        _reject_unknown_chart_keys(
            item,
            _ALLOWED_COMBO_TYPED_SERIES_KEYS if typed_combo else _ALLOWED_CATEGORY_SERIES_KEYS,
            "series[]",
        )
        values = [
            _chart_point_value(value)
            for value in _chart_list(item.get("values", []), "series[].values")
        ]
        if len(values) != len(categories):
            raise RuntimeError("Native PPTX chart series values must match categories length")
        if all(value is None for value in values):
            raise RuntimeError("Native PPTX chart series values must contain a number")
        if chart_type not in {"area", "bar", "column", "line"} and None in values:
            raise RuntimeError(
                f"Native PPTX {chart_type} chart series values cannot contain null gaps"
            )
        raw_point_colors = _first_present(
            item.get("point_colors"),
            item.get("pointColors"),
            root_point_colors if idx == 1 else None,
        )
        if raw_point_colors is not None and chart_type in {"area", "radar"}:
            raise RuntimeError(
                f"Native PPTX {chart_type} chart does not support series[].point_colors; "
                "use series colors instead"
            )
        point_colors = [
            _point_color(color, chart_type)
            for color in _chart_list(raw_point_colors, "series[].point_colors")
        ]
        if point_colors and len(point_colors) != len(values):
            raise RuntimeError("Native PPTX chart series point_colors must match values length")
        series_item = {"name": str(item.get("name") or f"Series {idx}"), "values": values}
        if point_colors:
            series_item["point_colors"] = point_colors
        marker_size = _marker_size(item, chart_type)
        if marker_size is not None:
            series_item["marker_size"] = marker_size
        fill_opacity = _series_fill_opacity(item)
        if fill_opacity is not None:
            if chart_type != "area" and not (chart_type == "radar" and radar_style == "filled"):
                raise RuntimeError(
                    f"Native PPTX {chart_type} chart series[].fill_opacity requires an area or "
                    "radarFilled series (for a combo line plot, set area_fill: true)"
                )
            series_item["fill_opacity"] = fill_opacity
        line_width = _first_present(
            item.get("line_width"),
            item.get("lineWidth"),
        )
        if line_width is not None:
            if chart_type in {"bar", "column"}:
                raise RuntimeError(
                    f"Native PPTX {chart_type} chart does not support series[].line_width; "
                    "use line_width on a line or area series"
                )
            line_width = _number(line_width, "series line_width")
            if line_width <= 0:
                raise RuntimeError("Native PPTX chart series line_width must be positive")
            _powerpoint_line_width_emu(line_width, "series line_width")
            series_item["line_width"] = line_width
        data_labels = _chart_data_labels(
            item,
            chart_type,
            grouping,
            len(categories),
        )
        if data_labels is not None:
            series_item["data_labels"] = data_labels
        series.append(series_item)
    return series


def _category_chart_data(
    payload: dict[str, Any],
    chart_type: str,
    alias_grouping: str | None,
    alias_style: str | None,
) -> dict[str, Any]:
    axes = _chart_axes(
        payload,
        {"category", "value"},
        bar_orientation=chart_type == "bar",
    )
    if axes and chart_type in {"doughnut", "of_pie", "pie"}:
        raise RuntimeError(
            f"Native PPTX {chart_type} chart axes are outside current support"
        )
    if _category_axis_is_date(axes) and chart_type != "area":
        raise RuntimeError(
            "Native PPTX date category axes are currently supported for area charts only"
        )
    raw_categories = _chart_list(payload.get("categories", []), "categories")
    categories = (
        [_chart_number(item) for item in raw_categories]
        if _category_axis_is_date(axes)
        else [str(item) for item in raw_categories]
    )
    style = payload.get("style") if isinstance(payload.get("style"), dict) else {}

    radar_style = None
    radar_marker_style = None
    if chart_type == "radar":
        radar_style, radar_marker_style = _radar_style(payload, alias_style)

    grouping = (
        _chart_grouping(chart_type, payload, alias_grouping)
        if chart_type in {"bar", "column", "line", "area"}
        else None
    )
    series = _category_series(
        payload,
        categories,
        chart_type=chart_type,
        grouping=grouping,
        radar_style=radar_style,
    )
    if chart_type in {"doughnut", "of_pie", "pie"}:
        if len(series) != 1:
            raise RuntimeError("Native PPTX pie-family charts support exactly one series")

    of_pie_type = None
    if chart_type == "of_pie":
        raw_of_pie_type = (
            payload.get("of_pie_type")
            or payload.get("ofPieType")
            or payload.get("secondary_type")
            or alias_style
            or "pie"
        )
        of_pie_aliases = {
            "bar": "bar",
            "barofpie": "bar",
            "pie": "pie",
            "pieofpie": "pie",
        }
        of_pie_type = of_pie_aliases.get(_compact_key(raw_of_pie_type))
        if not of_pie_type:
            raise RuntimeError("Native PPTX of_pie_type must be one of: bar, pie")

    line_style = _line_style(payload, alias_style) if chart_type == "line" else None

    if alias_style == "exploded" or payload.get("exploded"):
        raise RuntimeError("Native PPTX exploded pie/doughnut is outside current basic chart support")

    return {
        "kind": "category",
        "type": chart_type,
        "categories": categories,
        "grouping": grouping,
        "of_pie_type": of_pie_type,
        "hole_size": _doughnut_hole_size(payload, chart_type),
        "line_style": line_style,
        "marker_size": _marker_size(payload, chart_type),
        "gap_width": _gap_width(payload, chart_type),
        "overlap": _overlap(payload, chart_type),
        "radar_marker_style": radar_marker_style,
        "radar_style": radar_style,
        "show_value_axis_labels": _chart_bool(
            _first_present(
                payload.get("show_value_axis_labels"),
                payload.get("showValueAxisLabels"),
                style.get("show_value_axis_labels"),
                style.get("showValueAxisLabels"),
            ),
            True,
        ),
        "data_labels": _chart_data_labels(
            payload,
            chart_type,
            grouping,
            len(categories),
        ),
        "axes": axes,
        "series": series,
    }


def _combo_axis_name(plot_payload: dict[str, Any]) -> str:
    axis = plot_payload.get("axis") or plot_payload.get("value_axis")
    if axis is None and plot_payload.get("secondary_axis"):
        axis = "secondary"
    axis_key = _compact_key(axis or "primary")
    aliases = {
        "left": "primary",
        "primary": "primary",
        "right": "secondary",
        "secondary": "secondary",
        "secondaryaxis": "secondary",
    }
    normalized = aliases.get(axis_key)
    if not normalized:
        raise RuntimeError("Native PPTX combo plot axis must be primary or secondary")
    return normalized


def _combo_plot_type(plot_payload: dict[str, Any]) -> tuple[str, str | None, str | None]:
    chart_type, alias_grouping, alias_style = _chart_kind(plot_payload)
    if chart_type not in {"area", "column", "line"}:
        raise RuntimeError("Native PPTX combo plots support column, line, and area only")
    has_area_fill = bool(_first_present(plot_payload.get("area_fill"), plot_payload.get("areaFill")))
    if chart_type == "line" and has_area_fill:
        chart_type = "area"
    return chart_type, alias_grouping, alias_style


def _combo_series_indices(
    plot_payload: dict[str, Any],
    series_count: int,
) -> list[int] | None:
    raw_indices = plot_payload.get("series_indices")
    if raw_indices is None:
        return None
    indices: list[int] = []
    for value in _chart_list(raw_indices, "plots[].series_indices"):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise RuntimeError(
                "Native PPTX combo series_indices must contain non-negative integers"
            )
        indices.append(value)
    if len(indices) != series_count or len(set(indices)) != len(indices):
        raise RuntimeError(
            "Native PPTX combo series_indices must be unique and match series length"
        )
    return indices


def _combo_plot_entry(
    plot_payload: dict[str, Any],
    categories: list[Any],
    *,
    category_is_numeric: bool,
    axes: dict[str, dict[str, Any]],
    fallback_series: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    chart_type, alias_grouping, alias_style = _combo_plot_type(plot_payload)
    axis = _combo_axis_name(plot_payload)
    category_role = "secondary_category" if axis == "secondary" else "category"
    axis_is_date = axes.get(category_role, {}).get("kind") == "date"
    raw_numeric = plot_payload.get("category_numeric")
    if raw_numeric is not None and not isinstance(raw_numeric, bool):
        raise RuntimeError(
            "Native PPTX combo plot category_numeric must be a boolean"
        )
    if axis_is_date and raw_numeric is False:
        raise RuntimeError(
            "Native PPTX combo date-axis categories must remain numeric"
        )
    plot_category_is_numeric = axis_is_date or (
        raw_numeric if raw_numeric is not None else category_is_numeric
    )
    raw_plot_categories = plot_payload.get("categories")
    category_items = (
        categories
        if raw_plot_categories is None
        else _chart_list(raw_plot_categories, "plots[].categories")
    )
    plot_categories = (
        [_chart_number(item) for item in category_items]
        if plot_category_is_numeric
        else [str(item) for item in category_items]
    )
    if not plot_categories:
        raise RuntimeError("Native PPTX combo plot categories must be non-empty")
    grouping = (
        _chart_grouping(chart_type, plot_payload, alias_grouping)
        if chart_type in {"area", "column", "line"}
        else None
    )
    plot_series = fallback_series or _category_series(
        plot_payload,
        plot_categories,
        chart_type=chart_type,
        grouping=grouping,
    )
    entry: dict[str, Any] = {
        "axis": axis,
        "categories": plot_categories,
        "category_is_numeric": plot_category_is_numeric,
        "data_labels": _chart_data_labels(
            plot_payload,
            chart_type,
            grouping,
            len(plot_categories),
        ),
        "grouping": grouping,
        "series": plot_series,
        "type": chart_type,
    }
    series_indices = _combo_series_indices(plot_payload, len(plot_series))
    if series_indices is not None:
        entry["series_indices"] = series_indices
    marker_size = _marker_size(plot_payload, chart_type)
    gap_width = _gap_width(plot_payload, chart_type)
    overlap = _overlap(plot_payload, chart_type)
    if chart_type == "line":
        entry["line_style"] = _line_style(plot_payload, alias_style)
        entry["marker_size"] = marker_size
    elif _first_present(
        plot_payload.get("line_style"),
        plot_payload.get("lineStyle"),
        plot_payload.get("markers"),
    ) is not None:
        raise RuntimeError(
            "Native PPTX combo line_style/markers applies to line plots only"
        )
    if chart_type == "column":
        entry["gap_width"] = gap_width
        entry["overlap"] = overlap
    return entry


def _combo_chart_data(payload: dict[str, Any]) -> dict[str, Any]:
    if "data_labels" in payload or "dataLabels" in payload:
        raise RuntimeError(
            "Native PPTX combo chart data_labels must be set on each plot or series, "
            "not at chart root"
        )
    if "plots" in payload and "chart_plots" in payload:
        raise RuntimeError(
            "Native PPTX combo chart cannot specify both plots and chart_plots"
        )
    axes = _chart_axes(
        payload,
        {"category", "secondary_category", "secondary_value", "value"},
    )
    raw_category_numeric = payload.get("category_numeric")
    if raw_category_numeric is not None and not isinstance(raw_category_numeric, bool):
        raise RuntimeError("Native PPTX combo category_numeric must be a boolean")
    primary_axis_is_date = _category_axis_is_date(axes)
    if primary_axis_is_date and raw_category_numeric is False:
        raise RuntimeError("Native PPTX combo date-axis categories must remain numeric")
    category_is_numeric = primary_axis_is_date or raw_category_numeric is True
    raw_categories = _chart_list(payload.get("categories", []), "categories")
    categories = (
        [_chart_number(item) for item in raw_categories]
        if category_is_numeric
        else [str(item) for item in raw_categories]
    )
    if not categories:
        raise RuntimeError("Native PPTX combo chart categories must be non-empty")
    raw_plots = payload.get("plots", payload.get("chart_plots"))
    if raw_plots is not None and payload.get("series") is not None:
        raise RuntimeError(
            "Native PPTX combo chart cannot specify both plots and top-level series"
        )
    plots: list[dict[str, Any]] = []

    if raw_plots is not None:
        for item in _chart_list(raw_plots, "plots"):
            if not isinstance(item, dict):
                raise RuntimeError("Native PPTX combo plots must be objects")
            _reject_unknown_chart_keys(item, _ALLOWED_COMBO_PLOT_KEYS, "plots[]")
            _reject_conflicting_aliases(item, _PLOT_ALIASES + _SERIES_ALIASES, "plots[]")
            plots.append(_combo_plot_entry(
                item,
                categories,
                category_is_numeric=category_is_numeric,
                axes=axes,
            ))
    else:
        raw_series = _chart_list(payload.get("series", []), "series")
        if not raw_series:
            raise RuntimeError("Native PPTX combo chart requires plots or typed series")
        for idx, item in enumerate(raw_series, start=1):
            if not isinstance(item, dict):
                raise RuntimeError("Native PPTX chart series entries must be objects")
            _reject_conflicting_aliases(item, _PLOT_ALIASES, "series[]")
            if not (item.get("type") or item.get("chart_type")):
                raise RuntimeError("Native PPTX combo series entries require type")
            if any(
                field in item
                for field in ("categories", "category_numeric", "series_indices")
            ):
                raise RuntimeError(
                    "Native PPTX combo typed series with plot-scoped metadata "
                    "must use plots"
                )
            typed_chart_type, typed_grouping_alias, _typed_style = _combo_plot_type(item)
            typed_grouping = (
                _chart_grouping(typed_chart_type, item, typed_grouping_alias)
                if typed_chart_type in {"area", "column", "line"}
                else None
            )
            one_series = _category_series(
                {"series": [item]},
                categories,
                chart_type=typed_chart_type,
                grouping=typed_grouping,
                typed_combo=True,
            )
            plot = _combo_plot_entry(
                item,
                categories,
                category_is_numeric=category_is_numeric,
                axes=axes,
                fallback_series=one_series,
            )
            signature = (
                plot["axis"],
                plot.get("grouping"),
                plot.get("line_style"),
                plot["type"],
            )
            previous = plots[-1] if plots else None
            previous_signature = (
                previous.get("axis"),
                previous.get("grouping"),
                previous.get("line_style"),
                previous.get("type"),
            ) if previous else None
            if (
                previous is not None
                and signature == previous_signature
                and plot.get("data_labels") == previous.get("data_labels")
            ):
                previous["series"].extend(plot["series"])
            else:
                plots.append(plot)

    if not plots:
        raise RuntimeError("Native PPTX combo chart requires at least one plot")
    if not any(plot["axis"] == "primary" for plot in plots):
        raise RuntimeError("Native PPTX combo chart requires a primary-axis plot")
    has_secondary_plot = any(plot["axis"] == "secondary" for plot in plots)
    if not has_secondary_plot and {
        "secondary_category", "secondary_value",
    }.intersection(axes):
        raise RuntimeError(
            "Native PPTX combo secondary axes require a secondary-axis plot"
        )
    series_index_groups = [plot.get("series_indices") for plot in plots]
    if any(group is not None for group in series_index_groups):
        if any(group is None for group in series_index_groups):
            raise RuntimeError(
                "Native PPTX combo series_indices must cover every plot"
            )
        flat_indices = [
            index
            for group in series_index_groups
            for index in group
        ]
        if sorted(flat_indices) != list(range(len(flat_indices))):
            raise RuntimeError(
                "Native PPTX combo series_indices must form one contiguous range"
            )
    flat_series: list[dict[str, Any]] = []
    independent_categories = any(
        plot["categories"] != categories
        or plot["category_is_numeric"] != category_is_numeric
        for plot in plots
    )
    next_column = 1
    for plot in plots:
        plot["start_index"] = len(flat_series)
        if independent_categories:
            plot["category_column"] = next_column
            plot["start_column"] = next_column + 1
            next_column += len(plot["series"]) + 1
        flat_series.extend(plot["series"])
    if not flat_series:
        raise RuntimeError("Native PPTX combo chart requires at least one series")

    # A generated area and its top edge have distinct IDs and a single editable source.
    share = payload.get("share_area_data", False)
    if not isinstance(share, bool):
        raise RuntimeError("Native PPTX combo share_area_data must be a boolean")
    if share:
        def source(plot):
            return [(item["name"], item["values"]) for item in plot["series"]]

        if (independent_categories or [p["type"] for p in plots] != ["area", "line"]
                or plots[0]["axis"] != plots[1]["axis"] or plots[0]["grouping"] != plots[1]["grouping"]
                or source(plots[0]) != source(plots[1])):
            raise RuntimeError("share_area_data requires matching area and line plots on the same axis")
        plots[1]["start_column"] = 2

    return {
        "axes": axes,
        "categories": categories,
        "category_is_numeric": category_is_numeric,
        "independent_categories": independent_categories,
        "kind": "combo",
        "plots": plots,
        "series": flat_series,
        "workbook_series": plots[0]["series"] if share else flat_series,
        "type": "combo",
    }


def _single_series_chartex_data(payload: dict[str, Any], chart_type: str) -> dict[str, Any]:
    raw_values = payload.get("values")
    raw_series = payload.get("series")
    name = None
    if raw_values is not None and raw_series is not None:
        raise RuntimeError("Native PPTX chart cannot specify both values and series")
    if raw_series is not None:
        series_list = _chart_list(raw_series, "series")
        if len(series_list) != 1:
            raise RuntimeError(
                "Native PPTX single-series ChartEx chart supports exactly one series"
            )
        first_series = series_list[0]
        if not isinstance(first_series, dict):
            raise RuntimeError("Native PPTX chart series entries must be objects")
        _reject_unknown_chart_keys(
            first_series,
            frozenset({"name", "values"}),
            "ChartEx series[]",
        )
        name = first_series.get("name")
        raw_values = first_series.get("values")
    values = [_chart_number(value) for value in _chart_list(raw_values, "values")]
    if not values:
        raise RuntimeError("Native PPTX chart values must be a non-empty list")
    data = {"kind": "chartex", "type": chart_type, "values": values}
    if name is not None and name != "":
        data["series_name"] = str(name)
    return data


def _chart_categories(payload: dict[str, Any], count: int | None = None) -> list[str]:
    if payload.get("categories") is not None and payload.get("labels") is not None:
        raise RuntimeError(
            "Native PPTX chart cannot specify both categories and labels"
        )
    raw_categories = payload.get("categories", payload.get("labels", []))
    categories = [str(item) for item in _chart_list(raw_categories, "categories")]
    if count is not None:
        if not categories:
            categories = [f"Category {idx + 1}" for idx in range(count)]
        if len(categories) != count:
            raise RuntimeError("Native PPTX chart categories length must match values length")
    elif not categories:
        raise RuntimeError("Native PPTX chart requires non-empty categories")
    return categories


def _hierarchy_levels(payload: dict[str, Any], count: int) -> list[list[str]]:
    if payload.get("levels") is not None and payload.get("categories") is not None:
        raise RuntimeError(
            "Native PPTX hierarchical chart cannot specify both levels and categories"
        )
    raw_levels = payload.get("levels")
    if raw_levels is not None:
        levels = [
            [str(value) for value in _chart_list(level, "levels[]")]
            for level in _chart_list(raw_levels, "levels")
        ]
    else:
        raw_categories = _chart_list(payload.get("categories", []), "categories")
        if raw_categories and all(isinstance(item, list) for item in raw_categories):
            path_rows = [[str(value) for value in item] for item in raw_categories]
        else:
            path_rows = [[str(item)] for item in raw_categories]
        if len(path_rows) != count:
            raise RuntimeError("Native PPTX hierarchical chart categories length must match values length")
        max_depth = max((len(row) for row in path_rows), default=0)
        levels = [
            [row[depth] if depth < len(row) else "" for row in path_rows]
            for depth in range(max_depth)
        ]

    if not levels:
        raise RuntimeError("Native PPTX hierarchical charts require levels or path categories")
    for level in levels:
        if len(level) != count:
            raise RuntimeError("Native PPTX hierarchical chart levels must match values length")
    return levels


def _treemap_parent_labels(payload: dict[str, Any]) -> str:
    _reject_conflicting_aliases(
        payload,
        (("parent_label_layout", "parent_labels"),),
        "treemap payload",
    )
    raw = payload.get("parent_label_layout", payload.get("parent_labels", "overlapping"))
    aliases = {
        "banner": "banner",
        "none": "none",
        "overlapping": "overlapping",
    }
    layout = aliases.get(_compact_key(raw))
    if not layout:
        raise RuntimeError(
            "Native PPTX treemap parent_label_layout must be one of: banner, none, overlapping"
        )
    return layout


def _chartex_chart_data(payload: dict[str, Any], chart_type: str) -> dict[str, Any]:
    if chart_type in {"sunburst", "treemap"}:
        data = _single_series_chartex_data(payload, chart_type)
        data["levels"] = _hierarchy_levels(payload, len(data["values"]))
        if chart_type == "treemap":
            data["parent_labels"] = _treemap_parent_labels(payload)
        return data

    if chart_type == "histogram":
        return _single_series_chartex_data(payload, chart_type)

    if chart_type in {"funnel", "pareto", "waterfall"}:
        data = _single_series_chartex_data(payload, chart_type)
        values = data["values"]
        data["categories"] = _chart_categories(payload, len(values))
        if chart_type == "waterfall":
            _reject_conflicting_aliases(
                payload,
                (("subtotals", "subtotal_indices"),),
                "waterfall payload",
            )
            raw_subtotals = payload.get(
                "subtotals",
                payload.get("subtotal_indices", []),
            )
            subtotals: list[int] = []
            seen_subtotals: set[int] = set()
            for value in _chart_list(raw_subtotals, "subtotals"):
                index = _chart_number(value)
                if not isinstance(index, int):
                    raise RuntimeError("Native PPTX waterfall subtotal indices must be integers")
                if index < 0 or index >= len(values):
                    raise RuntimeError(
                        "Native PPTX waterfall subtotal index is outside point range"
                    )
                if index in seen_subtotals:
                    raise RuntimeError(
                        "Native PPTX waterfall subtotal indices must be unique"
                    )
                seen_subtotals.add(index)
                subtotals.append(index)
            data["subtotals"] = subtotals
            value = _chart_axes(payload, {"value"}).get("value", {})
            if set(value) - {"kind", "position", "visible", "label_position", "major_gridlines"} or (
                value.get("position", "left") != "left" or value.get("label_position") in {"low", "high"}
            ):
                raise RuntimeError(
                    "Full axes are supported for classic charts only; waterfall accepts "
                    "axes.value.visible, label_position (none or next_to) and major_gridlines"
                )
            style = payload.get("style") or {}
            labels = _first_present(
                payload.get("show_value_axis_labels"), payload.get("showValueAxisLabels"),
                style.get("show_value_axis_labels"), style.get("showValueAxisLabels"),
            )
            if labels is not None:
                if _chart_bool(labels):
                    value.setdefault("visible", True)
                else:
                    value["label_position"] = "none"
            data["axes"] = {"value": value}
        return data

    if chart_type == "box_whisker":
        raw_series = _chart_list(payload.get("series", []), "series")
        if not raw_series:
            raise RuntimeError("Native PPTX boxWhisker chart requires non-empty series")
        series: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_series, start=1):
            if not isinstance(item, dict):
                raise RuntimeError("Native PPTX chart series entries must be objects")
            _reject_unknown_chart_keys(
                item, _ALLOWED_BOX_WHISKER_SERIES_KEYS, "boxWhisker series[]",
            )
            values = [_chart_number(value) for value in _chart_list(item.get("values", []), "series[].values")]
            if not values:
                raise RuntimeError("Native PPTX boxWhisker series values must be non-empty")
            categories = item.get("categories")
            if categories is None:
                categories = [str(item.get("name") or f"Series {idx}")] * len(values)
            categories_list = [str(value) for value in _chart_list(categories, "series[].categories")]
            if len(categories_list) != len(values):
                raise RuntimeError("Native PPTX boxWhisker series categories must match values length")
            series.append({
                "categories": categories_list,
                "name": str(item.get("name") or f"Series {idx}"),
                "values": values,
            })
        return {
            "kind": "chartex",
            "series": series,
            "type": chart_type,
        }

    raise RuntimeError(f"Native PPTX {chart_type} chart is outside current basic chart support")


def _stock_chart_data(payload: dict[str, Any]) -> dict[str, Any]:
    if _data_labels_config(payload) is not None:
        raise RuntimeError("Native PPTX stock chart data labels are outside current support")
    if payload.get("categories") is not None and payload.get("dates") is not None:
        raise RuntimeError("Native PPTX stock chart cannot specify both categories and dates")
    if payload.get("series") is not None and any(
        payload.get(field_name) is not None
        for field_name in ("open", "high", "low", "close")
    ):
        raise RuntimeError(
            "Native PPTX stock chart cannot specify both series and open/high/low/close"
        )
    axes = _chart_axes(payload, {"category", "value"})
    if "category" in axes and not _category_axis_is_date(axes):
        raise RuntimeError("Native PPTX stock chart category axis must be date")
    categories = [
        _chart_number(item)
        for item in _chart_list(payload.get("categories", payload.get("dates", [])), "categories")
    ]
    if not categories:
        raise RuntimeError("Native PPTX stock chart requires non-empty categories or dates")

    raw_series = payload.get("series")
    if raw_series is None:
        field_names = [("open", "Open"), ("high", "High"), ("low", "Low"), ("close", "Close")]
        raw_series = [
            {"name": default_name, "values": payload.get(field_name, [])}
            for field_name, default_name in field_names
        ]
    series = _category_series(
        {"series": raw_series},
        categories,
        chart_type="stock",
        grouping=None,
    )
    if len(series) != 4:
        raise RuntimeError("Native PPTX stock chart requires exactly four series: open, high, low, close")
    return {
        "axes": axes,
        "categories": categories,
        "kind": "category",
        "series": series,
        "type": "stock",
    }


def _point_values(point: Any, *, chart_type: str) -> tuple[Any, Any, Any | None]:
    if isinstance(point, dict):
        allowed = _BUBBLE_POINT_KEYS if chart_type == "bubble" else _XY_POINT_KEYS
        _reject_unknown_chart_keys(point, allowed, f"{chart_type} series[].points[]")
        _reject_conflicting_aliases(point, (("size", "bubble_size"),), "series[].points[]")
        return point.get("x"), point.get("y"), point.get("size", point.get("bubble_size"))
    if isinstance(point, (list, tuple)):
        if chart_type == "bubble":
            if len(point) != 3:
                raise RuntimeError("Native PPTX bubble chart points require exactly x, y and size")
            return point[0], point[1], point[2]
        if len(point) != 2:
            raise RuntimeError("Native PPTX scatter chart points require exactly x and y, without size")
        return point[0], point[1], None
    raise RuntimeError("Native PPTX XY chart points must be objects or arrays")


def _xy_chart_data(
    payload: dict[str, Any],
    chart_type: str,
    alias_style: str | None,
    *,
    preserve_source: bool = False,
) -> dict[str, Any]:
    if _data_labels_config(payload) is not None:
        raise RuntimeError(
            f"Native PPTX {chart_type} chart data labels are outside current support"
        )
    axes = _chart_axes(payload, {"x", "y"})
    raw_series = payload.get("series", [])
    if not isinstance(raw_series, list) or not raw_series:
        raise RuntimeError("Native PPTX XY chart requires non-empty series")

    series: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_series, start=1):
        if not isinstance(item, dict):
            raise RuntimeError("Native PPTX chart series entries must be objects")
        allowed = _BUBBLE_SERIES_KEYS if chart_type == "bubble" else _XY_SERIES_KEYS
        _reject_unknown_chart_keys(item, allowed, f"{chart_type} series[]")
        _reject_conflicting_aliases(
            item,
            (
                ("x", "xs"),
                ("y", "ys", "values"),
                ("size", "sizes", "bubble_size"),
                ("fill_opacity", "fillOpacity"),
            ),
            "XY series[]",
        )
        if item.get("points") is not None and any(
            item.get(field_name) is not None
            for field_name in ("x", "xs", "y", "ys", "values", "size", "sizes", "bubble_size")
        ):
            raise RuntimeError(
                "Native PPTX XY chart series cannot specify both points and x/y arrays"
            )

        if item.get("points") is not None:
            points = [
                _point_values(point, chart_type=chart_type)
                for point in _chart_list(item.get("points"), "series[].points")
            ]
            x_values = [_chart_number(point[0]) for point in points]
            y_values = [_chart_number(point[1]) for point in points]
            size_values = [_chart_number(point[2]) for point in points if point[2] is not None]
        else:
            x_raw = _chart_list(item.get("x", item.get("xs", [])), "series[].x")
            y_raw = _chart_list(
                item.get("y", item.get("ys", item.get("values", []))),
                "series[].y",
            )
            size_raw = _chart_list(
                item.get("size", item.get("sizes", item.get("bubble_size", []))),
                "series[].size",
            )
            x_values = [_chart_number(value) for value in x_raw]
            y_values = [_chart_number(value) for value in y_raw]
            size_values = [_chart_number(value) for value in size_raw]

        if not x_values or len(x_values) != len(y_values):
            raise RuntimeError("Native PPTX XY chart x/y values must be non-empty and same length")
        if chart_type == "bubble" and len(size_values) != len(x_values):
            raise RuntimeError("Native PPTX bubble chart requires one size per x/y value")
        if chart_type == "bubble" and not preserve_source and any(size < 0 for size in size_values):
            raise RuntimeError(
                "Native PPTX bubble chart sizes must be non-negative; negative bubbles are hidden"
            )

        series_item = {
            "name": str(item.get("name") or f"Series {idx}"),
            "x": x_values,
            "y": y_values,
        }
        if chart_type == "bubble":
            series_item["sizes"] = size_values
            opacity = _series_fill_opacity(item)
            if opacity is not None:
                series_item["fill_opacity"] = opacity
        series.append(series_item)

    scatter_style = _compact_key(payload.get("scatter_style") or alias_style or "marker")
    style_aliases = {
        "line": "line",
        "linemarker": "lineMarker",
        "markers": "marker",
        "marker": "marker",
        "smooth": "smooth",
        "smoothmarker": "smoothMarker",
    }
    if chart_type == "scatter" and scatter_style not in style_aliases:
        raise RuntimeError("Native PPTX scatter_style is unsupported")
    return {
        "axes": axes,
        "kind": "xy",
        "type": chart_type,
        "scatter_style": style_aliases.get(scatter_style, "marker"),
        "series": series,
    }


def _chart_language(payload: dict[str, Any]) -> str | None:
    if "lang" not in payload:
        return None
    try:
        return normalize_language_tag(payload["lang"])
    except LanguageTagError as exc:
        raise RuntimeError(f"Native PPTX chart lang: {exc}") from exc


def _chart_data(payload: dict[str, Any], *, preserve_source: bool = False) -> dict[str, Any]:
    if "number_format" in payload or "numberFormat" in payload:
        raise RuntimeError(
            "Native PPTX chart root number_format is unsupported; "
            "set data_labels.number_format or axes.<role>.number_format instead"
        )
    _reject_unknown_chart_keys(payload, _ALLOWED_CHART_TOP_LEVEL_KEYS, "payload")
    _reject_conflicting_aliases(
        payload,
        _PLOT_ALIASES + _SERIES_ALIASES + (
            ("of_pie_type", "ofPieType", "secondary_type"),
            ("radar_style", "radarStyle"),
        ),
        "payload",
    )
    chart_type, alias_grouping, alias_style = _chart_kind(payload)
    raw_style = payload.get("style")
    if raw_style is not None:
        if not isinstance(raw_style, dict):
            raise RuntimeError("Native PPTX chart style must be an object")
        allowed = _ALLOWED_CHART_STYLE_KEYS
        if chart_type == "waterfall":
            allowed |= _WATERFALL_STYLE_KEYS
        _reject_unknown_chart_keys(raw_style, allowed, "style")
    if _chart_language(payload) is not None and chart_type in _CHARTEX_CHART_TYPES:
        raise RuntimeError("Native PPTX chart lang is supported for classic charts only")
    if payload.get("hole_size") is not None and chart_type != "doughnut":
        raise RuntimeError(
            "Native PPTX chart hole_size is supported for doughnut charts only"
        )
    plot_area = _chart_plot_area(payload)
    if plot_area is not None and chart_type in _CHARTEX_CHART_TYPES:
        raise RuntimeError(
            "Native PPTX chart plot_area is supported for classic charts only"
        )
    if payload.get("axes") is not None and chart_type in _CHARTEX_CHART_TYPES - {"waterfall"}:
        raise RuntimeError(
            "Native PPTX chart axes are supported for classic charts only; "
            f"a ChartEx {chart_type} chart draws its own axes"
        )
    if (
        chart_type not in _CATEGORY_CHART_TYPES | {"combo", "stock"} | _XY_CHART_TYPES
        and _data_labels_config(payload) is not None
    ):
        raise RuntimeError(
            f"Native PPTX {chart_type} chart data labels are outside current support"
        )
    allowed_for_type = _COMMON_CHART_TOP_LEVEL_KEYS | _CHART_TYPE_EXTRA_TOP_LEVEL_KEYS.get(
        chart_type, frozenset(),
    )
    _reject_unknown_chart_keys(payload, allowed_for_type, f"{chart_type} payload")
    if chart_type == "combo":
        chart_data = _combo_chart_data(payload)
        chart_data["plot_area"] = plot_area
        return chart_data
    if chart_type in _CHARTEX_CHART_TYPES:
        classic_only = _CLASSIC_ONLY_STYLE_KEYS
        if chart_type == "waterfall":
            classic_only -= _GRID_COLOR_KEYS
        unsupported = sorted(classic_only.intersection(payload))
        unsupported.extend(
            f"style.{key}" for key in sorted(classic_only.intersection(raw_style or {}))
        )
        if unsupported:
            raise RuntimeError(
                f"Native PPTX chart fields {', '.join(unsupported)} are supported for classic charts only; "
                f"use companion text for axis titles and supported ChartEx {chart_type} style fields"
            )
        return _chartex_chart_data(payload, chart_type)
    if chart_type == "stock":
        chart_data = _stock_chart_data(payload)
        chart_data["plot_area"] = plot_area
        return chart_data
    if chart_type in _XY_CHART_TYPES:
        chart_data = _xy_chart_data(payload, chart_type, alias_style, preserve_source=preserve_source)
        chart_data["plot_area"] = plot_area
        return chart_data
    chart_data = _category_chart_data(
        payload,
        chart_type,
        alias_grouping,
        alias_style,
    )
    chart_data["plot_area"] = plot_area
    return chart_data


def validate_chart_payload(payload: dict[str, Any]) -> None:
    """Check a native chart payload against the export schema.

    Public contract for the pptx_to_svg importer: raises RuntimeError on any
    payload the native chart exporter cannot represent.
    """
    _chart_data(payload, preserve_source=True)


def validate_data_label_position(
    value: Any,
    chart_type: str,
    grouping: str | None,
) -> None:
    """Check a data-label position against the export schema.

    Public contract for the pptx_to_svg importer: raises RuntimeError when the
    position is not representable for the given plot.
    """
    _data_label_position(value, chart_type, grouping)
