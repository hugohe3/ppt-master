"""Shared helpers for native PowerPoint object conversion."""

from __future__ import annotations

import contextvars
import json
import math
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from xml.etree import ElementTree as ET

from ..drawingml.context import ConvertContext, IDENTITY_MATRIX
from ..drawingml.paths import (
    normalize_path_commands,
    parse_svg_path,
    parse_svg_points,
    svg_path_to_absolute,
)
from ..drawingml.styles import (
    effective_stroke_scale_from_matrix,
    extract_gradient_stop_paints,
)
from ..drawingml.utils import (
    EMU_PER_PX,
    ctx_h,
    ctx_w,
    ctx_x,
    ctx_y,
    font_px_to_hpt,
    matrix_multiply,
    parse_inline_style,
    parse_opacity,
    parse_project_geometry_length,
    parse_svg_color,
    parse_transform_operations,
    parse_transform_matrix,
    px_to_emu,
    quantize_ooxml_alpha,
    resolve_url_id,
    svg_hidden_reason,
    transform_point,
)
from .marker_attributes import (
    NativeMarkerAttributeError,
    native_metadata_payload_matches,
    native_replacement_kind,
)

TABLE_URI = "http://schemas.openxmlformats.org/drawingml/2006/table"
CHART_URI = "http://schemas.openxmlformats.org/drawingml/2006/chart"
CHARTEX_URI = "http://schemas.microsoft.com/office/drawing/2014/chartex"
CHART_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart"
CHARTEX_REL_TYPE = "http://schemas.microsoft.com/office/2014/relationships/chartEx"
CHART_COLOR_STYLE_REL_TYPE = "http://schemas.microsoft.com/office/2011/relationships/chartColorStyle"
CHART_STYLE_REL_TYPE = "http://schemas.microsoft.com/office/2011/relationships/chartStyle"
PACKAGE_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/package"
CHART_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
CHARTEX_CONTENT_TYPE = "application/vnd.ms-office.chartex+xml"
CHART_COLOR_STYLE_CONTENT_TYPE = "application/vnd.ms-office.chartcolorstyle+xml"
CHART_STYLE_CONTENT_TYPE = "application/vnd.ms-office.chartstyle+xml"

_NATIVE_KINDS = {"table", "chart", "formula"}
_POWERPOINT_COORD_MIN = -(2**31)
_POWERPOINT_COORD_MAX = 2**31 - 1
_POWERPOINT_LINE_WIDTH_MAX = 20116800
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_RGB_RE = re.compile(r"^rgba?\(([^)]+)\)$", re.IGNORECASE)
_CSS_NAMED_COLORS = {
    "aliceblue": "F0F8FF",
    "black": "000000",
    "blue": "0000FF",
    "brown": "A52A2A",
    "cyan": "00FFFF",
    "darkgray": "A9A9A9",
    "darkgrey": "A9A9A9",
    "gold": "FFD700",
    "gray": "808080",
    "green": "008000",
    "grey": "808080",
    "lightgray": "D3D3D3",
    "lightgrey": "D3D3D3",
    "magenta": "FF00FF",
    "navy": "000080",
    "orange": "FFA500",
    "purple": "800080",
    "red": "FF0000",
    "silver": "C0C0C0",
    "transparent": None,
    "white": "FFFFFF",
    "yellow": "FFFF00",
}


@dataclass(frozen=True)
class _FallbackShapeRecord:
    tag: str
    bounds: tuple[float, float, float, float]
    fill: str | None
    stroke: str | None
    labels: tuple[str, ...]
    fill_opacity: float | None = None
    stroke_radii: tuple[float, float] = (0.0, 0.0)
    stroke_width_px: float = 0.0
    stroke_width_emu: int = 0
    stroke_width_explicit: bool = False
    stroke_opacity: float | None = None
    fill_is_paint_server: bool = False
    stroke_is_paint_server: bool = False
    fill_colors: frozenset[str] = frozenset()
    stroke_colors: frozenset[str] = frozenset()
    fill_alpha_range: tuple[int, int] | None = None
    stroke_alpha_range: tuple[int, int] | None = None
    geometry_key: tuple[Any, ...] | None = None

    @property
    def painted_bounds(self) -> tuple[float, float, float, float]:
        """Include stroke coverage without changing the geometry used for layout."""
        x0, y0, x1, y1 = self.bounds
        rx, ry = self.stroke_radii
        return x0 - rx, y0 - ry, x1 + rx, y1 + ry


@dataclass(frozen=True)
class _FallbackTextRun:
    text: str
    fill: str | None
    bold: bool


@dataclass(frozen=True)
class _FallbackTextRecord:
    text: str
    x: float | None
    y: float | None
    fill: str | None
    bold: bool
    anchor: str
    labels: tuple[str, ...]
    runs: tuple[_FallbackTextRun, ...] = ()


def _local_tag(elem: ET.Element) -> str:
    tag = elem.tag
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _clean_hex(value: Any, default: str) -> str:
    return _hex_or_none(value) or _hex_or_none(default) or "000000"


def _hex_or_none(value: Any) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    named = _CSS_NAMED_COLORS.get(raw.lower())
    if named is not None or raw.lower() in _CSS_NAMED_COLORS:
        return named

    match = _HEX_RE.match(raw)
    if match:
        color = match.group(1).upper()
        if len(color) == 3:
            return "".join(channel * 2 for channel in color)
        return color

    match = _RGB_RE.match(raw)
    if not match:
        return None
    parts = [part.strip() for part in match.group(1).split(",")]
    if len(parts) not in {3, 4}:
        return None
    channels: list[int] = []
    for part in parts[:3]:
        try:
            if part.endswith("%"):
                value_float = float(part[:-1]) * 255.0 / 100.0
            else:
                value_float = float(part)
        except ValueError:
            return None
        if not math.isfinite(value_float):
            return None
        channels.append(max(0, min(255, int(round(value_float)))))
    return "".join(f"{channel:02X}" for channel in channels)


def _style_attr(elem: ET.Element, name: str) -> str | None:
    return parse_inline_style(elem.get("style")).get(name, elem.get(name))


def _fallback_opacity(elem: ET.Element, name: str, default: float) -> float:
    try:
        return parse_opacity(_style_attr(elem, name), default, allow_percentage=True)
    except ValueError:
        return default


def _paint_visible(elem: ET.Element, paint: str) -> bool:
    for name in ("opacity", f"{paint}-opacity"):
        raw = _style_attr(elem, name)
        if raw is None:
            continue
        try:
            if float(raw) <= 0:
                return False
        except ValueError:
            continue
    return True


def _normalized_fallback_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _visible_fallback_texts(elem: ET.Element, *, include_metadata: bool = False) -> list[str]:
    texts: list[str] = []
    for _text_node, segments, _labels in _iter_visible_fallback_text_nodes(
        elem, include_metadata=include_metadata
    ):
        text = _normalized_fallback_text("".join(seg.text for seg in segments))
        if text:
            texts.append(text)
    return texts


def _number(value: Any, field_name: str) -> float:
    if isinstance(value, bool):
        raise RuntimeError(f"Native PPTX object requires numeric {field_name}")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError(f"Native PPTX object requires numeric {field_name}") from exc
    if not math.isfinite(number):
        raise RuntimeError(f"Native PPTX object requires finite numeric {field_name}")
    return number


def _maybe_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _project_geometry_number(
    elem: ET.Element,
    attribute: str,
    default: float = 0.0,
) -> float:
    """Read one fallback geometry value through the project length contract."""
    raw = elem.get(attribute)
    if raw is None:
        return default
    try:
        return parse_project_geometry_length(raw, attribute)
    except ValueError as exc:
        tag = _local_tag(elem)
        elem_id = elem.get("id")
        label = f"<{tag} id={elem_id!r}>" if elem_id else f"<{tag}>"
        raise RuntimeError(
            f"Native PPTX fallback {label} {attribute}={raw!r}: {exc}"
        ) from exc


def _powerpoint_emu_value(
    emu: int,
    field_name: str,
    *,
    positive: bool = False,
) -> int:
    """Validate an already-resolved EMU value for a PowerPoint coordinate."""
    lower_bound = 1 if positive else _POWERPOINT_COORD_MIN
    if emu < lower_bound or emu > _POWERPOINT_COORD_MAX:
        qualifier = "positive " if positive else ""
        raise RuntimeError(
            f"Native PPTX object {field_name} must resolve to a {qualifier}"
            "32-bit PowerPoint coordinate"
        )
    return emu


def _powerpoint_emu(value: Any, field_name: str, *, positive: bool = False) -> int:
    """Convert SVG px to an EMU value that PowerPoint can represent."""
    number = _number(value, field_name)
    scaled = number * EMU_PER_PX
    if not math.isfinite(scaled):
        raise RuntimeError(f"Native PPTX object {field_name} exceeds PowerPoint coordinates")
    return _powerpoint_emu_value(round(scaled), field_name, positive=positive)


def _powerpoint_line_width_emu(value: Any, field_name: str) -> int:
    """Convert SVG px to a legal DrawingML ``ST_LineWidth`` value."""
    emu = _powerpoint_emu(value, field_name, positive=True)
    if emu > _POWERPOINT_LINE_WIDTH_MAX:
        raise RuntimeError(
            f"Native PPTX object {field_name} exceeds DrawingML line-width range"
        )
    return emu


def native_marker_transform(transform: str | None) -> tuple[float, float, float, float]:
    """Return a strict native-marker transform as ``dx, dy, sx, sy``."""
    raw = (transform or "").strip()
    if not raw:
        return 0.0, 0.0, 1.0, 1.0

    try:
        operations = parse_transform_operations(raw)
    except ValueError as exc:
        raise RuntimeError(
            "Native PPTX replacement markers support translate/scale transforms only"
        ) from exc
    if any(name not in {"translate", "scale"} for name, _args in operations):
        raise RuntimeError(
            "Native PPTX replacement markers support translate/scale transforms only"
        )

    a, b, c, d, e, f = parse_transform_matrix(raw)
    components = (a, b, c, d, e, f)
    if not all(math.isfinite(value) for value in components):
        raise RuntimeError("Native PPTX marker transform exceeds finite coordinates")
    if b != 0.0 or c != 0.0:
        raise RuntimeError(
            "Native PPTX replacement markers support translate/scale transforms only"
        )
    return e, f, a, d


def _native_marker_validation_context(
    elem: ET.Element,
    ancestors: Iterable[ET.Element] = (),
) -> ConvertContext:
    """Build the scalar context used by native export for one marker path."""
    ctx = ConvertContext()
    for current in (*ancestors, elem):
        dx, dy, sx, sy = native_marker_transform(current.get("transform"))
        ctx = ctx.child(
            dx=ctx.scale_x * dx,
            dy=ctx.scale_y * dy,
            sx=sx,
            sy=sy,
        )
    return ctx


def _bbox_union(
    first: tuple[float, float, float, float] | None,
    second: tuple[float, float, float, float] | None,
) -> tuple[float, float, float, float] | None:
    if first is None:
        return second
    if second is None:
        return first
    return (
        min(first[0], second[0]),
        min(first[1], second[1]),
        max(first[2], second[2]),
        max(first[3], second[3]),
    )


def _bbox_from_points(points: list[tuple[float, float]]) -> tuple[float, float, float, float] | None:
    if not points:
        return None
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return min(xs), min(ys), max(xs), max(ys)


def _apply_matrix_bbox(
    bbox: tuple[float, float, float, float],
    matrix: tuple[float, float, float, float, float, float],
) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = bbox
    points = [
        transform_point(matrix, x1, y1),
        transform_point(matrix, x2, y1),
        transform_point(matrix, x2, y2),
        transform_point(matrix, x1, y2),
    ]
    result = _bbox_from_points(points)
    if result is None:
        raise RuntimeError("Native PPTX object fallback bbox inference failed")
    return result


def _points_attr_bbox(
    value: str | None,
    *,
    min_points: int,
) -> tuple[float, float, float, float] | None:
    try:
        points = parse_svg_points(value or "", min_points=min_points)
    except ValueError as exc:
        raise RuntimeError(f"Invalid native fallback points: {exc}") from exc
    return _bbox_from_points(points)


def _path_bbox(value: str | None) -> tuple[float, float, float, float] | None:
    try:
        commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(value or "")))
    except ValueError as exc:
        raise RuntimeError(f"Invalid native fallback path d: {exc}") from exc
    if not commands:
        return None

    try:
        import pathops
    except ImportError:
        pathops = None
    if pathops is not None:
        po = pathops.Path()
        for command in commands:
            if command.cmd == "M":
                po.moveTo(command.args[0], command.args[1])
            elif command.cmd == "L":
                po.lineTo(command.args[0], command.args[1])
            elif command.cmd == "C":
                po.cubicTo(*command.args)
            elif command.cmd == "Z":
                po.close()
        bx0, by0, bx1, by1 = po.bounds
        if all(math.isfinite(v) for v in (bx0, by0, bx1, by1)) and (bx1 > bx0 or by1 > by0):
            return (float(bx0), float(by0), float(bx1), float(by1))

    points: list[tuple[float, float]] = []
    subpath_x = 0.0
    subpath_y = 0.0
    for command in commands:
        values = command.args
        if command.cmd == "M":
            subpath_x, subpath_y = values
            points.append((subpath_x, subpath_y))
        elif command.cmd == "L":
            points.append((values[0], values[1]))
        elif command.cmd == "C":
            points.extend(
                (values[index], values[index + 1])
                for index in range(0, 6, 2)
            )
        elif command.cmd == "Z":
            points.append((subpath_x, subpath_y))
    return _bbox_from_points(points)


def _element_local_bbox(elem: ET.Element) -> tuple[float, float, float, float] | None:
    tag = _local_tag(elem)
    if tag == "metadata":
        return None
    if tag in {"defs", "clipPath", "mask", "filter", "style"}:
        return None
    if elem.get("display") == "none" or elem.get("visibility") == "hidden":
        return None

    if tag in {"g", "svg", "a"}:
        bbox = None
        for child in elem:
            bbox = _bbox_union(bbox, _fallback_bbox(child))
        return bbox

    if tag in {"rect", "image", "use"}:
        x = _project_geometry_number(elem, "x")
        y = _project_geometry_number(elem, "y")
        width = _project_geometry_number(elem, "width")
        height = _project_geometry_number(elem, "height")
        if width <= 0 or height <= 0:
            return None
        return x, y, x + width, y + height

    if tag == "circle":
        cx = _project_geometry_number(elem, "cx")
        cy = _project_geometry_number(elem, "cy")
        r = _project_geometry_number(elem, "r")
        if r <= 0:
            return None
        return cx - r, cy - r, cx + r, cy + r

    if tag == "ellipse":
        cx = _project_geometry_number(elem, "cx")
        cy = _project_geometry_number(elem, "cy")
        rx = _project_geometry_number(elem, "rx")
        ry = _project_geometry_number(elem, "ry")
        if rx <= 0 or ry <= 0:
            return None
        return cx - rx, cy - ry, cx + rx, cy + ry

    if tag == "line":
        points = [
            (
                _project_geometry_number(elem, "x1"),
                _project_geometry_number(elem, "y1"),
            ),
            (
                _project_geometry_number(elem, "x2"),
                _project_geometry_number(elem, "y2"),
            ),
        ]
        return _bbox_from_points(points)

    if tag in {"polygon", "polyline"}:
        return _points_attr_bbox(
            elem.get("points"),
            min_points=3 if tag == "polygon" else 2,
        )

    if tag == "path":
        # This intentionally approximates path geometry from command endpoints.
        # Explicit metadata remains the precise path for complex arcs/curves.
        return _path_bbox(elem.get("d"))

    if tag == "text":
        x, y = _resolved_text_origin(elem)
        font_size = _maybe_number(elem.get("font-size")) or 16.0
        text = "".join(elem.itertext())
        width = max(len(text), 1) * font_size * 0.55
        height = font_size * 1.25
        return x, y - height * 0.8, x + width, y + height * 0.2

    return None


def _fallback_bbox(
    elem: ET.Element,
    matrix: tuple[float, float, float, float, float, float] = IDENTITY_MATRIX,
) -> tuple[float, float, float, float] | None:
    local_matrix = matrix
    transform = elem.get("transform")
    if transform:
        local_matrix = matrix_multiply(matrix, parse_transform_matrix(transform))

    tag = _local_tag(elem)
    if tag in {"g", "svg", "a"}:
        bbox = None
        for child in elem:
            bbox = _bbox_union(bbox, _fallback_bbox(child, local_matrix))
        return bbox

    local_bbox = _element_local_bbox(elem)
    if local_bbox is None:
        return None
    return _apply_matrix_bbox(local_bbox, local_matrix)


def _inferred_bounds(elem: ET.Element) -> tuple[float, float, float, float] | None:
    bbox = None
    for child in elem:
        bbox = _bbox_union(bbox, _fallback_bbox(child))
    return bbox


_GENERATED_SUBPART_SUFFIXES = frozenset({
    "chartarea",
    "categories",
    "grid",
    "value-axis",
    "axis",
    "legend",
    "bars",
    "lines",
    "secondary-lines",
    "areas",
    "points",
    "tiles",
})


def _fallback_element_labels(
    elem: ET.Element,
    *,
    strip_prefix: str = "",
    generated_wrapper: bool = False,
) -> tuple[str, ...]:
    labels: list[str] = []
    for attribute in ("id", "class", "data-name"):
        raw = elem.get(attribute)
        if raw:
            value = str(raw).strip().lower()
            if attribute == "id" and strip_prefix and generated_wrapper:
                prefix = strip_prefix + "-"
                if value.startswith(prefix):
                    suffix = value[len(prefix):]
                    if suffix in _GENERATED_SUBPART_SUFFIXES:
                        value = suffix
            labels.append(value)
    return tuple(labels)


def _canonical_closed_ring(
    points: list[tuple[int, int]],
) -> tuple[Any, ...] | None:
    ring = list(points)
    while len(ring) > 1 and ring[-1] == ring[0]:
        ring.pop()
    if len(ring) < 3:
        return None
    min_pt = min(ring)
    candidates: list[tuple[tuple[int, int], ...]] = []
    for idx, pt in enumerate(ring):
        if pt != min_pt:
            continue
        fwd = tuple(ring[idx:] + ring[:idx])
        rev = tuple(ring[idx::-1] + ring[:idx:-1])
        candidates.append(fwd)
        candidates.append(rev)
    return ("closed", min(candidates))


def _relative_emu_points(
    points: list[tuple[float, float]],
) -> tuple[tuple[int, int], list[tuple[int, int]]]:
    """Quantize shape origin and relative vertices identically to DrawingML export."""
    min_x = min(p[0] for p in points)
    min_y = min(p[1] for p in points)
    origin = (px_to_emu(min_x), px_to_emu(min_y))
    rel = [(px_to_emu(x - min_x), px_to_emu(y - min_y)) for x, y in points]
    return origin, rel


def _canonical_contour_geometry(
    elem: ET.Element,
    tag: str,
    matrix: tuple[float, float, float, float, float, float],
    *,
    closed_polyline: bool = False,
) -> tuple[Any, ...] | None:
    """Return a DrawingML-EMU geometry signature invariant to syntax and start vertex."""
    if tag in {"polygon", "polyline"}:
        try:
            raw_pts = parse_svg_points(elem.get("points") or "")
        except ValueError:
            return None
        if len(raw_pts) < (3 if tag == "polygon" else 2):
            return None
        float_pts = [transform_point(matrix, x, y) for x, y in raw_pts]
        origin, rel_pts = _relative_emu_points(float_pts)
        # DrawingML closes filled polylines with >=3 vertices just like SVG.
        if (
            tag == "polygon"
            or (tag == "polyline" and closed_polyline and len(rel_pts) >= 3)
            or (len(rel_pts) >= 4 and rel_pts[0] == rel_pts[-1])
        ):
            ring = _canonical_closed_ring(rel_pts)
            return (origin, ring) if ring is not None else None
        fwd = tuple(rel_pts)
        rev = tuple(reversed(rel_pts))
        return (origin, ("open", min(fwd, rev)))
    if tag == "path":
        raw_d = (elem.get("d") or "").strip()
        if not raw_d:
            return None
        try:
            commands = normalize_path_commands(
                svg_path_to_absolute(parse_svg_path(raw_d))
            )
        except ValueError:
            return None
        if not commands:
            return None
        all_float_pts: list[tuple[float, float]] = []
        transformed_cmds: list[tuple[str, list[tuple[float, float]]]] = []
        for cmd in commands:
            cmd_pts = [
                transform_point(matrix, cmd.args[idx], cmd.args[idx + 1])
                for idx in range(0, len(cmd.args), 2)
            ]
            all_float_pts.extend(cmd_pts)
            transformed_cmds.append((cmd.cmd, cmd_pts))
        if not all_float_pts:
            return None
        min_x = min(p[0] for p in all_float_pts)
        min_y = min(p[1] for p in all_float_pts)
        origin = (px_to_emu(min_x), px_to_emu(min_y))
        closed_path = commands[-1].cmd == "Z"
        segments = transformed_cmds[:-1] if closed_path else transformed_cmds
        if commands[0].cmd == "M" and all(cmd == "L" for cmd, _ in segments[1:]):
            rel_pts = [
                (px_to_emu(x - min_x), px_to_emu(y - min_y))
                for _, cmd_pts in segments
                for x, y in cmd_pts
            ]
            if closed_path or rel_pts[0] == rel_pts[-1]:
                ring = _canonical_closed_ring(rel_pts)
                if ring is not None:
                    return (origin, ring)
        canonical_cmds: list[tuple[Any, ...]] = []
        for cmd_name, cmd_pts in transformed_cmds:
            coords: list[int] = []
            for x, y in cmd_pts:
                coords.extend((px_to_emu(x - min_x), px_to_emu(y - min_y)))
            canonical_cmds.append((cmd_name, tuple(coords)))
        return (origin, ("path", tuple(canonical_cmds)))
    return None


def _collect_document_defs(root: ET.Element | None) -> dict[str, ET.Element]:
    if root is None:
        return {}
    defs: dict[str, ET.Element] = {}
    for node in root.iter():
        node_id = node.get("id")
        if node_id and _local_tag(node) in {"linearGradient", "radialGradient", "pattern"}:
            defs[node_id] = node
    return defs


def _resolve_paint_server_details(
    paint: str | None,
    outer_opacity: float,
    defs_by_id: dict[str, ET.Element] | None,
) -> tuple[bool, frozenset[str], tuple[int, int] | None]:
    """Resolve ``url(#...)`` visibility, stop RGB set, and OOXML alpha range."""
    ref_id = resolve_url_id(paint or "")
    if ref_id is None:
        return False, frozenset(), None
    if defs_by_id is None:
        alpha = quantize_ooxml_alpha(outer_opacity)
        return (alpha > 0), frozenset(), ((alpha, alpha) if alpha > 0 else None)
    definition = defs_by_id.get(ref_id)
    if definition is None:
        return False, frozenset(), None
    def_tag = _local_tag(definition)
    if def_tag in {"linearGradient", "radialGradient"}:
        stop_paints = extract_gradient_stop_paints(definition, outer_opacity)
        if not stop_paints:
            return False, frozenset(), None
        alphas = [alpha for _, alpha in stop_paints]
        if max(alphas) == 0:
            return False, frozenset(), None
        colors = frozenset(color for color, alpha in stop_paints if color and alpha > 0)
        return True, colors, (min(alphas), max(alphas))
    alpha = quantize_ooxml_alpha(outer_opacity)
    return (alpha > 0), frozenset(), ((alpha, alpha) if alpha > 0 else None)


def radar_layers_color_compatible(
    first_colors: frozenset[str],
    second_colors: frozenset[str],
) -> bool:
    """Require known overlapping RGB paint colors before merging complementary layers."""
    return bool(first_colors and second_colors and (first_colors & second_colors))


def radar_series_vertices(
    values: list[float],
    center: tuple[float, float],
    radius: float,
    limits: tuple[float, float],
) -> list[tuple[float, float]]:
    """Project a workbook series clockwise from the top spoke."""
    cx, cy = center
    low, high = limits
    vertices = []
    for index, value in enumerate(values):
        angle = math.tau * index / len(values)
        distance = radius * ((value - low) / (high - low))
        vertices.append((cx + distance * math.sin(angle), cy - distance * math.cos(angle)))
    return vertices


def radar_ring_alignment(
    ring: list[tuple[float, float]],
    vertices: list[tuple[float, float]],
    closing: tuple[float, float] | None = None,
) -> tuple[float, int, int]:
    """Return minimum coordinate drift, start index and winding for one closed contour."""
    best = math.inf, 0, 1
    for shift in range(len(ring)):
        for step in (1, -1):
            drift = 0.0
            for index, (x, y) in enumerate(vertices):
                ax, ay = ring[(shift + step * index) % len(ring)]
                drift = max(drift, abs(ax - x), abs(ay - y))
                if drift >= best[0]:
                    break
            if closing is not None:
                x, y = vertices[(-shift * step) % len(ring)]
                drift = max(drift, abs(closing[0] - x), abs(closing[1] - y))
            if drift < best[0]:
                best = drift, shift, step
    return best


def radar_contour_drift(
    geometry: tuple[Any, ...] | None,
    vertices: list[tuple[float, float]],
) -> float:
    """Match a quantized DrawingML contour to the projected workbook vertices."""
    if not geometry:
        return math.inf
    (ox, oy), (kind, points) = geometry
    # Canonical rings omit a repeated closing vertex. Both end spokes
    # may also represent genuine zero values at the chart center.
    while len(vertices) > len(points) and vertices[0] == vertices[-1]:
        vertices = vertices[:-1]
    if kind != "closed" or len(points) != len(vertices):
        return math.inf
    ring = [((ox + x) / EMU_PER_PX, (oy + y) / EMU_PER_PX) for x, y in points]
    return radar_ring_alignment(ring, vertices)[0]


def radar_color_mismatches(
    expected: str,
    fill_colors: frozenset[str],
    stroke_colors: frozenset[str],
) -> list[str]:
    """Check each visible paint independently against its series color."""
    return [
        f"fallback {channel} {'/'.join('#' + rgb for rgb in sorted(colors))} "
        f"differs from series color #{expected}"
        for channel, colors in (("fill", fill_colors), ("stroke", stroke_colors))
        if colors and expected not in colors
    ]


def _build_fallback_parent_map(
    elem: ET.Element,
    ancestors: tuple[ET.Element, ...],
) -> dict[int, ET.Element]:
    parent_by_id: dict[int, ET.Element] = {}
    for parent, child in zip(ancestors, ancestors[1:]):
        parent_by_id[id(child)] = parent
    if ancestors and ancestors[-1] is not elem:
        parent_by_id[id(elem)] = ancestors[-1]
    for parent in elem.iter():
        for child in parent:
            parent_by_id[id(child)] = parent
    return parent_by_id


def radar_contour_layer_signature(
    node: ET.Element,
    parent_by_id: dict[int, ET.Element],
) -> tuple[tuple[Any, ...] | None, frozenset[str], frozenset[str], bool, bool]:
    """Resolve one radar contour element's canonical EMU geometry and visible paint layers."""
    is_hidden = svg_hidden_reason(node, parent_by_id) is not None
    chain: list[ET.Element] = []
    cur: ET.Element | None = node
    while cur is not None:
        chain.append(cur)
        cur = parent_by_id.get(id(cur))
    chain.reverse()
    doc_root = chain[0] if chain and _local_tag(chain[0]) == "svg" else None
    defs_by_id = _collect_document_defs(doc_root) if doc_root is not None else None
    fill: str | None = "000000"
    stroke: str | None = None
    stroke_width = 1.0
    fill_opacity = 1.0
    stroke_opacity = 1.0
    opacity_multiplier = 1.0
    matrix = IDENTITY_MATRIX
    for item in chain:
        transform = item.get("transform")
        if transform:
            matrix = matrix_multiply(matrix, parse_transform_matrix(transform))
        own_fill = _style_attr(item, "fill")
        if own_fill is not None:
            fill = own_fill
        own_stroke = _style_attr(item, "stroke")
        if own_stroke is not None:
            stroke = own_stroke
        raw_w = _style_attr(item, "stroke-width")
        if raw_w is not None:
            try:
                stroke_width = parse_project_geometry_length(raw_w, "stroke-width")
            except ValueError:
                pass
        opacity_multiplier *= _fallback_opacity(item, "opacity", 1.0)
        fill_opacity = _fallback_opacity(item, "fill-opacity", fill_opacity)
        stroke_opacity = _fallback_opacity(item, "stroke-opacity", stroke_opacity)
    tag = _local_tag(node)
    authored_fill = bool(fill and fill.strip().lower() not in {"none", "transparent"})
    if is_hidden:
        geom_key = _canonical_contour_geometry(
            node, tag, matrix, closed_polyline=authored_fill
        )
        return geom_key, frozenset(), frozenset(), False, False
    fill_color, paint_alpha = parse_svg_color(fill or "")
    eff_fill_alpha = opacity_multiplier * fill_opacity * paint_alpha
    if tag == "line" or quantize_ooxml_alpha(eff_fill_alpha) == 0:
        fill_color = None
    has_ps_fill, ps_fill_colors, _ = (
        (False, frozenset(), None)
        if tag == "line"
        else _resolve_paint_server_details(fill, opacity_multiplier * fill_opacity, defs_by_id)
    )
    has_fill = fill_color is not None or has_ps_fill
    fill_colors = frozenset({fill_color}) if fill_color is not None else ps_fill_colors
    stroke_color, stroke_paint_alpha = parse_svg_color(stroke or "")
    eff_stroke_alpha = opacity_multiplier * stroke_opacity * stroke_paint_alpha
    has_ps_stroke, ps_stroke_colors, _ = _resolve_paint_server_details(
        stroke, opacity_multiplier * stroke_opacity, defs_by_id
    )
    vector_effect = _style_attr(node, "vector-effect")
    try:
        stroke_scale = effective_stroke_scale_from_matrix(matrix, vector_effect)
    except ValueError:
        stroke_scale = effective_stroke_scale_from_matrix(matrix)
    eff_stroke_emu = px_to_emu(stroke_width * stroke_scale) if stroke_width > 0 else 0
    if stroke_width <= 0 or eff_stroke_emu <= 0 or (
        not has_ps_stroke and quantize_ooxml_alpha(eff_stroke_alpha) == 0
    ):
        stroke_color = None
        has_ps_stroke = False
        ps_stroke_colors = frozenset()
    has_stroke = stroke_color is not None or has_ps_stroke
    stroke_colors = frozenset({stroke_color}) if stroke_color is not None else ps_stroke_colors
    geom_key = _canonical_contour_geometry(
        node, tag, matrix, closed_polyline=(has_fill or authored_fill)
    )
    return geom_key, fill_colors, stroke_colors, has_fill, has_stroke


def _parse_inherited_opacity(raw: str | None, default: float = 1.0) -> float:
    if raw is None:
        return default
    try:
        return parse_opacity(raw, default, allow_percentage=True)
    except ValueError:
        return default


_UNSET: Any = object()


def _chart_annotations_group_id(elem: ET.Element) -> str:
    """Return the lower-cased ``<chart-id>-annotations`` group id for a chart marker."""
    root_id = (elem.get("id") or "").strip().lower()
    if not root_id:
        return ""
    try:
        kind = native_replacement_kind(elem)
    except NativeMarkerAttributeError:
        return ""
    return f"{root_id}-annotations" if kind == "chart" else ""


def _fallback_shape_records(
    elem: ET.Element,
    matrix: tuple[float, float, float, float, float, float] | None = None,
    inherited_fill: str | None = _UNSET,
    inherited_stroke: str | None = _UNSET,
    inherited_labels: tuple[str, ...] = (),
    *,
    inherited_stroke_width: float = _UNSET,
    inherited_stroke_width_explicit: bool = _UNSET,
    inherited_fill_opacity: float = _UNSET,
    inherited_stroke_opacity: float = _UNSET,
    opacity_multiplier: float = _UNSET,
    include_invisible: bool = False,
    _is_root: bool = True,
    _root_id: str = "",
    _skip_annotations_id: str = "",
    _generated_wrapper: bool = False,
    _parent_by_id: dict[int, ET.Element] | None = None,
    _defs_by_id: dict[str, ET.Element] | None = None,
) -> list[_FallbackShapeRecord]:
    """Collect visible painted fallback geometry with resolved bounds and ancestry."""
    if matrix is None:
        matrix = _FALLBACK_ANCESTOR_MATRIX.get()
    if _is_root:
        outer = _FALLBACK_TEXT_INHERITANCE.get()
        if inherited_fill is _UNSET:
            inherited_fill = outer.get("fill", "000000")
        if inherited_stroke is _UNSET:
            inherited_stroke = outer.get("stroke")
        if inherited_fill_opacity is _UNSET:
            inherited_fill_opacity = _parse_inherited_opacity(
                outer.get("fill-opacity"), 1.0
            )
        if inherited_stroke_opacity is _UNSET:
            inherited_stroke_opacity = _parse_inherited_opacity(
                outer.get("stroke-opacity"), 1.0
            )
        if inherited_stroke_width is _UNSET:
            outer_width = outer.get("stroke-width")
            if outer_width is not None:
                try:
                    inherited_stroke_width = parse_project_geometry_length(
                        outer_width, "stroke-width"
                    )
                    if inherited_stroke_width_explicit is _UNSET:
                        inherited_stroke_width_explicit = True
                except ValueError:
                    inherited_stroke_width = 1.0
            else:
                inherited_stroke_width = 1.0
        if inherited_stroke_width_explicit is _UNSET:
            inherited_stroke_width_explicit = False
        if opacity_multiplier is _UNSET:
            opacity_multiplier = _FALLBACK_ANCESTOR_OPACITY.get()
        _root_id = (elem.get("id") or "").strip().lower()
        _skip_annotations_id = _chart_annotations_group_id(elem)
        _generated_wrapper = bool(_root_id) and any(
            (child.get("id") or "").strip().lower() == f"{_root_id}-chartarea"
            for child in elem
        )
        ancestors, _defs_by_id = _FALLBACK_DOCUMENT.get()
        _parent_by_id = _build_fallback_parent_map(elem, ancestors)
    tag = _local_tag(elem)
    if tag == "metadata" or tag in {"defs", "clipPath", "mask", "filter", "style"}:
        return []
    if (
        not _is_root
        and tag == "g"
        and _skip_annotations_id
        and (elem.get("id") or "").strip().lower() == _skip_annotations_id
    ):
        return []
    hidden_reason = svg_hidden_reason(elem, _parent_by_id or {})
    is_hidden = hidden_reason is not None
    if hidden_reason == "display:none" and not include_invisible:
        return []

    local_matrix = matrix
    transform = elem.get("transform")
    if transform:
        local_matrix = matrix_multiply(matrix, parse_transform_matrix(transform))

    own_fill = _style_attr(elem, "fill")
    own_stroke = _style_attr(elem, "stroke")
    fill = own_fill if own_fill is not None else inherited_fill
    stroke = own_stroke if own_stroke is not None else inherited_stroke
    stroke_width = inherited_stroke_width
    stroke_width_explicit = inherited_stroke_width_explicit
    opacity_multiplier *= _fallback_opacity(elem, "opacity", 1.0)
    if not opacity_multiplier and not include_invisible:
        return []
    fill_opacity = _fallback_opacity(elem, "fill-opacity", inherited_fill_opacity)
    stroke_opacity = _fallback_opacity(elem, "stroke-opacity", inherited_stroke_opacity)
    raw_width = _style_attr(elem, "stroke-width")
    if raw_width is not None:
        try:
            stroke_width = parse_project_geometry_length(raw_width, "stroke-width")
            stroke_width_explicit = True
        except ValueError:
            # Unit validation belongs to the SVG checker.
            pass
    labels = inherited_labels if _is_root else (
        inherited_labels
        + _fallback_element_labels(
            elem,
            strip_prefix=_root_id,
            generated_wrapper=_generated_wrapper,
        )
    )

    records: list[_FallbackShapeRecord] = []
    if tag in {
        "circle", "ellipse", "line", "path", "polygon", "polyline", "rect",
    }:
        fill_color, paint_alpha = parse_svg_color(fill or "")
        effective_alpha = 0.0 if is_hidden else opacity_multiplier * fill_opacity * paint_alpha
        fill_ps_alpha = 0.0 if is_hidden else opacity_multiplier * fill_opacity
        if tag == "line" or quantize_ooxml_alpha(effective_alpha) == 0:
            fill_color = None
        if tag == "line" or is_hidden:
            fill_is_paint_server, ps_fill_colors, ps_fill_alpha_range = False, frozenset(), None
        else:
            fill_is_paint_server, ps_fill_colors, ps_fill_alpha_range = (
                _resolve_paint_server_details(fill, fill_ps_alpha, _defs_by_id)
            )
        stroke_color, stroke_paint_alpha = parse_svg_color(stroke or "")
        effective_stroke_alpha = (
            0.0 if is_hidden else opacity_multiplier * stroke_opacity * stroke_paint_alpha
        )
        stroke_ps_alpha = 0.0 if is_hidden else opacity_multiplier * stroke_opacity
        if is_hidden:
            stroke_is_paint_server, ps_stroke_colors, ps_stroke_alpha_range = (
                False, frozenset(), None
            )
        else:
            stroke_is_paint_server, ps_stroke_colors, ps_stroke_alpha_range = (
                _resolve_paint_server_details(stroke, stroke_ps_alpha, _defs_by_id)
            )
        vector_effect = _style_attr(elem, "vector-effect")
        try:
            stroke_scale = effective_stroke_scale_from_matrix(local_matrix, vector_effect)
        except ValueError:
            stroke_scale = effective_stroke_scale_from_matrix(local_matrix)
        effective_stroke_px = stroke_width * stroke_scale if stroke_width > 0 else 0.0
        effective_stroke_emu = px_to_emu(effective_stroke_px) if effective_stroke_px > 0 else 0
        if (
            stroke_width <= 0
            or effective_stroke_emu <= 0
            or (not stroke_is_paint_server and quantize_ooxml_alpha(effective_stroke_alpha) == 0)
        ):
            stroke_color = None
            stroke_is_paint_server = False
            ps_stroke_colors = frozenset()
            ps_stroke_alpha_range = None
            effective_stroke_px = 0.0
            effective_stroke_emu = 0
        has_visible_fill = fill_color is not None or fill_is_paint_server
        has_visible_stroke = stroke_color is not None or stroke_is_paint_server
        fill_colors = frozenset({fill_color}) if fill_color is not None else ps_fill_colors
        stroke_colors = frozenset({stroke_color}) if stroke_color is not None else ps_stroke_colors
        fill_alpha_range = (
            (quantize_ooxml_alpha(effective_alpha), quantize_ooxml_alpha(effective_alpha))
            if fill_color is not None
            else ps_fill_alpha_range
        )
        stroke_alpha_range = (
            (quantize_ooxml_alpha(effective_stroke_alpha), quantize_ooxml_alpha(effective_stroke_alpha))
            if stroke_color is not None
            else ps_stroke_alpha_range
        )
        if (
            has_visible_fill
            or has_visible_stroke
            or (include_invisible and tag in {"path", "polygon", "polyline"})
        ):
            local_bbox = _element_local_bbox(elem)
            if local_bbox is None and include_invisible and tag in {"path", "polygon", "polyline"}:
                local_bbox = (
                    _points_attr_bbox(elem.get("points"), min_points=3 if tag == "polygon" else 2)
                    if tag in {"polygon", "polyline"}
                    else _path_bbox(elem.get("d"))
                )
            if local_bbox is not None:
                a, b, c, d, _, _ = local_matrix
                radius = stroke_width / 2 if has_visible_stroke else 0.0
                authored_fill = bool(fill and fill.strip().lower() not in {"none", "transparent"})
                records.append(
                    _FallbackShapeRecord(
                        tag=tag,
                        bounds=_apply_matrix_bbox(local_bbox, local_matrix),
                        fill=fill_color,
                        stroke=stroke_color,
                        labels=labels,
                        fill_opacity=(
                            effective_alpha
                            if fill_color is not None
                            else (
                                (ps_fill_alpha_range[0] / 100000.0)
                                if ps_fill_alpha_range is not None
                                else None
                            )
                        ),
                        stroke_radii=(radius * math.hypot(a, c), radius * math.hypot(b, d)),
                        stroke_width_px=effective_stroke_px,
                        stroke_width_emu=effective_stroke_emu,
                        stroke_width_explicit=stroke_width_explicit,
                        stroke_opacity=(
                            effective_stroke_alpha
                            if stroke_color is not None
                            else (
                                (ps_stroke_alpha_range[0] / 100000.0)
                                if ps_stroke_alpha_range is not None
                                else None
                            )
                        ),
                        fill_is_paint_server=fill_is_paint_server,
                        stroke_is_paint_server=stroke_is_paint_server,
                        fill_colors=fill_colors,
                        stroke_colors=stroke_colors,
                        fill_alpha_range=fill_alpha_range,
                        stroke_alpha_range=stroke_alpha_range,
                        geometry_key=_canonical_contour_geometry(
                            elem, tag, local_matrix,
                            closed_polyline=(has_visible_fill or authored_fill),
                        ),
                    )
                )

    for child in elem:
        records.extend(
            _fallback_shape_records(
                child,
                local_matrix,
                fill,
                stroke,
                labels,
                inherited_stroke_width=stroke_width,
                inherited_stroke_width_explicit=stroke_width_explicit,
                inherited_fill_opacity=fill_opacity,
                inherited_stroke_opacity=stroke_opacity,
                opacity_multiplier=opacity_multiplier,
                include_invisible=include_invisible,
                _is_root=False,
                _root_id=_root_id,
                _skip_annotations_id=_skip_annotations_id,
                _generated_wrapper=_generated_wrapper,
                _parent_by_id=_parent_by_id,
                _defs_by_id=_defs_by_id,
            )
        )
    return records


_INHERITED_TEXT_ATTRS = ("fill", "font-weight", "text-anchor")
_INHERITED_FALLBACK_ATTRS = (
    "fill",
    "font-weight",
    "text-anchor",
    "stroke",
    "stroke-width",
    "fill-opacity",
    "stroke-opacity",
)
# Inherited presentation attributes a marker receives from outside its own
# subtree (root <svg> and ancestor groups); fallback record walks start from them.
_FALLBACK_TEXT_INHERITANCE: contextvars.ContextVar[dict[str, str]] = (
    contextvars.ContextVar("_FALLBACK_TEXT_INHERITANCE", default={})
)
_FALLBACK_ANCESTOR_MATRIX: contextvars.ContextVar[
    tuple[float, float, float, float, float, float]
] = contextvars.ContextVar("_FALLBACK_ANCESTOR_MATRIX", default=IDENTITY_MATRIX)
_FALLBACK_ANCESTOR_OPACITY: contextvars.ContextVar[float] = (
    contextvars.ContextVar("_FALLBACK_ANCESTOR_OPACITY", default=1.0)
)
_FALLBACK_DOCUMENT: contextvars.ContextVar[
    tuple[tuple[ET.Element, ...], dict[str, ET.Element] | None]
] = contextvars.ContextVar("_FALLBACK_DOCUMENT", default=((), None))


def inherited_text_attrs(chain: Iterable[ET.Element]) -> dict[str, str]:
    """Resolve inherited fallback attributes along an outermost-first element chain."""
    values: dict[str, str] = {}
    for element in chain:
        for name in _INHERITED_FALLBACK_ATTRS:
            value = _style_attr(element, name)
            if value is not None:
                values[name] = value
    return values


def inherited_opacity(chain: Iterable[ET.Element]) -> float:
    """Compose ancestor group opacities along an outermost-first element chain."""
    multiplier = 1.0
    for element in chain:
        multiplier *= _fallback_opacity(element, "opacity", 1.0)
    return multiplier


def inherited_transform_matrix(
    chain: Iterable[ET.Element],
) -> tuple[float, float, float, float, float, float]:
    """Compose ancestor transforms along an outermost-first element chain."""
    matrix = IDENTITY_MATRIX
    for element in chain:
        transform = element.get("transform")
        if transform:
            matrix = matrix_multiply(matrix, parse_transform_matrix(transform))
    return matrix


@contextmanager
def fallback_text_inheritance(
    values: dict[str, str],
    *,
    ancestor_matrix: tuple[float, float, float, float, float, float] = IDENTITY_MATRIX,
    ancestor_opacity: float = 1.0,
    ancestor_chain: tuple[ET.Element, ...] = (),
    definitions: dict[str, ET.Element] | None = None,
) -> Iterator[None]:
    """Let fallback text/shape records start from inherited attributes and transforms."""
    if definitions is None and ancestor_chain and _local_tag(ancestor_chain[0]) == "svg":
        definitions = _collect_document_defs(ancestor_chain[0])
    token = _FALLBACK_TEXT_INHERITANCE.set(
        {name: value for name, value in values.items() if name in _INHERITED_FALLBACK_ATTRS}
    )
    matrix_token = _FALLBACK_ANCESTOR_MATRIX.set(ancestor_matrix)
    opacity_token = _FALLBACK_ANCESTOR_OPACITY.set(ancestor_opacity)
    document_token = _FALLBACK_DOCUMENT.set((ancestor_chain, definitions))
    try:
        yield
    finally:
        _FALLBACK_DOCUMENT.reset(document_token)
        _FALLBACK_ANCESTOR_OPACITY.reset(opacity_token)
        _FALLBACK_ANCESTOR_MATRIX.reset(matrix_token)
        _FALLBACK_TEXT_INHERITANCE.reset(token)


def _fallback_text_bold(weight: str | None) -> bool:
    raw_weight = str(weight or "").strip().lower()
    numeric_weight = _maybe_number(raw_weight)
    return raw_weight in {"bold", "bolder"} or (
        numeric_weight is not None and numeric_weight >= 600
    )


@dataclass(frozen=True)
class _VisibleTextSegment:
    text: str
    fill: str | None
    explicit_fill: str | None
    fill_visible: bool
    weight: str | None
    attr_value: str | None

    @property
    def character_count(self) -> int:
        return len("".join(self.text.split()))


def _text_paint_visibility(
    fill: str | None,
    fill_opacity: float,
    stroke: str | None,
    stroke_opacity: float,
    stroke_width: float,
    opacity_multiplier: float,
    defs_by_id: dict[str, ET.Element] | None,
) -> tuple[bool, bool]:
    """Return ``(any_ink_visible, solid_fill_visible)`` for a text segment."""
    if quantize_ooxml_alpha(opacity_multiplier) == 0:
        return False, False
    effective_fill = fill if fill is not None else "000000"
    fill_color, fill_paint_alpha = parse_svg_color(effective_fill)
    solid_fill_visible = (
        fill_color is not None
        and quantize_ooxml_alpha(opacity_multiplier * fill_opacity * fill_paint_alpha) > 0
    )
    if solid_fill_visible:
        return True, True
    has_ps_fill, _, _ = _resolve_paint_server_details(
        effective_fill, opacity_multiplier * fill_opacity, defs_by_id
    )
    if has_ps_fill:
        return True, False
    if stroke_width > 0 and stroke:
        stroke_color, stroke_paint_alpha = parse_svg_color(stroke)
        if (
            stroke_color is not None
            and quantize_ooxml_alpha(opacity_multiplier * stroke_opacity * stroke_paint_alpha) > 0
        ):
            return True, False
        has_ps_stroke, _, _ = _resolve_paint_server_details(
            stroke, opacity_multiplier * stroke_opacity, defs_by_id
        )
        if has_ps_stroke:
            return True, False
    return False, False


def _collect_visible_text_segments(
    text_elem: ET.Element,
    parent_by_id: dict[int, ET.Element],
    defs_by_id: dict[str, ET.Element] | None,
    *,
    fill: str | None,
    explicit_fill: str | None,
    fill_opacity: float,
    stroke: str | None,
    stroke_opacity: float,
    stroke_width: float,
    opacity_multiplier: float,
    weight: str | None,
    attr_name: str | None = None,
    attr_value: str | None = None,
) -> list[_VisibleTextSegment]:
    """Collect painted text segments inside one ``<text>`` subtree."""
    segments: list[_VisibleTextSegment] = []
    pending_join_space = False

    def visit(
        node: ET.Element,
        cur_fill: str | None,
        cur_explicit_fill: str | None,
        cur_fill_op: float,
        cur_stroke: str | None,
        cur_stroke_op: float,
        cur_stroke_w: float,
        cur_op: float,
        cur_weight: str | None,
        cur_attr: str | None,
        is_root: bool,
    ) -> None:
        nonlocal pending_join_space
        if not is_root:
            tag = _local_tag(node)
            if tag in {"defs", "clipPath", "mask", "filter", "style", "metadata"}:
                return
            hidden = svg_hidden_reason(node, parent_by_id)
            if hidden == "display:none":
                return
            own_fill = _style_attr(node, "fill")
            if own_fill is not None:
                cur_fill = own_fill
                cur_explicit_fill = own_fill
            own_stroke = _style_attr(node, "stroke")
            if own_stroke is not None:
                cur_stroke = own_stroke
            raw_w = _style_attr(node, "stroke-width")
            if raw_w is not None:
                try:
                    cur_stroke_w = parse_project_geometry_length(raw_w, "stroke-width")
                except ValueError:
                    pass
            cur_op *= _fallback_opacity(node, "opacity", 1.0)
            cur_fill_op = _fallback_opacity(node, "fill-opacity", cur_fill_op)
            cur_stroke_op = _fallback_opacity(node, "stroke-opacity", cur_stroke_op)
            own_weight = _style_attr(node, "font-weight")
            if own_weight is not None:
                cur_weight = own_weight
            if attr_name is not None:
                own_attr = _style_attr(node, attr_name)
                if own_attr is not None:
                    cur_attr = own_attr
        else:
            hidden = svg_hidden_reason(node, parent_by_id)
            if hidden == "display:none":
                return

        if hidden is None:
            any_visible, solid_fill_visible = _text_paint_visibility(
                cur_fill,
                cur_fill_op,
                cur_stroke,
                cur_stroke_op,
                cur_stroke_w,
                cur_op,
                defs_by_id,
            )
        else:
            any_visible, solid_fill_visible = False, False

        # A wrapped line may start with nested spans, a link or hidden ink.
        # Only the first painted run consumes the separator, within this line.
        from svg_finalize.flatten_tspan import parse_paragraph_join_space_count

        join_count = parse_paragraph_join_space_count(
            node.get("data-paragraph-join-space")
        )
        starts_join = not pending_join_space and bool(join_count)
        if starts_join:
            pending_join_space = True

        def emit(chunk: str | None) -> None:
            nonlocal pending_join_space
            if chunk and any_visible:
                if (
                    pending_join_space
                    and segments
                    and not segments[-1].text[-1:].isspace()
                    and not chunk[:1].isspace()
                ):
                    segments.append(
                        _VisibleTextSegment(
                            text=" ",
                            fill=cur_fill,
                            explicit_fill=cur_explicit_fill,
                            fill_visible=solid_fill_visible,
                            weight=cur_weight,
                            attr_value=cur_attr,
                        )
                    )
                pending_join_space = False
                segments.append(
                    _VisibleTextSegment(
                        text=chunk,
                        fill=cur_fill,
                        explicit_fill=cur_explicit_fill,
                        fill_visible=solid_fill_visible,
                        weight=cur_weight,
                        attr_value=cur_attr,
                    )
                )

        emit(node.text)
        for child in node:
            visit(
                child,
                cur_fill,
                cur_explicit_fill,
                cur_fill_op,
                cur_stroke,
                cur_stroke_op,
                cur_stroke_w,
                cur_op,
                cur_weight,
                cur_attr,
                False,
            )
            emit(child.tail)
        if starts_join:
            pending_join_space = False

    visit(
        text_elem,
        fill,
        explicit_fill,
        fill_opacity,
        stroke,
        stroke_opacity,
        stroke_width,
        opacity_multiplier,
        weight,
        attr_value,
        True,
    )
    return segments


def _iter_visible_fallback_text_nodes(
    elem: ET.Element,
    *,
    inherited_fill: str | None = _UNSET,
    inherited_explicit_fill: str | None = _UNSET,
    inherited_weight: str | None = _UNSET,
    attr_name: str | None = None,
    inherited_attr: str | None = None,
    include_metadata: bool = False,
) -> list[tuple[ET.Element, list[_VisibleTextSegment], tuple[str, ...]]]:
    """Walk an element tree once with unified SVG text visibility and paint rules."""
    outer = _FALLBACK_TEXT_INHERITANCE.get()
    if inherited_fill is _UNSET:
        inherited_fill = outer.get("fill", "000000")
    if inherited_explicit_fill is _UNSET:
        inherited_explicit_fill = outer.get("fill")
    if inherited_weight is _UNSET:
        inherited_weight = outer.get("font-weight")
    outer_fill_op = _parse_inherited_opacity(outer.get("fill-opacity"), 1.0)
    outer_stroke_op = _parse_inherited_opacity(outer.get("stroke-opacity"), 1.0)
    outer_stroke = outer.get("stroke")
    outer_stroke_w = 1.0
    if outer.get("stroke-width") is not None:
        try:
            outer_stroke_w = parse_project_geometry_length(
                outer["stroke-width"], "stroke-width"
            )
        except ValueError:
            outer_stroke_w = 1.0
    outer_op = _FALLBACK_ANCESTOR_OPACITY.get()
    ancestors, defs_by_id = _FALLBACK_DOCUMENT.get()
    parent_by_id = _build_fallback_parent_map(elem, ancestors)
    results: list[tuple[ET.Element, list[_VisibleTextSegment], tuple[str, ...]]] = []

    def walk(
        node: ET.Element,
        cur_fill: str | None,
        cur_explicit_fill: str | None,
        cur_fill_op: float,
        cur_stroke: str | None,
        cur_stroke_op: float,
        cur_stroke_w: float,
        cur_op: float,
        cur_weight: str | None,
        cur_attr: str | None,
        labels: tuple[str, ...],
        is_root: bool,
    ) -> None:
        tag = _local_tag(node)
        if tag in {"defs", "clipPath", "mask", "filter", "style"}:
            return
        if tag == "metadata" and not include_metadata:
            return
        if svg_hidden_reason(node, parent_by_id) == "display:none":
            return

        own_fill = _style_attr(node, "fill")
        if own_fill is not None:
            cur_fill = own_fill
            cur_explicit_fill = own_fill
        own_stroke = _style_attr(node, "stroke")
        if own_stroke is not None:
            cur_stroke = own_stroke
        raw_w = _style_attr(node, "stroke-width")
        if raw_w is not None:
            try:
                cur_stroke_w = parse_project_geometry_length(raw_w, "stroke-width")
            except ValueError:
                pass
        cur_op *= _fallback_opacity(node, "opacity", 1.0)
        if quantize_ooxml_alpha(cur_op) == 0:
            return
        cur_fill_op = _fallback_opacity(node, "fill-opacity", cur_fill_op)
        cur_stroke_op = _fallback_opacity(node, "stroke-opacity", cur_stroke_op)
        own_weight = _style_attr(node, "font-weight")
        if own_weight is not None:
            cur_weight = own_weight
        if attr_name is not None:
            own_attr = _style_attr(node, attr_name)
            if own_attr is not None:
                cur_attr = own_attr
        next_labels = labels if is_root else (labels + _fallback_element_labels(node))

        if tag == "text":
            segments = _collect_visible_text_segments(
                node,
                parent_by_id,
                defs_by_id,
                fill=cur_fill,
                explicit_fill=cur_explicit_fill,
                fill_opacity=cur_fill_op,
                stroke=cur_stroke,
                stroke_opacity=cur_stroke_op,
                stroke_width=cur_stroke_w,
                opacity_multiplier=cur_op,
                weight=cur_weight,
                attr_name=attr_name,
                attr_value=cur_attr,
            )
            if any(seg.text.strip() for seg in segments):
                results.append((node, segments, next_labels))
            return

        for child in node:
            walk(
                child,
                cur_fill,
                cur_explicit_fill,
                cur_fill_op,
                cur_stroke,
                cur_stroke_op,
                cur_stroke_w,
                cur_op,
                cur_weight,
                cur_attr,
                next_labels,
                False,
            )

    walk(
        elem,
        inherited_fill,
        inherited_explicit_fill,
        outer_fill_op,
        outer_stroke,
        outer_stroke_op,
        outer_stroke_w,
        outer_op,
        inherited_weight,
        inherited_attr,
        (),
        True,
    )
    return results


def _fallback_visible_text_attr_values(
    elem: ET.Element,
    attr: str,
    inherited_value: str | None = None,
) -> list[str]:
    """Collect inherited attribute values only from visibly painted text runs."""
    values: list[str] = []
    for _node, segments, _labels in _iter_visible_fallback_text_nodes(
        elem, attr_name=attr, inherited_attr=inherited_value
    ):
        for seg in segments:
            if seg.text.strip() and seg.attr_value:
                values.append(str(seg.attr_value).strip())
    return values


def _dominant_text_style(
    segments: list[_VisibleTextSegment],
    fill: str | None,
    weight: str | None,
    *,
    runs: list[_FallbackTextRun] | None = None,
) -> tuple[str | None, str | None]:
    """Return the fill and weight carried by most visible characters."""
    counts: dict[tuple[str | None, str | None], int] = {}
    for seg in segments:
        key = (seg.fill, seg.weight)
        counts[key] = counts.get(key, 0) + seg.character_count
        if seg.text and runs is not None:
            runs.append(
                _FallbackTextRun(
                    seg.text,
                    _hex_or_none(seg.fill),
                    _fallback_text_bold(seg.weight),
                )
            )
    return max(counts, key=counts.get) if any(counts.values()) else (fill, weight)


def _resolved_text_origin(
    elem: ET.Element,
    parent_by_id: dict[int, ET.Element] | None = None,
) -> tuple[float, float]:
    """Resolve the first visible run in the same order as flatten_tspan."""
    x = _project_geometry_number(elem, "x")
    y = _project_geometry_number(elem, "y")
    if (elem.text or "").strip():
        return x, y
    parents = parent_by_id or {}
    for child in elem:
        if (
            _local_tag(child) in {"tspan", "a"}
            and svg_hidden_reason(child, parents) is None
        ):
            # Each absolute coordinate replaces its parent independently,
            # then the run advances by dx/dy before painting any character.
            x = _project_geometry_number(child, "x", x) + _project_geometry_number(child, "dx")
            y = _project_geometry_number(child, "y", y) + _project_geometry_number(child, "dy")
            if "".join(child.itertext()).strip():
                break
        if (child.tail or "").strip():
            break
    return x, y


def _fallback_text_records(
    elem: ET.Element,
    matrix: tuple[float, float, float, float, float, float] | None = None,
    inherited_fill: str | None = _UNSET,
    inherited_weight: str | None = _UNSET,
    inherited_anchor: str | None = _UNSET,
    inherited_labels: tuple[str, ...] = (),
    *,
    marker_local: bool = False,
    _is_root: bool = True,
    _skip_annotations_id: str = "",
    _parent_by_id: dict[int, ET.Element] | None = None,
    _defs_by_id: dict[str, ET.Element] | None = None,
    _fill_opacity: float = _UNSET,
    _stroke: str | None = _UNSET,
    _stroke_opacity: float = _UNSET,
    _stroke_width: float = _UNSET,
    _opacity_multiplier: float = _UNSET,
) -> list[_FallbackTextRecord]:
    """Collect visibly painted text in slide space or marker-local coordinates."""
    if matrix is None:
        matrix = _FALLBACK_ANCESTOR_MATRIX.get()
    outer = _FALLBACK_TEXT_INHERITANCE.get()
    if inherited_fill is _UNSET:
        inherited_fill = outer.get("fill", "000000")
    if inherited_weight is _UNSET:
        inherited_weight = outer.get("font-weight")
    if inherited_anchor is _UNSET:
        inherited_anchor = outer.get("text-anchor")
    if _is_root:
        _skip_annotations_id = _chart_annotations_group_id(elem)
        ancestors, definitions = _FALLBACK_DOCUMENT.get()
        if _parent_by_id is None:
            _parent_by_id = _build_fallback_parent_map(elem, ancestors)
        if _defs_by_id is None:
            _defs_by_id = definitions
        if _fill_opacity is _UNSET:
            _fill_opacity = _parse_inherited_opacity(outer.get("fill-opacity"), 1.0)
        if _stroke is _UNSET:
            _stroke = outer.get("stroke")
        if _stroke_opacity is _UNSET:
            _stroke_opacity = _parse_inherited_opacity(outer.get("stroke-opacity"), 1.0)
        if _stroke_width is _UNSET:
            outer_w = outer.get("stroke-width")
            if outer_w is not None:
                try:
                    _stroke_width = parse_project_geometry_length(outer_w, "stroke-width")
                except ValueError:
                    _stroke_width = 1.0
            else:
                _stroke_width = 1.0
        if _opacity_multiplier is _UNSET:
            _opacity_multiplier = _FALLBACK_ANCESTOR_OPACITY.get()
    tag = _local_tag(elem)
    if tag == "metadata" or tag in {"defs", "clipPath", "mask", "filter", "style"}:
        return []
    if (
        not _is_root
        and tag == "g"
        and _skip_annotations_id
        and (elem.get("id") or "").strip().lower() == _skip_annotations_id
    ):
        return []
    hidden_reason = svg_hidden_reason(elem, _parent_by_id or {})
    if hidden_reason == "display:none":
        return []

    local_matrix = IDENTITY_MATRIX if marker_local else matrix
    transform = elem.get("transform")
    if transform and not marker_local:
        local_matrix = matrix_multiply(matrix, parse_transform_matrix(transform))

    own_fill = _style_attr(elem, "fill")
    own_weight = _style_attr(elem, "font-weight")
    own_anchor = _style_attr(elem, "text-anchor")
    own_stroke = _style_attr(elem, "stroke")
    fill = own_fill if own_fill is not None else inherited_fill
    weight = own_weight if own_weight is not None else inherited_weight
    anchor = own_anchor if own_anchor is not None else inherited_anchor
    stroke = own_stroke if own_stroke is not None else _stroke
    stroke_width = _stroke_width
    raw_w = _style_attr(elem, "stroke-width")
    if raw_w is not None:
        try:
            stroke_width = parse_project_geometry_length(raw_w, "stroke-width")
        except ValueError:
            pass
    opacity_multiplier = _opacity_multiplier * _fallback_opacity(elem, "opacity", 1.0)
    if quantize_ooxml_alpha(opacity_multiplier) == 0:
        return []
    fill_opacity = _fallback_opacity(elem, "fill-opacity", _fill_opacity)
    stroke_opacity = _fallback_opacity(elem, "stroke-opacity", _stroke_opacity)
    labels = inherited_labels if _is_root else (inherited_labels + _fallback_element_labels(elem))

    if tag == "text":
        segments = _collect_visible_text_segments(
            elem,
            _parent_by_id or {},
            _defs_by_id,
            fill=fill,
            explicit_fill=fill,
            fill_opacity=fill_opacity,
            stroke=stroke,
            stroke_opacity=stroke_opacity,
            stroke_width=stroke_width,
            opacity_multiplier=opacity_multiplier,
            weight=weight,
        )
        text = _normalized_fallback_text("".join(seg.text for seg in segments))
        if not text:
            return []
        # A <text> whose visible characters mostly sit in styled <tspan>s
        # reads in their paint and weight (a whole cell set in an emphasis
        # tspan is that colour, not the <text> default).
        runs: list[_FallbackTextRun] = []
        fill, weight = _dominant_text_style(segments, fill, weight, runs=runs)
        ox, oy = _resolved_text_origin(elem, _parent_by_id)
        x, y = transform_point(local_matrix, ox, oy)
        return [
            _FallbackTextRecord(
                text=text,
                x=x,
                y=y,
                fill=_hex_or_none(fill),
                bold=_fallback_text_bold(weight),
                anchor=str(anchor or "start").strip().lower(),
                labels=labels,
                runs=tuple(runs),
            )
        ]

    records: list[_FallbackTextRecord] = []
    for child in elem:
        records.extend(
            _fallback_text_records(
                child,
                local_matrix,
                fill,
                weight,
                anchor,
                labels,
                _is_root=False,
                _skip_annotations_id=_skip_annotations_id,
                _parent_by_id=_parent_by_id,
                _defs_by_id=_defs_by_id,
                _fill_opacity=fill_opacity,
                _stroke=stroke,
                _stroke_opacity=stroke_opacity,
                _stroke_width=stroke_width,
                _opacity_multiplier=opacity_multiplier,
            )
        )
    return records


def _fallback_concentric_circle_radii(elem: ET.Element) -> list[float]:
    """Return the largest countable set of concentric circular grid radii."""
    groups: list[tuple[float, float, list[float]]] = []
    for record in _fallback_shape_records(elem):
        if record.tag != "circle" or record.stroke is None:
            continue
        x1, y1, x2, y2 = record.bounds
        radius_x = (x2 - x1) / 2
        radius_y = (y2 - y1) / 2
        if radius_x <= 0 or abs(radius_x - radius_y) > 1:
            continue
        center_x = (x1 + x2) / 2
        center_y = (y1 + y2) / 2
        group = next(
            (
                item
                for item in groups
                if abs(item[0] - center_x) <= 1 and abs(item[1] - center_y) <= 1
            ),
            None,
        )
        if group is None:
            group = (center_x, center_y, [])
            groups.append(group)
        group[2].append(radius_x)
    if not groups:
        return []
    radii = max(groups, key=lambda item: len(item[2]))[2]
    return sorted({round(radius, 3) for radius in radii})


def _dominant_fallback_text_color(
    elem: ET.Element,
    inherited_fill: str | None = None,
) -> str | None:
    counts: dict[str, int] = {}
    for _node, segments, _labels in _iter_visible_fallback_text_nodes(
        elem,
        inherited_fill=inherited_fill if inherited_fill is not None else _UNSET,
        inherited_explicit_fill=inherited_fill if inherited_fill is not None else _UNSET,
    ):
        for seg in segments:
            if seg.fill_visible and seg.explicit_fill:
                color = _hex_or_none(seg.explicit_fill)
                if color and (weight := seg.character_count):
                    counts[color] = counts.get(color, 0) + weight
    return max(counts, key=counts.get, default=None)


def _fallback_stroke_colors(
    elem: ET.Element,
    inherited_stroke: str | None = _UNSET,
) -> list[str]:
    return [
        record.stroke
        for record in _fallback_shape_records(elem, inherited_stroke=inherited_stroke)
        if record.stroke
    ]


def _most_common_color(colors: list[str]) -> str | None:
    if not colors:
        return None
    counts: dict[str, int] = {}
    for color in colors:
        counts[color] = counts.get(color, 0) + 1
    return max(counts.items(), key=lambda item: item[1])[0]


def _relative_luminance(color: str) -> float:
    channels = [int(color[idx:idx + 2], 16) / 255.0 for idx in (0, 2, 4)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722


def _resolved_bounds(
    elem: ET.Element,
    payload: dict[str, Any],
    ctx: ConvertContext,
) -> tuple[float, float, float, float, bool]:
    """Resolve object bounds in SVG px plus whether all bounds were explicit."""
    if ctx.use_transform_matrix:
        raise RuntimeError("Native PPTX replacement markers support translate/scale only")

    raw_x = payload.get("x", elem.get("data-pptx-x"))
    raw_y = payload.get("y", elem.get("data-pptx-y"))
    raw_width = payload.get("width", elem.get("data-pptx-width"))
    raw_height = payload.get("height", elem.get("data-pptx-height"))
    explicit_bounds = all(value is not None for value in (raw_x, raw_y, raw_width, raw_height))
    inferred = None
    if not explicit_bounds:
        inferred = _inferred_bounds(elem)
        if inferred is None:
            raise RuntimeError(
                "Native PPTX object requires x/y/width/height or visible fallback geometry"
            )

    x = _number(raw_x, "x") if raw_x is not None else inferred[0]  # type: ignore[index]
    y = _number(raw_y, "y") if raw_y is not None else inferred[1]  # type: ignore[index]
    width = (
        _number(raw_width, "width")
        if raw_width is not None else inferred[2] - inferred[0]  # type: ignore[index]
    )
    height = (
        _number(raw_height, "height")
        if raw_height is not None else inferred[3] - inferred[1]  # type: ignore[index]
    )
    if width <= 0 or height <= 0:
        raise RuntimeError("Native PPTX object width/height must be positive")

    if explicit_bounds:
        resolved_x = x
        resolved_y = y
        resolved_w = width
        resolved_h = height
    else:
        resolved_x = ctx_x(x, ctx)
        resolved_y = ctx_y(y, ctx)
        resolved_w = ctx_w(width, ctx)
        resolved_h = ctx_h(height, ctx)
    return resolved_x, resolved_y, resolved_w, resolved_h, explicit_bounds


def _bounds(elem: ET.Element, payload: dict[str, Any], ctx: ConvertContext) -> tuple[int, int, int, int]:
    """Return object bounds as DrawingML EMU tuple."""
    x, y, width, height, _ = _resolved_bounds(elem, payload, ctx)
    return (
        _powerpoint_emu(x, "x"),
        _powerpoint_emu(y, "y"),
        _powerpoint_emu(width, "width", positive=True),
        _powerpoint_emu(height, "height", positive=True),
    )


def _validate_bounds_inputs(
    elem: ET.Element,
    payload: dict[str, Any],
    ctx: ConvertContext,
) -> tuple[int, int, int, int, bool]:
    x, y, width, height, explicit_bounds = _resolved_bounds(elem, payload, ctx)
    return (
        _powerpoint_emu(x, "x"),
        _powerpoint_emu(y, "y"),
        _powerpoint_emu(width, "width", positive=True),
        _powerpoint_emu(height, "height", positive=True),
        explicit_bounds,
    )


def _validate_payload_xml_strings(value: Any) -> None:
    """Reject JSON strings that cannot be serialized into PPTX XML 1.0 parts."""
    if isinstance(value, dict):
        for key, item in value.items():
            _validate_payload_xml_strings(key)
            _validate_payload_xml_strings(item)
        return
    if isinstance(value, list):
        for item in value:
            _validate_payload_xml_strings(item)
        return
    if not isinstance(value, str):
        return
    for char in value:
        codepoint = ord(char)
        if (
            codepoint in {0x09, 0x0A, 0x0D}
            or 0x20 <= codepoint <= 0xD7FF
            or 0xE000 <= codepoint <= 0xFFFD
            or 0x10000 <= codepoint <= 0x10FFFF
        ):
            continue
        raise RuntimeError(
            "Native PPTX metadata contains an XML 1.0-invalid character "
            f"U+{codepoint:04X}"
        )


def _load_payload(elem: ET.Element, kind: str) -> dict[str, Any]:
    metadata = [
        child for child in elem
        if _local_tag(child) == "metadata" and native_metadata_payload_matches(child, kind)
    ]
    if len(metadata) > 1:
        raise RuntimeError(
            f"Native PPTX {kind} marker contains {len(metadata)} JSON payload children; "
            'merge their data and keep exactly one <metadata type="application/json"> child'
        )
    raw = elem.get("data-pptx-json") or elem.get("data-pptx-data")
    if raw is None and metadata:
        raw = "".join(metadata[0].itertext()).strip()

    if not raw:
        raise RuntimeError(
            f"PPTX {kind} replacement marker requires JSON metadata; add "
            '<metadata type="application/json"> for a real data-backed '
            "object, or remove data-pptx-replace-with from SVG-only "
            "KPI/diagram groups"
        )

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Native PPTX {kind} metadata is not valid JSON: {exc.msg}") from exc
    except (ValueError, RecursionError) as exc:
        raise RuntimeError(f"Native PPTX {kind} metadata cannot be decoded") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"Native PPTX {kind} metadata must be a JSON object")
    _validate_payload_xml_strings(payload)
    return payload


def _font_size_hpt(value: Any, default_px: int = 18) -> int:
    def convert(raw: Any) -> int | None:
        try:
            px = float(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        try:
            return font_px_to_hpt(px)
        except ValueError:
            return None

    return convert(value) or convert(default_px) or 1350


def _first_present(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


def _bool_attr(value: bool) -> str:
    return "1" if value else "0"


def _chart_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    key = _compact_key(value)
    if key in {"1", "on", "true", "yes"}:
        return True
    if key in {"0", "false", "no", "off"}:
        return False
    return bool(value)


def _excel_col(index: int) -> str:
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result or "A"


def _compact_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())
