#!/usr/bin/env python3
"""
PPT Master - Authored Preset Shape Contract

Build and validate compact canonical SVG groups for newly authored PowerPoint
preset shapes while retaining expanded authored input compatibility.

Usage:
    Import render_preset_shape_fragment or validate_authored_preset_group.

Examples:
    fragment = render_preset_shape_fragment(
        "rightArrow",
        (80, 120, 240, 96),
        element_id="next-step",
        style={"fill": "#2563EB", "stroke": "none"},
    )

Dependencies:
    None (only uses standard library and local PPT Master modules)
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Mapping
from xml.etree import ElementTree as ET

from pptx_shapes import (
    CONNECTOR_PRESET_TYPES,
    OOXML_COORDINATE_MAX,
    OOXML_COORDINATE_MIN,
    SUPPORTED_OPERATORS,
    EvaluatedPresetGeometry,
    get_preset_registry,
    resolve_preset_preview_hash,
    svg_preset_preview_fingerprint,
    validate_ooxml_line_width,
    validate_ooxml_xfrm,
)
from svg_xml import is_svg_element

from .emu_units import ANGLE_UNIT, EMU_PER_PX, Xfrm, fmt_num
from .preset_registry_to_svg import SvgPresetPath, render_preset_geometry
from .preset_svg_markup import (
    MARKER_ATTRS,
    attrs_to_xml,
    serialize_compact_preset_layers,
    serialize_preset_layers,
)


AUTHORING_ATTR = "data-pptx-authoring"
FIXED_ROUTE_ATTR = "data-pptx-fixed-route"
AUTHORING_VALUE = "preset"
_FRAME_PRECISION = 8
_ID_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.:-]*")
_PAINT_RE = re.compile(r"(?:none|#[0-9A-Fa-f]{6})")
_LOCAL_REF_RE = re.compile(r"url\(#[A-Za-z_][A-Za-z0-9_.:-]*\)")
_DASH_NUM_PATTERN = r"(?:\d+(?:\.\d+)?|\.\d+)"
_DASHARRAY_RE = re.compile(
    rf"^{_DASH_NUM_PATTERN}(?:(?:\s*,\s*|\s+){_DASH_NUM_PATTERN})+$"
)
_PATH_COORD_RE = re.compile(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?")
_INTEGER_RE = re.compile(r"[+-]?\d+")
_ADJUSTMENT_HINT = "Use '33%' or '222deg' or integer 'val 33000'."
_DEG_UNIT_RE = re.compile(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*deg", re.IGNORECASE)
_PCT_UNIT_RE = re.compile(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*%")
_ADJUSTMENT_PREFIX = "data-pptx-av-"
_STYLE_ATTRS = (
    "fill",
    "fill-opacity",
    "stroke",
    "stroke-dasharray",
    "stroke-linecap",
    "stroke-linejoin",
    "stroke-miterlimit",
    "stroke-opacity",
    "stroke-width",
)
_EFFECT_ATTRS = ("filter",)
_PRESENTATION_ATTRS = (*_STYLE_ATTRS, *_EFFECT_ATTRS)
CONNECTOR_ENDPOINT_ATTRS = tuple(
    f"data-pptx-{end}-{field}"
    for end in ("start", "end") for field in ("shape-id", "site")
)
_SEMANTIC_ATTRS = (
    AUTHORING_ATTR,
    FIXED_ROUTE_ATTR,
    *CONNECTOR_ENDPOINT_ATTRS,
    "data-pptx-object",
    "data-pptx-prst",
    "data-pptx-frame",
)
_TEMPLATE_ATOM_ATTRS = (
    "data-pptx-layer",
    "data-pptx-editable",
    "data-pptx-carrier",
    "data-pptx-role",
)
_EDITOR_ANNOTATION_ATTRS = ("data-edit-target", "data-edit-annotation")


def _validate_fixed_route(preset: str, value: str | None) -> None:
    if value is not None and (value != "1" or not preset.startswith("bentConnector")):
        raise ValueError(f'{FIXED_ROUTE_ATTR}="1" requires a bent connector preset')


def connector_target(attrs: Mapping[str, str], end: str) -> tuple[str, int] | None:
    """Read one optional SVG target or an imported numeric shape reference."""
    target = attrs.get(f"data-pptx-{end}-shape-id")
    site = attrs.get(f"data-pptx-{end}-site")
    if target is None and site is None:
        return None
    if attrs.get("data-pptx-object") != "connector":
        raise ValueError(f'Connector {end} binding requires data-pptx-object="connector"')
    if target is None or site is None:
        raise ValueError(f"Connector {end} endpoint requires both shape-id and site")
    if target.isascii() and target.isdecimal() and AUTHORING_ATTR not in attrs:
        if not 2 <= int(target) <= 0xFFFFFFFF:
            raise ValueError(f"Connector {end} shape-id is out of range")
    elif not _ID_RE.fullmatch(target):
        raise ValueError(f"Invalid connector {end} SVG shape-id {target!r}")
    if not re.fullmatch(r"[0-9]+", site) or int(site) > 0xFFFFFFFF:
        raise ValueError(f"Invalid connector {end} site {site!r}, use an unsigned integer")
    return target, int(site)


def _preset_rotation(x, y, width, height, rotate):
    degrees = _rotation_degrees(rotate)
    if not degrees:
        return ""
    return f"rotate({fmt_num(degrees, 8)} {fmt_num(x + width / 2, 8)} {fmt_num(y + height / 2, 8)})"


@dataclass(frozen=True)
class PresetLayout:
    """DrawingML layout references in the preset parent's local SVG coordinates."""

    geometry: EvaluatedPresetGeometry
    transform: str
    connection_sites_px: tuple[tuple[float, float], ...]
    text_rect_px: tuple[float, float, float, float] | None = None
    text_corners_px: tuple[tuple[float, float], ...] = ()


def authored_preset_layout(
    preset: str,
    frame: tuple[float, float, float, float],
    *,
    adjustments: Mapping[str, str],
    rotate: float | None = None,
) -> PresetLayout:
    """Project normalized guides into the parent using only the atom's own center rotation."""
    from svg_to_pptx.drawingml.utils import parse_transform_matrix, transform_point

    kind = "connector" if preset in CONNECTOR_PRESET_TYPES else "shape"
    x, y, width, height = _validate_frame(frame, kind, canonicalize=True)
    geometry = get_preset_registry().evaluate(preset, width, height, adjustments=adjustments)
    transform = _preset_rotation(x, y, width, height, rotate)
    matrix = parse_transform_matrix(transform)

    def project(u, v):
        return transform_point(matrix, x + u, y + v)

    sites = tuple(project(site.position.x, site.position.y) for site in geometry.connections)
    rect = geometry.text_rectangle
    if rect is None or kind == "connector":
        return PresetLayout(geometry, transform, sites)
    # Check the original extents first. Taking min/max would hide inverted guides (e.g. pie).
    if not all(math.isfinite(v) and v > 0 for v in (rect.right - rect.left, rect.bottom - rect.top)):
        return PresetLayout(geometry, transform, sites)
    corners = (
        project(rect.left, rect.top), project(rect.right, rect.top),
        project(rect.right, rect.bottom), project(rect.left, rect.bottom),
    )
    if not all(math.isfinite(value) for point in corners for value in point):
        return PresetLayout(geometry, transform, sites)
    xs, ys = zip(*corners)
    left, top = min(xs), min(ys)
    bounds = (round(left, 2), round(top, 2), round(max(xs) - left, 2), round(max(ys) - top, 2))
    if not all(math.isfinite(value) for value in bounds) or min(bounds[2:]) <= 0:
        return PresetLayout(geometry, transform, sites)
    rounded = tuple((round(u, 2), round(v, 2)) for u, v in corners)
    return PresetLayout(geometry, transform, sites, bounds, rounded)


def render_preset_shape_fragment(
    preset: str,
    frame: tuple[float, float, float, float],
    *,
    adjustments: Mapping[str, str | int | float] | None = None,
    object_kind: str = "shape",
    fixed_route: bool = False,
    start_target: tuple[str, int] | None = None,
    end_target: tuple[str, int] | None = None,
    element_id: str,
    name: str | None = None,
    style: Mapping[str, str] | None = None,
    filter_id: str | None = None,
    rotate: float | None = None,
) -> str:
    """Render one compact authored preset fragment for SVG insertion."""
    registry = get_preset_registry()
    if preset not in registry:
        raise ValueError(f"Unknown DrawingML preset shape: {preset!r}")
    if _ID_RE.fullmatch(element_id) is None:
        raise ValueError(f"Invalid SVG element id: {element_id!r}")
    if object_kind not in {"shape", "connector"}:
        raise ValueError("object_kind must be 'shape' or 'connector'")
    if preset in CONNECTOR_PRESET_TYPES and object_kind != "connector":
        raise ValueError(
            f"Connector preset {preset!r} requires object_kind='connector'"
        )
    if object_kind == "connector" and preset not in CONNECTOR_PRESET_TYPES:
        raise ValueError(
            f"Authored connector requires a connector preset, got {preset!r}"
        )
    filter_ref: str | None = None
    if filter_id is not None:
        normalized_filter_id = str(filter_id).strip()
        if _ID_RE.fullmatch(normalized_filter_id) is None:
            raise ValueError(f"Invalid SVG filter id: {filter_id!r}")
        filter_ref = _validate_filter_reference(f"url(#{normalized_filter_id})")

    frame = _validate_frame(frame, object_kind, canonicalize=True)
    x, y, width, height = frame
    adjustment_values = _normalize_adjustments(adjustments)
    _validate_adjustments(preset, adjustment_values)
    rendered = render_preset_geometry(
        preset,
        Xfrm(x=x, y=y, w=width, h=height),
        adjustment_values,
    )
    if not rendered.paths:
        raise ValueError(f"Preset {preset!r} produced no visible SVG paths")

    frame_text = " ".join(fmt_num(value, _FRAME_PRECISION) for value in frame)
    semantic_attrs = {
        AUTHORING_ATTR: AUTHORING_VALUE,
        "data-pptx-object": object_kind,
        "data-pptx-prst": preset,
        "data-pptx-frame": frame_text,
    }
    if fixed_route:
        _validate_fixed_route(preset, "1")
        semantic_attrs[FIXED_ROUTE_ATTR] = "1"
    for end, target in (("start", start_target), ("end", end_target)):
        if target is not None:
            semantic_attrs[f"data-pptx-{end}-shape-id"] = target[0]
            semantic_attrs[f"data-pptx-{end}-site"] = str(target[1])
            connector_target(semantic_attrs, end)
    if name:
        semantic_attrs["data-pptx-shape-name"] = name
    for guide_name, formula in adjustment_values.items():
        semantic_attrs[f"{_ADJUSTMENT_PREFIX}{guide_name}"] = str(formula)

    raw_style = dict(style or {})
    if "fill" not in raw_style or "stroke" not in raw_style:
        raise ValueError(
            "Compact authored preset requires explicit local fill and stroke"
        )
    style_attrs = _validate_style(raw_style, rendered.paths)
    _validate_ring_paint(preset, frame, adjustment_values, style_attrs)
    if (
        style_attrs.get("stroke", "none") != "none"
        and "stroke-width" not in style_attrs
    ):
        style_attrs["stroke-width"] = "1"
    if object_kind == "connector":
        if style_attrs.get("fill", "none") != "none":
            raise ValueError("Authored connector fill must be none")
        if not _has_visible_stroke(style_attrs):
            raise ValueError("Authored connector requires a visible stroke")
    _validate_gradient_stroke_layers(preset, rendered.paths, style_attrs)
    rotate_transform = _preset_rotation(x, y, width, height, rotate)

    group_attrs = {
        "id": element_id,
        **semantic_attrs,
        **{name: value for name, value in style_attrs.items() if name not in MARKER_ATTRS},
    }
    if filter_ref is not None:
        group_attrs["filter"] = filter_ref
    if rotate_transform:
        group_attrs["transform"] = rotate_transform
    return (
        f'<g{attrs_to_xml(group_attrs)}>\n'
        f"{serialize_compact_preset_layers(rendered.paths, style_attrs)}\n"
        "</g>"
    )


def _serialize_normalized_clip_commands(commands) -> str:
    parts: list[str] = []
    for cmd in commands:
        if cmd.cmd == "M":
            parts.append(f"M {fmt_num(cmd.args[0], 6)} {fmt_num(cmd.args[1], 6)}")
        elif cmd.cmd == "L":
            parts.append(f"L {fmt_num(cmd.args[0], 6)} {fmt_num(cmd.args[1], 6)}")
        elif cmd.cmd == "C":
            pts = " ".join(fmt_num(v, 6) for v in cmd.args)
            parts.append(f"C {pts}")
        elif cmd.cmd == "Z":
            parts.append("Z")
    return " ".join(parts)


def render_clip_path_fragment(
    clip_id: str,
    path_d: str,
    *,
    frame: tuple[float, float, float, float] | None = None,
    rotate: float | None = None,
    source_label: str = "shape",
) -> str:
    """Validate one closed single-contour path and emit a DrawingML-safe <clipPath>."""
    if _ID_RE.fullmatch(clip_id) is None:
        raise ValueError(f"Invalid SVG clipPath id: {clip_id!r}")
    from svg_to_pptx.drawingml.paths import (
        clip_contour_bounds,
        normalize_path_commands,
        parse_svg_path,
        quantize_clip_commands,
        svg_path_to_absolute,
        transform_path_commands,
    )
    from svg_to_pptx.drawingml.utils import parse_transform_matrix, px_to_emu

    commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(path_d)))
    if not commands:
        raise ValueError(f"Cannot emit --as-clip-path for {source_label}: path is empty")

    # Validate single closed contour (no open paths, no holes / multiple subpaths).
    subpath_count = 0
    open_subpath = False
    has_draw_cmd = False
    for cmd in commands:
        if cmd.cmd == "M":
            if open_subpath:
                raise ValueError(
                    f"Cannot emit --as-clip-path for {source_label}: "
                    "contour contains an open subpath"
                )
            subpath_count += 1
            open_subpath = True
            has_draw_cmd = False
        elif cmd.cmd in {"L", "C"}:
            has_draw_cmd = True
        elif cmd.cmd == "Z":
            if not open_subpath or not has_draw_cmd:
                raise ValueError(
                    f"Cannot emit --as-clip-path for {source_label}: "
                    "contour contains a degenerate closed subpath"
                )
            open_subpath = False
    if open_subpath or subpath_count == 0:
        raise ValueError(
            f"Cannot emit --as-clip-path for {source_label}: "
            "contour must be closed"
        )
    if subpath_count > 1:
        raise ValueError(
            f"Cannot emit --as-clip-path for {source_label}: geometry has "
            f"{subpath_count} subpaths (holes or disconnected contours are "
            "unsupported in DrawingML image clipPath because PowerPoint has "
            "no winding-rule control)"
        )

    label = f"Cannot emit --as-clip-path for {source_label}"
    pre_bx0, pre_by0, pre_bx1, pre_by1 = clip_contour_bounds(
        commands, label=f"{label}: source", min_area=1e-3,
    )
    if frame is not None:
        fx, fy, fw, fh = frame
        # Some registry curves extend slightly beyond their nominal unrotated
        # frame. This source tolerance must never apply to baked rotation.
        unrot_tol_x = max(0.5, min(2.0, fw * 0.004))
        unrot_tol_y = max(0.5, min(2.0, fh * 0.004))
        if (
            pre_bx0 < fx - unrot_tol_x
            or pre_bx1 > fx + fw + unrot_tol_x
            or pre_by0 < fy - unrot_tol_y
            or pre_by1 > fy + fh + unrot_tol_y
        ):
            raise ValueError(
                f"Cannot emit --as-clip-path for {source_label}: contour bounds "
                f"({fmt_num(pre_bx0, 2)}, {fmt_num(pre_by0, 2)}, {fmt_num(pre_bx1, 2)}, "
                f"{fmt_num(pre_by1, 2)}) extend outside its frame "
                f"({fmt_num(fx, 2)}, {fmt_num(fy, 2)}, {fmt_num(fw, 2)}, {fmt_num(fh, 2)}); "
                "DrawingML image clipPath maps geometry relative to the image frame"
            )

    rotate_deg = _rotation_degrees(rotate)
    if rotate_deg != 0.0:
        if frame is not None:
            cx = frame[0] + frame[2] / 2.0
            cy = frame[1] + frame[3] / 2.0
        else:
            cx = (pre_bx0 + pre_bx1) / 2.0
            cy = (pre_by0 + pre_by1) / 2.0
        matrix = parse_transform_matrix(f"rotate({rotate_deg} {cx} {cy})")
        commands = transform_path_commands(commands, matrix)

    # Reparse the final decimal spelling before testing SVG and DrawingML geometry.
    serialized_d = _serialize_normalized_clip_commands(commands)
    emitted_commands = normalize_path_commands(
        svg_path_to_absolute(parse_svg_path(serialized_d))
    )
    bx0, by0, _, _ = clip_contour_bounds(
        emitted_commands, label=f"{label}: final", min_area=1e-3,
    )

    # Standalone Boolean fragments have no target image yet. Check both the
    # document and tight-frame origins here. Export rechecks each actual use.
    origins = [frame[:2]] if frame is not None else [(0.0, 0.0), (bx0, by0)]
    for origin in dict.fromkeys(origins):
        emu_bounds = clip_contour_bounds(
            quantize_clip_commands(emitted_commands, origin),
            label=f"{label}: DrawingML EMU",
            min_area=1.0,
        )
        if frame is not None and rotate_deg != 0.0:
            x0, y0, x1, y1 = emu_bounds
            width, height = px_to_emu(frame[2]), px_to_emu(frame[3])
            if x0 < 0 or y0 < 0 or x1 > width or y1 > height:
                raise ValueError(
                    f"{label}: final DrawingML contour bounds {emu_bounds} extend outside its frame "
                    f"(0, 0, {width}, {height}) in EMU"
                )

    return (
        f'<clipPath{attrs_to_xml({"id": clip_id})}>\n'
        f'  <path{attrs_to_xml({"d": serialized_d})}/>\n'
        "</clipPath>"
    )


def render_preset_clip_path_fragment(
    preset: str,
    frame: tuple[float, float, float, float],
    *,
    adjustments: Mapping[str, str | int | float] | None = None,
    element_id: str,
    rotate: float | None = None,
) -> str:
    """Render one DrawingML preset silhouette as a DrawingML-safe <clipPath>."""
    registry = get_preset_registry()
    if preset not in registry:
        raise ValueError(f"Unknown DrawingML preset shape: {preset!r}")
    if preset in CONNECTOR_PRESET_TYPES:
        raise ValueError(
            f"Connector preset {preset!r} cannot be emitted with --as-clip-path"
        )
    x, y, width, height = _validate_frame(frame, "shape", canonicalize=True)
    adjustment_values = _normalize_adjustments(adjustments)
    _validate_adjustments(preset, adjustment_values)
    rendered = render_preset_geometry(
        preset,
        Xfrm(x=x, y=y, w=width, h=height),
        adjustment_values,
    )
    if not rendered.paths:
        raise ValueError(f"Preset {preset!r} produced no visible SVG paths")
    if len(rendered.paths) != 1 or rendered.paths[0].fill == "none":
        raise ValueError(
            f"Preset {preset!r} has {len(rendered.paths)} path layer(s) and "
            "cannot be emitted as a single image <clipPath> without losing "
            "geometry; choose a single-contour preset or use "
            "shape_boolean_svg.py --as-clip-path"
        )
    return render_clip_path_fragment(
        element_id,
        rendered.paths[0].d,
        frame=(x, y, width, height),
        rotate=rotate,
        source_label=f"preset {preset!r}",
    )


def authored_preset_encoding(group: ET.Element) -> str | None:
    """Return ``compact`` / ``expanded`` for an authored preset group."""
    if (
        not is_svg_element(group, "g")
        or group.get(AUTHORING_ATTR) != AUTHORING_VALUE
    ):
        return None
    parts = {
        child.get("data-pptx-part")
        for child in group
        if child.get("data-pptx-part") is not None
    }
    if parts:
        return "expanded"
    return "compact"


def validate_authored_preset_group(group: ET.Element) -> list[str]:
    """Return authored-preset contract errors for one logical group."""
    encoding = authored_preset_encoding(group)
    if encoding is None:
        return []
    try:
        for end in ("start", "end"):
            connector_target(group.attrib, end)
    except ValueError as exc:
        return [str(exc)]
    if encoding == "compact":
        return _validate_compact_authored_preset_group(group)
    return _validate_expanded_authored_preset_group(group)


def _compact_style(group: ET.Element) -> dict[str, str]:
    """Read group paint plus path-local markers for validation and expansion."""
    style = {name: group.attrib[name] for name in _STYLE_ATTRS if name in group.attrib}
    for child in group:
        for name in MARKER_ATTRS:
            if name in child.attrib:
                style[name] = child.attrib[name]
    return style


def _validate_compact_authored_preset_group(group: ET.Element) -> list[str]:
    """Validate the project-canonical compact authored-preset form."""
    errors: list[str] = []
    if not is_svg_element(group, "g"):
        return [f'{AUTHORING_ATTR}="{AUTHORING_VALUE}" requires an SVG <g>']
    element_id = group.get("id")
    if element_id is None:
        errors.append("Authored preset logical group requires a stable id")
    elif _ID_RE.fullmatch(element_id) is None:
        errors.append(f"Authored preset logical group has invalid id {element_id!r}")

    unexpected_group_attrs = sorted(
        name for name in group.attrib
        if _is_unexpected_group_attr(name, compact=True)
    )
    if unexpected_group_attrs:
        errors.append(
            "Authored preset logical group has unsupported attributes: "
            + ", ".join(unexpected_group_attrs)
        )
    if group.get("data-pptx-preview-sha256") is not None:
        errors.append(
            "Compact authored preset derives preview integrity from the registry; "
            "remove data-pptx-preview-sha256"
        )
    if (group.text or "").strip():
        errors.append("Compact authored preset cannot contain text content")

    direct_children = list(group)
    if not direct_children:
        errors.append("Compact authored preset requires visible direct path layers")
        return errors
    if any(child.get("data-pptx-part") is not None for child in direct_children):
        errors.append(
            "Compact authored preset cannot mix transport carrier/preview markers"
        )
        return errors
    if any(
        not is_svg_element(child, "path", root=group)
        for child in direct_children
    ):
        errors.append(
            "Compact authored preset is atomic and may contain only direct SVG paths"
        )
        return errors
    if any(list(child) for child in direct_children):
        errors.append("Compact authored preset paths cannot contain child elements")
    if any(
        (child.text or "").strip() or (child.tail or "").strip()
        for child in direct_children
    ):
        errors.append(
            "Compact authored preset paths may contain only whitespace around markup"
        )

    preset = group.get("data-pptx-prst") or ""
    object_kind = group.get("data-pptx-object") or ""
    if object_kind not in {"shape", "connector"}:
        errors.append(
            "Authored preset data-pptx-object must be 'shape' or 'connector'"
        )
    if preset in CONNECTOR_PRESET_TYPES and object_kind != "connector":
        errors.append(
            f"Connector preset {preset!r} requires data-pptx-object='connector'"
        )
    if object_kind == "connector" and preset not in CONNECTOR_PRESET_TYPES:
        errors.append(
            f"Authored connector requires a connector preset, got {preset!r}"
        )

    try:
        _validate_fixed_route(preset, group.get(FIXED_ROUTE_ATTR))
        frame = _parse_frame(group.get("data-pptx-frame"), object_kind)
        canonical_frame = " ".join(fmt_num(value, _FRAME_PRECISION) for value in frame)
        if group.get("data-pptx-frame") != canonical_frame:
            raise ValueError(
                "Compact authored preset data-pptx-frame must use the helper's "
                f"canonical spelling {canonical_frame!r}"
            )
        adjustments = {
            name[len(_ADJUSTMENT_PREFIX):]: value
            for name, value in group.attrib.items()
            if name.startswith(_ADJUSTMENT_PREFIX)
        }
        _validate_adjustments(preset, adjustments)
        rendered = render_preset_geometry(
            preset,
            Xfrm(x=frame[0], y=frame[1], w=frame[2], h=frame[3]),
            adjustments,
        )
        raw_style = _compact_style(group)
        if "fill" not in raw_style or "stroke" not in raw_style:
            raise ValueError(
                "Compact authored preset requires explicit local fill and stroke"
            )
        style_attrs = _validate_style(raw_style, rendered.paths)
        _validate_ring_paint(preset, frame, adjustments, style_attrs)
        _validate_filter_reference(group.get("filter"))
        noncanonical_style = sorted(
            name for name, value in style_attrs.items()
            if raw_style.get(name) != value
        )
        if noncanonical_style:
            raise ValueError(
                "Compact authored preset style uses non-canonical values: "
                + ", ".join(noncanonical_style)
            )
        if style_attrs.get("stroke", "none") != "none" and (
            "stroke-width" not in style_attrs
        ):
            raise ValueError(
                "Compact authored preset with a visible stroke requires stroke-width"
            )
        if object_kind == "connector":
            if style_attrs.get("fill", "none") != "none":
                raise ValueError("Authored connector fill must be none")
            if not _has_visible_stroke(style_attrs):
                raise ValueError("Authored connector requires a visible stroke")
        _validate_gradient_stroke_layers(preset, rendered.paths, style_attrs)
        expected_markup = serialize_compact_preset_layers(
            rendered.paths,
            style_attrs,
        )
        expected_root = ET.fromstring(
            f'<g xmlns="http://www.w3.org/2000/svg">{expected_markup}</g>'
        )
    except (ET.ParseError, ValueError) as exc:
        errors.append(f"Cannot regenerate compact authored preset: {exc}")
        return errors

    expected_children = list(expected_root)
    if len(direct_children) != len(expected_children):
        errors.append(
            "Compact authored preset path count differs from registry output: "
            f"expected {len(expected_children)}, found {len(direct_children)}"
        )
        return errors
    for index, (actual, expected) in enumerate(
        zip(direct_children, expected_children),
        start=1,
    ):
        if actual.attrib != expected.attrib:
            errors.append(
                f"Compact authored preset path {index} differs from registry output"
            )
    return errors


def _validate_expanded_authored_preset_group(group: ET.Element) -> list[str]:
    """Validate the legacy expanded authored-preset compatibility form."""
    if group.get(AUTHORING_ATTR) != AUTHORING_VALUE:
        return []
    errors: list[str] = []
    if not is_svg_element(group, "g"):
        return [f'{AUTHORING_ATTR}="{AUTHORING_VALUE}" requires an SVG <g>']
    element_id = group.get("id")
    if element_id is None:
        errors.append("Authored preset logical group requires a stable id")
    elif _ID_RE.fullmatch(element_id) is None:
        errors.append(f"Authored preset logical group has invalid id {element_id!r}")

    unexpected_group_attrs = sorted(
        name for name in group.attrib
        if _is_unexpected_group_attr(name, compact=False)
    )
    if unexpected_group_attrs:
        errors.append(
            "Authored preset logical group has unsupported attributes: "
            + ", ".join(unexpected_group_attrs)
        )

    direct_children = list(group)
    carriers = [
        child
        for child in direct_children
        if child.get("data-pptx-part") == "geometry"
    ]
    previews = [
        child
        for child in direct_children
        if child.get("data-pptx-part") == "geometry-preview"
    ]
    if len(carriers) != 1:
        errors.append(
            f"Authored preset requires exactly one direct geometry carrier; "
            f"found {len(carriers)}"
        )
    if len(previews) != 1:
        errors.append(
            f"Authored preset requires exactly one direct geometry preview; "
            f"found {len(previews)}"
        )
    allowed_children = set(carriers + previews)
    foreign_children = [
        child for child in direct_children
        if child not in allowed_children
    ]
    if foreign_children:
        errors.append(
            "Authored preset groups are atomic; place labels or decorations "
            "in a parent group"
        )
    if len(carriers) != 1 or len(previews) != 1:
        return errors

    carrier = carriers[0]
    preview = previews[0]
    if not is_svg_element(carrier, "path", root=group):
        errors.append("Authored preset geometry carrier must be an SVG <path>")
    if not is_svg_element(preview, "g", root=group):
        errors.append("Authored preset geometry preview must be an SVG <g>")
    if carrier.get("visibility") != "hidden":
        errors.append('Authored preset carrier requires visibility="hidden"')
    if carrier.get("pointer-events") != "none":
        errors.append('Authored preset carrier requires pointer-events="none"')

    for attr_name in _SEMANTIC_ATTRS:
        if group.get(attr_name) != carrier.get(attr_name):
            errors.append(
                f"Authored preset group/carrier {attr_name} values differ"
            )
    adjustment_names = {
        name
        for element in (group, carrier)
        for name in element.attrib
        if name.startswith(_ADJUSTMENT_PREFIX)
    }
    for attr_name in sorted(adjustment_names):
        if group.get(attr_name) != carrier.get(attr_name):
            errors.append(
                f"Authored preset group/carrier {attr_name} values differ"
            )

    unexpected_carrier_attrs = [
        name
        for name in carrier.attrib
        if _is_unexpected_carrier_attr(name)
    ]
    if unexpected_carrier_attrs:
        errors.append(
            "Authored preset carrier has unsupported presentation attributes: "
            + ", ".join(sorted(unexpected_carrier_attrs))
        )

    preset = carrier.get("data-pptx-prst") or ""
    object_kind = carrier.get("data-pptx-object") or ""
    if object_kind not in {"shape", "connector"}:
        errors.append(
            "Authored preset data-pptx-object must be 'shape' or 'connector'"
        )
    if preset in CONNECTOR_PRESET_TYPES and object_kind != "connector":
        errors.append(
            f"Connector preset {preset!r} requires data-pptx-object='connector'"
        )
    if object_kind == "connector" and preset not in CONNECTOR_PRESET_TYPES:
        errors.append(
            f"Authored connector requires a connector preset, got {preset!r}"
        )
    try:
        _validate_fixed_route(preset, carrier.get(FIXED_ROUTE_ATTR))
        frame = _parse_frame(carrier.get("data-pptx-frame"), object_kind)
        adjustments = {
            name[len(_ADJUSTMENT_PREFIX):]: value
            for name, value in carrier.attrib.items()
            if name.startswith(_ADJUSTMENT_PREFIX)
        }
        _validate_adjustments(preset, adjustments)
        rendered = render_preset_geometry(
            preset,
            Xfrm(x=frame[0], y=frame[1], w=frame[2], h=frame[3]),
            adjustments,
        )
        style_attrs = _validate_style({
            name: carrier.attrib[name]
            for name in (*_STYLE_ATTRS, *MARKER_ATTRS)
            if name in carrier.attrib
        }, rendered.paths)
        _validate_ring_paint(preset, frame, adjustments, style_attrs)
        filter_ref = _validate_filter_reference(carrier.get("filter"))
        if filter_ref is not None:
            style_attrs["filter"] = filter_ref
        if object_kind == "connector":
            if style_attrs.get("fill", "none") != "none":
                raise ValueError("Authored connector fill must be none")
            if not _has_visible_stroke(style_attrs):
                raise ValueError("Authored connector requires a visible stroke")
        expected = serialize_preset_layers(
            rendered.paths,
            {
                name: value
                for name, value in carrier.attrib.items()
                if name in _SEMANTIC_ATTRS
                or name.startswith(_ADJUSTMENT_PREFIX)
                or name == "data-pptx-shape-name"
            },
            style_attrs,
        )
    except ValueError as exc:
        errors.append(f"Cannot regenerate authored preset preview: {exc}")
        return errors

    if (carrier.get("d") or "").strip() != _carrier_path(rendered.paths):
        errors.append("Authored preset carrier path differs from registry output")
    actual_preview_hash = svg_preset_preview_fingerprint(group)
    if actual_preview_hash != expected.preview_hash:
        errors.append("Authored preset visible preview differs from registry output")
    try:
        stored_hash = resolve_preset_preview_hash(group)
    except ValueError as exc:
        errors.append(f"Invalid authored preset preview fingerprint: {exc}")
    else:
        if stored_hash != expected.preview_hash:
            errors.append(
                "Authored preset fingerprint does not match regenerated metadata"
            )
    return errors


def validate_authored_preset_tree(root: ET.Element) -> list[str]:
    """Return structural errors for every authored preset marker in one SVG."""
    errors: list[str] = []
    id_counts: dict[str, int] = {}
    for element in root.iter():
        element_id = element.get("id")
        if element_id:
            id_counts[element_id] = id_counts.get(element_id, 0) + 1
    parents = {
        child: parent
        for parent in root.iter()
        for child in parent
    }
    for element in root.iter():
        authoring = element.get(AUTHORING_ATTR)
        if authoring is None or not is_svg_element(element, root=root):
            continue
        tag = _local_name(element.tag)
        label = _element_label(element)
        if authoring != AUTHORING_VALUE:
            errors.append(
                f"{label}: unsupported {AUTHORING_ATTR} value {authoring!r}"
            )
            continue
        if tag == "g":
            errors.extend(
                f"{label}: {error}"
                for error in validate_authored_preset_group(element)
            )
            element_id = element.get("id")
            if element_id and id_counts.get(element_id, 0) > 1:
                errors.append(
                    f"{label}: authored preset logical group id must be "
                    "globally unique"
                )
            continue
        if element.get("data-pptx-part") != "geometry":
            errors.append(
                f"{label}: authored preset metadata is allowed only on the "
                "logical group and its direct geometry carrier"
            )
            continue
        parent = parents.get(element)
        if (
            parent is None
            or not is_svg_element(parent, "g", root=root)
            or parent.get(AUTHORING_ATTR) != AUTHORING_VALUE
        ):
            errors.append(
                f"{label}: authored preset geometry carrier must be a direct "
                "child of its authored logical group"
            )
    return errors


def materialize_compact_authored_preset_tree(root: ET.Element) -> int:
    """Expand validated compact authored presets in memory for conversion.

    Source SVG stays compact.  The converter reuses the established lossless
    carrier/preview path internally, so compact and expanded inputs share one
    DrawingML implementation.
    """
    materialized = 0
    for group in list(root.iter()):
        if not is_svg_element(group, root=root) or authored_preset_encoding(group) != "compact":
            continue
        errors = _validate_compact_authored_preset_group(group)
        if errors:
            raise ValueError("; ".join(errors))

        preset = group.get("data-pptx-prst") or ""
        object_kind = group.get("data-pptx-object") or ""
        frame = _parse_frame(group.get("data-pptx-frame"), object_kind)
        adjustments = {
            name[len(_ADJUSTMENT_PREFIX):]: value
            for name, value in group.attrib.items()
            if name.startswith(_ADJUSTMENT_PREFIX)
        }
        rendered = render_preset_geometry(
            preset,
            Xfrm(x=frame[0], y=frame[1], w=frame[2], h=frame[3]),
            adjustments,
        )
        style_attrs = _validate_style(_compact_style(group), rendered.paths)
        filter_ref = _validate_filter_reference(group.get("filter"))
        if filter_ref is not None:
            style_attrs["filter"] = filter_ref
        semantic_attrs = {
            name: value
            for name, value in group.attrib.items()
            if name in _SEMANTIC_ATTRS
            or name.startswith(_ADJUSTMENT_PREFIX)
            or name == "data-pptx-shape-name"
        }
        markup = serialize_preset_layers(
            rendered.paths,
            semantic_attrs,
            style_attrs,
        )

        for name in _PRESENTATION_ATTRS:
            group.attrib.pop(name, None)
        group.set("data-pptx-preview-sha256", markup.preview_hash)
        for child in list(group):
            group.remove(child)
        wrapper = ET.fromstring(
            '<svg xmlns="http://www.w3.org/2000/svg">'
            f"{markup.markup}"
            "</svg>"
        )
        for child in list(wrapper):
            wrapper.remove(child)
            group.append(child)
        materialized += 1
    return materialized


def _rotation_degrees(rotate: float | None) -> float:
    if rotate is None:
        return 0.0
    if isinstance(rotate, bool) or not isinstance(rotate, (int, float)):
        raise ValueError("rotate must be a finite number of degrees")
    try:
        degrees = float(rotate)
    except OverflowError as exc:
        raise ValueError("rotate is outside the DrawingML angle range") from exc
    if not math.isfinite(degrees * ANGLE_UNIT):
        raise ValueError("rotate must be finite in DrawingML angle units")
    return degrees


def _to_emu(value: float, label: str) -> int:
    scaled = value * EMU_PER_PX
    if not math.isfinite(scaled):
        raise ValueError(f"{label} is outside the DrawingML EMU range")
    return round(scaled)


def _validate_frame(
    frame: tuple[float, float, float, float],
    object_kind: str,
    *,
    canonicalize: bool = False,
) -> tuple[float, float, float, float]:
    if len(frame) != 4:
        raise ValueError("frame must contain x, y, width, and height")
    try:
        values = tuple(float(value) for value in frame)
    except OverflowError as exc:
        raise ValueError("frame values are outside the DrawingML EMU range") from exc
    if not all(math.isfinite(value) for value in values):
        raise ValueError("frame values must be finite")
    width, height = values[2], values[3]
    if object_kind == "connector":
        if width < 0 or height < 0 or (width == 0 and height == 0):
            raise ValueError(
                "connector frame dimensions must be non-negative and not both zero"
            )
    elif width <= 0 or height <= 0:
        raise ValueError("shape frame width and height must be positive")
    if canonicalize:
        # Regeneration reads this exact decimal spelling. Preserve the supplied
        # precision when validating existing expanded (legacy) carriers.
        values = tuple(round(value, _FRAME_PRECISION) for value in values)
    emus = tuple(_to_emu(value, "frame") for value in values)
    validate_ooxml_xfrm(*emus)
    if (width > 0 and emus[2] == 0) or (height > 0 and emus[3] == 0):
        raise ValueError("Positive frame dimensions must round to at least one DrawingML EMU")
    return values


def _parse_frame(
    raw: str | None,
    object_kind: str,
) -> tuple[float, float, float, float]:
    if raw is None:
        raise ValueError("authored preset requires data-pptx-frame")
    parts = re.split(r"[\s,]+", raw.strip())
    if len(parts) != 4:
        raise ValueError("data-pptx-frame must contain four numbers")
    return _validate_frame(tuple(float(part) for part in parts), object_kind)


def _validate_style(
    style: Mapping[str, str],
    layers: tuple[SvgPresetPath, ...],
) -> dict[str, str]:
    unknown = sorted(set(style) - set(_STYLE_ATTRS) - set(MARKER_ATTRS))
    if unknown:
        raise ValueError(f"Unsupported authored preset style attributes: {unknown}")
    normalized = {name: str(value).strip() for name, value in style.items()}
    if not normalized:
        raise ValueError("Authored preset requires explicit fill and/or stroke")
    if normalized.get("fill", "none") == "none" and normalized.get(
        "stroke", "none"
    ) == "none":
        raise ValueError("Authored preset cannot have both fill and stroke set to none")
    for name in ("fill", "stroke"):
        value = normalized.get(name, "none")
        if _PAINT_RE.fullmatch(value) is not None:
            normalized[name] = value.upper() if value != "none" else value
        elif _LOCAL_REF_RE.fullmatch(value) is not None:
            normalized[name] = value
        else:
            raise ValueError(
                f"{name} must be none, a six-digit HEX color, or a local "
                "url(#id) paint reference"
            )
    if normalized.get("stroke", "none") == "none":
        unused_stroke_attrs = sorted(
            name for name in normalized
            if name.startswith("stroke-")
        )
        if unused_stroke_attrs:
            raise ValueError(
                "Stroke presentation attributes require a visible stroke: "
                + ", ".join(unused_stroke_attrs)
            )
    if normalized.get("stroke-dasharray", "none") != "none":
        raw_dash = normalized["stroke-dasharray"]
        if _DASHARRAY_RE.fullmatch(raw_dash) is None:
            raise ValueError(
                "stroke-dasharray must be at least two positive finite numbers "
                "separated by spaces or single commas"
            )
        dash_values = [
            float(token)
            for token in re.findall(_DASH_NUM_PATTERN, raw_dash)
        ]
        if len(dash_values) < 2 or not all(
            math.isfinite(value) and value > 0 for value in dash_values
        ):
            raise ValueError(
                "stroke-dasharray must contain at least two positive finite numbers"
            )
        normalized["stroke-dasharray"] = raw_dash
    if normalized.get("stroke-linecap") not in {None, "butt", "round", "square"}:
        raise ValueError("stroke-linecap must be butt, round, or square")
    if normalized.get("stroke-linejoin") not in {None, "miter", "round", "bevel"}:
        raise ValueError("stroke-linejoin must be miter, round, or bevel")
    if "stroke-miterlimit" in normalized:
        from svg_to_pptx.drawingml.utils import (
            format_project_stroke_miterlimit,
            parse_project_stroke_miterlimit,
        )

        limit = parse_project_stroke_miterlimit(normalized["stroke-miterlimit"])
        normalized["stroke-miterlimit"] = format_project_stroke_miterlimit(limit)
    for name in ("fill-opacity", "stroke-opacity"):
        if name not in normalized:
            continue
        value = float(normalized[name])
        if not math.isfinite(value) or value < 0 or value > 1:
            raise ValueError(f"{name} must be between 0 and 1")
        normalized[name] = fmt_num(value, 6)
    if "stroke-width" in normalized:
        width = float(normalized["stroke-width"])
        if not math.isfinite(width) or width < 0:
            raise ValueError("stroke-width must be finite and non-negative")
        validate_ooxml_line_width(_to_emu(width, "stroke-width"))
        normalized["stroke-width"] = fmt_num(width, 6)
    if normalized.get("fill", "none") == "none" and "fill-opacity" in normalized:
        raise ValueError("fill-opacity requires a visible fill paint")
    if any(name in normalized for name in MARKER_ATTRS):
        _validate_marker_stroke(normalized, layers)
    if not _has_visible_fill(normalized) and not _has_visible_stroke(normalized):
        raise ValueError(
            "Authored preset requires at least one non-transparent visible paint"
        )
    return normalized


def _validate_marker_stroke(
    style: Mapping[str, str],
    layers: tuple[SvgPresetPath, ...],
) -> None:
    """Require one open contour so SVG and native line ends agree."""
    from svg_to_pptx.drawingml.paths import parse_svg_path

    for name in MARKER_ATTRS:
        if name in style and _LOCAL_REF_RE.fullmatch(style[name]) is None:
            raise ValueError(f"{name} must be a local url(#id) reference")
    if style.get("fill", "none") != "none" or not _has_visible_stroke(style):
        raise ValueError("Preset markers require fill=none and a visible stroke")

    paths = [layer.d for layer in layers if layer.stroke]
    error = "Preset markers require a single open stroked contour"
    if len(paths) != 1:
        raise ValueError(error)
    # The registry emits absolute commands. Some closed outlines return to
    # an earlier vertex and continue into a detail without an explicit Z.
    vertices = []
    for command in parse_svg_path(paths[0]):
        if command.cmd == "Z" or (command.cmd == "M" and vertices):
            raise ValueError(error)
        point = tuple(command.args[-2:])
        if not vertices or vertices[-1] != point:
            vertices.append(point)
    if len(vertices) < 2 or len(set(vertices)) != len(vertices):
        raise ValueError(error)


def _validate_filter_reference(raw_filter: str | None) -> str | None:
    """Validate one canonical authored-preset effect reference."""
    if raw_filter is None:
        return None
    if _LOCAL_REF_RE.fullmatch(raw_filter) is None:
        raise ValueError(
            'Authored preset filter must use exact local filter="url(#id)" syntax'
        )
    return raw_filter


def _parse_human_unit_formula(name: str, token: str) -> str | None:
    """Convert '<num>deg' (60000/deg) or '<num>%' (1000/pct) to DrawingML val."""
    deg_match = _DEG_UNIT_RE.fullmatch(token)
    if deg_match is not None:
        number = float(deg_match.group(1)) * ANGLE_UNIT
        if not math.isfinite(number):
            raise ValueError(f"Adjustment {name!r} degree value must be finite")
        return f"val {round(number)}"
    pct_match = _PCT_UNIT_RE.fullmatch(token)
    if pct_match is not None:
        number = float(pct_match.group(1)) * 1000
        if not math.isfinite(number):
            raise ValueError(f"Adjustment {name!r} percentage value must be finite")
        return f"val {round(number)}"
    lower = token.lower()
    if lower.endswith("deg") or token.endswith("%"):
        raise ValueError(
            f"Adjustment {name!r} has invalid unit syntax {token!r}; "
            "use '<number>deg' or '<number>%'"
        )
    return None


def normalize_preset_adjustments(
    adjustments: Mapping[str, str | int | float] | None,
) -> dict[str, str]:
    """Normalize raw/human-unit preset adjustments into DrawingML formulas."""
    if adjustments is None:
        return {}
    if not isinstance(adjustments, Mapping):
        raise ValueError(
            "Preset adjustments must be a mapping of guide names to values (e.g. {'adj': 13000})"
        )
    normalized: dict[str, str] = {}
    for name, value in adjustments.items():
        if isinstance(value, bool):
            raise ValueError(f"Adjustment {name!r} must not be boolean")
        if isinstance(value, int):
            formula = f"val {value}"
        elif isinstance(value, float):
            if not math.isfinite(value) or not value.is_integer():
                raise ValueError(
                    f"Numeric adjustment {name!r} must be a finite integer. {_ADJUSTMENT_HINT}"
                )
            formula = f"val {int(value)}"
        else:
            raw = str(value).strip()
            parts = raw.split()
            if len(parts) in {2, 3} and parts[0] == "val":
                unit_tail = " ".join(parts[1:])
                converted_tail = _parse_human_unit_formula(str(name), unit_tail)
                formula = converted_tail if converted_tail is not None else raw
            else:
                converted = _parse_human_unit_formula(str(name), raw)
                if converted is not None:
                    formula = converted
                elif len(parts) == 1:
                    formula = f"val {raw}"
                else:
                    formula = raw
        normalized[str(name)] = formula
    return normalized


_normalize_adjustments = normalize_preset_adjustments


def _validate_adjustments(
    preset: str,
    adjustments: Mapping[str, str | int | float],
) -> EvaluatedPresetGeometry | None:
    """Validate formulas and return their reference-frame evaluation when supplied."""
    registry = get_preset_registry()
    if preset not in registry:
        raise ValueError(f"Unknown DrawingML preset shape: {preset!r}")
    for name, formula in adjustments.items():
        if not isinstance(formula, str) or not formula.strip():
            raise ValueError(f"Adjustment {name!r} requires a formula")
        parts = formula.split()
        if parts[0] not in SUPPORTED_OPERATORS:
            raise ValueError(
                f"Adjustment {name!r} must use a DrawingML formula operator"
            )
        if parts[0] == "val" and len(parts) == 2:
            try:
                float(parts[1])
            except ValueError:
                pass
            else:
                if _INTEGER_RE.fullmatch(parts[1]) is None:
                    raise ValueError(
                        f"Adjustment {name!r} val operand must be an integer coordinate. "
                        f"{_ADJUSTMENT_HINT}"
                    )
    if not adjustments:
        return None
    try:
        evaluated = registry.evaluate(
            preset,
            100000,
            100000,
            adjustments=adjustments,
        )
    except OverflowError as exc:
        raise ValueError(f"Adjustment for {preset!r} exceeds the numeric range") from exc
    for name, value in evaluated.adjustments.items():
        if name not in adjustments:
            continue
        if not OOXML_COORDINATE_MIN <= value <= OOXML_COORDINATE_MAX:
            raise ValueError(
                f"Adjustment {name!r} evaluates outside OOXML coordinate range"
            )
    return evaluated


def _validate_ring_paint(
    preset: str,
    frame: tuple[float, float, float, float],
    adjustments: Mapping[str, str | int | float],
    style: Mapping[str, str],
) -> None:
    """Reject fill-only authored rings with coincident inner and outer arcs."""
    if preset not in {"donut", "blockArc"} or _has_visible_stroke(style):
        return
    geometry = get_preset_registry().evaluate(preset, *frame[2:], adjustments=adjustments)
    if geometry.guides["dr"] == 0:
        name = "adj" if preset == "donut" else "adj3"
        raise ValueError(f"{preset} has zero thickness. Increase {name} or use a visible stroke")


def _validate_gradient_stroke_layers(
    preset: str,
    layers,
    style_attrs: Mapping[str, str],
) -> None:
    """Reject gradient strokes on presets containing degenerate stroked lines."""
    stroke_value = style_attrs.get("stroke", "none")
    if _LOCAL_REF_RE.fullmatch(stroke_value) is None:
        return
    for layer in layers:
        if not layer.stroke:
            continue
        coords = [float(val) for val in _PATH_COORD_RE.findall(layer.d)]
        if len(coords) < 4:
            continue
        xs = coords[0::2]
        ys = coords[1::2]
        if not xs or not ys:
            continue
        zero_w = math.isclose(min(xs), max(xs), rel_tol=0.0, abs_tol=1e-9)
        zero_h = math.isclose(min(ys), max(ys), rel_tol=0.0, abs_tol=1e-9)
        if zero_w or zero_h:
            raise ValueError(
                f"Preset {preset!r} contains a horizontal or vertical stroked "
                "path whose bounding box has zero width or height and cannot "
                "take an objectBoundingBox gradient stroke; use a solid HEX "
                "stroke (or gradient fill with solid/none stroke) instead"
            )


def _has_visible_fill(style: Mapping[str, str]) -> bool:
    return (
        style.get("fill", "none") != "none"
        and float(style.get("fill-opacity", "1")) > 0
    )


def _has_visible_stroke(style: Mapping[str, str]) -> bool:
    return (
        style.get("stroke", "none") != "none"
        and float(style.get("stroke-opacity", "1")) > 0
        and float(style.get("stroke-width", "1")) > 0
    )


def _is_unexpected_carrier_attr(name: str) -> bool:
    if name in {
        "d",
        "data-pptx-preview-sha256",
        "data-pptx-part",
        "data-pptx-shape-name",
        "visibility",
        "pointer-events",
        *_SEMANTIC_ATTRS,
        *_PRESENTATION_ATTRS,
        *MARKER_ATTRS,
    }:
        return False
    return not name.startswith(_ADJUSTMENT_PREFIX)


def _is_unexpected_group_attr(name: str, *, compact: bool) -> bool:
    allowed = {
        "id",
        "transform",
        "data-pptx-preview-sha256",
        "data-pptx-shape-name",
        "data-pptx-alt",
        *_SEMANTIC_ATTRS,
        *_EDITOR_ANNOTATION_ATTRS,
    }
    if compact:
        allowed.update(_PRESENTATION_ATTRS)
        allowed.update(_TEMPLATE_ATOM_ATTRS)
    if name in allowed:
        return False
    if name.startswith(_ADJUSTMENT_PREFIX):
        return False
    if name.startswith("data-pptx-runtime-") or name.startswith("aria-"):
        return False
    return name not in {"role", "tabindex"}


def _carrier_path(paths) -> str:
    return " ".join(path.d for path in paths).strip()


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _element_label(element: ET.Element) -> str:
    tag = _local_name(element.tag)
    element_id = element.get("id")
    if element_id:
        return f'<{tag} id="{element_id}">'
    return f"<{tag}>"
