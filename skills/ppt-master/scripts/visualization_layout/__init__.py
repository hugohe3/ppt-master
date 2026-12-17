#!/usr/bin/env python3
"""
PPT Master - Data Visual SVG Fragments

Bind measured geometry to its native projection. See scripts/docs/data-visual.md.

Usage:
    Import render from visualization_layout.

Examples:
    python3 scripts/data_visual_svg.py render --input visual.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import json
from pathlib import Path
from xml.etree import ElementTree as ET

from compact_svg_styles import compact_svg_style_tree
from stamp_native_fallbacks import prepare_native_fallback_baselines
from svg_to_pptx.native_objects import validate_native_object_marker_with_warnings

from .spec import TABLES, parse


def verify(marker: ET.Element, root: ET.Element) -> None:
    """Apply both the fallback baseline and the native export projection gate."""
    findings = validate_native_object_marker_with_warnings(marker, document_root=root)
    if findings:
        raise ValueError(f"{marker.get('id')}: " + " | ".join(findings))


def build_group(data: dict) -> ET.Element:
    """Lay out a group before signing it in its final document context."""
    v = parse(data)
    if v.kind in TABLES:
        from .tables import table
        kind, payload = "table", table(v)
    else:
        from .charts import chart
        kind, payload = "chart", chart(v)
    if data.get("native", True):
        v.group.set("data-pptx-replace-with", kind)
        metadata = ET.Element("metadata", type="application/json")
        metadata.text = json.dumps({**payload, **data["frame"], "name": v.key},
                                   ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        v.group.insert(0, metadata)
    wrapper = ET.Element("svg")
    wrapper.append(v.group)
    compact_svg_style_tree(wrapper)
    # The group also works on pages whose font differs from this visual's.
    v.group.set("font-family", v.theme["font_family"])
    return v.group


def render(data: dict) -> str:
    """Produce a standalone, preflighted group in absolute slide coordinates."""
    group = build_group(data)
    svg = b"<svg>" + ET.tostring(group, encoding="utf-8") + b"</svg>"
    if data.get("native", True):
        svg, _, _, _ = prepare_native_fallback_baselines(svg, Path(data["key"] + ".svg"))
        root = ET.fromstring(svg)
        verify(root[0], root)
    else:
        ET.fromstring(svg)
    return svg[5:-6].decode("utf-8")
