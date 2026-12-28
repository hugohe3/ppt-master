#!/usr/bin/env python3
"""
PPT Master - Declarative Preset Shorthand Expander

Expand concise inline SVG preset shorthands (``<rect>``, framed ``<g>``,
and ``<clipPath id="..." data-pptx-preset="..." data-pptx-frame="..."/>``) into
canonical authored preset ``<g data-pptx-authoring="preset">`` and
``<clipPath><path .../></clipPath>`` fragments without altering untouched markup
or XML comments.

Usage:
    Import ``expand_preset_shorthands_in_svg_text`` or
    ``expand_preset_shorthands_in_file`` from ``pptx_to_svg.preset_shorthand``.

Examples:
    expanded_svg, stats, warnings = expand_preset_shorthands_in_svg_text(svg_text)

Dependencies:
    None (only uses standard library and local PPT Master modules)
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx_shapes import CONNECTOR_PRESET_TYPES
from svg_to_pptx.drawingml.connectors import connection_sites, resolve_connector_targets
from svg_to_pptx.drawingml.utils import (
    EMU_PER_PX,
    accumulated_transform_matrix,
    parse_svg_color,
    transform_point,
)
from svg_write_guard import guarded_svg_replace, reject_svg_symlinks
from svg_xml import SVG_NS, SvgElementSpan, is_svg_element, svg_element_spans

from .ln_to_svg import SIZE_BUCKET, _build_arrow_marker
from .preset_authoring import (
    CONNECTOR_ENDPOINT_ATTRS,
    _ADJUSTMENT_PREFIX,
    _EDITOR_ANNOTATION_ATTRS,
    _ID_RE,
    _STYLE_ATTRS,
    _TEMPLATE_ATOM_ATTRS,
    authored_preset_layout,
    normalize_preset_adjustments,
    render_preset_clip_path_fragment,
    render_preset_shape_fragment,
    validate_authored_preset_tree,
)
from .preset_svg_markup import MARKER_ATTRS, attrs_to_xml


PRESET_SHORTHAND_ATTR = "data-pptx-preset"
CONNECT_SHORTHAND_ATTR = "data-pptx-connect"

_CONNECT_STYLES = {
    "straight": "straightConnector1",
    "elbow": "bentConnector3",
    "curved": "curvedConnector3",
}
_CONNECT_SIDES = {"top": (1, -1), "right": (0, 1), "bottom": (1, 1), "left": (0, -1)}
_FRIENDLY_MARKERS = {
    "arrow": "triangle",
    "open_arrow": "arrow",
    "stealth": "stealth",
    "diamond": "diamond",
    "oval": "oval",
    "dot": "oval",
}
_CONNECT_ALLOWED_ATTRS = frozenset({
    "id",
    CONNECT_SHORTHAND_ATTR,
    "data-pptx-style",
    "data-pptx-adj",
    "data-pptx-shape-name",
    "data-pptx-marker-size",
    "filter",
    "fill",
    *_STYLE_ATTRS,
    *MARKER_ATTRS,
    *_TEMPLATE_ATOM_ATTRS,
    *_EDITOR_ANNOTATION_ATTRS,
})

_FILTER_URL_RE = re.compile(r"^url\(#([A-Za-z_][A-Za-z0-9_.:-]*)\)$")
_ROTATE_TRANSFORM_RE = re.compile(
    r"^\s*rotate\(\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))"
    r"(?:(?:\s*,\s*|\s+)([+-]?(?:\d+(?:\.\d*)?|\.\d+))"
    r"(?:\s*,\s*|\s+)([+-]?(?:\d+(?:\.\d*)?|\.\d+)))?\s*\)\s*$"
)

_SHAPE_ALLOWED_ATTRS = frozenset({
    "id",
    PRESET_SHORTHAND_ATTR,
    "x",
    "y",
    "width",
    "height",
    "data-pptx-frame",
    "data-pptx-adj",
    "data-pptx-rotate",
    "data-pptx-object",
    "data-pptx-shape-name",
    "transform",
    "filter",
    *CONNECTOR_ENDPOINT_ATTRS,
    *_STYLE_ATTRS,
    *MARKER_ATTRS,
    *_TEMPLATE_ATOM_ATTRS,
    *_EDITOR_ANNOTATION_ATTRS,
})

_CLIP_ALLOWED_ATTRS = frozenset({
    "id",
    PRESET_SHORTHAND_ATTR,
    "x",
    "y",
    "width",
    "height",
    "data-pptx-frame",
    "data-pptx-adj",
    "data-pptx-rotate",
    "transform",
    *_EDITOR_ANNOTATION_ATTRS,
})


@dataclass(frozen=True)
class ExpandStats:
    """Counts and evaluated text-box metadata of expanded preset shorthands."""

    shapes: int = 0
    clips: int = 0
    items: tuple[dict[str, object], ...] = ()

    @property
    def total(self) -> int:
        return self.shapes + self.clips


def _expanded_item_meta(
    kind: str,
    element_id: str,
    preset: str,
    frame: tuple[float, float, float, float],
    *,
    object_kind: str = "shape",
    adjustments: dict[str, str] | None = None,
    rotate: float | None = None,
) -> dict[str, object]:
    """Return compact placement and evaluated text-rectangle metadata for one shorthand."""
    item: dict[str, object] = {
        "id": element_id,
        "preset": preset,
        "kind": kind,
        "frame": [round(float(v), 2) for v in frame],
    }
    if object_kind == "connector":
        item["text_rect_px"] = None
    elif kind == "shape":
        layout = authored_preset_layout(
            preset, frame, adjustments=normalize_preset_adjustments(adjustments or {}), rotate=rotate,
        )
        item["text_rect_px"] = list(layout.text_rect_px) if layout.text_rect_px else None
        if layout.transform:
            item["transform"] = layout.transform
            item["text_corners_px"] = layout.text_corners_px or None
    return item


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _element_label(elem: ET.Element) -> str:
    tag = _local_name(elem.tag)
    elem_id = elem.get("id")
    preset = (elem.get(PRESET_SHORTHAND_ATTR) or "").strip()
    connect = (elem.get(CONNECT_SHORTHAND_ATTR) or "").strip()
    parts = [tag]
    if elem_id:
        parts.append(f'id="{elem_id}"')
    if preset:
        parts.append(f'{PRESET_SHORTHAND_ATTR}="{preset}"')
    if connect:
        parts.append(f'{CONNECT_SHORTHAND_ATTR}="{connect}"')
    return f"<{' '.join(parts)}>"


def is_connect_shorthand(elem: ET.Element, *, root: ET.Element | None = None) -> bool:
    """Recognize inline raw-SVG ``data-pptx-connect="A -> B"`` shorthands."""
    return elem.get(CONNECT_SHORTHAND_ATTR) is not None and is_svg_element(elem, root=root)


def is_preset_shorthand(elem: ET.Element, *, root: ET.Element | None = None) -> bool:
    """Recognize SVG and legacy unqualified input, never foreign XML metadata."""
    return (
        elem.get(PRESET_SHORTHAND_ATTR) is not None
        or elem.get(CONNECT_SHORTHAND_ATTR) is not None
    ) and is_svg_element(elem, root=root)


def find_preset_shorthands(root: ET.Element) -> list[ET.Element]:
    """Find all unexpanded SVG presets and connector shorthands."""
    return [elem for elem in root.iter() if is_preset_shorthand(elem, root=root)]


def reject_preset_shorthands(root: ET.Element, *, source: str = "") -> None:
    """Fail before any consumer can treat a preset placeholder as actual geometry."""
    pending = find_preset_shorthands(root)
    if pending:
        labels = ", ".join(_element_label(elem) for elem in pending[:5])
        prefix = f"{source}: " if source else ""
        raise ValueError(
            f"{prefix}Unexpanded preset shorthand in {labels}. "
            f"Unexpanded {PRESET_SHORTHAND_ATTR} attributes require "
            "`preset_shape_svg.py expand <svg-file>` before processing."
        )


def _local_use_targets(root: ET.Element) -> set[str]:
    return {
        href[1:]
        for elem in root.iter()
        if is_svg_element(elem, "use", root=root)
        for name in ("href", "{http://www.w3.org/1999/xlink}href")
        if (href := elem.get(name, "").strip()).startswith("#")
    }


def _check_reuse(
    elem: ET.Element,
    root: ET.Element,
    parents: dict[ET.Element, ET.Element],
    targets: set[str],
) -> None:
    node = elem
    while node is not None:
        if is_svg_element(node, root=root) and (
            _local_name(node.tag) == "symbol" or node.get("id") in targets
        ):
            raise ValueError(
                "Preset shorthands cannot appear inside <symbol> or local <use> targets. "
                "Place the preset directly on the slide or reuse plain SVG geometry."
            )
        node = parents.get(node)


def _parse_float(value: str, label: str) -> float:
    try:
        parsed = float(value.strip())
    except ValueError as exc:
        raise ValueError(f"{label} must be a finite number, got {value!r}") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{label} must be a finite number, got {value!r}")
    return parsed


def _parse_frame_attr(raw: str) -> tuple[float, float, float, float]:
    tokens = [tok for tok in re.split(r"[\s,]+", raw.strip()) if tok]
    if len(tokens) != 4:
        raise ValueError(
            f"data-pptx-frame must have four numbers 'X Y W H', got {raw!r}"
        )
    return (
        _parse_float(tokens[0], "data-pptx-frame x"),
        _parse_float(tokens[1], "data-pptx-frame y"),
        _parse_float(tokens[2], "data-pptx-frame width"),
        _parse_float(tokens[3], "data-pptx-frame height"),
    )


def _extract_frame(elem: ET.Element, *, require_explicit_xy: bool) -> tuple[float, float, float, float]:
    frame_attr = elem.get("data-pptx-frame")
    geom_attrs = {k: elem.get(k) for k in ("x", "y", "width", "height") if elem.get(k) is not None}
    if frame_attr is not None and geom_attrs:
        raise ValueError(
            "Specify either x/y/width/height or data-pptx-frame, not both"
        )
    if frame_attr is not None:
        return _parse_frame_attr(frame_attr)
    if "width" not in geom_attrs or "height" not in geom_attrs:
        if require_explicit_xy:
            raise ValueError(
                'Preset <clipPath> requires data-pptx-frame="X Y W H" '
                "(or x, y, width, height)"
            )
        raise ValueError(
            'Preset <rect> requires width and height (or data-pptx-frame="X Y W H")'
        )
    if require_explicit_xy and ("x" not in geom_attrs or "y" not in geom_attrs):
        raise ValueError(
            'Preset <clipPath> requires data-pptx-frame="X Y W H" '
            "(or explicit x, y, width, height)"
        )
    x = _parse_float(geom_attrs["x"], "x") if "x" in geom_attrs else 0.0
    y = _parse_float(geom_attrs["y"], "y") if "y" in geom_attrs else 0.0
    w = _parse_float(geom_attrs["width"], "width")
    h = _parse_float(geom_attrs["height"], "height")
    return (x, y, w, h)


def _extract_adjustments(elem: ET.Element) -> dict[str, str]:
    adjustments: dict[str, str] = {}
    raw_adj = elem.get("data-pptx-adj")
    if raw_adj is not None:
        for chunk in re.split(r"[;,]+", raw_adj):
            item = chunk.strip()
            if not item:
                continue
            name, sep, formula = item.partition("=")
            name = name.strip()
            formula = formula.strip()
            if not sep or not name or not formula:
                raise ValueError(
                    f"Invalid data-pptx-adj entry {item!r}; expected NAME=FORMULA"
                )
            if name in adjustments:
                raise ValueError(f"Duplicate adjustment guide {name!r} in data-pptx-adj")
            adjustments[name] = formula
    for attr_name, attr_val in elem.attrib.items():
        if not attr_name.startswith(_ADJUSTMENT_PREFIX):
            continue
        guide = attr_name[len(_ADJUSTMENT_PREFIX):].strip()
        formula = attr_val.strip()
        if not guide or not formula:
            raise ValueError(f"Invalid adjustment attribute {attr_name!r}")
        if guide in adjustments:
            raise ValueError(
                f"Duplicate adjustment guide {guide!r} across data-pptx-adj and {attr_name}"
            )
        adjustments[guide] = formula
    return adjustments


def _extract_rotate(
    elem: ET.Element,
    frame: tuple[float, float, float, float],
) -> float | None:
    raw_rot = elem.get("data-pptx-rotate")
    raw_tf = elem.get("transform")
    if raw_rot is not None and raw_tf is not None:
        raise ValueError("Specify either data-pptx-rotate or transform, not both")
    if raw_rot is not None:
        return _parse_float(raw_rot, "data-pptx-rotate")
    if raw_tf is None:
        return None
    m = _ROTATE_TRANSFORM_RE.match(raw_tf)
    if not m:
        raise ValueError(
            'Use data-pptx-rotate="<degrees>" for center rotation on preset '
            f"shorthands; unsupported transform {raw_tf!r}"
        )
    deg = _parse_float(m.group(1), "transform rotate")
    if deg == 0.0:
        return 0.0
    if m.group(2) is None or m.group(3) is None:
        raise ValueError(
            'Use data-pptx-rotate="<degrees>" for center rotation on preset '
            "shorthands (SVG rotate(deg) without cx cy rotates around the canvas origin)"
        )
    cx = _parse_float(m.group(2), "transform rotate cx")
    cy = _parse_float(m.group(3), "transform rotate cy")
    expected_cx = frame[0] + frame[2] / 2.0
    expected_cy = frame[1] + frame[3] / 2.0
    if abs(cx - expected_cx) > 0.5 or abs(cy - expected_cy) > 0.5:
        raise ValueError(
            f"Preset shorthand transform rotate center ({cx}, {cy}) does not match "
            f"frame center ({expected_cx:.2f}, {expected_cy:.2f}); use data-pptx-rotate"
        )
    return deg


def _check_unexpected_attrs(
    elem: ET.Element,
    allowed: frozenset[str],
    *,
    is_clip: bool,
) -> None:
    unexpected = sorted(
        name for name in elem.attrib
        if name not in allowed and not name.startswith(_ADJUSTMENT_PREFIX)
    )
    if not unexpected:
        return
    hints: list[str] = []
    if "rx" in unexpected or "ry" in unexpected:
        hints.append("use roundRect/round2SameRect with data-pptx-adj instead of rx/ry")
    if "opacity" in unexpected:
        hints.append("use fill-opacity/stroke-opacity instead of opacity")
    if "style" in unexpected:
        hints.append("use direct SVG presentation attributes instead of style=")
    if is_clip and any(k in unexpected for k in (*_STYLE_ATTRS, *MARKER_ATTRS, "filter")):
        hints.append("preset <clipPath> emits geometry only and accepts no paint or filter")
    suffix = f" ({'; '.join(hints)})" if hints else ""
    raise ValueError(
        f"Unsupported attribute(s) on preset shorthand: {', '.join(unexpected)}{suffix}"
    )


def _allocate_id(preset: str, used_ids: set[str]) -> str:
    n = 1
    while True:
        candidate = f"preset-{preset}-{n}"
        if candidate not in used_ids:
            used_ids.add(candidate)
            return candidate
        n += 1


def _extract_filter_id(raw_filter: str | None) -> str | None:
    if raw_filter is None:
        return None
    val = raw_filter.strip()
    if not val or val == "none":
        return None
    m = _FILTER_URL_RE.match(val)
    if not m:
        raise ValueError(
            f'filter must be a local url(#filter-id) reference, got {raw_filter!r}'
        )
    return m.group(1)


def _normalize_marker(value: str) -> str:
    v = value.strip()
    if v.startswith("url("):
        return v
    if v.startswith("#"):
        return f"url({v})"
    return f"url(#{v})"


def _restore_metadata(fragment: str, elem: ET.Element, namespace: str | None) -> str:
    extra = {
        name: elem.attrib[name]
        for name in (*_TEMPLATE_ATOM_ATTRS, *_EDITOR_ANNOTATION_ATTRS, *CONNECTOR_ENDPOINT_ATTRS)
        if name in elem.attrib
    }
    if namespace is not None:
        extra["xmlns"] = namespace
    if not extra:
        return fragment
    idx = fragment.index(">")
    return fragment[:idx] + attrs_to_xml(extra) + fragment[idx:]


def _render_shorthand_element(
    elem: ET.Element,
    *,
    used_ids: set[str],
    duplicate_ids: set[str],
) -> tuple[str, str, dict[str, object]]:
    """Validate one shorthand and return its kind, canonical fragment and placement metadata."""
    tag = _local_name(elem.tag)
    if tag not in {"rect", "g", "clipPath"}:
        raise ValueError(
            f"{PRESET_SHORTHAND_ATTR} is supported only on <rect>, framed <g> (shapes/connectors) "
            f"and <clipPath> (image clips), got <{tag}>"
        )
    if tag == "g" and "data-pptx-frame" not in elem.attrib:
        raise ValueError('Preset <g> requires data-pptx-frame="X Y W H". Use shape x/y/width/height only on <rect>.')
    if list(elem) or (elem.text or "").strip():
        raise ValueError(
            f"Preset shorthand <{tag}> must be empty (no children, comments, processing instructions or text)"
        )
    preset = (elem.get(PRESET_SHORTHAND_ATTR) or "").strip()
    if not preset:
        raise ValueError(f"{PRESET_SHORTHAND_ATTR} must be a non-empty DrawingML preset name")

    raw_id = elem.get("id")
    if raw_id is not None:
        if _ID_RE.fullmatch(raw_id) is None:
            raise ValueError(f"Invalid SVG id {raw_id!r}")
        if raw_id in duplicate_ids:
            raise ValueError(f"Duplicate SVG id {raw_id!r} in document")

    if tag == "clipPath":
        _check_unexpected_attrs(elem, _CLIP_ALLOWED_ATTRS, is_clip=True)
        if not raw_id:
            raise ValueError("Preset <clipPath> requires a unique id attribute")
        frame = _extract_frame(elem, require_explicit_xy=True)
        adjustments = _extract_adjustments(elem)
        rotate = _extract_rotate(elem, frame)
        fragment = render_preset_clip_path_fragment(
            preset,
            frame,
            adjustments=adjustments,
            element_id=raw_id,
            rotate=rotate,
        )
        return "clip", fragment, _expanded_item_meta("clip", raw_id, preset, frame)

    _check_unexpected_attrs(elem, _SHAPE_ALLOWED_ATTRS, is_clip=False)
    element_id = raw_id if raw_id else _allocate_id(preset, used_ids)
    frame = _extract_frame(elem, require_explicit_xy=False)
    adjustments = _extract_adjustments(elem)
    rotate = _extract_rotate(elem, frame)
    object_kind = (
        elem.get("data-pptx-object").strip()
        if elem.get("data-pptx-object") is not None
        else ("connector" if preset in CONNECTOR_PRESET_TYPES else "shape")
    )
    style: dict[str, str] = {
        "fill": (elem.get("fill") or "none").strip(),
        "stroke": (elem.get("stroke") or "none").strip(),
    }
    for attr_name in _STYLE_ATTRS:
        if attr_name in {"fill", "stroke"}:
            continue
        if attr_name in elem.attrib:
            style[attr_name] = elem.attrib[attr_name].strip()
    for attr_name in MARKER_ATTRS:
        if attr_name in elem.attrib and elem.attrib[attr_name].strip() != "none":
            style[attr_name] = _normalize_marker(elem.attrib[attr_name])
    if style["stroke"] == "none":
        for name in ("stroke-width", "stroke-miterlimit", "marker-start", "marker-end"):
            if name in style:
                raise ValueError(f"{name} requires a non-none stroke")
    filter_id = _extract_filter_id(elem.get("filter"))
    shape_name = elem.get("data-pptx-shape-name")
    fragment = render_preset_shape_fragment(
        preset,
        frame,
        adjustments=adjustments,
        object_kind=object_kind,
        element_id=element_id,
        name=shape_name.strip() if shape_name is not None else None,
        style=style,
        filter_id=filter_id,
        rotate=rotate,
    )
    meta = _expanded_item_meta(
        "shape",
        element_id,
        preset,
        frame,
        object_kind=object_kind,
        adjustments=adjustments,
        rotate=rotate,
    )
    return "shape", fragment, meta


def _render_shorthands(
    root: ET.Element,
    *,
    tolerant: bool,
    spans: dict[ET.Element, SvgElementSpan] | None = None,
) -> tuple[dict[ET.Element, str], ExpandStats, list[dict[str, str]]]:
    """Validate source elements before either preview or disk serialization."""
    elements = find_preset_shorthands(root) if spans is None else spans.keys()
    if not elements:
        return {}, ExpandStats(), []
    id_counts = Counter(node.get("id") for node in root.iter() if node.get("id"))
    targets = _local_use_targets(root)
    # Do not accidentally bind a dangling local <use> to a new atomic group.
    used_ids = set(id_counts) | targets
    duplicate_ids = {nid for nid, count in id_counts.items() if count > 1}
    parents = {child: parent for parent in root.iter() for child in parent}
    warnings: list[dict[str, str]] = []
    fragments: dict[ET.Element, str] = {}
    items_meta: list[dict[str, object]] = []
    clips = 0
    for elem in elements:
        try:
            _check_reuse(elem, root, parents, targets)
            kind, fragment, meta = _render_shorthand_element(
                elem, used_ids=used_ids, duplicate_ids=duplicate_ids,
            )
            # A standalone preview fragment needs its own namespace binding.
            namespace = SVG_NS if elem.tag.startswith("{") else None
            if spans is not None:
                namespace = spans[elem].namespace
            fragments[elem] = _restore_metadata(fragment, elem, namespace)
            items_meta.append(meta)
            if kind == "clip":
                clips += 1
        except (ValueError, OverflowError) as exc:
            if not tolerant:
                raise ValueError(f"{_element_label(elem)}: {exc}") from exc
            warnings.append({
                "preset": (elem.get(PRESET_SHORTHAND_ATTR) or "").strip(),
                "element_id": elem.get("id") or "",
                "reason": str(exc),
            })
    return fragments, ExpandStats(shapes=len(fragments) - clips, clips=clips, items=tuple(items_meta)), warnings


def prepare_preview_presets(root: ET.Element) -> tuple[dict[ET.Element, ET.Element], list[dict[str, str]]]:
    """Prepare replacements on the original tree before the editor synthesizes ids or geometry."""
    fragments, _, warnings = _render_shorthands(root, tolerant=True)
    return {elem: ET.fromstring(fragment) for elem, fragment in fragments.items()}, warnings


def _format_fragment(source: bytes, start: int, fragment: str) -> bytes:
    """Match the local line ending and indentation without touching other bytes."""
    prev = source.rfind(b"\n", 0, start)
    newline = prev if prev >= 0 else source.find(b"\n", start)
    eol = b"\r\n" if newline > 0 and source[newline - 1:newline] == b"\r" else b"\n"
    prefix = source[prev + 1:start]
    indent = prefix if not prefix.strip() else b""
    return fragment.encode("utf-8").replace(b"\n", eol + indent)


def _fmt_num(val: float) -> str:
    rounded = round(val, 4)
    if rounded == 0:
        return "0"
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.4f}".rstrip("0").rstrip(".")


def _parse_connect_endpoint(raw: str) -> tuple[str, int | str]:
    token = raw.strip()
    if ":" in token:
        name, _, side_raw = token.rpartition(":")
        name = name.strip()
        side: int | str = side_raw.strip()
        if side.isascii() and side.isdecimal():
            side = int(side)
    else:
        name, side = token, "auto"
    if not name or _ID_RE.fullmatch(name) is None:
        raise ValueError(f"Invalid connector target {raw!r}; expected 'ID' or 'ID:side'")
    if type(side) is int or (isinstance(side, str) and (side == "auto" or side in _CONNECT_SIDES)):
        return name, side
    raise ValueError(
        f"Invalid connector side {side!r}; use auto, top, right, bottom, left or a numeric site index"
    )


def _connect_sites_box(sites: list[tuple[float, float]]) -> tuple[float, float, float, float, float, float]:
    xs = [p[0] for p in sites]
    ys = [p[1] for p in sites]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    return x0, y0, x1, y1, (x0 + x1) / 2.0, (y0 + y1) / 2.0


def _connect_side_index(sites: list[tuple[float, float]], side: str) -> int:
    axis, sign = _CONNECT_SIDES[side]
    transverse = [pt[1 - axis] for pt in sites]
    middle = (min(transverse) + max(transverse)) / 2.0
    return min(
        range(len(sites)),
        key=lambda i: (round(-sign * sites[i][axis], 6), round(abs(transverse[i] - middle), 6)),
    )


def _connect_auto_sides(
    sites_a: list[tuple[float, float]],
    sites_b: list[tuple[float, float]],
) -> tuple[str, str]:
    ax0, ay0, ax1, ay1, acx, acy = _connect_sites_box(sites_a)
    bx0, by0, bx1, by1, bcx, bcy = _connect_sites_box(sites_b)
    if bx0 >= ax1 - 1.0:
        return "right", "left"
    if ax0 >= bx1 - 1.0:
        return "left", "right"
    if by0 >= ay1 - 1.0:
        return "bottom", "top"
    if ay0 >= by1 - 1.0:
        return "top", "bottom"
    dx, dy = bcx - acx, bcy - acy
    if abs(dx) >= abs(dy):
        return ("right", "left") if dx >= 0 else ("left", "right")
    return ("bottom", "top") if dy >= 0 else ("top", "bottom")


def _connect_nearest_index(sites: list[tuple[float, float]], point: tuple[float, float]) -> int:
    px, py = point
    return min(range(len(sites)), key=lambda i: round(math.hypot(sites[i][0] - px, sites[i][1] - py), 6))


def _resolve_connect_style(raw: str | None) -> str:
    if raw is None or not raw.strip():
        return "straightConnector1"
    key = raw.strip()
    if key in _CONNECT_STYLES:
        return _CONNECT_STYLES[key]
    if key in CONNECTOR_PRESET_TYPES:
        return key
    raise ValueError(
        f"Unknown data-pptx-style {raw!r}; use 'straight', 'elbow', 'curved', or an Office connector preset"
    )


def _expand_connect_shorthands(
    svg_text: str,
    *,
    tolerant: bool,
) -> tuple[str, ExpandStats, list[dict[str, str]]]:
    """Expand inline ``<g data-pptx-connect="A -> B" .../>`` into bound native connectors."""
    if CONNECT_SHORTHAND_ATTR not in svg_text:
        return svg_text, ExpandStats(), []

    source = svg_text.encode("utf-8")
    parser = ET.XMLParser(
        encoding="UTF-8", target=ET.TreeBuilder(insert_comments=True, insert_pis=True),
    )
    root = ET.fromstring(source, parser=parser)
    connect_elems = [elem for elem in root.iter() if is_connect_shorthand(elem, root=root)]
    if not connect_elems:
        return svg_text, ExpandStats(), []

    parents_by_id = {id(child): parent for parent in root.iter() for child in parent}
    parents_by_el = {child: parent for parent in root.iter() for child in parent}
    id_counts = Counter(node.get("id") for node in root.iter() if node.get("id"))
    duplicate_ids = {nid for nid, count in id_counts.items() if count > 1}
    targets_use = _local_use_targets(root)
    used_ids = set(id_counts) | targets_use
    by_id = {node.get("id"): node for node in root.iter() if node.get("id")}

    marker_cache: dict[tuple[str, str, str, str], str] = {}
    new_marker_xml: list[str] = []
    inject_ids: dict[ET.Element, str] = {}
    fragments: dict[ET.Element, str] = {}
    items_meta: list[dict[str, object]] = []
    warnings: list[dict[str, str]] = []

    def alloc_prefixed(prefix: str) -> str:
        n = 1
        while f"{prefix}-{n}" in used_ids:
            n += 1
        cid = f"{prefix}-{n}"
        used_ids.add(cid)
        return cid

    def ensure_marker(name: str, stroke_raw: str, size: str, stroke_opacity: str) -> str:
        kind = _FRIENDLY_MARKERS[name]
        parsed = parse_svg_color(stroke_raw)
        hex_rgb = parsed[0] if isinstance(parsed, tuple) else parsed
        if not hex_rgb:
            raise ValueError(f"Friendly marker {name!r} requires a hex stroke color, got {stroke_raw!r}")
        color = f"#{str(hex_rgb).upper()}"
        key = (kind, size, color, stroke_opacity)
        if key not in marker_cache:
            _, frag = _build_arrow_marker(
                ET.Element("end", type=kind, w=size, len=size),
                color, id_prefix="", seq=[0], reversed_=False,
            )
            mk = ET.fromstring(frag)
            mk_id = alloc_prefixed("marker")
            mk.set("id", mk_id)
            mk.set("orient", "auto-start-reverse")
            if stroke_opacity != "1":
                mk[0].set("stroke-opacity" if kind == "arrow" else "fill-opacity", stroke_opacity)
            new_marker_xml.append(ET.tostring(mk, encoding="unicode"))
            marker_cache[key] = f"url(#{mk_id})"
        return marker_cache[key]

    def lookup_target(name: str) -> tuple[str, list[tuple[float, float]]]:
        if name not in by_id:
            raise ValueError(f"Missing connector target {name!r}")
        el = by_id[name]
        sites = connection_sites(el, parents_by_id)
        if not sites and _local_name(el.tag) == "g":
            best_el = None
            best_sites = None
            best_area = -1.0
            for desc in el.iter():
                if desc is el or _local_name(desc.tag) in ("defs", "metadata", "clipPath", "mask", "filter"):
                    continue
                cand = connection_sites(desc, parents_by_id)
                if not cand:
                    continue
                x0, y0, x1, y1, _, _ = _connect_sites_box(cand)
                area = max(x1 - x0, 1.0) * max(y1 - y0, 1.0)
                if area > best_area:
                    best_area = area
                    best_el = desc
                    best_sites = cand
            if best_el is not None and best_sites is not None:
                existing_id = best_el.get("id") or inject_ids.get(best_el)
                if existing_id:
                    name = existing_id
                else:
                    new_id = alloc_prefixed(f"{name}-shape")
                    inject_ids[best_el] = new_id
                    by_id[new_id] = best_el
                    name = new_id
                sites = best_sites
        if not sites:
            raise ValueError(f"Target {name!r} has no native connection sites (bind a preset, rect, circle, or ellipse)")
        return name, sites

    for elem in connect_elems:
        try:
            _check_reuse(elem, root, parents_by_el, targets_use)
            tag = _local_name(elem.tag)
            if tag != "g":
                raise ValueError(f"{CONNECT_SHORTHAND_ATTR} is supported only on <g>, got <{tag}>")
            if list(elem) or (elem.text or "").strip():
                raise ValueError(f"{CONNECT_SHORTHAND_ATTR} <g> must be empty")
            _check_unexpected_attrs(elem, _CONNECT_ALLOWED_ATTRS, is_clip=False)
            raw_fill = (elem.get("fill") or "none").strip()
            if raw_fill != "none":
                raise ValueError(f"{CONNECT_SHORTHAND_ATTR} connectors must use fill='none' or omit fill")

            raw_id = elem.get("id")
            if raw_id is not None:
                if _ID_RE.fullmatch(raw_id) is None:
                    raise ValueError(f"Invalid SVG id {raw_id!r}")
                if raw_id in duplicate_ids:
                    raise ValueError(f"Duplicate SVG id {raw_id!r} in document")
            preset = _resolve_connect_style(elem.get("data-pptx-style"))
            element_id = raw_id if raw_id else _allocate_id(preset, used_ids)

            raw_conn = (elem.get(CONNECT_SHORTHAND_ATTR) or "").strip()
            endpoints = re.split(r"\s*->\s*", raw_conn)
            if len(endpoints) != 2 or not endpoints[0] or not endpoints[1]:
                raise ValueError(
                    f"Invalid {CONNECT_SHORTHAND_ATTR}={raw_conn!r}; expected 'start_id -> end_id'"
                )
            s_raw_name, s_side = _parse_connect_endpoint(endpoints[0])
            e_raw_name, e_side = _parse_connect_endpoint(endpoints[1])
            s_name, s_sites = lookup_target(s_raw_name)
            e_name, e_sites = lookup_target(e_raw_name)

            if s_side == "auto" and e_side == "auto":
                s_side, e_side = _connect_auto_sides(s_sites, e_sites)

            def resolve_idx(t_name: str, side: int | str, sites: list[tuple[float, float]]) -> int:
                idx = _connect_side_index(sites, side) if isinstance(side, str) else side
                if not 0 <= idx < len(sites):
                    raise ValueError(f"Target {t_name!r} has invalid site {idx}, use 0..{len(sites) - 1}")
                return idx

            if s_side == "auto":
                e_idx = resolve_idx(e_name, e_side, e_sites)
                s_idx = _connect_nearest_index(s_sites, e_sites[e_idx])
            elif e_side == "auto":
                s_idx = resolve_idx(s_name, s_side, s_sites)
                e_idx = _connect_nearest_index(e_sites, s_sites[s_idx])
            else:
                s_idx = resolve_idx(s_name, s_side, s_sites)
                e_idx = resolve_idx(e_name, e_side, e_sites)

            parent_el = parents_by_id.get(id(elem))
            a, b, c, d, tx, ty = (
                accumulated_transform_matrix(parent_el, parents_by_id)
                if parent_el is not None and parent_el is not root
                else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
            )
            det = a * d - b * c
            if abs(det) < 1e-12:
                raise ValueError("Connector ancestor transform is singular")
            inv = (d / det, -b / det, -c / det, a / det, 0.0, 0.0)
            x1, y1 = transform_point(inv, s_sites[s_idx][0] - tx, s_sites[s_idx][1] - ty)
            x2, y2 = transform_point(inv, e_sites[e_idx][0] - tx, e_sites[e_idx][1] - ty)
            dx = x2 - x1 if round((x2 - x1) * EMU_PER_PX) else 0.0
            dy = y2 - y1 if round((y2 - y1) * EMU_PER_PX) else 0.0
            if dx == 0.0 and dy == 0.0:
                raise ValueError("Connector endpoints coincide; choose distinct targets or sides")
            cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            frame = (cx - abs(dx) / 2.0, cy - abs(dy) / 2.0, abs(dx), abs(dy))
            inverse = preset == "lineInv"
            flip_x = dx < 0
            flip_y = dy > 0 if inverse else dy < 0

            stroke = (elem.get("stroke") or "#333333").strip()
            if stroke == "none":
                raise ValueError(f"{CONNECT_SHORTHAND_ATTR} requires a visible stroke color")
            style: dict[str, str] = {"fill": "none", "stroke": stroke}
            for attr_name in _STYLE_ATTRS:
                if attr_name in {"fill", "stroke"}:
                    continue
                if attr_name in elem.attrib:
                    style[attr_name] = elem.attrib[attr_name].strip()
            style.setdefault("stroke-width", "1.5")
            marker_size = (elem.get("data-pptx-marker-size") or "med").strip()
            if marker_size not in SIZE_BUCKET:
                raise ValueError("data-pptx-marker-size must be sm, med, or lg")
            stroke_opacity = style.get("stroke-opacity", "1")
            for attr_name in MARKER_ATTRS:
                if attr_name not in elem.attrib:
                    continue
                mval = elem.attrib[attr_name].strip()
                if not mval or mval == "none":
                    continue
                if mval in _FRIENDLY_MARKERS:
                    style[attr_name] = ensure_marker(mval, stroke, marker_size, stroke_opacity)
                else:
                    style[attr_name] = _normalize_marker(mval)

            adjustments = _extract_adjustments(elem)
            filter_id = _extract_filter_id(elem.get("filter"))
            shape_name = elem.get("data-pptx-shape-name")
            fragment = render_preset_shape_fragment(
                preset,
                frame,
                adjustments=adjustments,
                object_kind="connector",
                element_id=element_id,
                name=shape_name.strip() if shape_name is not None else None,
                style=style,
                filter_id=filter_id,
                start_target=(s_name, s_idx),
                end_target=(e_name, e_idx),
            )
            if flip_x or flip_y:
                sx, sy = (-1 if flip_x else 1), (-1 if flip_y else 1)
                mat = f"matrix({_fmt_num(sx)} 0 0 {_fmt_num(sy)} {_fmt_num(cx * (1 - sx))} {_fmt_num(cy * (1 - sy))})"
                idx_gt = fragment.index(">")
                fragment = fragment[:idx_gt] + f' transform="{mat}"' + fragment[idx_gt:]
            fragments[elem] = fragment
            items_meta.append(
                _expanded_item_meta("shape", element_id, preset, frame, object_kind="connector")
            )
        except (ValueError, OverflowError) as exc:
            if not tolerant:
                raise ValueError(f"{_element_label(elem)}: {exc}") from exc
            warnings.append({
                "preset": (elem.get("data-pptx-style") or "straight").strip(),
                "element_id": elem.get("id") or "",
                "reason": str(exc),
            })

    if not fragments:
        return svg_text, ExpandStats(), warnings

    target_set = set(fragments.keys()) | set(inject_ids.keys())
    defs_el = next((c for c in root if is_svg_element(c, "defs", root=root)), None)
    if new_marker_xml and defs_el is not None:
        target_set.add(defs_el)
    span_targets = [el for el in root.iter() if el in target_set]
    spans = svg_element_spans(source, root, span_targets, "Connector shorthands")

    edits: list[tuple[int, int, bytes]] = []
    for elem, fragment in fragments.items():
        span = spans[elem]
        final_frag = _restore_metadata(fragment, elem, span.namespace)
        edits.append((span.start, span.end, _format_fragment(source, span.start, final_frag)))
    for desc, new_id in inject_ids.items():
        span = spans[desc]
        tag_bytes = source[span.start:span.end]
        m = re.match(rb"^<\s*[A-Za-z_][A-Za-z0-9_.:-]*", tag_bytes)
        if not m:
            raise ValueError(f"Cannot inject id={new_id!r} on target shape")
        pos = span.start + m.end()
        edits.append((pos, pos, f' id="{new_id}"'.encode("utf-8")))
    if new_marker_xml:
        marker_block = ("\n  " + "\n  ".join(new_marker_xml) + "\n").encode("utf-8")
        if defs_el is not None:
            defs_span = spans[defs_el]
            defs_bytes = source[defs_span.start:defs_span.end]
            close_idx = defs_bytes.rfind(b"</")
            if close_idx > 0:
                pos = defs_span.start + close_idx
                edits.append((pos, pos, marker_block))
            else:
                # Self-closing <defs/>
                open_end = defs_bytes.rfind(b"/>")
                pos = defs_span.start + open_end
                edits.append((pos, defs_span.end, b">" + marker_block + b"</defs>"))
        else:
            svg_open = re.search(rb"<svg\b[^>]*>", source)
            if not svg_open:
                raise ValueError("Cannot locate root <svg> tag for marker <defs>")
            pos = svg_open.end()
            edits.append((pos, pos, b"\n  <defs>" + marker_block + b"  </defs>"))

    edits.sort(key=lambda e: (e[0], e[1]))
    parts: list[bytes] = []
    cursor = 0
    for start, end, repl in edits:
        if start < cursor:
            raise ValueError("Overlapping byte edits while expanding connector shorthands")
        parts.append(source[cursor:start])
        parts.append(repl)
        cursor = end
    parts.append(source[cursor:])
    expanded = b"".join(parts).decode("utf-8")
    return expanded, ExpandStats(shapes=len(fragments), clips=0, items=tuple(items_meta)), warnings


def expand_preset_shorthands_in_svg_text(
    svg_text: str,
    *,
    tolerant: bool = False,
) -> tuple[str, ExpandStats, list[dict[str, str]]]:
    """Expand real shorthand elements or report individual failures in Live Preview."""
    has_preset = PRESET_SHORTHAND_ATTR in svg_text
    has_connect = CONNECT_SHORTHAND_ATTR in svg_text
    if not has_preset and not has_connect and "<!DOCTYPE" not in svg_text:
        return svg_text, ExpandStats(), []

    expanded = svg_text
    total_shapes = 0
    total_clips = 0
    all_items: list[dict[str, object]] = []
    all_warnings: list[dict[str, str]] = []

    if has_preset or "<!DOCTYPE" in expanded:
        source = expanded.encode("utf-8")
        try:
            parser = ET.XMLParser(
                encoding="UTF-8", target=ET.TreeBuilder(insert_comments=True, insert_pis=True),
            )
            root = ET.fromstring(source, parser=parser)
            preset_only = [
                el for el in root.iter()
                if el.get(PRESET_SHORTHAND_ATTR) is not None and is_svg_element(el, root=root)
            ]
            spans = svg_element_spans(source, root, preset_only, "Preset shorthands")
        except (ET.ParseError, ValueError) as exc:
            if tolerant:
                return svg_text, ExpandStats(), [
                    {"preset": "", "element_id": "", "reason": f"SVG parse error: {exc}"}
                ]
            raise ValueError(f"Invalid SVG XML: {exc}") from exc
        if spans:
            fragments, stats, warnings = _render_shorthands(root, tolerant=tolerant, spans=spans)
            parts: list[bytes] = []
            cursor = 0
            for elem, fragment in fragments.items():
                span = spans[elem]
                parts.append(source[cursor:span.start])
                parts.append(_format_fragment(source, span.start, fragment))
                cursor = span.end
            parts.append(source[cursor:])
            expanded = b"".join(parts).decode("utf-8")
            total_shapes += stats.shapes
            total_clips += stats.clips
            all_items.extend(stats.items)
            all_warnings.extend(warnings)

    if CONNECT_SHORTHAND_ATTR in expanded:
        try:
            expanded, conn_stats, conn_warnings = _expand_connect_shorthands(expanded, tolerant=tolerant)
        except (ET.ParseError, ValueError) as exc:
            if tolerant:
                return expanded, ExpandStats(
                    shapes=total_shapes, clips=total_clips, items=tuple(all_items),
                ), all_warnings + [{"preset": "", "element_id": "", "reason": str(exc)}]
            raise
        total_shapes += conn_stats.shapes
        all_items.extend(conn_stats.items)
        all_warnings.extend(conn_warnings)

    combined = ExpandStats(shapes=total_shapes, clips=total_clips, items=tuple(all_items))
    if not combined.total:
        return expanded, combined, all_warnings

    if not tolerant:
        try:
            result = ET.fromstring(expanded)
        except ET.ParseError as exc:
            raise ValueError(f"Expanded SVG is invalid: {exc}") from exc
        reject_preset_shorthands(result)
        errors = validate_authored_preset_tree(result)
        if errors:
            raise ValueError("Invalid expanded preset: " + "; ".join(errors))
        if has_connect:
            resolve_connector_targets(result)
    return expanded, combined, all_warnings


def expand_preset_shorthands_in_file(
    svg_path: Path,
    *,
    dry_run: bool = False,
) -> ExpandStats:
    """Expand only if the SVG still matches the exact bytes we parsed."""
    reject_svg_symlinks(svg_path)
    original = svg_path.read_bytes()
    expanded, stats, _warnings = expand_preset_shorthands_in_svg_text(original.decode("utf-8"))
    if stats.total and not dry_run:
        guarded_svg_replace(
            svg_path, hashlib.sha256(original).hexdigest(), expanded.encode("utf-8"),
            sync_slide_hashes=True,
        )
    return stats


def resolve_expand_targets(paths: list[str] | tuple[str, ...]) -> list[Path]:
    """Resolve CLI paths (project dirs, SVG dirs, or SVG files) to sorted SVG paths."""
    resolved: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        p = Path(raw)
        reject_svg_symlinks(p)
        if not p.exists():
            raise ValueError(f"Path not found: {raw}")
        if p.is_file():
            if p.suffix.lower() != ".svg":
                raise ValueError(f"Expected an .svg file or directory, got: {raw}")
            candidates = [p]
        else:
            svg_out = p / "svg_output"
            reject_svg_symlinks(svg_out)
            target_dir = svg_out if svg_out.is_dir() else p
            candidates = sorted(target_dir.glob("*.svg"))
        for candidate in candidates:
            reject_svg_symlinks(candidate)
            if not candidate.is_file():
                continue
            key = candidate.resolve()
            if key not in seen:
                seen.add(key)
                resolved.append(candidate)
    return resolved
