#!/usr/bin/env python3
"""
PPT Master - Shape Boolean Core

Resolve closed SVG or text-outline operands into SVG-root-coordinate paths and
apply PowerPoint-compatible merge-shapes operations without mutating the source.
Callers insert returned paths at the original z-order under the final semantic
or structured parent, never under the old transformed ancestor.

Usage:
    Import render_boolean_svg_fragments from svg_to_pptx.shape_boolean.

Examples:
    fragment = render_boolean_svg_fragments(
        "projects/demo/svg_output/slide-01.svg",
        operation="intersect",
        source_ids=("shape-a", "shape-b"),
        output_id="shape-overlap",
    )

Dependencies:
    skia-pathops, local PPT Master modules, and uharfbuzz for text operands
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from pptx_to_svg.emu_units import Xfrm
from pptx_to_svg.preset_authoring import (
    authored_preset_encoding,
    render_clip_path_fragment,
    render_preset_shape_fragment,
    validate_authored_preset_group,
)
from pptx_to_svg.preset_registry_to_svg import render_preset_geometry
from pptx_to_svg.preset_shorthand import reject_preset_shorthands
from pptx_to_svg.preset_svg_markup import attrs_to_xml
from svg_xml import is_svg_element

from .drawingml.context import AffineMatrix, IDENTITY_MATRIX
from .drawingml.paths import (
    PathCommand,
    normalize_path_commands,
    parse_svg_path,
    parse_svg_points,
    path_commands_to_pathops as _commands_to_pathops,
    svg_path_to_absolute,
    transform_path_commands,
)
from .drawingml.utils import (
    format_project_geometry_length,
    format_project_stroke_miterlimit,
    matrix_multiply,
    parse_inline_style,
    parse_opacity,
    parse_project_geometry_length,
    parse_project_paint,
    parse_project_stroke_dasharray,
    parse_project_stroke_enum,
    parse_project_stroke_miterlimit,
    parse_transform_matrix,
)


BOOLEAN_OPERATIONS = frozenset({
    "combine",
    "fragment",
    "intersect",
    "partition",
    "subtract",
    "union",
})

_BOOLEAN_TAGS = frozenset({"circle", "ellipse", "path", "polygon", "rect"})
_DEFINITION_TAGS = frozenset({
    "clipPath",
    "defs",
    "marker",
    "mask",
    "metadata",
    "pattern",
    "symbol",
})
_ID_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.:-]*")
_STYLE_OVERRIDE_ATTRS = (
    "fill",
    "fill-opacity",
    "opacity",
    "stroke",
    "stroke-dasharray",
    "stroke-width",
    "stroke-opacity",
    "stroke-linecap",
    "stroke-linejoin",
    "stroke-miterlimit",
)
_PRESENTATION_ATTRS = (
    *_STYLE_OVERRIDE_ATTRS,
    "vector-effect",
)
_ROUNDTRIP_TRANSPORT_ATTRS = frozenset({
    "data-pptx-custgeom",
    "data-pptx-custgeom-ref",
    "data-pptx-geometry-kind",
    "data-pptx-native",
    "data-pptx-native-ref",
    "data-pptx-native-source",
    "data-pptx-native-status",
    "data-pptx-part",
    "data-pptx-shape-id",
    "data-pptx-shape-scope",
    "data-pptx-source-ref",
})
_RESULT_PRECISION = 6
_BEZIER_QUARTER_K = 0.5522847498307936


def render_boolean_svg_fragments(
    svg_file: str | Path,
    *,
    operation: str,
    source_ids: Sequence[str],
    output_id: str,
    style: Mapping[str, str] | None = None,
    font_dirs: Sequence[str | Path] = (),
    exclude_cutters: bool = False,
    as_clip_path: bool = False,
) -> str:
    """Return canonical SVG path fragments for one merge-shapes operation.

    The first source is the primary shape: subtract removes all later sources
    from it, partition slices only the primary shape using later sources as
    cutters, and every result inherits its effective presentation attributes.
    All transforms are baked into SVG-root coordinates, so callers insert the
    result at the original z-order under the final semantic or structured
    parent, never under the old transformed ancestor. Fragment and partition
    return top-to-bottom, left-to-right sibling paths named ``<output_id>-1``
    onward; every other operation returns one path named exactly ``output_id``.
    """
    if not isinstance(operation, str):
        raise ValueError("Shape Boolean operation must be a string")
    normalized_operation = operation.strip().lower()
    if normalized_operation not in BOOLEAN_OPERATIONS:
        allowed = ", ".join(sorted(BOOLEAN_OPERATIONS))
        raise ValueError(
            f"Unsupported shape Boolean operation {operation!r}; use {allowed}"
        )
    if not isinstance(exclude_cutters, bool):
        raise ValueError("exclude_cutters must be a boolean")
    if exclude_cutters and normalized_operation != "partition":
        raise ValueError(
            "exclude_cutters is supported only with operation='partition'"
        )
    if not isinstance(as_clip_path, bool):
        raise ValueError("as_clip_path must be a boolean")
    source_id_list = _validate_source_ids(source_ids)
    _validate_output_id(output_id)
    style_overrides = _validate_style_overrides(style)
    if as_clip_path and style_overrides:
        raise ValueError(
            "--as-clip-path emits geometry only and cannot be combined with "
            "style overrides: " + ", ".join(sorted(style_overrides))
        )

    source_path = Path(svg_file)
    try:
        root = ET.parse(source_path).getroot()
    except ET.ParseError as exc:
        raise ValueError(f"Cannot parse SVG {source_path}: {exc}") from exc
    return _render_boolean_from_root(
        root,
        operation=normalized_operation,
        source_id_list=source_id_list,
        output_id=output_id,
        style_overrides=style_overrides,
        font_dirs=font_dirs,
        source_label=str(source_path),
        exclude_cutters=exclude_cutters,
        as_clip_path=as_clip_path,
    )


def render_boolean_svg_fragments_from_xml(
    svg_xml: str,
    *,
    operation: str,
    source_ids: Sequence[str],
    output_id: str,
    style: Mapping[str, str] | None = None,
    font_dirs: Sequence[str | Path] = (),
    exclude_cutters: bool = False,
    piece_fills: Sequence[str] | None = None,
    as_clip_path: bool = False,
) -> str:
    """Return canonical SVG path fragments from an in-memory SVG XML string."""
    if not isinstance(operation, str):
        raise ValueError("Shape Boolean operation must be a string")
    normalized_operation = operation.strip().lower()
    if normalized_operation not in BOOLEAN_OPERATIONS:
        allowed = ", ".join(sorted(BOOLEAN_OPERATIONS))
        raise ValueError(
            f"Unsupported shape Boolean operation {operation!r}; use {allowed}"
        )
    if not isinstance(exclude_cutters, bool):
        raise ValueError("exclude_cutters must be a boolean")
    if exclude_cutters and normalized_operation != "partition":
        raise ValueError(
            "exclude_cutters is supported only with operation='partition'"
        )
    if not isinstance(as_clip_path, bool):
        raise ValueError("as_clip_path must be a boolean")
    source_id_list = _validate_source_ids(source_ids)
    _validate_output_id(output_id)
    style_overrides = _validate_style_overrides(style)
    if as_clip_path and (style_overrides or piece_fills):
        raise ValueError(
            "--as-clip-path emits geometry only and cannot be combined with "
            "paint or style overrides"
        )
    try:
        root = ET.fromstring(svg_xml)
    except ET.ParseError as exc:
        raise ValueError(f"Cannot parse SVG XML: {exc}") from exc
    return _render_boolean_from_root(
        root,
        operation=normalized_operation,
        source_id_list=source_id_list,
        output_id=output_id,
        style_overrides=style_overrides,
        font_dirs=font_dirs,
        source_label="<stdin>",
        exclude_cutters=exclude_cutters,
        piece_fills=piece_fills,
        as_clip_path=as_clip_path,
    )


_SPEC_ITEM_FIELDS = frozenset({
    "operation",
    "id",
    "operands",
    "exclude_cutters",
    "as_clip_path",
    "fills",
    "fill",
    "fill_opacity",
    "opacity",
    "stroke",
    "stroke_dasharray",
    "stroke_width",
    "stroke_opacity",
    "stroke_linecap",
    "stroke_linejoin",
    "stroke_miterlimit",
    "font_dirs",
})
_SPEC_WRAPPER_FIELDS = frozenset({"shared", "items"})
_SPEC_STYLE_MAP = {
    "fill": "fill",
    "fill_opacity": "fill-opacity",
    "opacity": "opacity",
    "stroke": "stroke",
    "stroke_dasharray": "stroke-dasharray",
    "stroke_width": "stroke-width",
    "stroke_opacity": "stroke-opacity",
    "stroke_linecap": "stroke-linecap",
    "stroke_linejoin": "stroke-linejoin",
    "stroke_miterlimit": "stroke-miterlimit",
}


_OPERAND_ALLOWED_FIELDS: dict[str, frozenset[str]] = {
    "rect": frozenset({"type", "frame", "x", "y", "width", "height", "rx", "ry", "rotate", "transform"}),
    "circle": frozenset({"type", "cx", "cy", "r", "rotate", "transform"}),
    "ellipse": frozenset({"type", "cx", "cy", "rx", "ry", "rotate", "transform"}),
    "polygon": frozenset({"type", "points", "rotate", "transform"}),
    "path": frozenset({"type", "d", "rotate", "transform"}),
    "preset": frozenset({"type", "preset", "frame", "adjustments", "rotate", "transform"}),
    "text": frozenset({
        "type", "text", "x", "y", "font_size",
        "font_family", "font_weight", "font_style",
        "text_anchor", "letter_spacing", "rotate", "transform",
    }),
}


def _require_finite_number(value: Any, *, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError(f"{label} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be a finite number")
    return result


def _validate_spec_style(
    raw_item: Mapping[str, Any],
    *,
    label: str,
    normalized_operation: str,
) -> tuple[dict[str, str], list[str] | None]:
    """Validate render-spec style attributes strictly against project contracts."""
    piece_fills: list[str] | None = None
    raw_fills = raw_item.get("fills")
    if raw_fills is not None:
        if normalized_operation not in {"fragment", "partition"}:
            raise ValueError(
                f"{label}.fills is supported only with operation='fragment' or 'partition'"
            )
        if not isinstance(raw_fills, list) or not raw_fills:
            raise ValueError(f"{label}.fills must be a non-empty JSON array of paints")
        piece_fills = []
        for idx, entry in enumerate(raw_fills):
            if not isinstance(entry, str) or not entry.strip():
                raise ValueError(
                    f"{label}.fills[{idx}] must be a non-empty paint string"
                )
            text = entry.strip()
            parse_project_paint(text, "fill")
            piece_fills.append(text)

    if "fill" not in raw_item and "stroke" not in raw_item and piece_fills is None:
        raise ValueError(
            f"{label} must specify explicit fill, fills, and/or stroke paint"
        )
    style: dict[str, str] = {}
    for field_name, attr_name in _SPEC_STYLE_MAP.items():
        if field_name not in raw_item or raw_item[field_name] is None:
            continue
        raw_val = raw_item[field_name]
        if attr_name in ("fill", "stroke"):
            if not isinstance(raw_val, str) or not raw_val.strip():
                raise ValueError(f"{label}.{field_name} must be a non-empty string")
            text = raw_val.strip()
            parse_project_paint(text, attr_name)
            style[attr_name] = text
        elif attr_name in ("fill-opacity", "stroke-opacity", "opacity"):
            num = _require_finite_number(raw_val, label=f"{label}.{field_name}")
            if not 0.0 <= num <= 1.0:
                raise ValueError(
                    f"{label}.{field_name} must be between 0 and 1"
                )
            style[attr_name] = _format_number(num)
        elif attr_name == "stroke-width":
            num = _require_finite_number(raw_val, label=f"{label}.{field_name}")
            if num < 0.0:
                raise ValueError(
                    f"{label}.{field_name} must be non-negative"
                )
            style[attr_name] = _format_number(num)
        elif attr_name == "stroke-dasharray":
            if not isinstance(raw_val, str) or not raw_val.strip():
                raise ValueError(f"{label}.{field_name} must be a non-empty string")
            text = raw_val.strip()
            parse_project_stroke_dasharray(text)
            style[attr_name] = text
        elif attr_name in ("stroke-linecap", "stroke-linejoin"):
            if not isinstance(raw_val, str):
                raise ValueError(f"{label}.{field_name} must be a string")
            style[attr_name] = parse_project_stroke_enum(attr_name, raw_val)
        elif attr_name == "stroke-miterlimit":
            if isinstance(raw_val, bool) or not isinstance(raw_val, (str, int, float, Decimal)):
                raise ValueError(f"{label}.{field_name} must be a number >= 1")
            style[attr_name] = str(raw_val)

    if piece_fills is not None and "fill" not in style:
        style["fill"] = piece_fills[0]
    style.setdefault("fill", "none")
    style.setdefault("stroke", "none")
    fill_opacity = float(style.get("fill-opacity", "1"))
    stroke_visible = (
        style["stroke"].lower() not in {"none", "transparent"}
        and float(style.get("stroke-opacity", "1")) > 0.0
        and float(style.get("stroke-width", "1")) > 0.0
    )
    if float(style.get("opacity", "1")) <= 0.0:
        raise ValueError(
            f"{label} requires at least one non-transparent visible fill or stroke"
        )
    if piece_fills is not None:
        if not stroke_visible and any(
            entry.lower() in {"none", "transparent"} or fill_opacity <= 0.0
            for entry in piece_fills
        ):
            raise ValueError(
                f"{label}.fills entries must be visible when stroke is none"
            )
    else:
        fill_visible = (
            style["fill"].lower() not in {"none", "transparent"}
            and fill_opacity > 0.0
        )
        if not fill_visible and not stroke_visible:
            raise ValueError(
                f"{label} requires at least one non-transparent visible fill or stroke"
            )
    return style, piece_fills


def _resolve_shared_operand(
    operand: Any,
    shared_operands: Mapping[str, Mapping[str, Any]],
    *,
    label: str,
) -> Any:
    if not isinstance(operand, Mapping) or "$ref" not in operand:
        return operand
    ref_name = operand["$ref"]
    if not isinstance(ref_name, str) or not ref_name.strip():
        raise ValueError(f"{label}.$ref must be a non-empty string")
    if ref_name not in shared_operands:
        raise ValueError(
            f"{label} references unknown shared operand {ref_name!r}"
        )
    resolved = dict(shared_operands[ref_name])
    for key, value in operand.items():
        if key != "$ref":
            resolved[key] = value
    return resolved


def render_boolean_spec_fragments(
    spec_or_items: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    *,
    font_dirs: Sequence[str | Path] = (),
    as_clip_path: bool = False,
) -> str:
    """Render one or more inline JSON Boolean specs directly to SVG paths."""
    shared_operands: dict[str, Mapping[str, Any]] = {}
    if isinstance(spec_or_items, Mapping):
        if "items" in spec_or_items or "shared" in spec_or_items:
            unknown_top = sorted(set(spec_or_items) - _SPEC_WRAPPER_FIELDS)
            if unknown_top:
                raise ValueError(
                    "Boolean spec wrapper has unsupported fields: "
                    + ", ".join(unknown_top)
                )
            raw_items = spec_or_items.get("items")
            if (
                not isinstance(raw_items, Sequence)
                or isinstance(raw_items, (str, bytes))
                or not raw_items
            ):
                raise ValueError("Boolean spec wrapper 'items' must be a non-empty array")
            raw_shared = spec_or_items.get("shared")
            if raw_shared is not None:
                if not isinstance(raw_shared, Mapping):
                    raise ValueError("Boolean spec wrapper 'shared' must be a JSON object")
                for ref_key, ref_obj in raw_shared.items():
                    if not isinstance(ref_key, str) or not ref_key.strip():
                        raise ValueError("Boolean spec 'shared' keys must be non-empty strings")
                    if not isinstance(ref_obj, Mapping):
                        raise ValueError(
                            f"shared.{ref_key} must be a JSON operand object"
                        )
                    if "$ref" in ref_obj:
                        raise ValueError(
                            f"shared.{ref_key} cannot nest '$ref'"
                        )
                    shared_operands[ref_key] = ref_obj
            items: Sequence[Any] = raw_items
        else:
            items = (spec_or_items,)
    elif isinstance(spec_or_items, Sequence) and not isinstance(
        spec_or_items, (str, bytes)
    ):
        if not spec_or_items:
            raise ValueError("Boolean spec array must not be empty")
        items = spec_or_items
    else:
        raise ValueError("Boolean spec must be a JSON object or non-empty array")

    fragments: list[str] = []
    emitted_ids: set[str] = set()
    for index, raw_item in enumerate(items):
        label = f"specs[{index}]" if len(items) > 1 else "spec"
        if not isinstance(raw_item, Mapping):
            raise ValueError(f"{label} must be a JSON object")
        unknown = sorted(set(raw_item) - _SPEC_ITEM_FIELDS)
        if unknown:
            raise ValueError(
                f"{label} has unsupported fields: {', '.join(unknown)}"
            )
        missing = [
            key for key in ("operation", "id", "operands")
            if key not in raw_item
        ]
        if missing:
            raise ValueError(f"{label} is missing: {', '.join(missing)}")

        raw_op = raw_item["operation"]
        if not isinstance(raw_op, str) or not raw_op.strip():
            raise ValueError(f"{label}.operation must be a non-empty string")
        normalized_op = raw_op.strip().lower()
        if normalized_op not in BOOLEAN_OPERATIONS:
            allowed = ", ".join(sorted(BOOLEAN_OPERATIONS))
            raise ValueError(
                f"{label}.operation {raw_op!r} is unsupported; use {allowed}"
            )

        raw_exclude = raw_item.get("exclude_cutters", False)
        if not isinstance(raw_exclude, bool):
            raise ValueError(f"{label}.exclude_cutters must be a boolean")
        if raw_exclude and normalized_op != "partition":
            raise ValueError(
                f"{label}.exclude_cutters is supported only with operation='partition'"
            )

        raw_id = raw_item["id"]
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ValueError(f"{label}.id must be a non-empty string")
        output_id = raw_id
        _validate_output_id(output_id)

        raw_operands = raw_item["operands"]
        if (
            not isinstance(raw_operands, Sequence)
            or isinstance(raw_operands, (str, bytes))
            or len(raw_operands) < 2
        ):
            raise ValueError(f"{label}.operands must contain at least two shapes")

        operand_markup: list[str] = []
        source_ids: list[str] = []
        for op_index, raw_operand in enumerate(raw_operands):
            op_label = f"{label}.operands[{op_index}]"
            operand = _resolve_shared_operand(
                raw_operand,
                shared_operands,
                label=op_label,
            )
            op_id = f"__bool_op_{op_index}"
            source_ids.append(op_id)
            operand_markup.append(
                _operand_dict_to_svg(
                    operand,
                    op_id,
                    label=op_label,
                )
            )

        item_clip_path = raw_item.get("as_clip_path", as_clip_path)
        if not isinstance(item_clip_path, bool):
            raise ValueError(f"{label}.as_clip_path must be a boolean")
        if item_clip_path:
            paint_fields = [
                key for key in ("fills", *_SPEC_STYLE_MAP)
                if raw_item.get(key) is not None
            ]
            if paint_fields:
                raise ValueError(
                    f"{label} with as_clip_path=true emits geometry only and "
                    "cannot specify paint/style fields: "
                    + ", ".join(sorted(paint_fields))
                )
            style: dict[str, str] = {}
            piece_fills: list[str] | None = None
        else:
            style, piece_fills = _validate_spec_style(
                raw_item,
                label=label,
                normalized_operation=normalized_op,
            )

        item_font_dirs: list[str | Path] = list(font_dirs)
        raw_font_dirs = raw_item.get("font_dirs")
        if raw_font_dirs is not None:
            if not isinstance(raw_font_dirs, list) or not all(
                isinstance(entry, str) for entry in raw_font_dirs
            ):
                raise ValueError(f"{label}.font_dirs must be a list of paths")
            item_font_dirs.extend(Path(entry) for entry in raw_font_dirs)

        svg_xml = (
            '<svg xmlns="http://www.w3.org/2000/svg">\n'
            + "\n".join(operand_markup)
            + "\n</svg>"
        )
        fragment_text = render_boolean_svg_fragments_from_xml(
            svg_xml,
            operation=normalized_op,
            source_ids=source_ids,
            output_id=output_id,
            style=style,
            font_dirs=item_font_dirs,
            exclude_cutters=raw_exclude,
            piece_fills=piece_fills,
            as_clip_path=item_clip_path,
        )
        wrapper = ET.fromstring(
            f'<svg xmlns="http://www.w3.org/2000/svg">{fragment_text}</svg>'
        )
        for child in list(wrapper):
            child_id = child.get("id")
            if child_id in emitted_ids:
                raise ValueError(
                    f"{label} produces duplicate output id {child_id!r} in batch"
                )
            if child_id:
                emitted_ids.add(child_id)
        fragments.append(fragment_text)
    return "\n".join(fragments)


def _center_rotate_transform(
    rotate_deg: float | None,
    cx: float,
    cy: float,
) -> str | None:
    if rotate_deg is None or rotate_deg == 0.0:
        return None
    return (
        f"rotate({_format_number(rotate_deg)} "
        f"{_format_number(cx)} {_format_number(cy)})"
    )


def _operand_dict_to_svg(
    operand: Any,
    element_id: str,
    *,
    label: str,
) -> str:
    """Serialize one inline JSON operand into a valid SVG shape element."""
    if not isinstance(operand, Mapping):
        raise ValueError(f"{label} must be a JSON object")
    raw_kind = operand.get("type")
    if not isinstance(raw_kind, str) or not raw_kind.strip():
        raise ValueError(f"{label} requires a string 'type' field")
    kind = raw_kind.strip().lower()
    allowed_fields = _OPERAND_ALLOWED_FIELDS.get(kind)
    if allowed_fields is None:
        raise ValueError(
            f"{label} has unsupported operand type {kind!r}; use rect, circle, "
            "ellipse, polygon, path, preset, or text"
        )
    unknown_fields = sorted(set(operand) - allowed_fields)
    if unknown_fields:
        raise ValueError(
            f"{label} ({kind}) has unsupported field(s): {', '.join(unknown_fields)}"
        )

    base_attrs: dict[str, str] = {
        "id": element_id,
        "fill": "#000000",
        "stroke": "none",
    }
    transform = operand.get("transform")
    raw_rotate = operand.get("rotate")
    if transform is not None and raw_rotate is not None:
        raise ValueError(
            f"{label} cannot combine 'rotate' and 'transform'; use one or the other"
        )
    rotate_deg: float | None = None
    if raw_rotate is not None:
        rotate_deg = _require_finite_number(raw_rotate, label=f"{label}.rotate")
    if transform is not None:
        if not isinstance(transform, str) or not transform.strip():
            raise ValueError(f"{label}.transform must be a non-empty string")
        base_attrs["transform"] = transform

    if kind == "rect":
        if "frame" in operand:
            frame = operand["frame"]
            if not isinstance(frame, list) or len(frame) != 4:
                raise ValueError(f"{label}.frame must be [x, y, width, height]")
            x, y, width, height = (
                _require_finite_number(frame[idx], label=f"{label}.frame[{idx}]")
                for idx in range(4)
            )
        else:
            missing = [
                k for k in ("x", "y", "width", "height") if k not in operand
            ]
            if missing:
                raise ValueError(
                    f"{label} rect requires frame or {', '.join(missing)}"
                )
            x = _require_finite_number(operand["x"], label=f"{label}.x")
            y = _require_finite_number(operand["y"], label=f"{label}.y")
            width = _require_finite_number(operand["width"], label=f"{label}.width")
            height = _require_finite_number(operand["height"], label=f"{label}.height")
        rot_attr = _center_rotate_transform(rotate_deg, x + width / 2.0, y + height / 2.0)
        attrs = {
            **base_attrs,
            "x": _format_number(x),
            "y": _format_number(y),
            "width": _format_number(width),
            "height": _format_number(height),
        }
        if rot_attr is not None:
            attrs["transform"] = rot_attr
        for radius in ("rx", "ry"):
            if operand.get(radius) is not None:
                rad = _require_finite_number(
                    operand[radius], label=f"{label}.{radius}"
                )
                attrs[radius] = _format_number(rad)
        return f"<rect{attrs_to_xml(attrs)}/>"

    if kind == "circle":
        missing = [k for k in ("cx", "cy", "r") if k not in operand]
        if missing:
            raise ValueError(f"{label} circle is missing: {', '.join(missing)}")
        cx = _require_finite_number(operand["cx"], label=f"{label}.cx")
        cy = _require_finite_number(operand["cy"], label=f"{label}.cy")
        rot_attr = _center_rotate_transform(rotate_deg, cx, cy)
        attrs = {
            **base_attrs,
            "cx": _format_number(cx),
            "cy": _format_number(cy),
            "r": _format_number(_require_finite_number(operand["r"], label=f"{label}.r")),
        }
        if rot_attr is not None:
            attrs["transform"] = rot_attr
        return f"<circle{attrs_to_xml(attrs)}/>"

    if kind == "ellipse":
        missing = [k for k in ("cx", "cy", "rx", "ry") if k not in operand]
        if missing:
            raise ValueError(f"{label} ellipse is missing: {', '.join(missing)}")
        cx = _require_finite_number(operand["cx"], label=f"{label}.cx")
        cy = _require_finite_number(operand["cy"], label=f"{label}.cy")
        rot_attr = _center_rotate_transform(rotate_deg, cx, cy)
        attrs = {
            **base_attrs,
            "cx": _format_number(cx),
            "cy": _format_number(cy),
            "rx": _format_number(_require_finite_number(operand["rx"], label=f"{label}.rx")),
            "ry": _format_number(_require_finite_number(operand["ry"], label=f"{label}.ry")),
        }
        if rot_attr is not None:
            attrs["transform"] = rot_attr
        return f"<ellipse{attrs_to_xml(attrs)}/>"

    if kind == "polygon":
        raw_points = operand.get("points")
        if raw_points is None:
            raise ValueError(f"{label} polygon requires 'points'")
        if isinstance(raw_points, list):
            parts = []
            for pt_idx, pt in enumerate(raw_points):
                if not isinstance(pt, list) or len(pt) != 2:
                    raise ValueError(
                        f"{label}.points[{pt_idx}] must be an [x, y] pair"
                    )
                px = _require_finite_number(pt[0], label=f"{label}.points[{pt_idx}][0]")
                py = _require_finite_number(pt[1], label=f"{label}.points[{pt_idx}][1]")
                parts.append(f"{_format_number(px)},{_format_number(py)}")
            points_text = " ".join(parts)
        elif isinstance(raw_points, str) and raw_points.strip():
            points_text = raw_points
        else:
            raise ValueError(f"{label}.points must be a string or [x, y] array")
        attrs = {**base_attrs, "points": points_text}
        if rotate_deg is not None and rotate_deg != 0.0:
            parsed_pts = parse_svg_points(points_text, min_points=3)
            xs = [pt[0] for pt in parsed_pts]
            ys = [pt[1] for pt in parsed_pts]
            rot_attr = _center_rotate_transform(
                rotate_deg,
                (min(xs) + max(xs)) / 2.0,
                (min(ys) + max(ys)) / 2.0,
            )
            if rot_attr is not None:
                attrs["transform"] = rot_attr
        return f"<polygon{attrs_to_xml(attrs)}/>"

    if kind == "path":
        d_val = operand.get("d")
        if not isinstance(d_val, str) or not d_val.strip():
            raise ValueError(f"{label} path requires non-empty 'd'")
        attrs = {**base_attrs, "d": d_val}
        if rotate_deg is not None and rotate_deg != 0.0:
            commands = normalize_path_commands(
                svg_path_to_absolute(parse_svg_path(d_val))
            )
            _require_closed_commands(commands, label=label)
            bounds = _commands_to_pathops(commands, _load_pathops()).bounds
            if bounds is None:
                raise ValueError(f"{label} path has empty bounds for 'rotate'")
            rot_attr = _center_rotate_transform(
                rotate_deg,
                (bounds[0] + bounds[2]) / 2.0,
                (bounds[1] + bounds[3]) / 2.0,
            )
            if rot_attr is not None:
                attrs["transform"] = rot_attr
        return f"<path{attrs_to_xml(attrs)}/>"

    if kind == "preset":
        preset_name = operand.get("preset")
        frame = operand.get("frame")
        if not isinstance(preset_name, str) or not preset_name.strip():
            raise ValueError(f"{label} preset requires 'preset'")
        if not isinstance(frame, list) or len(frame) != 4:
            raise ValueError(f"{label}.frame must be [x, y, width, height]")
        parsed_frame = tuple(
            _require_finite_number(frame[idx], label=f"{label}.frame[{idx}]")
            for idx in range(4)
        )
        raw_adj = operand.get("adjustments", {})
        if not isinstance(raw_adj, Mapping):
            raise ValueError(f"{label}.adjustments must be a JSON object")
        try:
            fragment = render_preset_shape_fragment(
                preset_name,
                parsed_frame,
                adjustments={str(k): v for k, v in raw_adj.items()},
                element_id=element_id,
                style={"fill": "#000000", "stroke": "none"},
                rotate=rotate_deg,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label}: {exc}") from exc
        if transform is not None:
            group = ET.fromstring(fragment)
            group.set("transform", transform)
            return ET.tostring(group, encoding="unicode")
        return fragment

    if kind == "text":
        missing = [k for k in ("text", "x", "y", "font_size") if k not in operand]
        if missing:
            raise ValueError(f"{label} text is missing: {', '.join(missing)}")
        raw_text = operand["text"]
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise ValueError(f"{label}.text must be a non-empty string")
        tx = _require_finite_number(operand["x"], label=f"{label}.x")
        ty = _require_finite_number(operand["y"], label=f"{label}.y")
        rot_attr = _center_rotate_transform(rotate_deg, tx, ty)
        text_attrs = {
            **base_attrs,
            "x": _format_number(tx),
            "y": _format_number(ty),
            "font-size": _format_number(
                _require_finite_number(operand["font_size"], label=f"{label}.font_size")
            ),
        }
        if rot_attr is not None:
            text_attrs["transform"] = rot_attr
        optional_map = {
            "font_family": "font-family",
            "font_weight": "font-weight",
            "font_style": "font-style",
            "text_anchor": "text-anchor",
            "letter_spacing": "letter-spacing",
        }
        for src_key, svg_attr in optional_map.items():
            if operand.get(src_key) is not None:
                val = operand[src_key]
                if not isinstance(val, (str, int, float)) or isinstance(val, bool):
                    raise ValueError(f"{label}.{src_key} must be a string or number")
                text_attrs[svg_attr] = str(val)
        text_elem = ET.Element("text", text_attrs)
        text_elem.text = raw_text
        return ET.tostring(text_elem, encoding="unicode")

    raise ValueError(f"{label} has unsupported operand type {kind!r}")


def _render_boolean_from_root(
    root: ET.Element,
    *,
    operation: str,
    source_id_list: list[str],
    output_id: str,
    style_overrides: dict[str, str],
    font_dirs: Sequence[str | Path],
    source_label: str,
    exclude_cutters: bool = False,
    piece_fills: Sequence[str] | None = None,
    as_clip_path: bool = False,
) -> str:
    normalized_operation = operation
    if not is_svg_element(root, "svg"):
        raise ValueError(
            f"Shape Boolean source must have an SVG root: {source_label}"
        )
    reject_preset_shorthands(root, source=source_label)
    if any(is_svg_element(elem, "style", root=root) for elem in root.iter()):
        raise ValueError(
            "Shape Boolean does not resolve embedded CSS; use explicit SVG "
            "presentation attributes on the operands"
        )

    parents = {
        child: parent
        for parent in root.iter()
        for child in list(parent)
    }
    elements_by_id, duplicate_ids = _index_element_ids(root)
    selected: list[ET.Element] = []
    for source_id in source_id_list:
        if source_id in duplicate_ids:
            raise ValueError(
                f"Shape Boolean source id {source_id!r} is not unique"
            )
        element = elements_by_id.get(source_id)
        if element is None:
            raise ValueError(f"Shape Boolean source id not found: {source_id!r}")
        selected.append(element)

    pathops = _load_pathops()
    operands = [
        _element_to_pathops(
            element,
            parents,
            pathops,
            font_dirs=font_dirs,
        )
        for element in selected
    ]
    inherited_style = _materialize_baked_stroke_style(
        _effective_style(selected[0], parents),
        _combined_transform(_element_chain(selected[0], parents)),
    )
    inherited_style.update(style_overrides)
    if "stroke-miterlimit" in inherited_style:
        limit = parse_project_stroke_miterlimit(inherited_style["stroke-miterlimit"])
        inherited_style["stroke-miterlimit"] = format_project_stroke_miterlimit(limit)

    if normalized_operation in {"fragment", "partition"}:
        results = (
            _partition_paths(operands, pathops, exclude_cutters=exclude_cutters)
            if normalized_operation == "partition"
            else _fragment_paths(operands, pathops)
        )
        fragments: list[str] = []
        for idx0, result in enumerate(results):
            result_id = f"{output_id}-{idx0 + 1}"
            _validate_result_id_collision(
                result_id,
                elements_by_id,
                source_id_list,
            )
            if as_clip_path:
                fragments.append(
                    _serialize_result_clip_path(
                        result,
                        result_id,
                        pathops,
                        source_label=f"boolean {normalized_operation} piece {result_id!r}",
                    )
                )
            else:
                piece_style = (
                    {**inherited_style, "fill": piece_fills[idx0 % len(piece_fills)]}
                    if piece_fills
                    else inherited_style
                )
                fragments.append(
                    _serialize_result_path(
                        result,
                        result_id,
                        piece_style,
                        pathops,
                    )
                )
        return "\n".join(fragments)

    result = _merge_paths(normalized_operation, operands, pathops)
    if _path_is_empty(result):
        raise ValueError(
            f"Shape Boolean {normalized_operation} produced no filled area"
        )
    _validate_result_id_collision(output_id, elements_by_id, source_id_list)
    if as_clip_path:
        return _serialize_result_clip_path(
            result,
            output_id,
            pathops,
            source_label=f"boolean {normalized_operation} {output_id!r}",
        )
    return _serialize_result_path(
        result,
        output_id,
        inherited_style,
        pathops,
    )


def _validate_source_ids(source_ids: Sequence[str]) -> list[str]:
    if isinstance(source_ids, (str, bytes)):
        raise ValueError("Shape Boolean source_ids must be a sequence of ids")
    values = list(source_ids)
    if len(values) < 2:
        raise ValueError("Shape Boolean requires at least two source ids")
    if any(not isinstance(value, str) or not value for value in values):
        raise ValueError("Shape Boolean source ids must be non-empty strings")
    if len(set(values)) != len(values):
        raise ValueError("Shape Boolean source ids must be unique")
    return values


def _validate_output_id(output_id: str) -> None:
    if not isinstance(output_id, str) or _ID_RE.fullmatch(output_id) is None:
        raise ValueError(f"Invalid SVG output id: {output_id!r}")


def _validate_style_overrides(
    style: Mapping[str, str] | None,
) -> dict[str, str]:
    if style is None:
        return {}
    unknown = sorted(set(style) - set(_STYLE_OVERRIDE_ATTRS))
    if unknown:
        raise ValueError(
            "Unsupported shape Boolean style override(s): "
            + ", ".join(unknown)
        )
    normalized: dict[str, str] = {}
    for name in _STYLE_OVERRIDE_ATTRS:
        if name not in style:
            continue
        value = style[name]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"Shape Boolean style override {name!r} must be a non-empty string"
            )
        normalized[name] = value.strip()
    return normalized


def _index_element_ids(
    root: ET.Element,
) -> tuple[dict[str, ET.Element], set[str]]:
    elements: dict[str, ET.Element] = {}
    duplicates: set[str] = set()
    for element in root.iter():
        element_id = element.get("id")
        if not element_id:
            continue
        if element_id in elements:
            duplicates.add(element_id)
        else:
            elements[element_id] = element
    return elements, duplicates


def _validate_result_id_collision(
    result_id: str,
    elements_by_id: Mapping[str, ET.Element],
    source_ids: Sequence[str],
) -> None:
    if result_id in elements_by_id and result_id not in source_ids:
        raise ValueError(
            f"Shape Boolean result id already exists outside the sources: "
            f"{result_id!r}"
        )


def _load_pathops() -> Any:
    try:
        import pathops
    except ImportError as exc:
        raise RuntimeError(
            "Shape Boolean operations require skia-pathops. Install the "
            "project requirements, or run: pip install skia-pathops"
        ) from exc
    required = (
        "FillType",
        "Path",
        "PathOp",
        "PathOpsError",
        "PathVerb",
        "op",
        "simplify",
    )
    missing = [name for name in required if not hasattr(pathops, name)]
    if missing:
        raise RuntimeError(
            "Installed skia-pathops is incompatible; missing: "
            + ", ".join(missing)
        )
    return pathops


def _element_to_pathops(
    element: ET.Element,
    parents: Mapping[ET.Element, ET.Element],
    pathops: Any,
    *,
    font_dirs: Sequence[str | Path] = (),
) -> Any:
    chain = _element_chain(element, parents)
    _validate_source_location(element, chain)
    matrix = _combined_transform(chain)
    tag = _local_name(element.tag)

    if tag == "g":
        commands = _compact_preset_commands(element, matrix)
    elif tag in _BOOLEAN_TAGS:
        commands = _shape_commands(element)
        commands = transform_path_commands(commands, matrix)
    elif tag == "text":
        from .text_outline import text_element_to_path_commands

        commands = text_element_to_path_commands(
            element,
            parents,
            font_dirs=font_dirs,
        )
        commands = transform_path_commands(commands, matrix)
    else:
        supported = ", ".join((*sorted(_BOOLEAN_TAGS), "text"))
        raise ValueError(
            f"Shape Boolean source {_element_label(element)} must be a "
            f"supported {supported}, or a compact authored preset group"
        )

    result = _simplify_path(_commands_to_pathops(commands, pathops), pathops)
    if _path_is_empty(result):
        raise ValueError(
            f"Shape Boolean source {_element_label(element)} has no filled area"
        )
    return result


def _element_chain(
    element: ET.Element,
    parents: Mapping[ET.Element, ET.Element],
) -> list[ET.Element]:
    chain = [element]
    current = element
    while current in parents:
        current = parents[current]
        chain.append(current)
    chain.reverse()
    return chain


def _validate_source_location(
    element: ET.Element,
    chain: Sequence[ET.Element],
) -> None:
    definition_ancestor = next(
        (
            ancestor
            for ancestor in chain[:-1]
            if _local_name(ancestor.tag) in _DEFINITION_TAGS
        ),
        None,
    )
    if definition_ancestor is not None:
        raise ValueError(
            f"Shape Boolean source {_element_label(element)} is inside "
            f"<{_local_name(definition_ancestor.tag)}>"
        )
    if any(not is_svg_element(node, root=chain[0]) for node in chain):
        raise ValueError(
            f"Shape Boolean source {_element_label(element)} or its ancestor "
            "is outside the SVG namespace; select SVG geometry on the slide"
        )
    nested_svg_count = sum(
        1 for ancestor in chain if _local_name(ancestor.tag) == "svg"
    )
    if nested_svg_count > 1:
        raise ValueError(
            f"Shape Boolean source {_element_label(element)} is inside a nested "
            "<svg>; materialize its viewport transform first"
        )
    for ancestor in chain[:-1]:
        if (
            _local_name(ancestor.tag) == "g"
            and authored_preset_encoding(ancestor) is not None
        ):
            raise ValueError(
                f"Shape Boolean source {_element_label(element)} is inside an "
                "authored preset; select the preset group's id"
            )
    _validate_geometry_presentation(element, chain)


def _validate_geometry_presentation(
    element: ET.Element,
    chain: Sequence[ET.Element],
) -> None:
    fill_rule = "nonzero"
    for current in chain:
        if current.get("class") is not None:
            raise ValueError(
                f"Shape Boolean source {_element_label(element)} uses class; "
                "materialize its computed presentation first"
            )
        transport_attrs = sorted(
            name
            for name in _ROUNDTRIP_TRANSPORT_ATTRS
            if current.get(name) is not None
        )
        if transport_attrs:
            raise ValueError(
                f"Shape Boolean source {_element_label(element)} carries "
                "PPTX import/round-trip metadata "
                f"({', '.join(transport_attrs)}); author or materialize an "
                "ordinary SVG shape first"
            )
        inline = parse_inline_style(current.get("style"))
        inline_transform = inline.get("transform")
        if (
            inline_transform is not None
            and inline_transform.strip().lower() not in {"", "none"}
        ):
            raise ValueError(
                f"Shape Boolean source {_element_label(element)} uses a CSS "
                "transform; write it as an SVG transform attribute first"
            )
        display = inline.get("display", current.get("display"))
        if display is not None and display.strip().lower() == "none":
            raise ValueError(
                f"Shape Boolean source {_element_label(element)} is not "
                "displayed"
            )
        visibility = inline.get("visibility", current.get("visibility"))
        if visibility is not None and visibility.strip().lower() in {
            "collapse",
            "hidden",
        }:
            raise ValueError(
                f"Shape Boolean source {_element_label(element)} is not visible"
            )
        for name in ("clip-path", "mask"):
            raw = inline.get(name, current.get(name))
            if raw is not None and raw.strip().lower() not in {"", "none"}:
                raise ValueError(
                    f"Shape Boolean source {_element_label(element)} uses "
                    f"{name}; materialize the visible contour first"
                )
        raw_filter = inline.get("filter", current.get("filter"))
        if raw_filter is not None and raw_filter.strip().lower() not in {
            "",
            "none",
        }:
            raise ValueError(
                f"Shape Boolean source {_element_label(element)} uses filter; "
                "reapply the effect after materializing the result"
            )
        raw_dash_offset = inline.get(
            "stroke-dashoffset",
            current.get("stroke-dashoffset"),
        )
        if raw_dash_offset is not None:
            raise ValueError(
                f"Shape Boolean source {_element_label(element)} uses "
                "stroke-dashoffset; dashed-arc phase cannot be materialized "
                "as filled Boolean geometry"
            )
        raw_fill_rule = inline.get("fill-rule", current.get("fill-rule"))
        if (
            raw_fill_rule is not None
            and raw_fill_rule.strip().lower() != "inherit"
        ):
            fill_rule = raw_fill_rule.strip().lower()
    if fill_rule != "nonzero":
        raise ValueError(
            f"Shape Boolean source {_element_label(element)} uses "
            f"fill-rule={fill_rule!r}; use explicit nonzero contour direction"
        )


def _combined_transform(chain: Sequence[ET.Element]) -> AffineMatrix:
    matrix = IDENTITY_MATRIX
    for element in chain[1:]:
        transform = element.get("transform")
        if transform:
            matrix = matrix_multiply(
                matrix,
                parse_transform_matrix(transform),
            )
    return matrix


def _materialize_baked_stroke_style(
    style: Mapping[str, str],
    matrix: AffineMatrix,
) -> dict[str, str]:
    """Keep stroke metrics visually stable after baking a geometry transform."""
    materialized = dict(style)
    raw_vector_effect = materialized.get("vector-effect")
    vector_effect = None
    if raw_vector_effect is not None:
        try:
            vector_effect = parse_project_stroke_enum(
                "vector-effect",
                raw_vector_effect,
            )
        except ValueError as exc:
            raise ValueError(
                f"Shape Boolean primary vector-effect "
                f"{raw_vector_effect!r} {exc}"
            ) from exc
        materialized["vector-effect"] = vector_effect

    stroke = materialized.get("stroke")
    if not stroke or stroke.strip().lower() in {"none", "transparent"}:
        return materialized
    if vector_effect == "non-scaling-stroke":
        return materialized

    a, b, c, d, _e, _f = matrix
    scale = math.sqrt(abs(a * d - b * c))
    if not math.isfinite(scale):
        raise ValueError(
            "Shape Boolean primary transform produces a non-finite stroke scale"
        )
    if scale == 1.0:
        return materialized

    raw_width = materialized.get("stroke-width", "1")
    try:
        source_width = parse_project_geometry_length(
            raw_width,
            "stroke-width",
        )
    except ValueError as exc:
        raise ValueError(
            f"Shape Boolean primary stroke-width {raw_width!r} {exc}"
        ) from exc
    materialized["stroke-width"] = format_project_geometry_length(
        source_width * scale
    )

    raw_dasharray = materialized.get("stroke-dasharray")
    if raw_dasharray is None or raw_dasharray.strip().lower() == "none":
        return materialized
    try:
        parsed_dasharray = parse_project_stroke_dasharray(raw_dasharray)
    except ValueError as exc:
        raise ValueError(
            f"Shape Boolean primary stroke-dasharray {raw_dasharray!r} {exc}"
        ) from exc
    if parsed_dasharray is not None:
        _preset, values = parsed_dasharray
        materialized["stroke-dasharray"] = " ".join(
            format_project_geometry_length(value * scale)
            for value in values
        )
    return materialized


def _shape_commands(element: ET.Element) -> list[PathCommand]:
    tag = _local_name(element.tag)
    if tag == "path":
        raw_path = element.get("d")
        if raw_path is None:
            raise ValueError(f"{_element_label(element)} requires d")
        commands = normalize_path_commands(
            svg_path_to_absolute(parse_svg_path(raw_path))
        )
        _require_closed_commands(commands, _element_label(element))
        return commands

    if tag == "polygon":
        points = parse_svg_points(
            element.get("points", ""),
            min_points=3,
        )
        commands = [PathCommand("M", [*points[0]])]
        commands.extend(
            PathCommand("L", [x, y])
            for x, y in points[1:]
        )
        commands.append(PathCommand("Z", []))
        return commands

    if tag == "rect":
        return _rect_commands(element)

    if tag == "circle":
        cx = _geometry_value(element, "cx", default=0.0)
        cy = _geometry_value(element, "cy", default=0.0)
        radius = _geometry_value(element, "r", required=True)
        if radius <= 0:
            raise ValueError(f"{_element_label(element)} r must be greater than 0")
        return _ellipse_commands(cx, cy, radius, radius)

    if tag == "ellipse":
        cx = _geometry_value(element, "cx", default=0.0)
        cy = _geometry_value(element, "cy", default=0.0)
        radius_x = _geometry_value(element, "rx", required=True)
        radius_y = _geometry_value(element, "ry", required=True)
        if radius_x <= 0 or radius_y <= 0:
            raise ValueError(
                f"{_element_label(element)} rx and ry must be greater than 0"
            )
        return _ellipse_commands(cx, cy, radius_x, radius_y)

    raise AssertionError(f"Unhandled Boolean source tag: {tag}")


def _geometry_value(
    element: ET.Element,
    attribute: str,
    *,
    default: float | None = None,
    required: bool = False,
) -> float:
    raw = element.get(attribute)
    if raw is None:
        if required:
            raise ValueError(f"{_element_label(element)} requires {attribute}")
        if default is None:
            raise AssertionError("Geometry attribute requires a default")
        return default
    try:
        return parse_project_geometry_length(raw, attribute)
    except ValueError as exc:
        raise ValueError(
            f"{_element_label(element)} {attribute}: {exc}"
        ) from exc


def _rect_commands(element: ET.Element) -> list[PathCommand]:
    x = _geometry_value(element, "x", default=0.0)
    y = _geometry_value(element, "y", default=0.0)
    width = _geometry_value(element, "width", required=True)
    height = _geometry_value(element, "height", required=True)
    if width <= 0 or height <= 0:
        raise ValueError(
            f"{_element_label(element)} width and height must be greater than 0"
        )

    raw_rx = element.get("rx")
    raw_ry = element.get("ry")
    radius_x = (
        _geometry_value(element, "rx", required=True)
        if raw_rx is not None else 0.0
    )
    radius_y = (
        _geometry_value(element, "ry", required=True)
        if raw_ry is not None else 0.0
    )
    if raw_rx is not None and raw_ry is None:
        radius_y = radius_x
    elif raw_ry is not None and raw_rx is None:
        radius_x = radius_y
    if radius_x < 0 or radius_y < 0:
        raise ValueError(
            f"{_element_label(element)} rx and ry must not be negative"
        )

    radius_x = min(radius_x, width / 2.0)
    radius_y = min(radius_y, height / 2.0)
    if radius_x <= 0 or radius_y <= 0:
        return [
            PathCommand("M", [x, y]),
            PathCommand("L", [x + width, y]),
            PathCommand("L", [x + width, y + height]),
            PathCommand("L", [x, y + height]),
            PathCommand("Z", []),
        ]

    kx = radius_x * _BEZIER_QUARTER_K
    ky = radius_y * _BEZIER_QUARTER_K
    right = x + width
    bottom = y + height
    return [
        PathCommand("M", [x + radius_x, y]),
        PathCommand("L", [right - radius_x, y]),
        PathCommand(
            "C",
            [
                right - radius_x + kx,
                y,
                right,
                y + radius_y - ky,
                right,
                y + radius_y,
            ],
        ),
        PathCommand("L", [right, bottom - radius_y]),
        PathCommand(
            "C",
            [
                right,
                bottom - radius_y + ky,
                right - radius_x + kx,
                bottom,
                right - radius_x,
                bottom,
            ],
        ),
        PathCommand("L", [x + radius_x, bottom]),
        PathCommand(
            "C",
            [
                x + radius_x - kx,
                bottom,
                x,
                bottom - radius_y + ky,
                x,
                bottom - radius_y,
            ],
        ),
        PathCommand("L", [x, y + radius_y]),
        PathCommand(
            "C",
            [
                x,
                y + radius_y - ky,
                x + radius_x - kx,
                y,
                x + radius_x,
                y,
            ],
        ),
        PathCommand("Z", []),
    ]


def _ellipse_commands(
    center_x: float,
    center_y: float,
    radius_x: float,
    radius_y: float,
) -> list[PathCommand]:
    kx = radius_x * _BEZIER_QUARTER_K
    ky = radius_y * _BEZIER_QUARTER_K
    return [
        PathCommand("M", [center_x + radius_x, center_y]),
        PathCommand(
            "C",
            [
                center_x + radius_x,
                center_y + ky,
                center_x + kx,
                center_y + radius_y,
                center_x,
                center_y + radius_y,
            ],
        ),
        PathCommand(
            "C",
            [
                center_x - kx,
                center_y + radius_y,
                center_x - radius_x,
                center_y + ky,
                center_x - radius_x,
                center_y,
            ],
        ),
        PathCommand(
            "C",
            [
                center_x - radius_x,
                center_y - ky,
                center_x - kx,
                center_y - radius_y,
                center_x,
                center_y - radius_y,
            ],
        ),
        PathCommand(
            "C",
            [
                center_x + kx,
                center_y - radius_y,
                center_x + radius_x,
                center_y - ky,
                center_x + radius_x,
                center_y,
            ],
        ),
        PathCommand("Z", []),
    ]


def _compact_preset_commands(
    group: ET.Element,
    matrix: AffineMatrix,
) -> list[PathCommand]:
    encoding = authored_preset_encoding(group)
    if encoding != "compact":
        raise ValueError(
            f"Shape Boolean source {_element_label(group)} must be a compact "
            "authored preset group"
        )
    errors = validate_authored_preset_group(group)
    if errors:
        raise ValueError(
            f"Invalid compact authored preset {_element_label(group)}: "
            + "; ".join(errors)
        )
    if group.get("data-pptx-object") != "shape":
        raise ValueError(
            f"Shape Boolean source {_element_label(group)} must be a shape, "
            "not a connector"
        )

    frame = tuple(
        float(value)
        for value in (group.get("data-pptx-frame") or "").split()
    )
    if len(frame) != 4:
        raise ValueError(
            f"Compact authored preset {_element_label(group)} has an invalid "
            "data-pptx-frame"
        )
    adjustments = {
        name[len("data-pptx-av-"):]: value
        for name, value in group.attrib.items()
        if name.startswith("data-pptx-av-")
    }
    rendered = render_preset_geometry(
        group.get("data-pptx-prst") or "",
        Xfrm(x=frame[0], y=frame[1], w=frame[2], h=frame[3]),
        adjustments,
    )
    children = list(group)
    if len(children) != len(rendered.paths):
        raise ValueError(
            f"Compact authored preset {_element_label(group)} layer count "
            "differs from its registry geometry"
        )

    commands: list[PathCommand] = []
    for child, layer in zip(children, rendered.paths):
        if layer.fill == "none":
            continue
        raw_path = child.get("d")
        if raw_path is None:
            raise ValueError(
                f"Compact authored preset {_element_label(group)} contains a "
                "path without d"
            )
        child_commands = normalize_path_commands(
            svg_path_to_absolute(parse_svg_path(raw_path))
        )
        child_commands = _close_filled_commands(
            child_commands,
            f"{_element_label(group)} preset layer",
        )
        commands.extend(transform_path_commands(child_commands, matrix))
    if not commands:
        raise ValueError(
            f"Compact authored preset {_element_label(group)} has no filled "
            "silhouette"
        )
    return commands


def _close_filled_commands(
    commands: Sequence[PathCommand],
    label: str,
) -> list[PathCommand]:
    closed: list[PathCommand] = []
    open_subpath = False
    drew_segment = False
    for command in commands:
        if command.cmd == "M":
            if open_subpath:
                if not drew_segment:
                    raise ValueError(f"{label} has an empty subpath")
                closed.append(PathCommand("Z", []))
            open_subpath = True
            drew_segment = False
        elif command.cmd in {"L", "C"}:
            if not open_subpath:
                raise ValueError(f"{label} draws before its first move")
            drew_segment = True
        elif command.cmd == "Z":
            if not open_subpath:
                raise ValueError(f"{label} closes without an open subpath")
            if not drew_segment:
                raise ValueError(f"{label} has an empty subpath")
            open_subpath = False
        closed.append(command)
    if open_subpath:
        if not drew_segment:
            raise ValueError(f"{label} has an empty subpath")
        closed.append(PathCommand("Z", []))
    if not closed:
        raise ValueError(f"{label} has no drawable contour")
    return closed


def _require_closed_commands(
    commands: Sequence[PathCommand],
    label: str,
) -> None:
    open_subpath = False
    drew_segment = False
    closed_contour = False
    for command in commands:
        if command.cmd == "M":
            if open_subpath:
                raise ValueError(f"{label} contains an open subpath")
            open_subpath = True
            drew_segment = False
        elif command.cmd in {"L", "C"}:
            if not open_subpath:
                raise ValueError(f"{label} draws before its first move")
            drew_segment = True
        elif command.cmd == "Z":
            if not open_subpath:
                raise ValueError(f"{label} closes without an open subpath")
            if not drew_segment:
                raise ValueError(f"{label} has an empty subpath")
            open_subpath = False
            closed_contour = True
    if open_subpath:
        raise ValueError(f"{label} contains an open subpath")
    if not closed_contour:
        raise ValueError(f"{label} has no drawable closed contour")


def _merge_paths(
    operation: str,
    operands: Sequence[Any],
    pathops: Any,
) -> Any:
    operator_by_name = {
        "combine": pathops.PathOp.XOR,
        "intersect": pathops.PathOp.INTERSECTION,
        "subtract": pathops.PathOp.DIFFERENCE,
        "union": pathops.PathOp.UNION,
    }
    operator = operator_by_name[operation]
    result = operands[0]
    for operand in operands[1:]:
        result = _path_op(result, operand, operator, pathops)
        if _path_is_empty(result) and operation in {"intersect", "subtract"}:
            break
    return result


def _path_op(
    first: Any,
    second: Any,
    operator: Any,
    pathops: Any,
) -> Any:
    try:
        return pathops.op(
            first,
            second,
            operator,
            fix_winding=True,
            keep_starting_points=False,
            clockwise=False,
        )
    except pathops.PathOpsError as exc:
        raise ValueError(f"Skia path Boolean operation failed: {exc}") from exc


def _simplify_path(path: Any, pathops: Any) -> Any:
    """Resolve winding and self-intersections before filled-area checks."""
    try:
        return pathops.simplify(
            path,
            fix_winding=True,
            keep_starting_points=False,
            clockwise=False,
        )
    except pathops.PathOpsError as exc:
        raise ValueError(f"Skia path simplification failed: {exc}") from exc


def _fragment_paths(
    operands: Sequence[Any],
    pathops: Any,
) -> list[Any]:
    pieces: list[Any] = []
    covered: Any | None = None
    for operand in operands:
        split_pieces: list[Any] = []
        for piece in pieces:
            difference = _path_op(
                piece,
                operand,
                pathops.PathOp.DIFFERENCE,
                pathops,
            )
            intersection = _path_op(
                piece,
                operand,
                pathops.PathOp.INTERSECTION,
                pathops,
            )
            if not _path_is_empty(difference):
                split_pieces.append(difference)
            if not _path_is_empty(intersection):
                split_pieces.append(intersection)

        unique = (
            operand
            if covered is None
            else _path_op(
                operand,
                covered,
                pathops.PathOp.DIFFERENCE,
                pathops,
            )
        )
        if not _path_is_empty(unique):
            split_pieces.append(unique)
        pieces = split_pieces
        covered = (
            operand
            if covered is None
            else _path_op(
                covered,
                operand,
                pathops.PathOp.UNION,
                pathops,
            )
        )

    components = [
        component
        for piece in pieces
        for component in _connected_components(piece, pathops)
        if not _path_is_empty(component)
    ]
    if not components:
        raise ValueError("Shape Boolean fragment produced no filled area")
    components.sort(key=_path_sort_key)
    return components


def _partition_paths(
    operands: Sequence[Any],
    pathops: Any,
    *,
    exclude_cutters: bool = False,
) -> list[Any]:
    """Slice ``operands[0]`` (subject) with ``operands[1:]`` (cutters), keeping only inside-subject pieces."""
    subject = operands[0]
    cutters = operands[1:]
    if exclude_cutters:
        remaining = subject
        for cutter in cutters:
            remaining = _path_op(
                remaining,
                cutter,
                pathops.PathOp.DIFFERENCE,
                pathops,
            )
            if _path_is_empty(remaining):
                break
        pieces = [] if _path_is_empty(remaining) else [remaining]
    else:
        pieces = [subject]
        for cutter in cutters:
            split_pieces: list[Any] = []
            for piece in pieces:
                difference = _path_op(
                    piece,
                    cutter,
                    pathops.PathOp.DIFFERENCE,
                    pathops,
                )
                intersection = _path_op(
                    piece,
                    cutter,
                    pathops.PathOp.INTERSECTION,
                    pathops,
                )
                if not _path_is_empty(difference):
                    split_pieces.append(difference)
                if not _path_is_empty(intersection):
                    split_pieces.append(intersection)
            pieces = split_pieces

    components = [
        component
        for piece in pieces
        for component in _connected_components(piece, pathops)
        if not _path_is_empty(component)
    ]
    if not components:
        raise ValueError("Shape Boolean partition produced no filled area")
    components.sort(key=_path_sort_key)
    return components


def _connected_components(path: Any, pathops: Any) -> list[Any]:
    contours = [
        contour
        for contour in path.contours
        if not _path_is_empty(contour)
    ]
    if len(contours) <= 1:
        return contours

    parents: list[int | None] = [None] * len(contours)
    for child_index, child in enumerate(contours):
        child_bounds = child.bounds
        child_points = child.firstPoints
        if child_bounds is None or not child_points:
            continue
        candidates: list[tuple[float, int]] = []
        for parent_index, candidate in enumerate(contours):
            if child_index == parent_index:
                continue
            candidate_bounds = candidate.bounds
            if candidate_bounds is None:
                continue
            if not _bounds_contain(candidate_bounds, child_bounds):
                continue
            if candidate.area <= child.area:
                continue
            if candidate.contains(child_points[0]):
                candidates.append((candidate.area, parent_index))
        if candidates:
            parents[child_index] = min(candidates)[1]

    depths = [
        _contour_depth(index, parents)
        for index in range(len(contours))
    ]
    components: list[Any] = []
    for index, contour in enumerate(contours):
        if depths[index] % 2:
            continue
        component = pathops.Path(fillType=pathops.FillType.WINDING)
        component.addPath(contour)
        for child_index, parent_index in enumerate(parents):
            if parent_index == index and depths[child_index] % 2:
                component.addPath(contours[child_index])
        components.append(component)
    return components


def _bounds_contain(
    outer: tuple[float, float, float, float],
    inner: tuple[float, float, float, float],
) -> bool:
    scale = max(
        *(abs(value) for value in outer),
        *(abs(value) for value in inner),
        1.0,
    )
    tolerance = scale * 1e-7
    return (
        outer[0] <= inner[0] + tolerance
        and outer[1] <= inner[1] + tolerance
        and outer[2] >= inner[2] - tolerance
        and outer[3] >= inner[3] - tolerance
    )


def _contour_depth(
    index: int,
    parents: Sequence[int | None],
) -> int:
    depth = 0
    seen = {index}
    parent = parents[index]
    while parent is not None:
        if parent in seen:
            raise ValueError("Shape Boolean fragment produced cyclic contours")
        seen.add(parent)
        depth += 1
        parent = parents[parent]
    return depth


def _path_is_empty(path: Any) -> bool:
    bounds = path.bounds
    if bounds is None or len(path) == 0:
        return True
    width = bounds[2] - bounds[0]
    height = bounds[3] - bounds[1]
    scale = max(abs(width), abs(height), 1.0)
    return (
        width <= 0
        or height <= 0
        or not math.isfinite(path.area)
        or path.area <= scale * scale * 1e-12
    )


def _path_sort_key(
    path: Any,
) -> tuple[
    float,
    float,
    float,
    float,
    float,
    tuple[tuple[str, tuple[float, ...]], ...],
]:
    bounds = path.bounds
    signature = tuple(
        (
            str(verb),
            tuple(
                round(coordinate, _RESULT_PRECISION)
                for point in points
                for coordinate in point
            ),
        )
        for verb, points in path
    )
    if bounds is None:
        return (
            math.inf,
            math.inf,
            math.inf,
            math.inf,
            math.inf,
            signature,
        )
    return (
        round(bounds[1], _RESULT_PRECISION),
        round(bounds[0], _RESULT_PRECISION),
        round(bounds[3], _RESULT_PRECISION),
        round(bounds[2], _RESULT_PRECISION),
        round(path.area, _RESULT_PRECISION),
        signature,
    )


def _effective_style(
    element: ET.Element,
    parents: Mapping[ET.Element, ET.Element],
) -> dict[str, str]:
    values: dict[str, str] = {}
    opacity = 1.0
    parent_opacity = 1.0
    chain = _element_chain(element, parents)
    for index, current in enumerate(chain):
        inline = parse_inline_style(current.get("style"))
        raw_opacity = inline.get("opacity", current.get("opacity"))
        if raw_opacity is None:
            local_opacity = 1.0
        elif raw_opacity.strip() == "inherit":
            local_opacity = parent_opacity
        else:
            local_opacity = parse_opacity(raw_opacity)
        if index > 0:
            opacity *= local_opacity
        parent_opacity = local_opacity
        for name in _PRESENTATION_ATTRS:
            if name == "opacity":
                continue
            raw = inline.get(name, current.get(name))
            if raw is not None and raw.strip() != "inherit":
                values[name] = raw.strip()
    if opacity < 1.0:
        values["opacity"] = _format_number(opacity)
    return {
        name: values[name]
        for name in _PRESENTATION_ATTRS
        if name in values
    }


def _serialize_result_path(
    path: Any,
    result_id: str,
    style: Mapping[str, str],
    pathops: Any,
) -> str:
    path_data = _pathops_to_svg_path(path, pathops)
    attributes = {
        "id": result_id,
        "d": path_data,
        **style,
    }
    return f"<path{attrs_to_xml(attributes)}/>"


def _serialize_result_clip_path(
    path: Any,
    result_id: str,
    pathops: Any,
    *,
    source_label: str,
) -> str:
    path_data = _pathops_to_svg_path(path, pathops)
    return render_clip_path_fragment(
        result_id,
        path_data,
        source_label=source_label,
    )


def _pathops_to_svg_path(path: Any, pathops: Any) -> str:
    path.convertConicsToQuads(0.05)
    parts: list[str] = []
    current: tuple[float, float] | None = None
    subpath_start: tuple[float, float] | None = None
    open_subpath = False

    for verb, points in path:
        if verb == pathops.PathVerb.MOVE:
            point = points[0]
            parts.append(
                f"M {_format_number(point[0])} {_format_number(point[1])}"
            )
            current = point
            subpath_start = point
            open_subpath = True
        elif verb == pathops.PathVerb.LINE:
            point = points[0]
            parts.append(
                f"L {_format_number(point[0])} {_format_number(point[1])}"
            )
            current = point
        elif verb == pathops.PathVerb.QUAD:
            if current is None:
                raise ValueError("Shape Boolean result quadratic has no start point")
            control, end = points
            control_1 = (
                current[0] + (control[0] - current[0]) * 2.0 / 3.0,
                current[1] + (control[1] - current[1]) * 2.0 / 3.0,
            )
            control_2 = (
                end[0] + (control[0] - end[0]) * 2.0 / 3.0,
                end[1] + (control[1] - end[1]) * 2.0 / 3.0,
            )
            parts.append(
                "C "
                f"{_format_point(control_1)} "
                f"{_format_point(control_2)} "
                f"{_format_point(end)}"
            )
            current = end
        elif verb == pathops.PathVerb.CUBIC:
            control_1, control_2, end = points
            parts.append(
                "C "
                f"{_format_point(control_1)} "
                f"{_format_point(control_2)} "
                f"{_format_point(end)}"
            )
            current = end
        elif verb == pathops.PathVerb.CLOSE:
            parts.append("Z")
            current = subpath_start
            open_subpath = False
        else:
            raise ValueError(f"Unsupported skia-pathops result verb: {verb}")

    if open_subpath:
        raise ValueError("Shape Boolean engine returned an open contour")
    if not parts:
        raise ValueError("Shape Boolean engine returned no path commands")
    return " ".join(parts)


def _format_point(point: tuple[float, float]) -> str:
    return f"{_format_number(point[0])} {_format_number(point[1])}"


def _format_number(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError("Shape Boolean result contains a non-finite coordinate")
    rounded = round(value, _RESULT_PRECISION)
    if abs(rounded) < 10 ** (-_RESULT_PRECISION):
        return "0"
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.{_RESULT_PRECISION}f}".rstrip("0").rstrip(".")


def _local_name(tag: object) -> str:
    raw = str(tag)
    return raw.rsplit("}", 1)[-1] if "}" in raw else raw


def _element_label(element: ET.Element) -> str:
    tag = _local_name(element.tag)
    element_id = element.get("id")
    return f"<{tag} id={element_id!r}>" if element_id else f"<{tag}>"
