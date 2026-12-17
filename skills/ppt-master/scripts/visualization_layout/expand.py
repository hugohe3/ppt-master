#!/usr/bin/env python3
"""
PPT Master - Declarative Chart and Table Expansion

Replace only explicitly selected XML elements, checking each completed host first.

Usage:
    Import expand from visualization_layout.expand.

Examples:
    python3 scripts/data_visual_svg.py expand projects/example

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx_to_svg.preset_shorthand import _check_reuse, _local_use_targets, resolve_expand_targets
from svg_to_pptx.canvas_contract import parse_project_viewbox
from svg_to_pptx.drawingml.styles import get_element_opacity
from svg_to_pptx.native_objects import stamp_native_fallback_baseline
from svg_write_guard import guarded_svg_batch
from svg_xml import is_svg_element, svg_element_spans

from . import build_group, verify

STUB = "data-pptx-visual-spec"
_XML_ENCODING_RE = re.compile(r"""<\?xml\s+[^?]*?encoding\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


def _fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON field {key!r}")
        result[key] = value
    return result


def load_spec(source: str) -> dict:
    """Keep duplicate fields from silently overwriting data."""
    value = json.loads(source, object_pairs_hook=_fields)
    if not isinstance(value, dict):
        raise ValueError("Expected one visual JSON object")
    return value


def _read_stub(elem, root, parents, targets):
    key = elem.get("id")
    if (not is_svg_element(elem, "g", root=root) or elem.get(STUB) != "1"
            or not key or set(elem.attrib) != {"id", STUB}
            or len(elem) != 1 or not is_svg_element(elem[0], "metadata", root=root)
            or elem[0].attrib != {"type": "application/json"} or len(elem[0])
            or (elem.text or "").strip() or (elem[0].tail or "").strip()):
        raise ValueError(f"{key}: expected a keyed visual stub with one JSON metadata child")
    try:
        _check_reuse(elem, root, parents, targets)
    except ValueError as exc:
        raise ValueError(f"{key}: place visual stubs outside <symbol> and local <use> targets") from exc
    data = load_spec(elem[0].text or "")
    parent = parents.get(elem)
    while parent is not None:
        if (parent is not root and not is_svg_element(parent, "g", root=root)
                or any(attr in parent.attrib for attr in ("transform", "data-pptx-replace-with", STUB))):
            raise ValueError(f"{key}: place absolute visual frames in untransformed slide groups")
        if data.get("native", True) and get_element_opacity(parent) is not None:
            raise ValueError(f"{key}: remove ancestor opacity or set native to false")
        parent = parents.get(parent)
    if data.setdefault("key", key) != key:
        raise ValueError(f"{key}: the JSON key must match the stub id")
    return data


def _prepare(source):
    # Splice UTF-8 fragments into the original bytes without rewriting the declaration.
    try:
        text = source.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Save the SVG as UTF-8 before expanding") from exc
    declared = _XML_ENCODING_RE.match(text)
    if "\x00" in text or (declared and declared.group(1).lower() != "utf-8"):
        raise ValueError("Save the SVG and its XML declaration as UTF-8 before expanding")
    root = ET.fromstring(source)
    if not is_svg_element(root, "svg"):
        raise ValueError("Expected an SVG document")
    stubs = [e for e in root.iter() if STUB in e.attrib]
    if not stubs:
        return source, 0
    spans = svg_element_spans(source, root, stubs, "Data visual stubs")
    canvas = parse_project_viewbox(root.get("viewBox")).pixel_dimensions
    parents = {child: parent for parent in root.iter() for child in parent}
    targets = _local_use_targets(root)
    groups = {}
    for elem, span in spans.items():
        data = _read_stub(elem, root, parents, targets)
        group = build_group(data, canvas=canvas)
        parent = parents[elem]
        if (parent is root and not root.get("style")
                and root.get("font-family") == group.get("font-family")):
            group.attrib.pop("font-family")
        if span.namespace is not None:
            group.set("xmlns", span.namespace)
        # Use the exporter's comment-free XML view for signing. Keep plot
        # comments and all unrelated source bytes in the published document.
        marker = ET.fromstring(ET.tostring(group, encoding="utf-8"))
        parent[list(parent).index(elem)] = marker
        groups[elem] = group, marker
    counts = Counter(e.get("id") for e in root.iter())
    chunks = []
    offset = 0
    for elem, (group, marker) in groups.items():
        for child in marker.iter():
            key = child.get("id")
            if key and counts[key] != 1:
                raise ValueError(f"Conflicting id in expanded page: {key}")
            if key in targets:
                raise ValueError(f"Generated id {key} would activate a local <use> reference")
        if marker.get("data-pptx-replace-with"):
            digest = stamp_native_fallback_baseline(marker, document_root=root)
            group.set("data-pptx-fallback-sha256", digest)
        span = spans[elem]
        chunks.extend((source[offset:span.start], ET.tostring(group, encoding="utf-8")))
        offset = span.end
    result = b"".join([*chunks, source[offset:]])
    host = ET.fromstring(result)
    keys = {e.get("id") for e in stubs}
    for elem in host.iter():
        if elem.get("id") in keys and elem.get("data-pptx-replace-with"):
            verify(elem, host)
    return result, len(stubs)


def expand(path: Path) -> dict:
    """Preflight the full selection before publishing any changed pages."""
    paths = resolve_expand_targets([str(path)])
    if not paths:
        raise ValueError(f"No SVG files in {path}")
    plans = []
    total = 0
    for svg in paths:
        original = svg.read_bytes()
        try:
            result, count = _prepare(original)
        except (ValueError, RuntimeError, ET.ParseError) as exc:
            exc.args = (f"{svg.name}: {exc}",)
            raise
        if count:
            total += count
            plans.append((svg, original, result))
    guarded_svg_batch(plans)
    return {"expanded": total, "changed": len(plans), "checked": len(paths)}
