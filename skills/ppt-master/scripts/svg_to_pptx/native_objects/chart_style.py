"""Native chart styling and companion text helpers."""

from __future__ import annotations

import math
import re
from collections import defaultdict, deque
from dataclasses import replace
from decimal import Decimal
from itertools import combinations
from typing import Any
from xml.etree import ElementTree as ET

from .marker_attributes import native_import_source, native_json_is_authoritative

from ..drawingml.context import ConvertContext, ShapeResult
from ..drawingml.theme_fonts import ThemeFontSpec, theme_font_tokens
from ..drawingml.utils import (
    EMU_PER_PX,
    _xml_escape,
    ctx_x,
    ctx_y,
    detect_text_lang,
    parse_font_family,
    px_to_emu,
    quantize_ooxml_alpha,
    text_has_rtl_characters,
    text_uses_rtl,
)
from .chart_data import (
    _DATA_LABEL_CHART_TYPES,
    _DEFAULT_CHART_COLORS,
    _category_axis_reversed,
    _chart_data,
    _data_label_flags,
    _data_label_point_overrides,
    _extract_number_format,
)
from .marker_common import (
    _FALLBACK_ANCESTOR_MATRIX,
    _FallbackShapeRecord,
    _FallbackTextRecord,
    _UNSET,
    _bool_attr,
    _bounds,
    _chart_bool,
    _clean_hex,
    _compact_key,
    _fallback_bbox,
    _fallback_concentric_circle_radii,
    _fallback_shape_records,
    _fallback_text_colors,
    _fallback_text_records,
    _fallback_visible_text_attr_values,
    _first_present,
    _font_size_hpt,
    _hex_or_none,
    _local_tag,
    _maybe_number,
    _most_common_color,
    _number,
    _normalized_fallback_text,
    _powerpoint_emu,
    _powerpoint_emu_value,
    _powerpoint_line_width_emu,
    _style_attr,
    _visible_fallback_texts,
    radar_layers_color_compatible,
)


def _chart_style_value(payload: dict[str, Any], *keys: str) -> Any:
    style = payload.get("style") if isinstance(payload.get("style"), dict) else {}
    for source in (payload, style):
        for key in keys:
            if source.get(key) is not None:
                return source.get(key)
    return None


def _chart_style_color(
    payload: dict[str, Any],
    keys: tuple[str, ...],
    default: str | None,
) -> str | None:
    raw = _chart_style_value(payload, *keys)
    if raw is None:
        return default
    if str(raw).strip().lower() in {"none", "transparent"}:
        return None
    return _hex_or_none(raw) or default


def _fallback_text_attr_values(
    elem: ET.Element,
    attr: str,
    inherited_value: str | None = None,
) -> list[str]:
    return _fallback_visible_text_attr_values(elem, attr, inherited_value)


def _most_common_value(values: list[str]) -> str | None:
    if not values:
        return None
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return max(counts.items(), key=lambda item: item[1])[0]


def _most_common_font_size(values: list[str]) -> str | None:
    if not values:
        return None
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    max_count = max(counts.values())
    candidates = [value for value, count in counts.items() if count == max_count]
    numeric_candidates = [
        (float(value), value)
        for value in candidates
        if _maybe_number(value) is not None
    ]
    if numeric_candidates:
        return min(numeric_candidates, key=lambda item: item[0])[1]
    return candidates[0]


_CHART_ROLES = {
    "axis", "grid", "legend", "bar", "column", "line", "area", "point", "series",
    "tile", "sector", "segment", "slice", "marker", "data",
}
_ROLE_ALIASES = {
    "axes": "axis", "xaxis": "axis", "yaxis": "axis", "valueaxis": "axis",
    "gridline": "grid", "gridlines": "grid",
}


def _record_has_label(record: Any, *needles: str) -> bool:
    """Read the most specific role in each identifier, preserving ancestor roles."""
    for label in record.labels:
        label = re.sub(r"\b(grid|axis)[\W_]+lines?\b", r"\1", label)
        tokens = re.findall(r"[a-z]+", label)
        if "legend" in tokens:
            if "legend" in needles:
                return True
            continue
        for token in reversed(tokens):
            role = _ROLE_ALIASES.get(token, token)
            if role not in _CHART_ROLES and role.endswith("s"):
                role = role[:-1]
            if role in _CHART_ROLES:
                if role in needles:
                    return True
                break
    return False


_VALUE_AXIS_ROLE = re.compile(r"(?:^|[^a-z])(?:value[\W_]*axis|axis[\W_]*value)(?:[^a-z]|$)")


def _is_value_axis_record(record: Any) -> bool:
    return any(_VALUE_AXIS_ROLE.search(label) for label in record.labels)


def _fallback_chart_colors(
    elem: ET.Element,
    inherited_styles: dict[str, str] | None = None,
) -> dict[str, str | None]:
    inherited_styles = inherited_styles or {}
    text_color = _most_common_color(
        _fallback_text_colors(elem, inherited_styles.get("fill"))
    )
    shape_records = _fallback_shape_records(
        elem,
        inherited_stroke=(
            inherited_styles["stroke"] if "stroke" in inherited_styles else _UNSET
        ),
    )
    stroke_colors = [record.stroke for record in shape_records if record.stroke]
    axis_colors = [
        record.stroke
        for record in shape_records
        if record.stroke and _record_has_label(record, "axis")
    ]
    grid_colors = [
        record.stroke
        for record in shape_records
        if record.stroke and _record_has_label(record, "grid")
    ]
    dominant_stroke = _most_common_color(stroke_colors)
    return {
        "text_color": text_color,
        "axis_color": _most_common_color(axis_colors) or dominant_stroke,
        "grid_color": _most_common_color(grid_colors) or dominant_stroke,
        # Which roles were read from labeled strokes; an unlabeled role fell
        # back to the marker's dominant stroke and the warning says so.
        "axis_labeled": bool(axis_colors),
        "grid_labeled": bool(grid_colors),
    }


def _inferred_chart_background(elem: ET.Element, payload: dict[str, Any]) -> str | None:
    """Require an opaque underlay that covers the frame, never just a large mark."""
    records = _fallback_shape_records(elem)
    if not records:
        return None
    first = records[0]
    if (
        first.tag != "rect" or not first.fill or first.fill_opacity not in {None, 1}
        or _record_has_label(first, *_CHART_ROLES)
    ):
        return None
    named = any(re.search(r"\b(?:bg|background|panel)\b", label) for label in first.labels)
    if named:
        return first.fill
    if len(records) == 1:
        return None
    keys = ("x", "y", "width", "height")
    frame = [payload.get(k, elem.get(f"data-pptx-{k}")) for k in keys]
    if all(value is not None for value in frame):
        x, y, w, h = (_number(value, key) for key, value in zip(keys, frame))
        bounds = x, y, x + w, y + h
    else:
        bounds = _fallback_bbox(elem, _FALLBACK_ANCESTOR_MATRIX.get())
    if bounds is None:
        return None
    x0, y0, x1, y1 = first.bounds
    return first.fill if x0 <= bounds[0] and y0 <= bounds[1] and x1 >= bounds[2] and y1 >= bounds[3] else None


def _classic_chart_style(
    payload: dict[str, Any],
    elem: ET.Element | None,
    inherited_styles: dict[str, str] | None = None,
) -> dict[str, str | None]:
    inherited_styles = inherited_styles or {}
    json_authority = elem is None or native_json_is_authoritative(elem)
    fallback_background = None if json_authority else _inferred_chart_background(elem, payload)
    fallback_colors = (
        {"text_color": None, "axis_color": None, "grid_color": None}
        if json_authority
        else _fallback_chart_colors(elem, inherited_styles)
    )
    text_color = fallback_colors["text_color"] or "404040"
    raw_font_face = _chart_style_value(payload, "font_family", "fontFamily", "font_face", "fontFace")
    fallback_font_face = (
        None
        if json_authority
        else _most_common_value(
            _fallback_text_attr_values(
                elem,
                "font-family",
                inherited_styles.get("font-family"),
            )
        )
    )
    font_face = str(raw_font_face).strip() if raw_font_face is not None else fallback_font_face
    axis_color = fallback_colors["axis_color"] or text_color
    grid_color = fallback_colors["grid_color"] or "D9DED8"
    chart_fill = _chart_style_color(
        payload,
        (
            "chart_area_fill",
            "chartAreaFill",
            "chart_fill",
            "chartFill",
            "background",
            "background_color",
            "backgroundColor",
            "fill",
        ),
        fallback_background,
    )
    return {
        "axis_color": _chart_style_color(
            payload,
            ("axis_color", "axisColor", "axis_line_color", "axisLineColor"),
            axis_color,
        ),
        "chart_fill": chart_fill,
        "grid_color": _chart_style_color(
            payload,
            ("grid_color", "gridColor", "gridline_color", "gridlineColor"),
            grid_color,
        ),
        "plot_fill": _chart_style_color(
            payload,
            ("plot_area_fill", "plotAreaFill", "plot_background", "plotBackground"),
            None,
        ),
        "text_color": _chart_style_color(
            payload,
            ("text_color", "textColor", "label_color", "labelColor", "font_color", "fontColor"),
            text_color,
        ),
        "font_face": font_face or None,
    }


def _chart_text_sizes(
    payload: dict[str, Any],
    elem: ET.Element | None = None,
    inherited_styles: dict[str, str] | None = None,
) -> dict[str, int]:
    style = payload.get("style") if isinstance(payload.get("style"), dict) else {}
    inherited_styles = inherited_styles or {}
    if elem is not None and native_json_is_authoritative(elem):
        elem = None
    fallback_font_size = (
        _most_common_font_size(
            _fallback_text_attr_values(
                elem,
                "font-size",
                inherited_styles.get("font-size"),
            )
        )
        if elem is not None else None
    )
    base_raw = _first_present(
        payload.get("font_size"),
        payload.get("chart_font_size"),
        payload.get("chartFontSize"),
        style.get("font_size"),
        style.get("chart_font_size"),
        style.get("chartFontSize"),
        fallback_font_size,
    )
    axis_raw = _first_present(
        payload.get("axis_font_size"),
        payload.get("axisFontSize"),
        payload.get("tick_font_size"),
        payload.get("tickFontSize"),
        style.get("axis_font_size"),
        style.get("axisFontSize"),
        style.get("tick_font_size"),
        style.get("tickFontSize"),
        base_raw,
    )
    axis_title_raw = _first_present(
        payload.get("axis_title_font_size"),
        payload.get("axisTitleFontSize"),
        style.get("axis_title_font_size"),
        style.get("axisTitleFontSize"),
        axis_raw,
    )
    legend_raw = _first_present(
        payload.get("legend_font_size"),
        payload.get("legendFontSize"),
        style.get("legend_font_size"),
        style.get("legendFontSize"),
        axis_raw,
    )
    title_raw = _first_present(
        payload.get("title_font_size"),
        payload.get("titleFontSize"),
        style.get("title_font_size"),
        style.get("titleFontSize"),
    )
    subtitle_raw = _first_present(
        payload.get("subtitle_font_size"),
        payload.get("subtitleFontSize"),
        style.get("subtitle_font_size"),
        style.get("subtitleFontSize"),
        base_raw,
    )
    note_raw = _first_present(
        payload.get("note_font_size"),
        payload.get("noteFontSize"),
        style.get("note_font_size"),
        style.get("noteFontSize"),
        style.get("caption_font_size"),
        style.get("captionFontSize"),
        base_raw,
    )
    return {
        "axis": _font_size_hpt(axis_raw, 12),
        "axis_title": _font_size_hpt(axis_title_raw, 12),
        "base": _font_size_hpt(base_raw, 12),
        "legend": _font_size_hpt(legend_raw, 12),
        "note": _font_size_hpt(note_raw, 12),
        "subtitle": _font_size_hpt(subtitle_raw, 12),
        "title": _font_size_hpt(title_raw, 16),
    }


def _solid_fill_xml(color: str | None) -> str:
    if not color:
        return "<a:noFill/>"
    return f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'


def _chart_area_sp_pr_xml(fill_color: str | None, prefix: str = "c") -> str:
    return f"<{prefix}:spPr>{_solid_fill_xml(fill_color)}<a:ln><a:noFill/></a:ln></{prefix}:spPr>"


def _chart_line_sp_pr_xml(color: str | None, *, width: int = 9525) -> str:
    if not color:
        line_xml = "<a:ln><a:noFill/></a:ln>"
    else:
        line_xml = (
            f'<a:ln w="{width}" cap="flat" cmpd="sng" algn="ctr">'
            f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
            "<a:round/></a:ln>"
        )
    return f"<c:spPr>{line_xml}</c:spPr>"


def _major_gridlines_xml(color: str | None) -> str:
    return f'<c:majorGridlines>{_chart_line_sp_pr_xml(color, width=6350)}</c:majorGridlines>'


_THEME_FONT_TOKEN = re.compile(r"^\+(mn|mj)-(lt|ea|cs)$")


def _font_face_xml(
    font_face: str | None,
    language: str | None = None,
    theme_font_spec: ThemeFontSpec | None = None,
    *,
    exact_font_face: bool = False,
) -> str:
    if not font_face:
        return ""
    if exact_font_face:
        # A rich table run names one literal face for all three slots.
        fonts = dict.fromkeys(("latin", "ea", "cs"), font_face)
    else:
        fonts = _font_stack_slots(font_face, language)
    # Mixed explicit tokens (including a CS-only override) own their slots.
    if theme_font_spec and not any(_THEME_FONT_TOKEN.match(face) for face in fonts.values()):
        fonts = theme_font_tokens(fonts, theme_font_spec) or fonts
    return "".join(
        f'<a:{slot} typeface="{_xml_escape(fonts[slot])}"/>'
        for slot in ("latin", "ea", "cs")
    )


def _font_stack_slots(font_face: str, language: str | None) -> dict[str, str]:
    # Imported charts keep theme font tokens such as ``+mn-lt, +mn-ea``;
    # each token owns its own slot and named faces fill the rest.
    tokens: dict[str, str] = {}
    named: list[str] = []
    for entry in font_face.split(","):
        face = entry.strip().strip("'\"")
        match = _THEME_FONT_TOKEN.match(face)
        if match:
            tokens.setdefault(match.group(2), face)
        elif face:
            named.append(face)
    fonts = parse_font_family(", ".join(named), language) if named or not tokens else {}
    latin_font = tokens.get("lt") or fonts.get("latin")
    if latin_font is None:
        latin_font = tokens.get("ea", "").replace("-ea", "-lt") or "Segoe UI"
    ea_font = tokens.get("ea") or fonts.get("ea")
    if ea_font is None:
        ea_font = latin_font.replace("-lt", "-ea")
    cs_font = tokens.get("cs") or (
        latin_font.replace("-lt", "-cs") if _THEME_FONT_TOKEN.match(latin_font) else latin_font
    )
    return {"latin": latin_font, "ea": ea_font, "cs": cs_font}


def _chart_tx_pr_xml(
    font_size: int,
    color: str | None = None,
    *,
    bold: bool = False,
    font_face: str | None = None,
    language: str | None = None,
    theme_font_spec: ThemeFontSpec | None = None,
) -> str:
    fill_xml = (
        f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
        if color else ""
    )
    bold_attr = ' b="1"' if bold else ""
    resolved_language = language or 'en-US'
    rtl_attr = ' rtl="1"' if text_uses_rtl('', language) else ''
    return (
        f"<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr{rtl_attr}>"
        f'<a:defRPr lang="{resolved_language}" sz="{font_size}"{bold_attr}>'
        f'{fill_xml}{_font_face_xml(font_face, language, theme_font_spec)}</a:defRPr>'
        f'</a:pPr><a:endParaRPr lang="{resolved_language}"/></a:p></c:txPr>'
    )


def _chart_text_entry(value: Any) -> tuple[str, dict[str, Any]] | None:
    if isinstance(value, dict):
        text = _first_present(value.get("text"), value.get("value"), value.get("content"))
        if text is None or not str(text).strip():
            return None
        return str(text).strip(), value
    if value is None or not str(value).strip():
        return None
    return str(value).strip(), {}


def _chart_title_is_bounded(payload: dict[str, Any]) -> bool:
    """Return whether the classic title requests an explicit companion box."""
    title = payload.get("title")
    return isinstance(title, dict) and _chart_companion_box(title) is not None


def _chart_text_entry_font_size(item: dict[str, Any], fallback: int) -> int:
    raw = _first_present(item.get("font_size"), item.get("fontSize"))
    if raw is None:
        return fallback
    return _font_size_hpt(raw, 12)


def _chart_text_entry_color(item: dict[str, Any], fallback: str | None) -> str | None:
    return _hex_or_none(_first_present(
        item.get("color"),
        item.get("font_color"),
        item.get("fontColor"),
    )) or fallback


def _chart_text_entry_font_face(item: dict[str, Any], fallback: str | None) -> str | None:
    raw = _first_present(
        item.get("font_family"),
        item.get("fontFamily"),
        item.get("font_face"),
        item.get("fontFace"),
    )
    if raw is None:
        return fallback
    font_face = str(raw).strip()
    return font_face or fallback


def _alpha_xml(value: Any, field_name: str = "fill_opacity") -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        raise RuntimeError(f"Native PPTX chart {field_name} must be numeric")
    try:
        alpha = float(value)
    except (TypeError, ValueError, OverflowError):
        raise RuntimeError(f"Native PPTX chart {field_name} must be numeric") from None
    if not math.isfinite(alpha):
        raise RuntimeError(f"Native PPTX chart {field_name} must be finite")
    if alpha < 0 or alpha > 1:
        raise RuntimeError(f"Native PPTX chart {field_name} must be between 0 and 1")
    return f'<a:alpha val="{quantize_ooxml_alpha(alpha)}"/>'


def _axis_title_xml(
    title: Any,
    *,
    font_size: int,
    color: str | None = None,
    font_face: str | None = None,
    primary_language: str | None = None,
    theme_font_spec: ThemeFontSpec | None = None,
) -> str:
    entry = _chart_text_entry(title)
    if entry is None:
        return ""
    text, item = entry
    font_face = _chart_text_entry_font_face(item, font_face)
    text_color = _chart_text_entry_color(item, color)
    fill_xml = (
        f'<a:solidFill><a:srgbClr val="{text_color}"/></a:solidFill>'
        if text_color else ""
    )
    lang = detect_text_lang(text, primary_language)
    rtl_attr = (
        ' rtl="1"'
        if text_uses_rtl(text, primary_language)
        else ''
    )
    run_rtl = '<a:rtl val="1"/>' if text_has_rtl_characters(text) else ''
    return (
        "<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/>"
        f'<a:p><a:pPr{rtl_attr}/><a:r><a:rPr lang="{lang}" '
        f'sz="{_chart_text_entry_font_size(item, font_size)}">'
        f"{fill_xml}{_font_face_xml(font_face, primary_language, theme_font_spec)}"
        f"{run_rtl}</a:rPr>"
        f"<a:t>{_xml_escape(text)}</a:t></a:r></a:p>"
        "</c:rich></c:tx><c:layout/><c:overlay val=\"0\"/></c:title>"
    )


_AXIS_TITLE_KEY_GROUPS = {
    "category": (
        ("category",),
        ("category_axis_title", "categoryAxisTitle"),
    ),
    "value": (
        ("value",),
        ("value_axis_title", "valueAxisTitle"),
    ),
    "x": (
        ("x",),
        ("x_axis_title", "xAxisTitle"),
    ),
    "y": (
        ("y",),
        ("y_axis_title", "yAxisTitle"),
    ),
    "secondary_value": (
        ("secondary_value", "secondaryValue"),
        ("secondary_value_axis_title", "secondaryValueAxisTitle"),
    ),
}


def _axis_titles(payload: dict[str, Any]) -> dict[str, Any]:
    style = payload.get("style") if isinstance(payload.get("style"), dict) else {}
    raw = payload.get("axis_titles", payload.get("axisTitles"))
    style_raw = style.get("axis_titles", style.get("axisTitles"))
    axis_map = raw if isinstance(raw, dict) else {}
    style_axis_map = style_raw if isinstance(style_raw, dict) else {}

    def pick(axis_keys: tuple[str, ...], root_keys: tuple[str, ...]) -> Any:
        values: list[Any] = []
        for key in root_keys:
            values.extend((
                payload.get(key),
                style.get(key),
            ))
        for key in axis_keys + root_keys:
            values.extend((
                axis_map.get(key),
                style_axis_map.get(key),
            ))
        return _first_present(*values)

    return {
        field_name: pick(axis_keys, root_keys)
        for field_name, (axis_keys, root_keys) in _AXIS_TITLE_KEY_GROUPS.items()
    }


def _metadata_text(value: Any) -> str | None:
    entry = _chart_text_entry(value)
    if entry is None:
        return None
    text, _ = entry
    return _normalized_fallback_text(text)


def _native_chart_chrome_errors(elem: ET.Element, payload: dict[str, Any]) -> list[str]:
    if native_json_is_authoritative(elem):
        return []
    fallback_texts = set(_visible_fallback_texts(elem))
    missing: list[str] = []

    for field_name in ("title", "subtitle"):
        text = _metadata_text(payload.get(field_name))
        if text and text not in fallback_texts:
            missing.append(f"{field_name}={text!r}")

    for field_name, value in _axis_titles(payload).items():
        text = _metadata_text(value)
        if text and text not in fallback_texts:
            missing.append(f"axis_titles.{field_name}={text!r}")

    if not missing:
        return []

    sample = ", ".join(missing[:5])
    suffix = "" if len(missing) <= 5 else f", and {len(missing) - 5} more"
    return [
        "Native PPTX chart metadata contains title/axis text that is not visible "
        "inside the fallback marker and would appear only after "
        f"--native-charts-and-tables: {sample}{suffix}. "
        "Use `name` for object naming, or draw the same text in the chart fallback."
    ]


def _native_chart_export_payload(
    elem: ET.Element,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    if native_import_source(elem) == "pptx" or native_json_is_authoritative(elem):
        return payload, []
    fallback_texts = set(_visible_fallback_texts(elem))
    output = payload
    messages: list[str] = []

    def mutable_payload() -> dict[str, Any]:
        nonlocal output
        if output is payload:
            output = dict(payload)
        return output

    def mutable_style(target: dict[str, Any]) -> dict[str, Any] | None:
        style = target.get("style")
        if not isinstance(style, dict):
            return None
        if target.get("style") is payload.get("style"):
            style = dict(style)
            target["style"] = style
        return style

    def drop_map_keys(source: dict[str, Any], map_key: str, keys: tuple[str, ...]) -> None:
        raw_map = source.get(map_key)
        if not isinstance(raw_map, dict):
            return
        next_map = dict(raw_map)
        for key in keys:
            next_map.pop(key, None)
        if next_map:
            source[map_key] = next_map
        else:
            source.pop(map_key, None)

    for key in ("title", "subtitle"):
        text = _metadata_text(payload.get(key))
        if text and text not in fallback_texts:
            mutable_payload().pop(key, None)
            messages.append(
                f"omitted native chart {key} {text!r} because it is not visible in the fallback"
            )

    for field_name, value in _axis_titles(payload).items():
        text = _metadata_text(value)
        if not text or text in fallback_texts:
            continue
        axis_keys, root_keys = _AXIS_TITLE_KEY_GROUPS[field_name]
        target = mutable_payload()
        for key in root_keys:
            target.pop(key, None)
        for map_key in ("axis_titles", "axisTitles"):
            drop_map_keys(target, map_key, axis_keys + root_keys)
        style = mutable_style(target)
        if style is not None:
            for key in root_keys:
                style.pop(key, None)
            for map_key in ("axis_titles", "axisTitles"):
                drop_map_keys(style, map_key, axis_keys + root_keys)
        messages.append(
            f"omitted native chart axis_titles.{field_name} {text!r} "
            "because it is not visible in the fallback"
        )

    style = payload.get("style") if isinstance(payload.get("style"), dict) else {}
    show_legend = payload.get("show_legend", style.get("show_legend", False))
    if show_legend:
        legend_texts = _legend_candidate_texts(payload)
        missing_legend = [
            text for text in legend_texts if text not in fallback_texts
        ]
        if missing_legend:
            mutable_payload()["show_legend"] = False
            sample = ", ".join(repr(text) for text in missing_legend)
            messages.append(
                "omitted native chart legend because these expected labels are "
                f"missing from the fallback: {sample}"
            )

    return output, messages


def _legend_candidate_texts(payload: dict[str, Any]) -> list[str]:
    series_values: list[str] = []
    category_values: list[str] = []
    categories = payload.get("categories")
    if isinstance(categories, list):
        category_values.extend(str(item) for item in categories if str(item).strip())
    series = payload.get("series")
    if isinstance(series, list):
        for item in series:
            if isinstance(item, dict) and item.get("name") is not None:
                series_values.append(str(item.get("name")))
    plots = payload.get("plots")
    if isinstance(plots, list):
        for plot in plots:
            if not isinstance(plot, dict):
                continue
            plot_series = plot.get("series")
            if not isinstance(plot_series, list):
                continue
            for item in plot_series:
                if isinstance(item, dict) and item.get("name") is not None:
                    series_values.append(str(item.get("name")))
    chart_type = _compact_key(payload.get("type") or payload.get("chart_type") or "")
    category_legend_types = {"pie", "doughnut", "donut", "ofpie", "pieofpie", "barofpie"}
    values = category_values if chart_type in category_legend_types else series_values
    normalized: list[str] = []
    for value in values:
        text = _normalized_fallback_text(value)
        if text:
            normalized.append(text)
    return normalized


def _native_chart_style_color_warnings(
    elem: ET.Element,
    payload: dict[str, Any],
) -> list[str]:
    inferred = _fallback_chart_colors(elem)
    fields = {
        "text_color": (
            "text_color", "textColor", "label_color", "labelColor",
            "font_color", "fontColor",
        ),
        "axis_color": (
            "axis_color", "axisColor", "axis_line_color", "axisLineColor",
        ),
        "grid_color": (
            "grid_color", "gridColor", "gridline_color", "gridlineColor",
        ),
    }
    warnings: list[str] = []
    for field_name, aliases in fields.items():
        raw = _chart_style_value(payload, *aliases)
        if raw is None:
            continue
        payload_color = _hex_or_none(raw)
        fallback_color = inferred[field_name]
        if (
            payload_color is None
            or fallback_color is None
            or payload_color == fallback_color
        ):
            continue
        message = (
            f"Native PPTX chart style.{field_name} #{payload_color} differs "
            f"from fallback dominant {field_name} #{fallback_color}; set "
            f"style.{field_name} to #{fallback_color} or repaint the fallback "
            f"so #{payload_color} is its dominant {field_name}"
        )
        label_needle = {"axis_color": "axis", "grid_color": "grid"}.get(field_name)
        if label_needle and not inferred.get(f"{label_needle}_labeled"):
            message += (
                f" (no stroke carries an id or class naming '{label_needle}', so "
                f"the marker's dominant stroke was read instead — label the "
                f"{label_needle} lines to read their own color)"
            )
        warnings.append(message)
    return warnings


def _native_chart_point_color_warnings(
    elem: ET.Element,
    payload: dict[str, Any],
    chart_data: dict[str, Any],
) -> list[str]:
    if chart_data.get("kind") != "category" or chart_data.get("type") not in {
        "bar", "column",
    }:
        return []
    series = chart_data.get("series")
    if not isinstance(series, list) or not series:
        return []
    series_colors = set(_series_palette(payload, len(series)))
    point_colors = {
        color
        for item in series
        if isinstance(item, dict)
        for color in item.get("point_colors", [])
    }
    deviations = sorted({
        record.fill
        for record in _fallback_shape_records(elem)
        if (
            record.tag == "rect"
            and record.fill is not None
            and _record_has_label(record, "bar", "column")
            and not _record_has_label(record, "legend")
            and record.fill not in series_colors
            and record.fill not in point_colors
        )
    })
    return [
        "Native PPTX chart data mark fill "
        f"#{color} deviates from its series color, but series point_colors is absent"
        for color in deviations
    ]


def _fallback_data_shapes(
    elem: ET.Element,
    *,
    include_invisible: bool = False,
) -> list[Any]:
    """Painted fallback geometry that is not axis, grid, or legend chrome."""
    return [
        record
        for record in _fallback_shape_records(elem, include_invisible=include_invisible)
        if not _record_has_label(record, "axis", "grid", "legend")
    ]


def _chart_colors(payload: dict[str, Any]) -> list[str]:
    style = payload.get("style") if isinstance(payload.get("style"), dict) else {}
    raw_colors = _first_present(style.get("colors"), payload.get("colors"))
    return (
        [_clean_hex(color, "#4472C4") for color in raw_colors]
        if isinstance(raw_colors, list) else []
    )


def _chart_color(colors: list[str], index: int) -> str:
    if index < len(colors):
        return colors[index]
    return _DEFAULT_CHART_COLORS[index % len(_DEFAULT_CHART_COLORS)]


def _series_palette(payload: dict[str, Any], series_count: int) -> list[str]:
    colors = _chart_colors(payload)
    return [_chart_color(colors, idx) for idx in range(series_count)]


def _line_marker_colors(item: dict[str, Any], line_style: str, color: str) -> list[str | None]:
    """Explicit point overrides replace the series marker, including bare points."""
    default = color if line_style == "lineMarker" else None
    overrides = item.get("point_colors")
    return [
        (overrides[idx] if overrides else default) if value is not None else None
        for idx, value in enumerate(item["values"])
    ]


def _typed_series(chart_data: dict[str, Any], chart_type: str) -> list[dict[str, Any]]:
    """Series of one plot type from a category chart or the matching combo plots."""
    if chart_data.get("kind") == "category" and chart_data.get("type") == chart_type:
        return list(chart_data.get("series") or [])
    if chart_data.get("kind") == "combo":
        return [
            item
            for plot in chart_data.get("plots") or []
            if plot.get("type") == chart_type
            for item in plot.get("series") or []
        ]
    return []


def _native_chart_line_marker_warnings(
    elem: ET.Element,
    payload: dict[str, Any],
    chart_data: dict[str, Any],
) -> list[str]:
    line_series = _typed_series(chart_data, "line")
    if not line_series:
        return []
    dots = [
        record
        for record in _fallback_data_shapes(elem)
        if record.tag in {"circle", "ellipse"} and record.fill is not None
    ]
    if not dots:
        return []
    colors = _chart_colors(payload)
    known = set()
    for plot in chart_data.get("plots") or [chart_data]:
        if plot["type"] != "line":
            continue
        for idx, item in enumerate(plot["series"], start=plot.get("start_index", 0)):
            markers = _line_marker_colors(item, plot.get("line_style", "line"), _chart_color(colors, idx))
            known.update(color for color in markers if color is not None)
    warnings: list[str] = []
    if not known:
        warnings.append(
            f"Native PPTX line chart fallback draws {len(dots)} point marker(s) "
            "but the payload has none; set chart-root line_style \"lineMarker\" "
            "(combo: per plot; marker_size in px) for every point, or series "
            "point_colors with a colour per marked point "
            "and null elsewhere"
        )
    deviations = sorted({
        record.fill for record in dots if record.fill not in known
    })
    warnings.extend(
        f"Native PPTX line marker fill #{color} deviates from its series color, "
        "but series point_colors is absent"
        for color in deviations
    )
    return warnings


def _native_chart_area_warnings(
    elem: ET.Element,
    payload: dict[str, Any],
    chart_data: dict[str, Any],
) -> list[str]:
    area_series = _typed_series(chart_data, "area")
    if not area_series:
        return []
    shapes = _fallback_data_shapes(elem)
    regions = [
        record
        for record in shapes
        if record.tag in {"path", "polygon"} and record.fill is not None
    ]
    warnings: list[str] = []
    translucent = sorted({
        record.fill_opacity
        for record in regions
        if record.fill_opacity is not None and record.fill_opacity < 1
    })
    if translucent and not any(item.get("fill_opacity") is not None for item in area_series):
        sample = ", ".join(f"{value:g}" for value in translucent[:3])
        warnings.append(
            f"Native PPTX area chart fallback fills are translucent (fill-opacity {sample}) "
            "but no area series sets fill_opacity; native areas export opaque"
        )
    if chart_data.get("kind") != "category":
        return warnings
    strokes = [
        record
        for record in shapes
        if record.tag in {"path", "polyline"} and record.fill is None and record.stroke is not None
    ]
    dots = [
        record
        for record in shapes
        if record.tag in {"circle", "ellipse"} and record.fill is not None
    ]
    outlined = any(item.get("line_width") is not None for item in area_series)
    if (strokes and not outlined) or dots:
        warnings.append(
            "Native PPTX area chart fallback draws a line"
            + (" and point markers" if dots else "")
            + " over the filled region, but an area series exports as a fill without "
            "either; give the series line_width for a same-colour outline, or use type "
            "\"combo\" with an area plot (fill_opacity) under a line plot (line_width, "
            "line_style \"lineMarker\")"
        )
    return warnings


def _native_chart_category_order_warnings(
    chart_type: str,
    categories: list[str],
    matches: dict[int, Any],
    *,
    expect_increasing: bool,
) -> list[str]:
    """Check every matched category in one pass, including uniform reversals."""
    is_bar = chart_type == "bar"
    positions = {
        idx: float(record.y if is_bar else record.x)
        for idx, record in matches.items()
    }
    ordered = sorted(positions)
    direction = 1 if expect_increasing else -1
    violations = [
        (a, b) for a, b in zip(ordered, ordered[1:])
        if direction * (positions[b] - positions[a]) < -1.0
    ]
    if not violations:
        return []
    if (
        chart_type in {"bar", "column"}
        and len(violations) == len(ordered) - 1
        and 0 in matches and len(categories) - 1 in matches
    ):
        resolved = expect_increasing if is_bar else not expect_increasing
        if is_bar:
            drawn = "bottom-up" if resolved else "top-down"
        else:
            drawn = "left-to-right" if resolved else "right-to-left"
        return [
            f"Native PPTX {chart_type} chart fallback lists categories {drawn} "
            f"({categories[0]!r} before {categories[-1]!r}) but the payload resolves "
            f"axes.category.reverse to {str(resolved).lower()}; set axes.category.reverse: "
            f"{str(not resolved).lower()}"
        ]
    first, second = violations[0]
    return [
        f"Native PPTX {chart_type} chart fallback category label order does not match "
        f"payload categories: {categories[first]!r} and {categories[second]!r} are out of order"
    ]


def _fallback_bar_clusters(
    elem: ET.Element,
    chart_data: dict[str, Any],
) -> tuple[float, dict[int, list[tuple[float, float]]]] | None:
    """Fallback bars grouped by category slot: slot size plus (low, high) edges per slot."""
    chart_type = chart_data.get("type")
    plot_area = chart_data.get("plot_area")
    if chart_data.get("kind") != "category" or chart_type not in {"bar", "column"}:
        return None
    if not isinstance(plot_area, dict):
        return None
    categories = chart_data.get("categories") or []
    if not categories or not chart_data.get("series"):
        return None
    px, py = float(plot_area["x"]), float(plot_area["y"])
    pw, ph = float(plot_area["width"]), float(plot_area["height"])
    along = 0 if chart_type == "column" else 1  # axis index that carries the categories
    origin = px if along == 0 else py
    extent = pw if along == 0 else ph
    slot = extent / len(categories)
    clusters: dict[int, list[tuple[float, float]]] = {}
    for record in _fallback_data_shapes(elem):
        if record.tag != "rect" or record.fill is None:
            continue
        x0, y0, x1, y1 = record.bounds
        if (x1 - x0) * (y1 - y0) >= 0.9 * pw * ph:
            continue
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if not (px <= cx <= px + pw and py <= cy <= py + ph):
            continue
        low, high = (x0, x1) if along == 0 else (y0, y1)
        index = min(len(categories) - 1, max(0, int((((low + high) / 2) - origin) // slot)))
        clusters.setdefault(index, []).append((low, high))
    if not clusters:
        return None
    return slot, clusters


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def _inferred_bar_gap_width(
    elem: ET.Element,
    chart_data: dict[str, Any],
) -> int | None:
    """Read the bar/column gap width from fallback bars inside a known plot area.

    PowerPoint's gapWidth is the empty slot share as a percentage of one bar
    width; the fallback slot is the plot extent divided by the category count.
    """
    grouped = _fallback_bar_clusters(elem, chart_data)
    if grouped is None:
        return None
    slot, clusters = grouped
    cluster = _median([
        max(high for _, high in edges) - min(low for low, _ in edges)
        for edges in clusters.values()
    ])
    if cluster <= 0:
        return None
    if cluster >= slot:
        return 0
    clustered = chart_data.get("grouping") == "clustered"
    bars_per_cluster = len(chart_data.get("series") or []) if clustered else 1
    bar_width = cluster / bars_per_cluster
    return max(0, min(500, int(round((slot - cluster) / bar_width * 100))))


def _inferred_bar_overlap(
    elem: ET.Element,
    chart_data: dict[str, Any],
) -> int | None:
    """Read clustered bar overlap: the share of one bar that the next bar covers (negative = gap)."""
    if chart_data.get("grouping") != "clustered" or len(chart_data.get("series") or []) < 2:
        return None
    grouped = _fallback_bar_clusters(elem, chart_data)
    if grouped is None:
        return None
    _, clusters = grouped
    pitches: list[float] = []
    widths: list[float] = []
    for edges in clusters.values():
        ordered = sorted(edges)
        if len(ordered) < 2:
            continue
        widths.extend(high - low for low, high in ordered)
        pitches.extend(
            ordered[idx + 1][0] - ordered[idx][0] for idx in range(len(ordered) - 1)
        )
    if not pitches or not widths:
        return None
    bar_width = _median(widths)
    if bar_width <= 0:
        return None
    return max(-100, min(100, int(round((bar_width - _median(pitches)) / bar_width * 100))))


def _inferred_cross_between(
    elem: ET.Element,
    chart_data: dict[str, Any],
) -> str | None:
    """Read whether fallback line/area points sit between ticks or on the axis edge.

    The first data point of a category line/area starts either half a slot
    inside the plot (``between``) or on the plot edge (``midCat``).
    """
    chart_type = chart_data.get("type")
    plot_area = chart_data.get("plot_area")
    if chart_data.get("kind") != "category" or chart_type not in {"area", "line"}:
        return None
    if not isinstance(plot_area, dict):
        return None
    categories = chart_data.get("categories") or []
    if len(categories) < 2:
        return None
    px, pw = float(plot_area["x"]), float(plot_area["width"])
    slot = pw / len(categories)
    starts = [
        record.bounds[0]
        for record in _fallback_data_shapes(elem)
        if record.tag in {"path", "polygon", "polyline"}
        and (record.bounds[2] - record.bounds[0]) >= slot
    ]
    if not starts:
        return None
    start = min(starts)
    return "midCat" if abs(start - px) < abs(start - (px + slot / 2)) else "between"


def _merged_radar_contours(
    shapes: list[Any],
    *,
    expected_count: int = 0,
) -> list[dict[str, Any]]:
    """Combine color-compatible complementary fill/stroke layers and duplicate hidden layers."""
    raw_entries: list[dict[str, Any]] = []
    for record in shapes:
        if record.tag not in {"path", "polygon", "polyline"}:
            continue
        visible_fill = record.fill is not None or record.fill_is_paint_server
        visible_stroke = (
            (record.stroke is not None or record.stroke_is_paint_server)
            and record.stroke_width_emu > 0
        )
        raw_entries.append({
            "fill_color": record.fill if record.fill is not None else None,
            "fill_colors": record.fill_colors if visible_fill else frozenset(),
            "fill_is_paint_server": record.fill_is_paint_server if visible_fill else False,
            "fill_alpha_range": record.fill_alpha_range if visible_fill else None,
            "fill_opacity": (
                float(record.fill_opacity)
                if visible_fill and record.fill_opacity is not None
                else (1.0 if visible_fill else 0.0)
            ),
            "has_fill": visible_fill,
            "stroke_color": record.stroke if (visible_stroke and record.stroke is not None) else None,
            "stroke_colors": record.stroke_colors if visible_stroke else frozenset(),
            "stroke_is_paint_server": record.stroke_is_paint_server if visible_stroke else False,
            "stroke_alpha_range": record.stroke_alpha_range if visible_stroke else None,
            "stroke_width": record.stroke_width_px if visible_stroke else 0.0,
            "stroke_width_emu": record.stroke_width_emu if visible_stroke else 0,
            "stroke_opacity": (
                float(record.stroke_opacity)
                if visible_stroke and record.stroke_opacity is not None
                else (1.0 if visible_stroke else 0.0)
            ),
            "has_stroke": visible_stroke,
            "stroke_width_explicit": record.stroke_width_explicit if visible_stroke else False,
            "geometry_key": record.geometry_key,
        })
    if expected_count > 0 and len(raw_entries) <= expected_count:
        return raw_entries

    contours: list[dict[str, Any]] = []
    by_geom: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    remaining_excess = (
        len(raw_entries) - expected_count if expected_count > 0 else len(raw_entries)
    )
    for entry in raw_entries:
        geom_key = entry["geometry_key"]
        fill_only = entry["has_fill"] and not entry["has_stroke"]
        stroke_only = entry["has_stroke"] and not entry["has_fill"]
        invisible = not entry["has_fill"] and not entry["has_stroke"]
        if remaining_excess > 0 and geom_key is not None:
            peers = by_geom[geom_key]
            if invisible and peers:
                # Fold redundant hidden duplicate over an existing identical contour.
                remaining_excess -= 1
                continue
            if fill_only:
                match = next(
                    (
                        peer for peer in peers
                        if peer["has_stroke"] and not peer["has_fill"]
                        and radar_layers_color_compatible(entry["fill_colors"], peer["stroke_colors"])
                    ),
                    None,
                )
                if match is not None:
                    match["has_fill"] = True
                    match["fill_color"] = entry["fill_color"]
                    match["fill_colors"] = entry["fill_colors"]
                    match["fill_is_paint_server"] = entry["fill_is_paint_server"]
                    match["fill_alpha_range"] = entry["fill_alpha_range"]
                    match["fill_opacity"] = entry["fill_opacity"]
                    remaining_excess -= 1
                    continue
            if stroke_only:
                match = next(
                    (
                        peer for peer in peers
                        if peer["has_fill"] and not peer["has_stroke"]
                        and radar_layers_color_compatible(peer["fill_colors"], entry["stroke_colors"])
                    ),
                    None,
                )
                if match is not None:
                    match["has_stroke"] = True
                    match["stroke_color"] = entry["stroke_color"]
                    match["stroke_colors"] = entry["stroke_colors"]
                    match["stroke_is_paint_server"] = entry["stroke_is_paint_server"]
                    match["stroke_alpha_range"] = entry["stroke_alpha_range"]
                    match["stroke_width"] = entry["stroke_width"]
                    match["stroke_width_emu"] = entry["stroke_width_emu"]
                    match["stroke_opacity"] = entry["stroke_opacity"]
                    match["stroke_width_explicit"] = entry["stroke_width_explicit"]
                    remaining_excess -= 1
                    continue
            if not invisible:
                hidden_peer = next(
                    (c for c in peers if not c["has_fill"] and not c["has_stroke"]),
                    None,
                )
                if hidden_peer is not None:
                    hidden_peer.update(entry)
                    remaining_excess -= 1
                    continue
        contours.append(entry)
        if geom_key is not None:
            by_geom[geom_key].append(entry)
    return contours


def _radar_contour_color(contour: dict[str, Any], palette_set: set[str]) -> str | None:
    colors = contour["fill_colors"] | contour["stroke_colors"]
    if not colors:
        return None
    in_palette = colors & palette_set
    if len(in_palette) == 1:
        return next(iter(in_palette))
    for single in (contour["fill_color"], contour["stroke_color"]):
        if single and single in palette_set:
            return single
    if in_palette:
        return sorted(in_palette)[0]
    for single in (contour["fill_color"], contour["stroke_color"]):
        if single:
            return single
    return sorted(colors)[0]


def _radar_fill_layer_warnings(
    idx: int,
    contour: dict[str, Any],
    pl_op: float,
) -> list[str]:
    pl_alpha = quantize_ooxml_alpha(pl_op)
    if contour["has_fill"] and contour["fill_alpha_range"] is not None:
        lo_a, hi_a = contour["fill_alpha_range"]
        if lo_a == hi_a:
            fb_label = f"{lo_a / 100000:g}"
        else:
            fb_label = f"{lo_a / 100000:g}..{hi_a / 100000:g}"
        if pl_alpha == 0:
            return [
                f"Native PPTX radarFilled series {idx} fallback has visible fill "
                f"(fill-opacity {fb_label}), but payload fill_opacity (0) exports no visible fill"
            ]
        if lo_a <= pl_alpha <= hi_a:
            return []
        return [
            f"Native PPTX radarFilled series {idx} fallback fill-opacity ({fb_label}) "
            f"differs from payload fill_opacity ({pl_op:g})"
        ]
    if not contour["has_fill"]:
        if pl_alpha != 0:
            return [
                f"Native PPTX radarFilled series {idx} fallback fill-opacity (0) "
                f"differs from payload fill_opacity ({pl_op:g})"
            ]
        return []
    fb_op = contour["fill_opacity"]
    if quantize_ooxml_alpha(fb_op) != pl_alpha:
        return [
            f"Native PPTX radarFilled series {idx} fallback fill-opacity ({fb_op:g}) "
            f"differs from payload fill_opacity ({pl_op:g})"
        ]
    return []


def _radar_stroke_layer_warnings(
    idx: int,
    contour: dict[str, Any],
    pl_w: Any,
    *,
    is_filled: bool,
) -> list[str]:
    warnings: list[str] = []
    chart_label = "radarFilled" if is_filled else "radar"
    stroke_min_alpha = (
        contour["stroke_alpha_range"][0]
        if contour.get("stroke_alpha_range") is not None
        else quantize_ooxml_alpha(contour["stroke_opacity"])
    )
    if is_filled:
        if contour["has_stroke"]:
            if pl_w is None:
                warnings.append(
                    f"Native PPTX radarFilled series {idx} fallback draws an outline, "
                    "but payload omits line_width and exports without an outline"
                )
            else:
                if contour["stroke_width_emu"] != _powerpoint_line_width_emu(float(pl_w), "line_width"):
                    warnings.append(
                        f"Native PPTX radarFilled series {idx} fallback stroke-width ({contour['stroke_width']:g}) "
                        f"differs from payload line_width ({float(pl_w):g})"
                    )
                if stroke_min_alpha < 100000:
                    warnings.append(
                        f"Native PPTX {chart_label} series {idx} fallback stroke is translucent "
                        f"(stroke-opacity {stroke_min_alpha / 100000:g}), which native radar exports opaque"
                    )
        elif pl_w is not None:
            warnings.append(
                f"Native PPTX radarFilled series {idx} payload sets line_width "
                "but fallback polygon has no visible outline"
            )
    else:
        if not contour["has_stroke"]:
            warnings.append(
                f"Native PPTX radar series {idx} fallback has no visible outline, "
                "but native radar exports a stroked series line"
            )
        else:
            if pl_w is None:
                if contour["stroke_width_explicit"]:
                    warnings.append(
                        f"Native PPTX radar series {idx} fallback stroke-width ({contour['stroke_width']:g}) "
                        "is not projected because payload omits line_width"
                    )
            elif contour["stroke_width_emu"] != _powerpoint_line_width_emu(float(pl_w), "line_width"):
                warnings.append(
                    f"Native PPTX radar series {idx} fallback stroke-width ({contour['stroke_width']:g}) "
                    f"differs from payload line_width ({float(pl_w):g})"
                )
            if stroke_min_alpha < 100000:
                warnings.append(
                    f"Native PPTX {chart_label} series {idx} fallback stroke is translucent "
                    f"(stroke-opacity {stroke_min_alpha / 100000:g}), which native radar exports opaque"
                )
    return warnings


def _radar_series_style_warnings(
    idx: int,
    contour: dict[str, Any],
    item: dict[str, Any],
    *,
    is_filled: bool,
) -> list[str]:
    warnings: list[str] = []
    if is_filled:
        pl_op = 1.0 if item.get("fill_opacity") is None else float(item["fill_opacity"])
        warnings.extend(_radar_fill_layer_warnings(idx, contour, pl_op))
    warnings.extend(
        _radar_stroke_layer_warnings(idx, contour, item.get("line_width"), is_filled=is_filled)
    )
    return warnings


def _radar_multi_layer_warnings(
    idx: int,
    layers: list[dict[str, Any]],
    item: dict[str, Any],
    *,
    is_filled: bool,
) -> list[str]:
    """Validate every visible fill and stroke layer belonging to one series."""
    warnings: list[str] = []
    seen: set[str] = set()

    def add(items: list[str]) -> None:
        for msg in items:
            if msg not in seen:
                seen.add(msg)
                warnings.append(msg)

    fill_layers = [c for c in layers if c["has_fill"]]
    stroke_layers = [c for c in layers if c["has_stroke"]]
    if is_filled:
        pl_op = 1.0 if item.get("fill_opacity") is None else float(item["fill_opacity"])
        if not fill_layers:
            add(_radar_fill_layer_warnings(idx, {"has_fill": False, "fill_alpha_range": None}, pl_op))
        else:
            for layer in fill_layers:
                add(_radar_fill_layer_warnings(idx, layer, pl_op))
    pl_w = item.get("line_width")
    if not stroke_layers:
        add(_radar_stroke_layer_warnings(
            idx,
            {"has_stroke": False, "stroke_opacity": 0.0, "stroke_alpha_range": None},
            pl_w,
            is_filled=is_filled,
        ))
    else:
        for layer in stroke_layers:
            add(_radar_stroke_layer_warnings(idx, layer, pl_w, is_filled=is_filled))
    return warnings


def _native_chart_radar_style_warnings(
    elem: ET.Element,
    payload: dict[str, Any],
    chart_data: dict[str, Any],
) -> list[str]:
    """Keep filled radar opacity and radar stroke widths aligned with the SVG fallback."""
    series = chart_data.get("series") if isinstance(chart_data.get("series"), list) else []
    if not series:
        return []
    is_filled = chart_data.get("radar_style") == "filled"
    palette = _series_palette(payload, len(series))
    palette_set = set(palette)
    contours = _merged_radar_contours(
        _fallback_data_shapes(elem, include_invisible=True),
        expected_count=len(series),
    )
    if len(contours) > len(series):
        # Drop unlabeled chrome rings (polygons whose visible colors are all outside the series palette).
        series_colored = [
            c for c in contours
            if (
                not (c["has_fill"] or c["has_stroke"])
                or bool((c["fill_colors"] | c["stroke_colors"]) & palette_set)
                or (c["fill_is_paint_server"] and not c["fill_colors"])
                or (c["stroke_is_paint_server"] and not c["stroke_colors"])
            )
        ]
        if 0 < len(series_colored) <= len(series):
            contours = series_colored
    if not contours:
        if not is_filled:
            return [
                "Native PPTX radar fallback draws no series outline, "
                "but native radar exports stroked series line(s)"
            ]
        if any(
            quantize_ooxml_alpha(1.0 if item.get("fill_opacity") is None else float(item["fill_opacity"])) > 0
            or item.get("line_width") is not None
            for item in series
        ):
            return [
                "Native PPTX radarFilled fallback draws no series contour, "
                "but payload exports visible series fill or outline"
            ]
        return []

    # Always prefer unambiguous series-color pairing so paint order cannot swap series styles.
    matched: dict[int, dict[str, Any]] = {}
    matched_multi: dict[int, list[dict[str, Any]]] = {}
    used_contour_ids: set[int] = set()
    color_to_series: dict[str, list[int]] = defaultdict(list)
    for s_idx, color in enumerate(palette):
        color_to_series[color].append(s_idx)
    color_to_contours: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    for c_idx, contour in enumerate(contours):
        color = _radar_contour_color(contour, palette_set)
        if color:
            color_to_contours[color].append((c_idx, contour))
    for color, s_indices in color_to_series.items():
        c_list = color_to_contours.get(color, [])
        if len(s_indices) == len(c_list):
            for s_idx, (c_idx, contour) in zip(s_indices, c_list):
                matched[s_idx] = contour
                used_contour_ids.add(c_idx)
        elif len(s_indices) == 1 and len(c_list) > 1:
            s_idx = s_indices[0]
            matched_multi[s_idx] = [contour for _, contour in c_list]
            used_contour_ids.update(c_idx for c_idx, _ in c_list)

    unmatched_series = [
        s_idx for s_idx in range(len(series))
        if s_idx not in matched and s_idx not in matched_multi
    ]
    unmatched_contours = [
        contour for c_idx, contour in enumerate(contours) if c_idx not in used_contour_ids
    ]
    # If surplus unmatched contours are hidden duplicates, collapse excess hidden entries
    # while preserving relative order so every remaining series is checked individually.
    if unmatched_series and len(unmatched_contours) > len(unmatched_series):
        visible_count = sum(1 for c in unmatched_contours if c["has_fill"] or c["has_stroke"])
        if visible_count <= len(unmatched_series):
            hidden_budget = len(unmatched_series) - visible_count
            reduced: list[dict[str, Any]] = []
            for contour in unmatched_contours:
                if contour["has_fill"] or contour["has_stroke"]:
                    reduced.append(contour)
                elif hidden_budget > 0:
                    reduced.append(contour)
                    hidden_budget -= 1
            unmatched_contours = reduced
    if unmatched_series and len(unmatched_contours) == len(unmatched_series):
        for s_idx, contour in zip(unmatched_series, unmatched_contours):
            matched[s_idx] = contour
        unmatched_series = []
        unmatched_contours = []

    warnings: list[str] = []
    for s_idx in range(len(series)):
        if s_idx in matched:
            warnings.extend(
                _radar_series_style_warnings(
                    s_idx + 1, matched[s_idx], series[s_idx], is_filled=is_filled
                )
            )
            continue
        if s_idx in matched_multi:
            warnings.extend(
                _radar_multi_layer_warnings(
                    s_idx + 1, matched_multi[s_idx], series[s_idx], is_filled=is_filled
                )
            )
            continue

    if unmatched_series:
        visible_unmatched = [
            c for c in unmatched_contours if c["has_fill"] or c["has_stroke"]
        ]
        required_visible = [
            s_idx for s_idx in unmatched_series
            if (not is_filled)
            or quantize_ooxml_alpha(
                1.0 if series[s_idx].get("fill_opacity") is None else float(series[s_idx]["fill_opacity"])
            ) > 0
            or series[s_idx].get("line_width") is not None
        ]
        seen_unmatched: set[str] = set()

        def add_unmatched(items: list[str]) -> None:
            for msg in items:
                if msg not in seen_unmatched:
                    seen_unmatched.add(msg)
                    warnings.append(msg)

        if len(visible_unmatched) < len(required_visible):
            chart_label = "radarFilled" if is_filled else "radar"
            add_unmatched([
                f"Native PPTX {chart_label} fallback has only {len(visible_unmatched)} visible contour(s) "
                f"for {len(required_visible)} series exporting visible fill or outline"
            ])

        def candidate_series_for(contour: dict[str, Any]) -> list[int]:
            color = _radar_contour_color(contour, palette_set)
            if color:
                same_color = [s_idx for s_idx in unmatched_series if palette[s_idx] == color]
                if same_color:
                    return same_color
            return unmatched_series

        # Every visible unmatched contour must match the style of at least one candidate series.
        for contour in visible_unmatched:
            candidates = candidate_series_for(contour)
            per_candidate = [
                _radar_series_style_warnings(
                    s_idx + 1, contour, series[s_idx], is_filled=is_filled
                )
                for s_idx in candidates
            ]
            if all(per_candidate):
                add_unmatched(per_candidate[0])

        # Every unmatched series must also have a distinct style-compatible contour.
        if unmatched_contours:
            compat: dict[int, list[int]] = {}
            for s_idx in unmatched_series:
                edges: list[int] = []
                for c_idx, contour in enumerate(unmatched_contours):
                    if (
                        s_idx in candidate_series_for(contour)
                        and not _radar_series_style_warnings(
                            s_idx + 1, contour, series[s_idx], is_filled=is_filled
                        )
                    ):
                        edges.append(c_idx)
                compat[s_idx] = edges

            match_contour_to_series: dict[int, int] = {}

            def augment(s_idx: int, visited: set[int]) -> bool:
                for c_idx in compat.get(s_idx, ()):
                    if c_idx in visited:
                        continue
                    visited.add(c_idx)
                    owner = match_contour_to_series.get(c_idx)
                    if owner is None or augment(owner, visited):
                        match_contour_to_series[c_idx] = s_idx
                        return True
                return False

            matched_unmatched_series: set[int] = set()
            for s_idx in unmatched_series:
                if augment(s_idx, set()):
                    matched_unmatched_series.add(s_idx)

            for s_idx in unmatched_series:
                if s_idx in matched_unmatched_series:
                    continue
                same_color_contours = [
                    c for c in unmatched_contours if s_idx in candidate_series_for(c)
                ]
                pool = same_color_contours or unmatched_contours
                for contour in pool:
                    msgs = _radar_series_style_warnings(
                        s_idx + 1, contour, series[s_idx], is_filled=is_filled
                    )
                    if msgs:
                        add_unmatched(msgs)
                        break
    return warnings


def _native_chart_radial_warnings(
    elem: ET.Element,
    payload: dict[str, Any],
    chart_data: dict[str, Any],
) -> list[str]:
    if chart_data.get("kind") != "category" or chart_data.get("type") != "radar":
        return []
    warnings = _native_chart_radar_style_warnings(elem, payload, chart_data)
    radii = _fallback_concentric_circle_radii(elem)
    if len(radii) < 2:
        return warnings
    if payload.get("plot_area") is None:
        warnings.append(
            "Native PPTX radial chart plot area is visible in the fallback, but "
            "classic payload has no plot_area"
        )
    axes = chart_data.get("axes") if isinstance(chart_data.get("axes"), dict) else {}
    value_axis = axes.get("value") if isinstance(axes.get("value"), dict) else {}
    if not all(value_axis.get(field) is not None for field in (
        "minimum", "maximum", "major_unit",
    )):
        warnings.append(
            f"Native PPTX radial chart has {len(radii)} countable radial gridlines, "
            "but payload has no complete axes.value minimum/maximum/major_unit scale"
        )
    return warnings


def _native_chart_tile_color_warnings(
    elem: ET.Element,
    payload: dict[str, Any],
    chart_data: dict[str, Any],
) -> list[str]:
    if chart_data.get("kind") != "chartex" or chart_data.get("type") not in {
        "sunburst", "treemap",
    }:
        return []
    values = chart_data.get("values")
    if not isinstance(values, list) or not values:
        return []
    all_shapes = _fallback_shape_records(elem)
    tile_shapes = [
        record
        for record in all_shapes
        if (
            record.fill is not None
            and record.tag in {"path", "polygon", "rect"}
            and _record_has_label(record, "tile", "sector", "segment", "slice")
            and not _record_has_label(record, "legend")
        )
    ]
    if len(tile_shapes) < len(values):
        return []
    fallback_colors = [record.fill for record in tile_shapes[:len(values)]]
    style = payload.get("style") if isinstance(payload.get("style"), dict) else {}
    raw_colors = _first_present(style.get("colors"), payload.get("colors"))
    payload_colors = (
        [_clean_hex(color, "#4472C4") for color in raw_colors]
        if isinstance(raw_colors, list)
        else []
    )
    if fallback_colors == payload_colors:
        return []
    return [
        "Native PPTX ChartEx tile color sequence not projected: fallback has "
        f"{len(fallback_colors)} colors, payload style.colors has "
        f"{len(payload_colors)}"
    ]


def _chart_projection_text_variants(value: Any) -> set[str]:
    text = _normalized_fallback_text(value)
    variants = {text} if text else set()
    numeric = _maybe_number(value)
    if numeric is not None and numeric.is_integer():
        variants.add(str(int(numeric)))
    return variants


_NUMBER_FORMAT_RE = re.compile(
    r'^(?:"(?P<prefix>[^"]*)")?(#,##|#|0)?(0*)(?:\.(0+))?(%?)(?:"(?P<suffix>[^"]*)")?$'
)


def _format_number_like_excel(number: float, number_format: str) -> str | None:
    """Render ``number`` the way PowerPoint shows a plain Excel format code.

    Covers the codes a chart payload realistically writes — ``0``, ``0.0``,
    ``0.00``, ``#,##0``, ``#,##0.0``, their ``%`` forms, and a quoted literal
    prefix or suffix such as ``"$"#,##0`` or ``0.0"%"`` (a literal percent
    sign does not scale the value). Anything else returns ``None`` so the
    caller keeps only the literal variants.
    """
    match = _NUMBER_FORMAT_RE.match(number_format.strip())
    if match is None:
        return None
    prefix = match.group("prefix") or ""
    suffix = match.group("suffix") or ""
    grouping, _integers, decimals, percent = match.groups()[1:5]
    value = Decimal(str(number))
    if percent:
        value *= 100
    digits = len(decimals or "")
    text = f"{value:,.{digits}f}" if grouping == "#,##" else f"{value:.{digits}f}"
    return f"{prefix}{text}{'%' if percent else ''}{suffix}"


def _point_data_label_projection(
    config: dict[str, Any],
    point: dict[str, Any],
) -> tuple[bool, str | None, str | None]:
    """Resolve numeric visibility independently of any explicit custom text."""
    if point.get("delete") is True:
        return False, None, None
    if not _data_label_flags(config, point)["show_value"]:
        return False, None, point.get("text")
    number_format = _extract_number_format(point, _extract_number_format(config))
    return True, number_format, point.get("text")


def _chart_number_formats(chart_data: dict[str, Any]) -> list[str]:
    """Collect number formats only from normalized plots, series and axes."""
    formats: list[str] = []

    def add(container: Any) -> None:
        fmt = _extract_number_format(container)
        if fmt and fmt not in formats:
            formats.append(fmt)

    for plot in chart_data.get("plots") or [chart_data]:
        for owner in (plot, *(plot.get("series") or [])):
            labels = owner.get("data_labels")
            if isinstance(labels, dict):
                add(labels)
                for point in labels.get("points") or []:
                    add(point)
    for axis in (chart_data.get("axes") or {}).values():
        add(axis)
    return formats


def _axis_ticks(config):
    """Project the decimal step written to OOXML without a fixed rounding cutoff."""
    limits = [_maybe_number(config.get(key)) for key in ("minimum", "maximum", "major_unit")]
    if None in limits or limits[2] <= 0:
        return
    minimum, maximum, step = (Decimal(str(n)) for n in limits)
    for index in range(1000):
        value = minimum + index * step
        if value > maximum + step * Decimal("1e-6"):
            break
        yield float(value)


def _chart_projected_texts(
    payload: dict[str, Any],
    chart_data: dict[str, Any],
    *,
    include_companions: bool = True,
) -> set[str]:
    projected: set[str] = set()

    def add_plain(value: Any, fmt: str | None = None) -> None:
        if isinstance(value, list):
            for item in value:
                add_plain(item, fmt)
            return
        projected.update(_chart_projection_text_variants(value))
        if fmt is not None:
            numeric = _maybe_number(value)
            if numeric is not None:
                formatted = _format_number_like_excel(numeric, fmt)
                if formatted:
                    projected.add(formatted)

    axes = chart_data.get("axes") if isinstance(chart_data.get("axes"), dict) else {}
    pie_family = chart_data["type"] in {"pie", "doughnut", "of_pie"}
    if _chart_style_value(payload, "show_legend"):
        add_plain(_legend_candidate_texts(payload))

    def visible_axis(role: str) -> bool:
        config = axes.get(role, {})
        return config.get("visible", role != "secondary_category") and config.get("label_position") != "none"

    def add_series_list(owner: dict[str, Any]) -> None:
        cat_role = "secondary_category" if owner.get("axis") == "secondary" else "category"
        categories = owner.get("categories") or []
        if not pie_family and visible_axis(cat_role):
            add_plain(categories, _extract_number_format(axes.get(cat_role)))
        for item in owner.get("series") or []:
            if not isinstance(item, dict):
                continue
            if "categories" in item:
                add_plain(item.get("categories"))
            vals = item.get("values")
            if owner["type"] not in _DATA_LABEL_CHART_TYPES:
                continue
            labels = item.get("data_labels", owner.get("data_labels"))
            if not isinstance(vals, list) or labels is None:
                continue
            overrides = _data_label_point_overrides(
                labels, owner["type"], owner.get("grouping"), len(vals),
            )
            for idx, value in enumerate(vals):
                point = overrides.get(idx, {})
                if value is None or point.get("delete") is True:
                    continue
                flags = _data_label_flags(labels, point)
                if flags["show_category"] and idx < len(categories):
                    add_plain(categories[idx])
                if flags["show_series"]:
                    add_plain(item.get("name"))
                show_value, number_format, custom_text = _point_data_label_projection(
                    labels, point,
                )
                if show_value and value is not None:
                    add_plain(value, number_format)
                if custom_text:
                    projected.add(_normalized_fallback_text(custom_text))

    add_plain(chart_data.get("levels"))
    if chart_data["type"] in {"treemap", "sunburst", "waterfall", "funnel"}:
        add_plain(chart_data.get("values"))

    if chart_data.get("kind") == "combo":
        for plot in chart_data.get("plots") or []:
            if not isinstance(plot, dict):
                continue
            add_series_list(plot)
    else:
        add_series_list(chart_data)

    for field_name in ("title", "subtitle"):
        text = _metadata_text(payload.get(field_name))
        if text:
            projected.add(text)
    for value in _axis_titles(payload).values():
        text = _metadata_text(value)
        if text:
            projected.add(text)
    if include_companions:
        for item in _chart_companion_entries(payload, include_title=True, include_subtitle=True):
            projected.update(_chart_projection_text_variants(item.get("text")))

    for role, config in axes.items():
        if not isinstance(config, dict) or not visible_axis(role):
            continue
        axis_fmt = _extract_number_format(config)
        for value in _axis_ticks(config):
            add_plain(value, axis_fmt)
    return projected


def _native_chart_reverse_text_warnings(
    elem: ET.Element,
    payload: dict[str, Any],
    chart_data: dict[str, Any],
) -> list[str]:
    projected = _chart_projected_texts(payload, chart_data)
    missing: list[str] = []
    for record in _fallback_text_records(elem):
        if record.text not in projected and record.text not in missing:
            missing.append(record.text)
    if not missing:
        return []
    sample = ", ".join(repr(text) for text in missing[:8])
    suffix = "" if len(missing) <= 8 else f", and {len(missing) - 8} more"
    message = (
        "Native PPTX chart visible text not projected: "
        f"{sample}{suffix}. Use categories/data labels/axis labels/legend or companion text."
        " For formatted value labels, set data_labels.number_format to match the fallback."
    )
    # ``73.0`` in the fallback while the payload value is 73: General format
    # renders ``73``, so the decimals need an explicit number_format.
    if any(
        re.fullmatch(r"-?\d+\.\d+", text)
        and str(int(float(text))) in projected
        and float(text).is_integer()
        for text in missing
    ):
        message += (
            " A value that ends in .0 renders without the decimals under the "
            "General format; set data_labels.number_format (for example "
            '"0.0") when the fallback shows them.'
        )
    return [message]


def _chart_value_variants(
    value: Any,
    number_formats: list[str],
) -> set[str]:
    variants = _chart_projection_text_variants(value)
    numeric = _maybe_number(value)
    if numeric is not None:
        for number_format in number_formats:
            formatted = _format_number_like_excel(numeric, number_format)
            if formatted:
                variants.add(formatted)
    return variants


def _match_category_records(
    records: list[Any],
    cat_texts: list[str],
    *,
    is_bar: bool,
    plot_area: dict[str, Any] | None,
) -> dict[int, Any]:
    """Match category labels, isolating the category-axis lane when texts collide with values."""
    unique_cats = {
        idx: cat_text
        for idx, cat_text in enumerate(cat_texts)
        if cat_text and cat_texts.count(cat_text) == 1
    }
    if not unique_cats:
        return {}
    cat_matches: dict[int, Any] = {}
    ambiguous = False
    for idx, cat_text in unique_cats.items():
        matched = [r for r in records if r.text == cat_text]
        if len(matched) == 1:
            cat_matches[idx] = matched[0]
        elif len(matched) > 1:
            ambiguous = True
    if not ambiguous or len(cat_matches) == len(unique_cats):
        return cat_matches

    # Group candidate records by their shared category-axis lane coordinate
    # (y for column/line/area/combo, x for bar) to disambiguate numeric categories
    # that repeat as data labels.
    cat_text_set = set(unique_cats.values())
    lane_buckets: dict[int, list[Any]] = {}
    for rec in records:
        if rec.text not in cat_text_set:
            continue
        lane_coord = float(rec.x if is_bar else rec.y)
        bucket_key = int(round(lane_coord / 4.0))
        lane_buckets.setdefault(bucket_key, []).append(rec)

    best_matches: dict[int, Any] | None = None
    best_score: tuple[int, int, float] = (-1, -1, float("-inf"))
    for bucket in lane_buckets.values():
        lane_matches: dict[int, Any] = {}
        for idx, cat_text in unique_cats.items():
            hits = [r for r in bucket if r.text == cat_text]
            if len(hits) == 1:
                lane_matches[idx] = hits[0]
        if len(lane_matches) < max(2, len(cat_matches) + 1):
            continue
        avg_lane = sum(float(r.x if is_bar else r.y) for r in lane_matches.values()) / len(lane_matches)
        on_axis_edge = 0
        if plot_area is not None:
            px, py = float(plot_area["x"]), float(plot_area["y"])
            pw, ph = float(plot_area["width"]), float(plot_area["height"])
            if is_bar:
                if avg_lane <= px + 6 or avg_lane >= px + pw - 6:
                    on_axis_edge = 1
            else:
                if avg_lane >= py + ph - 6 or avg_lane <= py + 6:
                    on_axis_edge = 1
        # Prefer lanes with more matches, on the axis edge, and toward the
        # canonical axis edge (bottom y for vertical charts, left x for bar).
        edge_bias = -avg_lane if is_bar else avg_lane
        score = (len(lane_matches), on_axis_edge, edge_bias)
        if score > best_score:
            best_score = score
            best_matches = lane_matches

    return best_matches if best_matches is not None else cat_matches


def _attributed_bar_slots(
    elem: ET.Element,
    count: int,
    centers: dict[int, float],
    step: float,
    plot_area: dict[str, Any] | None,
    *,
    horizontal: bool,
    increasing: bool,
) -> dict[int, list[_FallbackShapeRecord]]:
    """Group bars by plot slot or, without a plot, by label and shared baseline."""
    slots: dict[int, list[_FallbackShapeRecord]] = {}
    candidates: list[tuple[int, _FallbackShapeRecord, tuple[float, float]]] = []
    if plot_area is not None:
        x, y, w, h = (float(plot_area[key]) for key in ("x", "y", "width", "height"))
        origin, extent = (y, h) if horizontal else (x, w)
    elif count > 1 and (len(centers) < count or step <= 0):
        return slots

    for shape in _fallback_data_shapes(elem):
        if shape.tag != "rect" or shape.fill is None:
            continue
        x0, y0, x1, y1 = shape.bounds
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        pos = cy if horizontal else cx
        if plot_area is not None:
            if not (x <= cx <= x + w and y <= cy <= y + h):
                continue
            if (x1 - x0) * (y1 - y0) >= 0.9 * w * h:
                continue
            visual = min(count - 1, int((pos - origin) * count / extent))
            idx = visual if increasing else count - 1 - visual
            slots.setdefault(idx, []).append(shape)
            continue

        if x1 <= x0 or y1 <= y0:
            continue
        idx = 0
        if count > 1:
            thickness = y1 - y0 if horizontal else x1 - x0
            idx = min(centers, key=lambda i: abs(centers[i] - pos))
            if thickness >= step * count * 0.85 or abs(centers[idx] - pos) > step * 0.48:
                continue
        edges = (x0, x1) if horizontal else (y1, y0)
        candidates.append((idx, shape, edges))

    if len(candidates) >= 2:
        # An edge shared by several bars identifies the baseline. Both ends
        # participate so that the same test works on either side of zero.
        edges = [edge for _, _, pair in candidates for edge in pair]
        baseline = max(edges, key=lambda edge: sum(abs(x - edge) <= 1.5 for x in edges))
        aligned = [
            (idx, shape) for idx, shape, pair in candidates
            if any(abs(edge - baseline) <= 1.5 for edge in pair)
        ]
        if len(aligned) >= 2:
            for idx, shape in aligned:
                slots.setdefault(idx, []).append(shape)
    return slots


def _bar_geometry_warning(
    bars: list[tuple[str, float, _FallbackShapeRecord]],
    chart_type: str,
    *,
    reversed_values: bool,
    category: str | None = None,
) -> str | None:
    """Compare length ranks on one side of zero and direction across zero."""
    horizontal = chart_type == "bar"
    axis = 0 if horizontal else 1
    positive_increases = horizontal != reversed_values
    mixed_signs = any(v < 0 for _, v, _ in bars) and any(v > 0 for _, v, _ in bars)
    for (name_a, va, a), (name_b, vb, b) in combinations(bars, 2):
        low_a, high_a = a.bounds[axis], a.bounds[axis + 2]
        low_b, high_b = b.bounds[axis], b.bounds[axis + 2]
        if va * vb < 0:
            # Opposite signs must meet at zero. The positive bar must extend
            # toward increasing values, even when the two lengths are equal.
            if min(abs(low_a - high_b), abs(low_b - high_a)) > 1.5:
                continue
            positive_center = low_a + high_a if va > 0 else low_b + high_b
            negative_center = low_b + high_b if va > 0 else low_a + high_a
            if (positive_center > negative_center) == positive_increases:
                continue
            reason = "point in the wrong directions"
        else:
            if mixed_signs and (va == 0 or vb == 0):
                continue
            length_a, length_b = high_a - low_a, high_b - low_b
            if not (
                (abs(va) > abs(vb) * 1.05 and length_a < length_b * 0.95)
                or (abs(vb) > abs(va) * 1.05 and length_b < length_a * 0.95)
            ):
                continue
            reason = "have inconsistent lengths"
        where = f" for {category!r}" if category is not None else ""
        return (
            f"Native PPTX {chart_type} chart bar geometry does not match payload values{where}: "
            f"{name_a!r} ({va:g}) and {name_b!r} ({vb:g}) {reason}"
        )
    return None


def _native_chart_data_attribution_warnings(
    elem: ET.Element,
    payload: dict[str, Any],
    chart_data: dict[str, Any],
    *,
    fallback: tuple[list[_FallbackTextRecord], set[int]] | None = None,
) -> list[str]:
    """Verify fallback category order, value labels, and bar geometry match payload attribution."""
    kind = chart_data.get("kind")
    chart_type = chart_data.get("type")
    if kind not in {"category", "combo"}:
        return []
    categories = [str(item) for item in chart_data.get("categories") or []]
    if not categories:
        return []
    is_clustered_multi_bar = (
        kind == "category"
        and chart_type in {"bar", "column"}
        and len(chart_data.get("series") or []) >= 2
        and chart_data.get("grouping") in {None, "clustered"}
    )
    if len(categories) < 2 and not is_clustered_multi_bar:
        return []

    if fallback is None:
        text_records = _fallback_text_records(elem)
        entries = _chart_companion_entries(payload, include_title=False, include_subtitle=False)
        _, companion_record_ids = _chart_companion_matches(payload, entries, text_records)
    else:
        text_records, companion_record_ids = fallback
    all_text_records = [
        record
        for record in text_records
        if record.x is not None and record.y is not None
    ]
    records = [
        record
        for record in all_text_records
        if not _record_has_label(record, "legend")
        and not _is_value_axis_record(record)
    ]
    cat_texts = [_normalized_fallback_text(cat) for cat in categories]

    warnings: list[str] = []
    axes = chart_data.get("axes") if isinstance(chart_data.get("axes"), dict) else {}
    cat_axis = axes.get("category") if isinstance(axes.get("category"), dict) else {}
    number_formats = _chart_number_formats(chart_data)

    # 1) Pie / doughnut label-to-value attribution (handles both legend rows and slice callouts).
    if kind == "category" and chart_type in {"pie", "doughnut"}:
        series = chart_data.get("series") or []
        if len(series) != 1:
            return []
        pie_cat_matches: dict[int, Any] = {}
        for idx, cat_text in enumerate(cat_texts):
            if not cat_text or cat_texts.count(cat_text) != 1:
                continue
            matched = [r for r in all_text_records if r.text == cat_text]
            if len(matched) == 1:
                pie_cat_matches[idx] = matched[0]
        if len(pie_cat_matches) < 2:
            return []
        values = series[0].get("values") or []
        if len(values) != len(categories):
            return []
        total = sum(abs(float(v)) for v in values if isinstance(v, (int, float)))
        expected_by_cat: list[set[str]] = []
        for val in values:
            variants = _chart_value_variants(val, number_formats)
            if total > 0 and isinstance(val, (int, float)):
                pct = abs(float(val)) / total * 100.0
                variants.add(f"{pct:.0f}%")
                variants.add(f"{pct:.1f}%")
                if abs(pct - round(pct)) < 1e-6:
                    variants.add(f"{int(round(pct))}%")
            expected_by_cat.append(variants)
        all_value_texts = set().union(*expected_by_cat)
        cat_record_ids = {id(rec) for rec in pie_cat_matches.values()}

        # Compute bounding box of pie slice geometry (excluding tiny legend swatches).
        pie_bbox: tuple[float, float, float, float] | None = None
        for shape in _fallback_data_shapes(elem):
            if shape.tag not in {"path", "circle", "ellipse"}:
                continue
            sx0, sy0, sx1, sy1 = shape.painted_bounds
            if max(sx1 - sx0, sy1 - sy0) < 28.0:
                continue
            if pie_bbox is None:
                pie_bbox = (sx0, sy0, sx1, sy1)
            else:
                pie_bbox = (
                    min(pie_bbox[0], sx0),
                    min(pie_bbox[1], sy0),
                    max(pie_bbox[2], sx1),
                    max(pie_bbox[3], sy1),
                )

        def _point_in_pie(px_val: float, py_val: float) -> bool:
            if pie_bbox is None:
                return False
            return (
                pie_bbox[0] - 4 <= px_val <= pie_bbox[2] + 4
                and pie_bbox[1] - 4 <= py_val <= pie_bbox[3] + 4
            )

        cat_recs = list(pie_cat_matches.values())
        cat_xs = [float(r.x) for r in cat_recs]
        cat_ys = [float(r.y) for r in cat_recs]
        cats_labeled_legend = all(_record_has_label(r, "legend") for r in cat_recs)
        cats_vertical_column = (
            max(cat_xs) - min(cat_xs) <= 8.0
            and max(cat_ys) - min(cat_ys) >= 12.0
        )
        cats_outside_pie = (
            pie_bbox is not None
            and all(not _point_in_pie(float(r.x), float(r.y)) for r in cat_recs)
        )
        is_vertical_legend = cats_vertical_column and (
            cats_labeled_legend or cats_outside_pie or pie_bbox is None
        )

        mismatches: list[str] = []
        if is_vertical_legend:
            # Check same-row legend (category, value) pairs; do not falsely map
            # interior pie slice labels onto an isolated legend list.
            for c_idx, c_rec in sorted(pie_cat_matches.items()):
                row_vals = [
                    rec for rec in all_text_records
                    if id(rec) not in cat_record_ids
                    and rec.text in all_value_texts
                    and abs(float(rec.y) - float(c_rec.y)) <= 8.0
                    and abs(float(rec.x) - float(c_rec.x)) <= 220.0
                    and not _point_in_pie(float(rec.x), float(rec.y))
                ]
                if len(row_vals) != 1:
                    continue
                val_rec = row_vals[0]
                if val_rec.text not in expected_by_cat[c_idx]:
                    mismatches.append(
                        f"{val_rec.text!r} next to {categories[c_idx]!r} "
                        f"(payload has {values[c_idx]!r})"
                    )
        else:
            for rec in all_text_records:
                if id(rec) in cat_record_ids or rec.text not in all_value_texts:
                    continue
                if cats_labeled_legend and not _record_has_label(rec, "legend"):
                    continue
                if cats_outside_pie and _point_in_pie(float(rec.x), float(rec.y)):
                    continue
                dists = sorted(
                    (math.hypot(rec.x - c_rec.x, rec.y - c_rec.y), c_idx)
                    for c_idx, c_rec in pie_cat_matches.items()
                )
                if len(dists) < 2 or dists[0][0] >= dists[1][0] * 0.75:
                    continue
                nearest_idx = dists[0][1]
                nearest_cat = pie_cat_matches[nearest_idx]
                same_row = (
                    abs(float(rec.y) - float(nearest_cat.y)) <= 8.0
                    and abs(float(rec.x) - float(nearest_cat.x)) <= 160.0
                )
                same_col = (
                    abs(float(rec.x) - float(nearest_cat.x)) <= 24.0
                    and abs(float(rec.y) - float(nearest_cat.y)) <= 45.0
                )
                if not (same_row or same_col or dists[0][0] <= 90.0):
                    continue
                if rec.text not in expected_by_cat[nearest_idx]:
                    mismatches.append(
                        f"{rec.text!r} next to {categories[nearest_idx]!r} "
                        f"(payload has {values[nearest_idx]!r})"
                    )
        if mismatches:
            warnings.append(
                f"Native PPTX {chart_type} chart data attribution mismatch: "
                + "; ".join(mismatches[:4])
            )
        return warnings

    if chart_type not in {"bar", "column", "line", "area", "combo"}:
        return []

    is_bar = kind == "category" and chart_type == "bar"
    plot_area = chart_data.get("plot_area") if isinstance(chart_data.get("plot_area"), dict) else None
    cat_matches = _match_category_records(
        records,
        cat_texts,
        is_bar=is_bar,
        plot_area=plot_area,
    )
    reversed_cats = _category_axis_reversed(
        cat_axis, "bar" if is_bar else "column",
    )
    # Expected coordinate monotonicity along the category axis:
    # - bar reversed (default, top-down): y increases; bar unreversed: y decreases
    # - column/line/area/combo unreversed (left-to-right): x increases; reversed: x decreases
    expect_increasing = reversed_cats if is_bar else (not reversed_cats)

    warnings.extend(_native_chart_category_order_warnings(
        chart_type, categories, cat_matches, expect_increasing=expect_increasing,
    ))

    # Collect series aligned to root categories.
    aligned_series: list[dict[str, Any]] = []
    if kind == "category":
        aligned_series = list(chart_data.get("series") or [])
    else:
        for plot in chart_data.get("plots") or []:
            if plot.get("categories") == chart_data.get("categories"):
                aligned_series.extend(plot.get("series") or [])

    if not aligned_series:
        return warnings

    # Build slot centers along the category axis (prefer exact category label anchors).
    slot_centers: dict[int, float] = {}
    if len(cat_matches) == len(categories):
        for idx, rec in cat_matches.items():
            slot_centers[idx] = float(rec.y if is_bar else rec.x)
    elif plot_area is not None:
        origin = float(plot_area["y"] if is_bar else plot_area["x"])
        extent = float(plot_area["height"] if is_bar else plot_area["width"])
        slot = extent / len(categories)
        for idx in range(len(categories)):
            visual_idx = idx if expect_increasing else (len(categories) - 1 - idx)
            slot_centers[idx] = origin + (visual_idx + 0.5) * slot

    # Build candidate data-label exclusion sets shared by category-level and
    # multi-series per-bar attribution checks.
    cat_record_ids = {id(rec) for rec in cat_matches.values()}
    chrome_texts = {
        t for t in (
            _metadata_text(payload.get("title")),
            _metadata_text(payload.get("subtitle")),
            *(_metadata_text(v) for v in _axis_titles(payload).values()),
        )
        if t
    }
    axis_tick_record_ids: set[int] = set()
    tick_texts: set[str] = set()
    for cfg in axes.values():
        if not isinstance(cfg, dict):
            continue
        for val in _axis_ticks(cfg):
            tick_texts.update(_chart_value_variants(val, number_formats))

    sorted_centers = sorted(slot_centers.values()) if len(slot_centers) == len(categories) else []
    min_center = sorted_centers[0] if sorted_centers else 0.0
    max_center = sorted_centers[-1] if sorted_centers else 0.0
    slot_step = (
        (max_center - min_center) / (len(categories) - 1)
        if len(sorted_centers) > 1 and max_center > min_center
        else 0.0
    )

    bar_series = None
    if kind == "category" and chart_type in {"bar", "column"} and len(aligned_series) == 1:
        bar_series = aligned_series[0]
    elif kind == "combo":
        primary_columns = [
            p for p in chart_data.get("plots", [])
            if p.get("type") == "column" and p.get("axis") == "primary"
            and p.get("categories") == chart_data.get("categories")
            and len(p.get("series") or []) == 1
        ]
        if len(primary_columns) == 1:
            bar_series = primary_columns[0]["series"][0]
    slot_bars = {}
    if bar_series is not None or is_clustered_multi_bar:
        slot_bars = _attributed_bar_slots(
            elem, len(categories), slot_centers, slot_step, plot_area,
            horizontal=is_bar, increasing=expect_increasing,
        )
    reversed_values = bool((axes.get("value") or {}).get("reverse"))

    # Without a plot frame the outer bars can extend past the category
    # centers, especially when there is only one cluster.
    if plot_area is not None:
        low = float(plot_area["y" if is_bar else "x"])
        high = low + float(plot_area["height" if is_bar else "width"])
    else:
        low, high = min_center, max_center
        cross_axis = 1 if is_bar else 0
        for shapes in slot_bars.values():
            for shape in shapes:
                low = min(low, shape.bounds[cross_axis])
                high = max(high, shape.bounds[cross_axis + 2])

    if sorted_centers or slot_bars:
        lane_buckets: dict[int, list[Any]] = {}
        for rec in records:
            if id(rec) in cat_record_ids or id(rec) in companion_record_ids or rec.text in chrome_texts:
                continue
            cross = float(rec.y if is_bar else rec.x)
            if low <= cross <= high and (
                plot_area is None or low + 4 < cross < high - 4
            ):
                continue
            if rec.text in tick_texts and not low <= cross <= high:
                axis_tick_record_ids.add(id(rec))
            if _maybe_number(rec.text.rstrip("%").replace(",", "").lstrip("$€£¥")) is not None:
                lane_buckets.setdefault(round(cross / 3.0), []).append(rec)
        for bucket in lane_buckets.values():
            along = [float(r.x if is_bar else r.y) for r in bucket]
            if max(along) - min(along) > 20:
                axis_tick_record_ids.update(id(r) for r in bucket)

    expected_by_cat = [set() for _ in categories]
    for series in aligned_series:
        for idx, value in enumerate(series.get("values") or []):
            if idx < len(categories) and value is not None:
                expected_by_cat[idx].update(_chart_value_variants(value, number_formats))
    all_value_texts = set().union(*expected_by_cat)

    def _is_candidate_data_label(rec: Any) -> bool:
        if (
            id(rec) in cat_record_ids
            or id(rec) in companion_record_ids
            or id(rec) in axis_tick_record_ids
            or rec.text in chrome_texts
            or rec.text not in all_value_texts
        ):
            return False
        pos = float(rec.y if is_bar else rec.x)
        return plot_area is None or low - 1.0 <= pos <= high + 1.0

    # Check category attribution before distinguishing series within a slot.
    if len(slot_centers) == len(categories):
        label_mismatches: list[str] = []
        for rec in records:
            if not _is_candidate_data_label(rec):
                continue
            pos = float(rec.y if is_bar else rec.x)
            if slot_step > 0 and (
                pos < min_center - slot_step * 0.75
                or pos > max_center + slot_step * 0.75
            ):
                continue
            nearest_idx = min(slot_centers, key=lambda idx: abs(slot_centers[idx] - pos))
            if rec.text not in expected_by_cat[nearest_idx]:
                expected_vals = ", ".join(
                    str(s.get("values")[nearest_idx])
                    for s in aligned_series
                    if nearest_idx < len(s.get("values") or [])
                )
                label_mismatches.append(
                    f"fallback label {rec.text!r} aligns with category "
                    f"{categories[nearest_idx]!r} (payload value: {expected_vals})"
                )
        if label_mismatches:
            warnings.append(
                f"Native PPTX {chart_type} chart data attribution mismatch: "
                + "; ".join(label_mismatches[:4])
            )

    if bar_series is not None:
        values = bar_series.get("values") or []
        bars = [
            (categories[idx], float(values[idx]), shapes[0])
            for idx, shapes in sorted(slot_bars.items())
            if len(shapes) == 1 and idx < len(values) and values[idx] is not None
        ]
        mismatch = _bar_geometry_warning(bars, chart_type, reversed_values=reversed_values)
        if mismatch:
            warnings.append(mismatch)

    if is_clustered_multi_bar:
        series_colors = _series_palette(payload, len(aligned_series))
        distinct_series_colors = (
            len(set(series_colors)) == len(aligned_series)
            and not any(s.get("point_colors") for s in aligned_series)
        )
        color_to_series = (
            {color: s_idx for s_idx, color in enumerate(series_colors)}
            if distinct_series_colors
            else {}
        )
        # Prefer distinct series colors. Positional assignment requires exactly
        # one visible bar for every series in the cluster.
        resolved_slot_bars: dict[int, dict[int, _FallbackShapeRecord]] = {}
        for cat_idx, shapes in slot_bars.items():
            colored = [s for s in shapes if s.fill in color_to_series]
            if len(colored) >= 2 and len({s.fill for s in colored}) == len(colored):
                mapping = {color_to_series[s.fill]: s for s in colored}
            elif len(shapes) == len(aligned_series):
                axis = 1 if is_bar else 0
                ordered = sorted(shapes, key=lambda s: s.bounds[axis] + s.bounds[axis + 2])
                mapping = dict(enumerate(ordered))
            else:
                continue
            resolved_slot_bars[cat_idx] = mapping

        for cat_idx, mapping in resolved_slot_bars.items():
            bars = []
            for series_idx, shape in mapping.items():
                series = aligned_series[series_idx]
                values = series.get("values") or []
                if cat_idx < len(values) and values[cat_idx] is not None:
                    bars.append((series["name"], float(values[cat_idx]), shape))
            mismatch = _bar_geometry_warning(
                bars, chart_type, reversed_values=reversed_values, category=categories[cat_idx],
            )
            if mismatch:
                warnings.append(mismatch)
                break

        per_bar_mismatches: list[str] = []
        for rec in records:
            if not _is_candidate_data_label(rec):
                continue
            coord = float(rec.y if is_bar else rec.x)
            if plot_area is not None:
                if not low <= coord <= high:
                    continue
                visual = min(len(categories) - 1, int((coord - low) * len(categories) / (high - low)))
                cat_idx = visual if expect_increasing else len(categories) - 1 - visual
            elif len(categories) == 1:
                cat_idx = 0
            elif sorted_centers and slot_step > 0:
                cat_idx = min(slot_centers, key=lambda idx: abs(slot_centers[idx] - coord))
                if abs(slot_centers[cat_idx] - coord) > slot_step * 0.55:
                    continue
            else:
                continue
            s_map = resolved_slot_bars.get(cat_idx)
            if not s_map or len(s_map) < 2:
                continue
            axis = 1 if is_bar else 0
            dists = sorted(
                (abs(coord - (shape.bounds[axis] + shape.bounds[axis + 2]) / 2), s_idx)
                for s_idx, shape in s_map.items()
            )
            best_dist, best_s = dists[0]
            best_bounds = s_map[best_s].bounds
            inside_best = best_bounds[axis] - 2 <= coord <= best_bounds[axis + 2] + 2
            if not (inside_best and best_dist < dists[1][0] * 0.65):
                continue
            vals = aligned_series[best_s].get("values") or []
            if cat_idx >= len(vals) or vals[cat_idx] is None:
                continue
            expected_variants = _chart_value_variants(vals[cat_idx], number_formats)
            if rec.text not in expected_variants:
                per_bar_mismatches.append(
                    f"fallback label {rec.text!r} aligns with series "
                    f"{aligned_series[best_s].get('name')!r} in category "
                    f"{categories[cat_idx]!r} (payload value: {vals[cat_idx]})"
                )
        if per_bar_mismatches:
            warnings.append(
                f"Native PPTX {chart_type} chart data attribution mismatch: "
                + "; ".join(per_bar_mismatches[:4])
            )

    return warnings


def _native_chart_chrome_warnings(elem: ET.Element, payload: dict[str, Any]) -> list[str]:
    records = _fallback_text_records(elem)
    fallback_texts = {rec.text for rec in records}
    warnings: list[str] = []
    style = payload.get("style") if isinstance(payload.get("style"), dict) else {}
    show_legend = payload.get("show_legend", style.get("show_legend", False))
    if show_legend:
        legend_texts = _legend_candidate_texts(payload)
        missing_legend = [
            text for text in legend_texts if text not in fallback_texts
        ]
        for text in missing_legend:
            warnings.append(
                "Native PPTX chart legend label is not visible inside the fallback "
                f"marker: {text!r}. Add the expected label or remove show_legend."
            )

    companion_entries = _chart_companion_entries(
        payload,
        include_title=False,
        include_subtitle=False,
    )
    matches, companion_record_ids = _chart_companion_matches(payload, companion_entries, records)
    missing_companion: list[str] = []
    for index, item in enumerate(companion_entries):
        text = _normalized_fallback_text(item["text"])
        if text and index not in matches and (text not in fallback_texts or _chart_companion_box(item)):
            missing_companion.append(text)
    if missing_companion:
        sample = ", ".join(repr(text) for text in missing_companion[:5])
        suffix = "" if len(missing_companion) <= 5 else f", and {len(missing_companion) - 5} more"
        warnings.append(
            "Native PPTX chart companion text is not visible inside the fallback "
            "marker and may appear only after --native-charts-and-tables: "
            f"{sample}{suffix}. "
            "Keep companion metadata aligned with visible chart annotations."
        )
    warnings.extend(_native_chart_style_color_warnings(elem, payload))
    chart_data = _chart_data(payload)
    warnings.extend(_native_chart_point_color_warnings(elem, payload, chart_data))
    warnings.extend(_native_chart_radial_warnings(elem, payload, chart_data))
    warnings.extend(_native_chart_tile_color_warnings(elem, payload, chart_data))
    warnings.extend(_native_chart_reverse_text_warnings(elem, payload, chart_data))
    warnings.extend(_native_chart_line_marker_warnings(elem, payload, chart_data))
    warnings.extend(_native_chart_area_warnings(elem, payload, chart_data))
    warnings.extend(_native_chart_data_attribution_warnings(
        elem, payload, chart_data, fallback=(records, companion_record_ids),
    ))
    return warnings


def _chart_text_alignment(align: str) -> str:
    return {
        "center": "ctr",
        "centre": "ctr",
        "ctr": "ctr",
        "middle": "ctr",
        "right": "r",
        "r": "r",
    }.get(_compact_key(align), "l")


def _text_box_xml(
    ctx: ConvertContext,
    *,
    text: str,
    role: str,
    off_x: int,
    off_y: int,
    ext_cx: int,
    ext_cy: int,
    font_size: int,
    color: str | None,
    align: str = "l",
    bold: bool = False,
    font_face: str | None = None,
    theme_font_spec: ThemeFontSpec | None = None,
    anchor: str = "t",
) -> str:
    shape_id = ctx.next_id()
    algn = _chart_text_alignment(align)
    fill_xml = (
        f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
        if color else ""
    )
    bold_attr = ' b="1"' if bold else ""
    lang = detect_text_lang(text, ctx.primary_language)
    run_rtl = '<a:rtl val="1"/>' if text_has_rtl_characters(text) else ''
    run_properties_xml = (
        f'{fill_xml}{_font_face_xml(font_face, ctx.primary_language, theme_font_spec)}'
        f'{run_rtl}'
    )
    rtl_attr = (
        ' rtl="1"'
        if text_uses_rtl(text, ctx.primary_language)
        else ''
    )
    name = _xml_escape(f"Chart {role.title()} {shape_id}")
    return f'''<p:sp>
<p:nvSpPr>
<p:cNvPr id="{shape_id}" name="{name}"/>
<p:cNvSpPr txBox="1"/><p:nvPr/>
</p:nvSpPr>
<p:spPr>
<a:xfrm><a:off x="{off_x}" y="{off_y}"/><a:ext cx="{ext_cx}" cy="{ext_cy}"/></a:xfrm>
<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
<a:noFill/>
<a:ln><a:noFill/></a:ln>
</p:spPr>
<p:txBody>
<a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="{anchor}" anchorCtr="0"/>
<a:lstStyle/>
<a:p><a:pPr algn="{algn}"{rtl_attr}/>
<a:r><a:rPr lang="{lang}" sz="{font_size}"{bold_attr}>{run_properties_xml}</a:rPr><a:t>{_xml_escape(text)}</a:t></a:r>
</a:p>
</p:txBody>
</p:sp>'''


def _chart_companion_entries(
    payload: dict[str, Any],
    *,
    include_title: bool,
    include_subtitle: bool,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []

    def add(role: str, value: Any) -> None:
        if value is None:
            return
        values = value if isinstance(value, list) else [value]
        for item in values:
            if isinstance(item, dict):
                text = _first_present(item.get("text"), item.get("value"), item.get("content"))
                if text:
                    entries.append({"role": role, **item, "text": str(text)})
            elif str(item).strip():
                entries.append({"role": role, "text": str(item)})

    if include_title:
        add("title", payload.get("title"))
    if include_subtitle:
        add("subtitle", payload.get("subtitle"))
    add("caption", payload.get("caption"))
    add("source", payload.get("source"))
    for key in ("note", "notes", "footnote", "footnotes"):
        add("note", payload.get(key))
    return entries


def _chart_companion_width_only(item: dict[str, Any]) -> int | None:
    """Return the authored width when a companion carries only `width`."""
    if "width" in item and not any(key in item for key in ("x", "y", "height")):
        return _powerpoint_emu(item["width"], "companion text width", positive=True)
    return None


def _chart_companion_box(item: dict[str, Any]) -> tuple[int, int, int, int] | None:
    """Validate and resolve an optional explicit companion text box."""
    box_keys = ("x", "y", "width", "height")
    provided_box_keys = [key for key in box_keys if key in item]
    if provided_box_keys == ["width"]:
        # Width alone: the box is placed from the matching fallback text or
        # the default slot; only its width is authored.
        return None
    if provided_box_keys and len(provided_box_keys) != len(box_keys):
        raise RuntimeError(
            "Native PPTX chart companion text boxes require x/y/width/height together"
        )
    if not provided_box_keys:
        return None
    return (
        _powerpoint_emu(item["x"], "companion text x"),
        _powerpoint_emu(item["y"], "companion text y"),
        _powerpoint_emu(item["width"], "companion text width", positive=True),
        _powerpoint_emu(item["height"], "companion text height", positive=True),
    )


def _possible_chart_labels(payload: dict[str, Any]) -> set[str]:
    """Include potential data labels even when the chart hides segment values."""
    data = _chart_data(payload)
    texts = _chart_projected_texts(payload, data, include_companions=False)
    formats = _chart_number_formats(data)
    for plot in data.get("plots") or [data]:
        for series in plot.get("series") or []:
            for value in series.get("values") or []:
                texts.update(_chart_value_variants(value, formats))
    return texts


def _chart_companion_matches(
    payload: dict[str, Any],
    entries: list[dict[str, Any]],
    records: list[_FallbackTextRecord],
) -> tuple[dict[int, _FallbackTextRecord], set[int]]:
    """Match in slide pixels. Only positioned matches can exempt a data label."""
    if not entries or not records:
        return {}, set()
    candidates = defaultdict(deque)
    for record in records:
        if record.x is not None and record.y is not None:
            candidates[record.text].append(record)
    matches = {}
    texts = [_normalized_fallback_text(item["text"]) for item in entries]
    for index, item in enumerate(entries):
        box = _chart_companion_box(item)
        pool = candidates[texts[index]]
        if box is None or not pool:
            continue
        x, y, width, height = (v / EMU_PER_PX for v in box)
        # Measured labels use a 1.2 em box with the baseline 0.25 em below center.
        font_px = _chart_text_entry_font_size(item, round(height * 75 / 1.2)) / 75
        baseline = y + height / 2 + font_px * 0.25
        align = _chart_text_alignment(str(item["align"])) if item.get("align") else None
        nearest = None
        distance = math.inf
        for i, rec in enumerate(pool):
            anchor = {"middle": "ctr", "end": "r"}.get(rec.anchor, "l")
            if align and align != anchor:
                continue
            dx = rec.x - x - {"ctr": width / 2, "r": width}.get(anchor, 0)
            # Allow rounded coordinates and hand-authored boxes starting at the baseline.
            if abs(dx) > 1 or not y - 1 <= rec.y <= y + height + 1:
                continue
            d = math.hypot(dx, rec.y - baseline)
            if d < distance:
                nearest, distance = i, d
        if nearest is not None:
            matches[index] = pool[nearest]
            del pool[nearest]

    positioned = {id(record) for record in matches.values()}
    # Reserve explicit boxes before taking unpositioned notes in document order.
    # A unique handwritten annotation can follow a transformed baseline outside
    # its original box only if no chart label could account for that text.
    chart_texts = None
    for index, text in enumerate(texts):
        pool = candidates[text]
        if index in matches or not pool:
            continue
        if _chart_companion_box(entries[index]) is not None:
            if len(pool) != 1 or texts.count(text) != 1:
                continue
            if chart_texts is None:
                chart_texts = _possible_chart_labels(payload)
            if text in chart_texts:
                continue
        matches[index] = pool.popleft()
    return matches, positioned


def _chart_companion_shapes(
    ctx: ConvertContext,
    elem: ET.Element,
    payload: dict[str, Any],
    *,
    chart_bounds: tuple[int, int, int, int],
    is_chartex: bool,
    text_sizes: dict[str, int],
    chart_style: dict[str, str | None] | None = None,
    theme_font_spec: ThemeFontSpec | None = None,
    check_viewport: bool = True,
) -> list[ShapeResult]:
    """Resolve identical boxes in preflight and export. Only export supplies paint.

    Disambiguate repeated labels by box position when available. Bottom anchoring puts the text
    baseline a quarter em above the box edge regardless of font ascent.
    """
    title_bounded = _chart_title_is_bounded(payload)
    if (
        title_bounded
        and not is_chartex
        and _chart_text_entry(payload.get("subtitle")) is not None
    ):
        raise RuntimeError(
            "Native PPTX classic chart bounded title does not support subtitle; "
            "use a separately bounded caption"
        )
    entries = _chart_companion_entries(
        payload, include_title=title_bounded or is_chartex, include_subtitle=is_chartex,
    )
    if not entries:
        return []
    # The context includes the marker and its ancestors. Resolve descendants only.
    records = []
    if not native_json_is_authoritative(elem):
        for record in _fallback_text_records(elem, marker_local=True):
            if record.x is not None and record.y is not None:
                records.append(replace(record, x=ctx_x(record.x, ctx), y=ctx_y(record.y, ctx)))
    matches, _ = _chart_companion_matches(payload, entries, records)
    check_viewport = check_viewport and native_import_source(elem) != "pptx"

    chart_off_x, chart_off_y, chart_ext_cx, chart_ext_cy = chart_bounds
    shapes: list[ShapeResult] = []
    below_index = 0
    for index, item in enumerate(entries):
        role = str(item.get("role") or "note")
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        font_size = _chart_text_entry_font_size(item, text_sizes.get(role, text_sizes["note"]))
        align = str(item.get("align") or ("ctr" if role == "title" else "l"))
        bold = bool(item.get("bold", role == "title"))
        explicit_box = _chart_companion_box(item)
        width_only = _chart_companion_width_only(item)
        if explicit_box is not None:
            off_x, off_y, ext_cx, ext_cy = explicit_box
        elif role == "title":
            off_x = chart_off_x
            off_y = chart_off_y
            ext_cx = chart_ext_cx
            ext_cy = px_to_emu(28)
        else:
            off_x = chart_off_x
            off_y = _powerpoint_emu_value(
                chart_off_y + chart_ext_cy + px_to_emu(4 + below_index * 18),
                "companion text y",
            )
            ext_cx = chart_ext_cx
            ext_cy = px_to_emu(16)
            below_index += 1
        if width_only is not None:
            ext_cx = width_only
        anchor = "t"
        record = matches.get(index)
        if record is not None:
            font_px = font_size / 100 / 0.75
            width_px = ext_cx / EMU_PER_PX
            left_px = record.x - {"middle": width_px / 2, "end": width_px}.get(record.anchor, 0)
            bottom_px = record.y + font_px * 0.25
            off_x = _powerpoint_emu_value(px_to_emu(left_px), "companion text x")
            off_y = _powerpoint_emu_value(px_to_emu(bottom_px - font_px * 1.6), "companion text y")
            ext_cy = px_to_emu(font_px * 1.6)
            anchor = "b"
            align = {"middle": "ctr", "end": "r"}.get(record.anchor, "l")
        if check_viewport and (
            off_x + ext_cx <= 0 or off_y + ext_cy <= 0
            or off_x >= px_to_emu(ctx.viewport_width) or off_y >= px_to_emu(ctx.viewport_height)
        ):
            raise RuntimeError(
                f"Native PPTX chart companion {text!r} is outside the slide; "
                "place the fallback text or its explicit box on the slide"
            )
        if chart_style is None:
            continue
        color = _chart_text_entry_color(item, chart_style.get("text_color"))
        font_face = _chart_text_entry_font_face(item, chart_style.get("font_face"))
        text_xml = _text_box_xml(
            ctx,
            text=text,
            role=role,
            off_x=off_x,
            off_y=off_y,
            ext_cx=ext_cx,
            ext_cy=ext_cy,
            font_size=font_size,
            color=color,
            align=align,
            bold=bold,
            font_face=font_face,
            theme_font_spec=theme_font_spec,
            anchor=anchor,
        )
        shapes.append(ShapeResult(
            xml=text_xml,
            bounds_emu=(off_x, off_y, off_x + ext_cx, off_y + ext_cy),
        ))
    return shapes
