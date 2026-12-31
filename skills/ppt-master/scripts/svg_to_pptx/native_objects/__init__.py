"""Native PowerPoint object converters for explicit SVG metadata markers."""

from __future__ import annotations

import base64
import binascii
import hashlib
import posixpath
import sys
from typing import Any
from xml.etree import ElementTree as ET

from pptx_shapes import validate_ooxml_xfrm

from ..canvas_contract import parse_project_viewbox
from ..drawingml.context import ConvertContext, ShapeResult
from ..drawingml.utils import _xml_escape, px_to_emu
from .chart_data import _chart_data, _chart_plot_area_layout
from .chart_style import (
    _chart_companion_shapes,
    _chart_text_sizes,
    _classic_chart_style,
    _native_chart_chrome_errors,
    _native_chart_chrome_warnings,
    _native_chart_export_payload,
    _waterfall_value_axis,
)
from .chart_xml import _chart_rels_xml, _chart_xml
from .chartex import (
    _chart_ex_colors_xml,
    _chart_ex_rels_xml,
    _chart_ex_series_name,
    _chart_ex_style_xml,
    _chart_ex_xml,
)
from .fallback_hash import (
    native_fallback_contract_warnings,
    require_fresh_native_fallback,
    snapshot_native_fallback_freshness,
    stamp_native_fallback_baseline,
)
from .formula import FormulaSpec, build_native_formula, validate_formula_payload
from .formula_compiler import estimate_inline_formula_vertical_extent
from .inline_formula import (
    INLINE_FORMULA_ATTR,
    inline_formula_marker_errors,
)
from .marker_common import (
    _bounds,
    fallback_text_inheritance,
    inherited_opacity,
    inherited_text_attrs,
    inherited_transform_matrix,
    CHART_COLOR_STYLE_CONTENT_TYPE,
    CHART_CONTENT_TYPE,
    CHART_REL_TYPE,
    CHART_STYLE_CONTENT_TYPE,
    CHART_URI,
    CHARTEX_CONTENT_TYPE,
    CHARTEX_REL_TYPE,
    CHARTEX_URI,
    _load_payload,
    _local_tag,
    _NATIVE_KINDS,
    native_marker_transform,
    _native_marker_validation_context,
    _powerpoint_emu,
    _validate_bounds_inputs,
)
from .marker_attributes import (
    JSON_NATIVE_AUTHORITY,
    NATIVE_AUTHORITY_ATTR,
    NativeMarkerAttributeError,
    PSEUDO_REPLACEMENT_ATTRS,
    native_fallback_kind,
    native_import_source,
    native_metadata_payload_matches,
    native_json_is_authoritative,
    native_marker_legacy_warnings,
    native_replacement_kind,
    native_replacement_status,
)
from .marker_status import (
    collect_active_native_markers,
    design_spec_missing_native_ready_warnings,
    native_marker_status_errors,
    parse_design_spec_native_ready,
    parse_design_spec_native_ready_by_slide,
    reconcile_design_spec_native_ready,
)
from semantic_table import expand_semantic_table_payload
from .table import (
    _build_native_table,
    _native_table_warnings,
    _validate_table_payload,
)
from .workbook import (
    _minimal_category_chart_workbook,
    _minimal_chart_ex_workbook,
    _minimal_xy_chart_workbook,
)

__all__ = [
    "collect_active_native_markers",
    "convert_native_object",
    "design_spec_missing_native_ready_warnings",
    "estimate_inline_formula_vertical_extent",
    "INLINE_FORMULA_ATTR",
    "JSON_NATIVE_AUTHORITY",
    "NATIVE_AUTHORITY_ATTR",
    "NativeMarkerAttributeError",
    "PSEUDO_REPLACEMENT_ATTRS",
    "native_fallback_kind",
    "native_import_source",
    "native_metadata_payload_matches",
    "native_json_is_authoritative",
    "native_marker_legacy_warnings",
    "native_object_marker_warnings",
    "native_object_projection_warnings",
    "native_replacement_kind",
    "native_replacement_status",
    "native_marker_transform",
    "inline_formula_marker_errors",
    "parse_design_spec_native_ready",
    "parse_design_spec_native_ready_by_slide",
    "reconcile_design_spec_native_ready",
    "require_fresh_native_fallback",
    "snapshot_native_fallback_freshness",
    "stamp_native_fallback_baseline",
    "validate_native_object_marker",
    "validate_native_object_marker_with_warnings",
]


def _decode_source_chart_blob(blob: object, field_name: str) -> bytes:
    if not isinstance(blob, dict) or blob.get("encoding") != "base64":
        raise RuntimeError(f"Native PPTX chart {field_name} must be base64 metadata")
    encoded = blob.get("payload")
    expected_sha = blob.get("sha256")
    if not isinstance(encoded, str) or not isinstance(expected_sha, str):
        raise RuntimeError(f"Native PPTX chart {field_name} is incomplete")
    try:
        payload = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise RuntimeError(f"Native PPTX chart {field_name} is invalid base64") from exc
    if hashlib.sha256(payload).hexdigest() != expected_sha.lower():
        raise RuntimeError(f"Native PPTX chart {field_name} checksum mismatch")
    return payload


def _source_part_owner(rels_name: str) -> str:
    marker = "/_rels/"
    if marker not in rels_name or not rels_name.endswith(".rels"):
        raise RuntimeError("Native PPTX chart source relationship part name is invalid")
    parent, filename = rels_name.split(marker, 1)
    return f"{parent}/{filename[:-5]}"


def _decode_source_chart_package(
    payload: dict[str, Any],
) -> tuple[str, ET.Element, dict[str, bytes], dict[str, str]] | None:
    source = payload.get("source_package")
    if source is None:
        return None
    if not isinstance(source, dict):
        raise RuntimeError("Native PPTX chart source_package must be an object")
    chart_part = source.get("chart_part")
    raw_parts = source.get("parts")
    if (
        not isinstance(chart_part, str)
        or not chart_part.startswith("ppt/charts/")
        or not isinstance(raw_parts, list)
        or not raw_parts
        or len(raw_parts) > 32
    ):
        raise RuntimeError("Native PPTX chart source_package inventory is invalid")

    parts: dict[str, bytes] = {}
    content_types: dict[str, str] = {}
    total_size = 0
    for index, item in enumerate(raw_parts):
        if not isinstance(item, dict):
            raise RuntimeError("Native PPTX chart source_package part must be an object")
        name = item.get("name")
        if (
            not isinstance(name, str)
            or "\\" in name
            or name.startswith("/")
            or posixpath.normpath(name) != name
            or not name.startswith(
                ("ppt/charts/", "ppt/embeddings/", "ppt/theme/")
            )
            or name in parts
        ):
            raise RuntimeError("Native PPTX chart source_package part name is invalid")
        part_payload = _decode_source_chart_blob(
            item,
            f"source_package.parts[{index}]",
        )
        total_size += len(part_payload)
        if total_size > 20_000_000:
            raise RuntimeError("Native PPTX chart source_package is too large")
        parts[name] = part_payload
        content_type = item.get("content_type")
        if content_type is not None and not isinstance(content_type, str):
            raise RuntimeError(
                "Native PPTX chart source_package content_type must be a string"
            )
        if content_type:
            content_types[name] = content_type

    chart_xml = parts.get(chart_part)
    if chart_xml is None:
        raise RuntimeError("Native PPTX chart source_package omits its chart part")
    try:
        chart_root = ET.fromstring(chart_xml)
    except ET.ParseError as exc:
        raise RuntimeError("Native PPTX chart source package chart XML is malformed") from exc
    if chart_root.tag != f"{{{CHART_URI}}}chartSpace":
        raise RuntimeError("Native PPTX chart source package root must be c:chartSpace")

    package_rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    for name, part_payload in parts.items():
        if not name.endswith(".rels"):
            continue
        try:
            rels_root = ET.fromstring(part_payload)
        except ET.ParseError as exc:
            raise RuntimeError(
                "Native PPTX chart source relationship XML is malformed"
            ) from exc
        owner = _source_part_owner(name)
        for rel in rels_root.findall(f"{{{package_rel_ns}}}Relationship"):
            if rel.attrib.get("TargetMode") == "External":
                raise RuntimeError(
                    "Native PPTX chart source_package cannot contain external relationships"
                )
            target = rel.attrib.get("Target")
            if not target:
                raise RuntimeError(
                    "Native PPTX chart source_package relationship has no target"
                )
            resolved = posixpath.normpath(
                posixpath.join(posixpath.dirname(owner), target)
            ).lstrip("/")
            if resolved not in parts:
                raise RuntimeError(
                    "Native PPTX chart source_package relationship target is missing"
                )

    frame_payload = _decode_source_chart_blob(
        source.get("frame"),
        "source_package.frame",
    )
    try:
        frame = ET.fromstring(frame_payload)
    except ET.ParseError as exc:
        raise RuntimeError("Native PPTX chart source frame is malformed") from exc
    pml_ns = "http://schemas.openxmlformats.org/presentationml/2006/main"
    if frame.tag != f"{{{pml_ns}}}graphicFrame":
        raise RuntimeError("Native PPTX chart source frame must be p:graphicFrame")
    return chart_part, frame, parts, content_types


def _source_chart_frame_xml(
    frame: ET.Element,
    *,
    shape_id: int,
    rel_id: str,
    alt_text: str = "",
) -> str:
    pml_ns = "http://schemas.openxmlformats.org/presentationml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    c_nv_pr = frame.find(f"{{{pml_ns}}}nvGraphicFramePr/{{{pml_ns}}}cNvPr")
    chart_refs = list(frame.iter(f"{{{CHART_URI}}}chart"))
    if c_nv_pr is None or len(chart_refs) != 1:
        raise RuntimeError("Native PPTX chart source frame structure is invalid")
    relationship_attrs = [
        (node, name)
        for node in frame.iter()
        for name in node.attrib
        if isinstance(name, str) and name.startswith(f"{{{rel_ns}}}")
    ]
    if len(relationship_attrs) != 1 or relationship_attrs[0][0] is not chart_refs[0]:
        raise RuntimeError(
            "Native PPTX chart source frame has unsupported relationships"
        )
    c_nv_pr.set("id", str(shape_id))
    if alt_text:
        c_nv_pr.set("descr", alt_text)
    chart_refs[0].set(f"{{{rel_ns}}}id", rel_id)
    return ET.tostring(frame, encoding="unicode")


_AXIS_LABEL_MARGIN_EM = 2.0  # PowerPoint's own auto layout reserves about this much for tick labels


def _vertical_label_sides(chart_data: dict[str, Any]) -> set[str]:
    """Frame sides (top/bottom) where a classic chart draws tick labels."""
    kind = chart_data.get("kind")
    chart_type = chart_data.get("type")
    if kind == "combo":
        horizontal_roles = ["category"]
    elif kind == "category" and chart_type in {"area", "column", "line"}:
        horizontal_roles = ["category"]
    elif kind == "category" and chart_type == "bar":
        horizontal_roles = ["value"]
    else:
        return set()
    axes = chart_data.get("axes") if isinstance(chart_data.get("axes"), dict) else {}
    sides: set[str] = set()
    for role in horizontal_roles:
        config = axes.get(role) if isinstance(axes.get(role), dict) else {}
        if config.get("visible") is False or config.get("label_position") == "none":
            continue
        if role == "value" and not chart_data.get("show_value_axis_labels", True):
            continue
        sides.add(str(config.get("position") or "bottom"))
    return sides


def _grow_chart_frame_for_axis_labels(
    chart_data: dict[str, Any] | None,
    bounds: tuple[int, int, int, int],
    *,
    axis_font_px: float,
) -> tuple[int, int, int, int]:
    """Extend the chart frame past the plot so PowerPoint keeps the manual layout.

    PowerPoint reads the plot area's manual y/h but discards them when the
    strip between the plot edge and the frame edge cannot hold the tick
    labels it lays out (about two em); it then auto-fits the plot to the
    frame top and covers whatever was drawn above the plot. The frame is
    invisible, so growing it outward on the label side costs nothing and
    keeps the plot where the fallback drew it.
    """
    off_x, off_y, ext_cx, ext_cy = bounds
    if chart_data is None:
        return bounds
    plot_area = chart_data.get("plot_area")
    if not isinstance(plot_area, dict):
        return bounds
    required = px_to_emu(axis_font_px * _AXIS_LABEL_MARGIN_EM)
    plot_top = _powerpoint_emu(plot_area["y"], "chart plot_area.y")
    plot_bottom = plot_top + _powerpoint_emu(plot_area["height"], "chart plot_area.height", positive=True)
    for side in _vertical_label_sides(chart_data):
        if side == "bottom":
            deficit = required - ((off_y + ext_cy) - plot_bottom)
            if deficit > 0:
                ext_cy += deficit
        elif side == "top":
            deficit = required - (plot_top - off_y)
            if deficit > 0:
                off_y -= deficit
                ext_cy += deficit
    return off_x, off_y, ext_cx, ext_cy


def reserve_source_chart_parts(root: ET.Element, ctx: ConvertContext) -> None:
    """Reserve source chart packages even when they follow newly authored charts."""
    for elem in root.iter():
        if native_replacement_kind(elem) != "chart":
            continue
        source = _decode_source_chart_package(_load_payload(elem, "chart"))
        if source is not None:
            ctx.package_parts.reserve_source(source[2], _chart_part_owner(elem, ctx))


def _chart_part_owner(elem: ET.Element, ctx: ConvertContext) -> str:
    return (
        f"slide {ctx.slide_num} chart {elem.get('id')!r} "
        f"(source shape {elem.get('data-pptx-shape-id')!r})"
    )


def _chart_expectation(data: dict) -> dict:
    """Project resolved plot data without drawing styles or preserved package bytes."""
    chartex = data.get("kind") == "chartex"
    categories = [str(value) for value in data.get("categories", [])]
    series = []
    if chartex and "values" in data:
        item = {"name": data["series_name"], "values": data["values"]}
        if "subtotals" in data:
            item["subtotals"] = data["subtotals"]
        series.append(item)
    else:
        for plot in data.get("plots", [data]):
            for offset, source in enumerate(plot["series"]):
                item = {"name": source["name"], "values": source.get("values", [])}
                if "x" in source:
                    item.update(x_values=source["x"], y_values=source["y"])
                if "sizes" in source:
                    item["sizes"] = source["sizes"]
                if data["type"] == "combo":
                    item["plot_type"] = plot["type"]
                labels = source.get("categories", plot.get("categories"))
                if labels is not None and labels != data.get("categories"):
                    item["categories"] = [str(value) for value in labels]
                if "series_indices" in plot:
                    item["series_index"] = plot["series_indices"][offset]
                series.append(item)
    return {
        "chart_family": "chartex" if chartex else "classic",
        "chart_type": data["type"], "categories": data.get("levels", categories), "series": series,
    }


def _chart_annotation_companions(ctx: ConvertContext, elem: ET.Element) -> list[ShapeResult]:
    """Convert any ``<g id="<chart_id>-annotations">`` overlay into native DrawingML shapes."""
    chart_id = (elem.get("id") or "").strip()
    if not chart_id:
        return []
    target_id = f"{chart_id.lower()}-annotations"
    ann_group = next(
        (
            node
            for node in elem.iter()
            if node is not elem
            and _local_tag(node) == "g"
            and (node.get("id") or "").strip().lower() == target_id
        ),
        None,
    )
    if ann_group is None:
        return []
    from ..drawingml.converter import convert_element

    # Inherit marker-level font/paint styles so annotation labels match the SVG fallback.
    overrides: dict[str, str] = {}
    for attr in ("font-family", "font-size", "fill", "stroke", "text-anchor", "font-weight"):
        val = elem.get(attr)
        if val is not None:
            overrides[attr] = val
    sub_ctx = ctx.child(style_overrides=overrides)
    results: list[ShapeResult] = []
    for child in ann_group:
        res = convert_element(child, sub_ctx)
        if res is not None and res.xml and res.bounds_emu is not None:
            results.append(res)
    ctx.sync_from_child(sub_ctx)
    return results


def _build_native_chart(elem: ET.Element, ctx: ConvertContext, payload: dict[str, Any]) -> ShapeResult:
    source_package = _decode_source_chart_package(payload)
    chart_data = None if source_package is not None else _chart_data(
        payload, preserve_source=native_import_source(elem) == "pptx",
    )
    text_sizes = _chart_text_sizes(payload, elem, ctx.inherited_styles)
    off_x, off_y, ext_cx, ext_cy = _grow_chart_frame_for_axis_labels(
        chart_data,
        _bounds(elem, payload, ctx),
        axis_font_px=text_sizes["axis"] / 75,
    )

    source_id = elem.get("data-pptx-shape-id")
    shape_id = ctx.claim_shape_id(
        source_id,
        elem.get("data-pptx-shape-scope"),
    )
    rel_id = ctx.next_rel_id()
    local_index = 1 + sum(1 for part in ctx.package_files if part.startswith("ppt/charts/chart"))
    part_index = ctx.slide_num * 100 + local_index
    if source_package is None:
        chart_style = _classic_chart_style(payload, elem, ctx.inherited_styles)
        is_chartex = chart_data is not None and chart_data["kind"] == "chartex"
        theme_font_spec = (
            None if is_chartex or native_import_source(elem) == "pptx" else ctx.theme_font_spec
        )
        chart_pattern = "chartEx{}.xml" if is_chartex else "chart{}.xml"
        patterns = (
            f"ppt/charts/{chart_pattern}",
            f"ppt/charts/_rels/{chart_pattern}.rels",
            "ppt/embeddings/Microsoft_Excel_Sheet{}.xlsx",
        )
        if is_chartex:
            patterns += ("ppt/charts/style{}.xml", "ppt/charts/colors{}.xml")
        part_index = ctx.package_parts.next_index(
            patterns, part_index, ctx.package_files.keys() | ctx.content_type_overrides.keys(),
        )
    parts: dict[str, bytes] = {}
    content_types: dict[str, str] = {}
    workbook_name = f"Microsoft_Excel_Sheet{part_index}.xlsx"
    workbook_part = f"ppt/embeddings/{workbook_name}"
    if source_package is not None:
        chart_part, source_frame, source_parts, source_content_types = source_package
        chart_name = posixpath.basename(chart_part)
        graphic_uri = CHART_URI
        chart_ref_xml = ""
        ctx.rel_entries.append({
            "id": rel_id,
            "type": CHART_REL_TYPE,
            "target": posixpath.relpath(chart_part, "ppt/slides"),
        })
        parts = source_parts
        content_types = source_content_types
    elif chart_data is not None and chart_data["kind"] == "chartex":
        # Resolve the same default for the series cache and its workbook header.
        if "values" in chart_data:
            chart_data["series_name"] = _chart_ex_series_name(payload, chart_data)
        chart_name = f"chartEx{part_index}.xml"
        style_name = f"style{part_index}.xml"
        colors_name = f"colors{part_index}.xml"
        chart_part = f"ppt/charts/{chart_name}"
        chart_rels_part = f"ppt/charts/_rels/{chart_name}.rels"
        style_part = f"ppt/charts/{style_name}"
        colors_part = f"ppt/charts/{colors_name}"
        graphic_uri = CHARTEX_URI
        chart_ref_xml = (
            f'<cx:chart xmlns:cx="{CHARTEX_URI}" '
            f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            f'r:id="{rel_id}"/>'
        )
        ctx.rel_entries.append({
            "id": rel_id,
            "type": CHARTEX_REL_TYPE,
            "target": f"../charts/{chart_name}",
        })
        if chart_data["type"] == "waterfall":
            chart_data["axes"]["value"] = _waterfall_value_axis(elem, chart_data)
            if not chart_style["grid_color"]:
                chart_data["axes"]["value"]["major_gridlines"] = False
        parts[chart_part] = _chart_ex_xml(
            payload, chart_data, chart_rels_id="rId1", chart_style=chart_style, companion_title=True,
        )
        parts[chart_rels_part] = _chart_ex_rels_xml(
            f"../embeddings/{workbook_name}",
            style_name,
            colors_name,
        )
        parts[style_part] = _chart_ex_style_xml(chart_data["type"], chart_style, text_sizes)
        parts[colors_part] = _chart_ex_colors_xml(payload)
        parts[workbook_part] = _minimal_chart_ex_workbook(chart_data)
        content_types[chart_part] = CHARTEX_CONTENT_TYPE
        content_types[style_part] = CHART_STYLE_CONTENT_TYPE
        content_types[colors_part] = CHART_COLOR_STYLE_CONTENT_TYPE
    else:
        chart_name = f"chart{part_index}.xml"
        chart_part = f"ppt/charts/{chart_name}"
        chart_rels_part = f"ppt/charts/_rels/{chart_name}.rels"
        graphic_uri = CHART_URI
        chart_ref_xml = (
            '<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
            f'r:id="{rel_id}"/>'
        )
        ctx.rel_entries.append({
            "id": rel_id,
            "type": CHART_REL_TYPE,
            "target": f"../charts/{chart_name}",
        })
        parts[chart_part] = _chart_xml(
            elem,
            payload,
            chart_rels_id="rId1",
            chart_data=chart_data,
            inherited_styles=ctx.inherited_styles,
            primary_language=ctx.primary_language,
            theme_font_spec=theme_font_spec,
            chart_bounds=(off_x, off_y, ext_cx, ext_cy),
        )
        parts[chart_rels_part] = _chart_rels_xml(f"../embeddings/{workbook_name}")
        assert chart_data is not None
        if chart_data["kind"] == "xy":
            parts[workbook_part] = _minimal_xy_chart_workbook(chart_data)
        else:
            parts[workbook_part] = _minimal_category_chart_workbook(chart_data)
        content_types[chart_part] = CHART_CONTENT_TYPE

    ctx.package_parts.register(
        parts, content_types, _chart_part_owner(elem, ctx), source=source_package is not None,
    )
    ctx.package_files.update(parts)
    ctx.content_type_overrides.update(content_types)

    source_name = elem.get("data-pptx-shape-name") if source_id is not None else None
    name = _xml_escape(str(source_name or payload.get("name") or elem.get("id") or f"Native Chart {shape_id}"))
    chart_frame_xml = (
        _source_chart_frame_xml(
            source_frame,
            shape_id=shape_id,
            rel_id=rel_id,
            alt_text=elem.get("data-pptx-alt", "").strip(),
        )
        if source_package is not None
        else f'''<p:graphicFrame>
<p:nvGraphicFramePr>
<p:cNvPr id="{shape_id}" name="{name}"/>
<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>
<p:nvPr/>
</p:nvGraphicFramePr>
<p:xfrm><a:off x="{off_x}" y="{off_y}"/><a:ext cx="{ext_cx}" cy="{ext_cy}"/></p:xfrm>
<a:graphic>
<a:graphicData uri="{graphic_uri}">
{chart_ref_xml}
</a:graphicData>
</a:graphic>
</p:graphicFrame>'''
    )
    chart_bounds = (off_x, off_y, off_x + ext_cx, off_y + ext_cy)
    if ctx.native_expectations is not None:
        # Data-only round-trip edits keep the source part and the edited JSON.
        # Opaque copied packages have no authoring data to reconcile.
        data = chart_data
        if source_package is not None and elem.get("data-pptx-roundtrip-object") == "source-chart-package":
            if payload.get("series") or payload.get("plots"):
                data = payload
        if data is not None:
            ctx.native_expectations.append({
                "kind": "chart", "element_id": elem.get("id", ""), "shape_id": shape_id,
                "chart_part": chart_part, **_chart_expectation(data),
                **({"preserved": True} if source_package is not None else {}),
            })
    if source_package is not None:
        return ShapeResult(xml=chart_frame_xml, bounds_emu=chart_bounds)

    assert chart_data is not None
    companions = _chart_companion_shapes(
        ctx, elem, payload,
        chart_bounds=(off_x, off_y, ext_cx, ext_cy),
        chart_style=chart_style,
        text_sizes=text_sizes,
        is_chartex=is_chartex,
        theme_font_spec=theme_font_spec,
    )
    companions.extend(_chart_annotation_companions(ctx, elem))
    if not companions:
        return ShapeResult(xml=chart_frame_xml, bounds_emu=chart_bounds)

    min_x, min_y, max_x, max_y = chart_bounds
    for companion in companions:
        assert companion.bounds_emu is not None
        x0, y0, x1, y1 = companion.bounds_emu
        min_x, min_y = min(min_x, x0), min(min_y, y0)
        max_x, max_y = max(max_x, x1), max(max_y, y1)
    companion_xml = "".join(companion.xml for companion in companions)
    if source_id is not None:
        # Preserve the imported frame's hierarchy and Morph object type.
        # Frame-first output keeps animation and trace consumers on its id.
        return ShapeResult(
            xml=chart_frame_xml + companion_xml,
            bounds_emu=(min_x, min_y, max_x, max_y),
        )

    group_w, group_h = max_x - min_x, max_y - min_y
    validate_ooxml_xfrm(min_x, min_y, group_w, group_h)
    group_id = ctx.next_id()
    # The marker owns one selectable/animatable unit. Identity mapping keeps
    # the chart and labels at their already resolved slide coordinates.
    xml = f'''<p:grpSp>
<p:nvGrpSpPr>
<p:cNvPr id="{group_id}" name="{name}"/>
<p:cNvGrpSpPr/><p:nvPr/>
</p:nvGrpSpPr>
<p:grpSpPr><a:xfrm>
<a:off x="{min_x}" y="{min_y}"/><a:ext cx="{group_w}" cy="{group_h}"/>
<a:chOff x="{min_x}" y="{min_y}"/><a:chExt cx="{group_w}" cy="{group_h}"/>
</a:xfrm></p:grpSpPr>
{chart_frame_xml}{companion_xml}
</p:grpSp>'''
    return ShapeResult(xml=xml, bounds_emu=(min_x, min_y, max_x, max_y))


def _validate_native_object_marker_payload(
    elem: ET.Element,
    *,
    validate_chrome: bool = True,
    ctx: ConvertContext | None = None,
    ancestors: tuple[ET.Element, ...] = (),
    require_fresh_fallback: bool = False,
    document_root: ET.Element | None = None,
) -> tuple[str, dict[str, Any], list[list[Any]] | FormulaSpec | None]:
    try:
        kind = native_replacement_kind(elem)
    except NativeMarkerAttributeError as exc:
        raise RuntimeError(str(exc)) from exc
    if not kind:
        return "", {}, None
    status_errors = native_marker_status_errors(elem)
    if status_errors:
        raise RuntimeError("; ".join(status_errors))
    if kind not in _NATIVE_KINDS:
        raise RuntimeError(f"Unsupported data-pptx-replace-with value: {kind}")
    if _local_tag(elem) != "g":
        raise RuntimeError("Native PPTX replacement markers must be <g> elements")
    native_marker_transform(elem.get("transform"))
    if require_fresh_fallback and kind in {"chart", "table"}:
        require_fresh_native_fallback(elem, use_runtime_snapshot=True)

    try:
        payload = _load_payload(elem, kind)
    except NativeMarkerAttributeError as exc:
        raise RuntimeError(str(exc)) from exc
    if native_json_is_authoritative(elem):
        missing_bounds = [
            key for key in ("x", "y", "width", "height")
            if payload.get(key) is None
        ]
        if missing_bounds:
            raise RuntimeError(
                "JSON-authoritative Chart/Table metadata requires explicit "
                "x/y/width/height; missing " + ", ".join(missing_bounds)
            )
    bounds_ctx = ctx or _native_marker_validation_context(elem, ancestors)
    off_x, off_y, ext_cx, ext_cy, _ = _validate_bounds_inputs(elem, payload, bounds_ctx)
    validated_data: list[list[Any]] | FormulaSpec | None = None
    if kind == "table":
        _expanded_payload, table_rows, col_count, _merge_layout = (
            _validate_table_payload(payload, preserve_source_style=native_import_source(elem) == "pptx")
        )
        validated_data = table_rows
        if ext_cx < col_count or ext_cy < len(table_rows):
            raise RuntimeError(
                "Native PPTX table bounds must provide at least one EMU per row and column"
            )
    elif kind == "chart":
        source_package = _decode_source_chart_package(payload)
        if (
            elem.get("data-pptx-roundtrip-object")
            == "source-chart-package"
            and source_package is None
        ):
            raise RuntimeError(
                "Round-trip source-chart marker requires source_package"
            )
        if source_package is None:
            chart_data = _chart_data(payload, preserve_source=native_import_source(elem) == "pptx")
            _chart_plot_area_layout(
                chart_data,
                (off_x, off_y, ext_cx, ext_cy),
            )
            if ctx is None:
                viewbox = document_root.get("viewBox") if document_root is not None else None
                if viewbox and native_import_source(elem) != "pptx":
                    dimensions = parse_project_viewbox(viewbox).pixel_dimensions
                    bounds_ctx.viewport_width, bounds_ctx.viewport_height = dimensions
                sizes = _chart_text_sizes(payload, elem)
                bounds = _grow_chart_frame_for_axis_labels(
                    chart_data, (off_x, off_y, ext_cx, ext_cy), axis_font_px=sizes["axis"] / 75,
                )
                _chart_companion_shapes(
                    bounds_ctx, elem, payload, chart_bounds=bounds, text_sizes=sizes,
                    is_chartex=chart_data["kind"] == "chartex", check_viewport=bool(viewbox),
                )
            if validate_chrome and native_import_source(elem) != "pptx":
                chrome_errors = _native_chart_chrome_errors(elem, payload)
                if chrome_errors:
                    raise RuntimeError("; ".join(chrome_errors))
    else:
        validated_data = validate_formula_payload(payload, ctx=ctx, preview=elem)
    return kind, payload, validated_data


def validate_native_object_marker(
    elem: ET.Element,
    *,
    ancestors: tuple[ET.Element, ...] = (),
    document_root: ET.Element | None = None,
) -> None:
    """Validate a native replacement marker without mutating the package."""
    _validated_marker_projection(elem, ancestors, document_root, project=False)


def _projection_warnings_for_validated_marker(
    elem: ET.Element,
    kind: str,
    payload: dict[str, Any],
    validated_data: list[list[Any]] | FormulaSpec | None,
) -> list[str]:
    if (
        native_json_is_authoritative(elem)
        or native_import_source(elem) == "pptx"
    ):
        return []
    if kind == "table" and isinstance(validated_data, list):
        # Expand a copy for the parity checks; the caller keeps the original
        # payload so the table writer can expand it again itself.
        return _native_table_warnings(
            elem,
            expand_semantic_table_payload(payload),
            validated_data,
        )
    if kind == "chart" and payload.get("source_package") is None:
        return _native_chart_chrome_warnings(elem, payload)
    return []


def _marker_ancestors(elem: ET.Element, parent_by_id: dict[int, ET.Element]) -> tuple[ET.Element, ...]:
    chain: list[ET.Element] = []
    current = parent_by_id.get(id(elem))
    while current is not None:
        if _local_tag(current) in {"g", "a", "svg"}:
            chain.append(current)
        current = parent_by_id.get(id(current))
    return tuple(reversed(chain))


def _validated_marker_projection(
    elem: ET.Element,
    ancestors: tuple[ET.Element, ...],
    document_root: ET.Element | None,
    *,
    project: bool = True,
) -> tuple[str, list[str]]:
    """Resolve chrome, companion text and style from the same document context."""
    if document_root is not None and document_root is not elem:
        parents = {id(child): parent for parent in document_root.iter() for child in parent}
        ancestors = _marker_ancestors(elem, parents) or ancestors
        if ancestors and ancestors[0] is document_root:
            ancestors = ancestors[1:]
    chain = (document_root, *ancestors) if document_root is not None else ancestors
    with fallback_text_inheritance(
        inherited_text_attrs(chain),
        ancestor_matrix=inherited_transform_matrix(ancestors),
        ancestor_opacity=inherited_opacity(chain),
        ancestor_chain=chain,
    ):
        kind, payload, validated_data = _validate_native_object_marker_payload(
            elem, ancestors=ancestors, document_root=document_root,
        )
        if not project:
            return kind, []
        return kind, _projection_warnings_for_validated_marker(elem, kind, payload, validated_data)


def native_object_projection_warnings(
    elem: ET.Element,
    *,
    ancestors: tuple[ET.Element, ...] = (),
    document_root: ET.Element | None = None,
) -> list[str]:
    """Return SVG-first fallback details that marker metadata does not project."""
    _, warnings = _validated_marker_projection(elem, ancestors, document_root)
    return warnings


def validate_native_object_marker_with_warnings(
    elem: ET.Element,
    *,
    ancestors: tuple[ET.Element, ...] = (),
    document_root: ET.Element | None = None,
) -> list[str]:
    """Validate a native replacement marker and return non-fatal warnings."""
    kind, projection = _validated_marker_projection(elem, ancestors, document_root)
    warnings = (
        native_fallback_contract_warnings(
            elem,
            document_root=document_root,
        )
        if kind in {"chart", "table"} else []
    )
    # The final checker reports these as warnings because activation is an
    # export-time choice; ``--native-charts-and-tables`` refuses the same
    # findings as errors, so say so where the author reads them.
    warnings.extend(
        f"{warning} (blocks --native-charts-and-tables export)"
        for warning in projection
    )
    return warnings


def native_object_marker_warnings(
    elem: ET.Element,
    *,
    ancestors: tuple[ET.Element, ...] = (),
    document_root: ET.Element | None = None,
) -> list[str]:
    """Return non-fatal warnings for a native replacement marker."""
    return validate_native_object_marker_with_warnings(
        elem,
        ancestors=ancestors,
        document_root=document_root,
    )


def convert_native_object(elem: ET.Element, ctx: ConvertContext) -> ShapeResult | None:
    """Convert a marked SVG group to its native PowerPoint object."""
    try:
        kind = native_replacement_kind(elem)
    except NativeMarkerAttributeError as exc:
        raise RuntimeError(str(exc)) from exc
    if not kind:
        return None

    kind, payload, validated_data = _validate_native_object_marker_payload(
        elem,
        validate_chrome=False,
        ctx=ctx,
        require_fresh_fallback=True,
    )
    if kind == "formula":
        formula_spec = (
            validated_data if isinstance(validated_data, FormulaSpec) else None
        )
        return build_native_formula(elem, ctx, payload, formula_spec)

    marker_id = elem.get("id") or "<unnamed>"
    for warning in native_fallback_contract_warnings(
        elem,
        use_runtime_snapshot=True,
    ):
        print(
            f"  Warning: data-pptx-replace-with marker {marker_id}: {warning}",
            file=sys.stderr,
        )
    # The original ancestor chain also supplies visibility and root paint servers.
    chain = _marker_ancestors(elem, ctx.parent_by_id)
    with fallback_text_inheritance(
        {**inherited_text_attrs(chain), **ctx.inherited_styles},
        ancestor_opacity=ctx.opacity_multiplier,
        ancestor_chain=chain,
        definitions=ctx.defs,
    ):
        if kind == "table":
            return _build_native_table(elem, ctx, payload)
        if payload.get("source_package") is None:
            payload, warnings = _native_chart_export_payload(elem, payload)
            for warning in warnings:
                print(
                    f"  Warning: data-pptx-replace-with marker {marker_id}: {warning}",
                    file=sys.stderr,
                )
        return _build_native_chart(elem, ctx, payload)
