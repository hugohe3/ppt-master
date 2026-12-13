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
from ..drawingml.utils import (
    EMU_PER_PX,
    ctx_h,
    ctx_w,
    ctx_x,
    ctx_y,
    font_px_to_hpt,
    matrix_multiply,
    parse_project_geometry_length,
    parse_transform_operations,
    parse_transform_matrix,
    transform_point,
)
from .marker_attributes import (
    NativeMarkerAttributeError,
    native_metadata_payload_matches,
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
    return elem.tag.rsplit("}", 1)[-1] if "}" in elem.tag else elem.tag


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
    if elem.get(name) is not None:
        return elem.get(name)
    style = elem.get("style")
    if not style:
        return None
    for part in style.split(";"):
        if ":" not in part:
            continue
        key, value = part.split(":", 1)
        if key.strip() == name:
            return value.strip()
    return None


def _own_fill_opacity(elem: ET.Element) -> float | None:
    """The element's own ``opacity`` × ``fill-opacity``, or None when neither is set."""
    result: float | None = None
    for name in ("opacity", "fill-opacity"):
        raw = _style_attr(elem, name)
        if raw is None:
            continue
        try:
            value = float(str(raw).strip().rstrip("%")) / (100.0 if str(raw).strip().endswith("%") else 1.0)
        except ValueError:
            continue
        value = max(0.0, min(1.0, value))
        result = value if result is None else result * value
    return result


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

    def visit(node: ET.Element, hidden: bool) -> None:
        tag = _local_tag(node)
        if tag in {"defs", "clipPath", "mask", "filter", "style"}:
            return
        if tag == "metadata" and not include_metadata:
            return
        node_hidden = (
            hidden
            or _style_attr(node, "display") == "none"
            or _style_attr(node, "visibility") == "hidden"
        )
        if tag == "text" and not node_hidden:
            text = _normalized_fallback_text("".join(node.itertext()))
            if text:
                texts.append(text)
            return
        for child in node:
            visit(child, node_hidden)

    visit(elem, False)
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


def _fallback_element_labels(elem: ET.Element) -> tuple[str, ...]:
    labels: list[str] = []
    for attribute in ("id", "class", "data-name"):
        raw = elem.get(attribute)
        if raw:
            labels.append(str(raw).strip().lower())
    return tuple(labels)


def _fallback_shape_records(
    elem: ET.Element,
    matrix: tuple[float, float, float, float, float, float] | None = None,
    inherited_fill: str | None = "000000",
    inherited_stroke: str | None = None,
    inherited_labels: tuple[str, ...] = (),
    *,
    inherited_stroke_width: float = 1.0,
    _is_root: bool = True,
) -> list[_FallbackShapeRecord]:
    """Collect visible painted fallback geometry with resolved bounds and ancestry."""
    if matrix is None:
        matrix = _FALLBACK_ANCESTOR_MATRIX.get()
    tag = _local_tag(elem)
    if tag == "metadata" or tag in {"defs", "clipPath", "mask", "filter", "style"}:
        return []
    if (
        _style_attr(elem, "display") == "none"
        or _style_attr(elem, "visibility") == "hidden"
    ):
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
    raw_width = _style_attr(elem, "stroke-width")
    if raw_width is not None:
        try:
            stroke_width = parse_project_geometry_length(raw_width, "stroke-width")
        except ValueError:
            # Unit validation belongs to the SVG checker.
            pass
    # Do not propagate the marker container's own object key (e.g. id="power-grid")
    # as an internal sub-role label onto child data shapes.
    labels = inherited_labels if _is_root else (inherited_labels + _fallback_element_labels(elem))

    records: list[_FallbackShapeRecord] = []
    if tag in {
        "circle", "ellipse", "line", "path", "polygon", "polyline", "rect",
    }:
        fill_color = (
            _hex_or_none(fill)
            if fill and _paint_visible(elem, "fill") and tag != "line"
            else None
        )
        stroke_color = (
            _hex_or_none(stroke)
            if stroke and _paint_visible(elem, "stroke")
            else None
        )
        if fill_color is not None or stroke_color is not None:
            local_bbox = _element_local_bbox(elem)
            if local_bbox is not None:
                a, b, c, d, _, _ = local_matrix
                radius = stroke_width / 2 if stroke_color else 0.0
                records.append(
                    _FallbackShapeRecord(
                        tag=tag,
                        bounds=_apply_matrix_bbox(local_bbox, local_matrix),
                        fill=fill_color,
                        stroke=stroke_color,
                        labels=labels,
                        fill_opacity=_own_fill_opacity(elem) if fill_color else None,
                        stroke_radii=(radius * math.hypot(a, c), radius * math.hypot(b, d)),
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
                _is_root=False,
            )
        )
    return records


_INHERITED_TEXT_ATTRS = ("fill", "font-weight", "text-anchor")
# fill / font-weight / text-anchor a marker inherits from outside its own
# subtree (root <svg> and ancestor groups); the record walk starts from them.
_FALLBACK_TEXT_INHERITANCE: contextvars.ContextVar[dict[str, str]] = (
    contextvars.ContextVar("_FALLBACK_TEXT_INHERITANCE", default={})
)
_FALLBACK_ANCESTOR_MATRIX: contextvars.ContextVar[
    tuple[float, float, float, float, float, float]
] = contextvars.ContextVar("_FALLBACK_ANCESTOR_MATRIX", default=IDENTITY_MATRIX)
_UNSET: Any = object()


def inherited_text_attrs(chain: Iterable[ET.Element]) -> dict[str, str]:
    """Resolve inherited text attributes along an outermost-first element chain."""
    values: dict[str, str] = {}
    for element in chain:
        for name in _INHERITED_TEXT_ATTRS:
            value = _style_attr(element, name)
            if value is not None:
                values[name] = value
    return values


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
) -> Iterator[None]:
    """Let fallback text/shape records start from inherited attributes and transforms."""
    token = _FALLBACK_TEXT_INHERITANCE.set(
        {name: value for name, value in values.items() if name in _INHERITED_TEXT_ATTRS}
    )
    matrix_token = _FALLBACK_ANCESTOR_MATRIX.set(ancestor_matrix)
    try:
        yield
    finally:
        _FALLBACK_ANCESTOR_MATRIX.reset(matrix_token)
        _FALLBACK_TEXT_INHERITANCE.reset(token)


def _fallback_text_bold(weight: str | None) -> bool:
    raw_weight = str(weight or "").strip().lower()
    numeric_weight = _maybe_number(raw_weight)
    return raw_weight in {"bold", "bolder"} or (
        numeric_weight is not None and numeric_weight >= 600
    )


def _dominant_text_style(
    elem: ET.Element,
    fill: str | None,
    weight: str | None,
    *,
    runs: list[_FallbackTextRun] | None = None,
) -> tuple[str | None, str | None]:
    """Return the fill and weight carried by most visible characters."""
    counts: dict[tuple[str | None, str | None], int] = {}

    def add_text(text: str, node_fill: str | None, node_weight: str | None) -> None:
        key = (node_fill, node_weight)
        counts[key] = counts.get(key, 0) + len("".join(text.split()))
        if text and runs is not None:
            runs.append(_FallbackTextRun(text, _hex_or_none(node_fill), _fallback_text_bold(node_weight)))

    def visit(node: ET.Element, node_fill: str | None, node_weight: str | None) -> None:
        node_fill = _style_attr(node, "fill") or node_fill
        node_weight = _style_attr(node, "font-weight") or node_weight
        add_text(node.text or "", node_fill, node_weight)
        for child in node:
            visit(child, node_fill, node_weight)
            add_text(child.tail or "", node_fill, node_weight)

    visit(elem, fill, weight)
    return max(counts, key=counts.get) if any(counts.values()) else (fill, weight)


def _resolved_text_origin(elem: ET.Element) -> tuple[float, float]:
    """Resolve the first visible run in the same order as flatten_tspan."""
    x = _project_geometry_number(elem, "x")
    y = _project_geometry_number(elem, "y")
    if (elem.text or "").strip():
        return x, y
    for child in elem:
        if (
            _local_tag(child) in {"tspan", "a"}
            and _style_attr(child, "display") != "none"
            and _style_attr(child, "visibility") != "hidden"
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
) -> list[_FallbackTextRecord]:
    """Collect text in slide space or relative to the marker's own coordinate system."""
    if matrix is None:
        matrix = _FALLBACK_ANCESTOR_MATRIX.get()
    outer = _FALLBACK_TEXT_INHERITANCE.get()
    if inherited_fill is _UNSET:
        inherited_fill = outer.get("fill", "000000")
    if inherited_weight is _UNSET:
        inherited_weight = outer.get("font-weight")
    if inherited_anchor is _UNSET:
        inherited_anchor = outer.get("text-anchor")
    tag = _local_tag(elem)
    if tag == "metadata" or tag in {"defs", "clipPath", "mask", "filter", "style"}:
        return []
    if (
        _style_attr(elem, "display") == "none"
        or _style_attr(elem, "visibility") == "hidden"
    ):
        return []

    local_matrix = IDENTITY_MATRIX if marker_local else matrix
    transform = elem.get("transform")
    if transform and not marker_local:
        local_matrix = matrix_multiply(matrix, parse_transform_matrix(transform))

    own_fill = _style_attr(elem, "fill")
    own_weight = _style_attr(elem, "font-weight")
    own_anchor = _style_attr(elem, "text-anchor")
    fill = own_fill if own_fill is not None else inherited_fill
    weight = own_weight if own_weight is not None else inherited_weight
    anchor = own_anchor if own_anchor is not None else inherited_anchor
    labels = inherited_labels if _is_root else (inherited_labels + _fallback_element_labels(elem))

    if tag == "text":
        text = _normalized_fallback_text("".join(elem.itertext()))
        if not text:
            return []
        # A <text> whose visible characters mostly sit in styled <tspan>s
        # reads in their paint and weight (a whole cell set in an emphasis
        # tspan is that colour, not the <text> default).
        runs: list[_FallbackTextRun] = []
        fill, weight = _dominant_text_style(elem, fill, weight, runs=runs)
        ox, oy = _resolved_text_origin(elem)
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


def _fallback_fill_candidates(
    elem: ET.Element,
    matrix: tuple[float, float, float, float, float, float] = IDENTITY_MATRIX,
    inherited_fill: str | None = None,
) -> list[tuple[float, str]]:
    tag = _local_tag(elem)
    if tag == "metadata" or tag in {"defs", "clipPath", "mask", "filter", "style"}:
        return []
    if elem.get("display") == "none" or elem.get("visibility") == "hidden":
        return []
    if not _paint_visible(elem, "fill"):
        return []

    local_matrix = matrix
    transform = elem.get("transform")
    if transform:
        local_matrix = matrix_multiply(matrix, parse_transform_matrix(transform))

    fill = _style_attr(elem, "fill")
    next_fill = fill if fill is not None else inherited_fill
    if tag in {"g", "svg", "a"}:
        candidates: list[tuple[float, str]] = []
        for child in elem:
            candidates.extend(_fallback_fill_candidates(child, local_matrix, next_fill))
        return candidates

    if tag != "rect":
        return []
    if not next_fill or next_fill.strip().lower() in {"none", "transparent"}:
        return []
    color = _hex_or_none(next_fill)
    if not color:
        return []
    local_bbox = _element_local_bbox(elem)
    if local_bbox is None:
        return []
    x1, y1, x2, y2 = _apply_matrix_bbox(local_bbox, local_matrix)
    area = max(x2 - x1, 0.0) * max(y2 - y1, 0.0)
    return [(area, color)] if area > 0 else []


def _inferred_chart_background(elem: ET.Element) -> str | None:
    bounds = _inferred_bounds(elem)
    if bounds is None:
        return None
    x1, y1, x2, y2 = bounds
    bounds_area = max(x2 - x1, 0.0) * max(y2 - y1, 0.0)
    if bounds_area <= 0:
        return None

    candidates: list[tuple[float, str]] = []
    for child in elem:
        candidates.extend(_fallback_fill_candidates(child))
    if not candidates:
        return None
    area, color = max(candidates, key=lambda item: item[0])
    # Avoid mistaking a large data bar for a chart background when no panel /
    # plot-area rectangle exists in the fallback drawing.
    return color if area >= bounds_area * 0.25 else None


def _fallback_text_colors(
    elem: ET.Element,
    inherited_fill: str | None = None,
) -> list[str]:
    tag = _local_tag(elem)
    if tag == "metadata" or tag in {"defs", "clipPath", "mask", "filter", "style"}:
        return []
    if elem.get("display") == "none" or elem.get("visibility") == "hidden":
        return []
    if not _paint_visible(elem, "fill"):
        return []

    fill = _style_attr(elem, "fill")
    next_fill = fill if fill is not None else inherited_fill
    colors: list[str] = []
    if tag in {"text", "tspan"} and next_fill:
        color = _hex_or_none(next_fill)
        if color:
            colors.append(color)
    for child in elem:
        colors.extend(_fallback_text_colors(child, next_fill))
    return colors


def _fallback_stroke_colors(
    elem: ET.Element,
    inherited_stroke: str | None = None,
) -> list[str]:
    tag = _local_tag(elem)
    if tag == "metadata" or tag in {"defs", "clipPath", "mask", "filter", "style"}:
        return []
    if elem.get("display") == "none" or elem.get("visibility") == "hidden":
        return []
    if not _paint_visible(elem, "stroke"):
        return []

    stroke = _style_attr(elem, "stroke")
    next_stroke = stroke if stroke is not None else inherited_stroke
    colors: list[str] = []
    if tag in {"circle", "ellipse", "line", "path", "polygon", "polyline", "rect"} and next_stroke:
        color = _hex_or_none(next_stroke)
        if color:
            colors.append(color)
    for child in elem:
        colors.extend(_fallback_stroke_colors(child, next_stroke))
    return colors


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
