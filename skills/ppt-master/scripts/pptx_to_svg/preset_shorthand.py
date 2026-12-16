#!/usr/bin/env python3
"""
PPT Master - Declarative Preset Shorthand Expander

Expand concise inline SVG preset shorthands (``<rect data-pptx-preset="..."/>``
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
from xml.parsers import expat

from pptx_shapes import CONNECTOR_PRESET_TYPES
from svg_write_guard import guarded_svg_replace, reject_svg_symlinks

from .preset_authoring import (
    _ADJUSTMENT_PREFIX,
    _EDITOR_ANNOTATION_ATTRS,
    _ID_RE,
    _STYLE_ATTRS,
    _TEMPLATE_ATOM_ATTRS,
    render_preset_clip_path_fragment,
    render_preset_shape_fragment,
    validate_authored_preset_tree,
)
from .preset_svg_markup import MARKER_ATTRS, attrs_to_xml


PRESET_SHORTHAND_ATTR = "data-pptx-preset"
_SVG_NS = "http://www.w3.org/2000/svg"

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
    """Counts of expanded preset shorthands within one SVG document."""

    shapes: int = 0
    clips: int = 0

    @property
    def total(self) -> int:
        return self.shapes + self.clips


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _element_label(elem: ET.Element) -> str:
    tag = _local_name(elem.tag)
    elem_id = elem.get("id")
    preset = (elem.get(PRESET_SHORTHAND_ATTR) or "").strip()
    parts = [tag]
    if elem_id:
        parts.append(f'id="{elem_id}"')
    if preset:
        parts.append(f'{PRESET_SHORTHAND_ATTR}="{preset}"')
    return f"<{' '.join(parts)}>"


def is_svg_element(elem: ET.Element) -> bool:
    """Include SVG and legacy unqualified elements, excluding foreign XML."""
    tag = elem.tag
    return isinstance(tag, str) and (not tag.startswith("{") or tag.startswith(f"{{{_SVG_NS}}}"))


def is_preset_shorthand(elem: ET.Element) -> bool:
    """Recognize SVG and legacy unqualified input, never foreign XML metadata."""
    return elem.get(PRESET_SHORTHAND_ATTR) is not None and is_svg_element(elem)


def find_preset_shorthands(root: ET.Element) -> list[ET.Element]:
    """Find all unexpanded SVG presets, including invalid tags and empty values."""
    return [elem for elem in root.iter() if is_preset_shorthand(elem)]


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


@dataclass
class _Span:
    start: int
    namespace: str | None
    end: int = 0


def _shorthand_spans(source: bytes, root: ET.Element) -> dict[ET.Element, _Span]:
    """Pair Expat's UTF-8 byte offsets with the full namespace-resolved tree."""
    elements = iter(elem for elem in root.iter() if isinstance(elem.tag, str))
    parser = expat.ParserCreate("UTF-8", "}")
    spans: dict[ET.Element, _Span] = {}
    stack: list[ET.Element] = []
    defaults = [""]
    declared_default: str | None = None

    def declare(prefix: str | None, uri: str | None) -> None:
        nonlocal declared_default
        if prefix is None:
            declared_default = uri or ""

    def start(name: str, attrs: dict[str, str]) -> None:
        nonlocal declared_default
        elem = next(elements, None)
        tag = "{" + name if "}" in name else name
        if elem is None or elem.tag != tag or elem.get(PRESET_SHORTHAND_ATTR) != attrs.get(PRESET_SHORTHAND_ATTR):
            raise ValueError("SVG element order or attributes differ between XML parsers")
        if is_preset_shorthand(elem):
            offset = parser.CurrentByteIndex
            if not source.startswith(b"<", offset):
                raise ValueError("Preset shorthands must be literal SVG elements, not XML entities")
            # Generated fragments are unprefixed. Restore a namespace binding
            # if the replaced tag used a prefix or supplied its own default.
            namespace = _SVG_NS if tag.startswith("{") else ""
            spans[elem] = _Span(offset, namespace if namespace != defaults[-1] else None)
        stack.append(elem)
        defaults.append(declared_default if declared_default is not None else defaults[-1])
        declared_default = None

    def end(_name: str) -> None:
        defaults.pop()
        span = spans.get(stack.pop())
        if span is None:
            return
        offset = parser.CurrentByteIndex
        # For an empty tag Expat points just past '/>', otherwise at '</'.
        if source[offset - 2:offset] != b"/>":
            if not source.startswith(b"</", offset):
                raise ValueError(f"Invalid SVG closing tag at byte {offset}")
            offset = source.index(b">", offset) + 1
        span.end = offset

    parser.StartNamespaceDeclHandler = declare
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        parser.Parse(source, True)
    except expat.ExpatError as exc:
        raise ValueError(f"Invalid SVG XML: {exc}") from exc
    if next(elements, None) is not None or stack or list(spans) != find_preset_shorthands(root):
        raise ValueError("Parsed SVG elements do not match preset shorthand byte offsets")
    return spans


def _local_use_targets(root: ET.Element) -> set[str]:
    return {
        href[1:]
        for elem in root.iter()
        if is_svg_element(elem) and _local_name(elem.tag) == "use"
        for name in ("href", "{http://www.w3.org/1999/xlink}href")
        if (href := elem.get(name, "").strip()).startswith("#")
    }


def _check_reuse(
    elem: ET.Element,
    parents: dict[ET.Element, ET.Element],
    targets: set[str],
) -> None:
    node = elem
    while node is not None:
        if is_svg_element(node) and (_local_name(node.tag) == "symbol" or node.get("id") in targets):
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
        for name in (*_TEMPLATE_ATOM_ATTRS, *_EDITOR_ANNOTATION_ATTRS)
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
) -> tuple[str, str]:
    """Validate one shorthand element and return ``(kind, canonical_fragment)``."""
    tag = _local_name(elem.tag)
    if tag not in {"rect", "clipPath"}:
        raise ValueError(
            f"{PRESET_SHORTHAND_ATTR} is supported only on <rect> (shapes/connectors) "
            f"and <clipPath> (image clips), got <{tag}>"
        )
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
        return "clip", fragment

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
    return "shape", fragment


def _render_shorthands(
    root: ET.Element,
    *,
    tolerant: bool,
    spans: dict[ET.Element, _Span] | None = None,
) -> tuple[dict[ET.Element, str], ExpandStats, list[dict[str, str]]]:
    """Validate source elements before either preview or disk serialization."""
    elements = find_preset_shorthands(root) if spans is None else spans.keys()
    if not elements:
        return {}, ExpandStats(), []
    id_counts = Counter(node.get("id") for node in root.iter() if node.get("id"))
    used_ids = set(id_counts)
    duplicate_ids = {nid for nid, count in id_counts.items() if count > 1}
    parents = {child: parent for parent in root.iter() for child in parent}
    targets = _local_use_targets(root)
    warnings: list[dict[str, str]] = []
    fragments: dict[ET.Element, str] = {}
    clips = 0
    for elem in elements:
        try:
            _check_reuse(elem, parents, targets)
            kind, fragment = _render_shorthand_element(
                elem, used_ids=used_ids, duplicate_ids=duplicate_ids,
            )
            # A standalone preview fragment needs its own namespace binding.
            namespace = _SVG_NS if elem.tag.startswith("{") else None
            if spans is not None:
                namespace = spans[elem].namespace
            fragments[elem] = _restore_metadata(fragment, elem, namespace)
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
    return fragments, ExpandStats(shapes=len(fragments) - clips, clips=clips), warnings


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


def expand_preset_shorthands_in_svg_text(
    svg_text: str,
    *,
    tolerant: bool = False,
) -> tuple[str, ExpandStats, list[dict[str, str]]]:
    """Expand real shorthand elements or report individual failures in Live Preview."""
    if PRESET_SHORTHAND_ATTR not in svg_text:
        return svg_text, ExpandStats(), []

    source = svg_text.encode("utf-8")
    try:
        parser = ET.XMLParser(
            encoding="UTF-8", target=ET.TreeBuilder(insert_comments=True, insert_pis=True),
        )
        root = ET.fromstring(source, parser=parser)
        spans = _shorthand_spans(source, root)
    except (ET.ParseError, ValueError) as exc:
        if tolerant:
            return svg_text, ExpandStats(), [
                {"preset": "", "element_id": "", "reason": f"SVG parse error: {exc}"}
            ]
        raise ValueError(f"Invalid SVG XML: {exc}") from exc
    if not spans:
        return svg_text, ExpandStats(), []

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
    if not tolerant:
        try:
            result = ET.fromstring(expanded)
        except ET.ParseError as exc:
            raise ValueError(f"Expanded SVG is invalid: {exc}") from exc
        reject_preset_shorthands(result)
        errors = validate_authored_preset_tree(result)
        if errors:
            raise ValueError("Invalid expanded preset: " + "; ".join(errors))
    return expanded, stats, warnings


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
        guarded_svg_replace(svg_path, hashlib.sha256(original).hexdigest(), expanded.encode("utf-8"))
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
