#!/usr/bin/env python3
"""
PPT Master - Slide Delivery Checks

Check PresentationML sequences, slide size metadata and DrawingML geometry
during the package XML inventory. See scripts/docs/svg-pipeline.md.

Usage:
    Import check_markup from the delivery checker.

Examples:
    check_markup(part, root, errors, advisories)

Dependencies:
    Standard library and shared OOXML helpers.
"""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from pptx_animations import validate_slide_animation_structure
from pptx_ooxml.ooxml import NS
from pptx_shapes import CXNSP_PRESET_TYPES, get_preset_registry
from pptx_shapes.formula import OOXML_COORDINATE_MAX, OOXML_COORDINATE_MIN, build_builtin_guides
from pptx_transitions import MAX_OOXML_UNSIGNED_INT
from svg_to_pptx.canvas_contract import (
    PPTX_SLIDE_EMU_MAX,
    PPTX_SLIDE_EMU_MIN,
    SCREEN_RATIOS,
    slide_size_type,
)

from . import issue


_A = f"{{{NS['a']}}}"
_P = f"{{{NS['p']}}}"
_ENDPOINTS = (_A + "stCxn", _A + "endCxn")
_SEQUENCES = {
    _P + "sld": ("cSld", "clrMapOvr", "transition", "timing", "extLst"),
    _P + "cTn": ("stCondLst", "endCondLst", "endSync", "iterate", "childTnLst", "subTnLst"),
    _P + "seq": ("cTn", "prevCondLst", "nextCondLst"),
    _P + "animEffect": ("cBhvr", "progress"),
}
_COORDINATES = {
    _A + "off": ("x", "y"), _A + "chOff": ("x", "y"), _A + "pt": ("x", "y"),
    _A + "ext": ("cx", "cy"), _A + "chExt": ("cx", "cy"), _A + "path": ("w", "h"),
}
_BUILTIN_GUIDES = frozenset(build_builtin_guides(1, 1))


def _integer(raw: str | None) -> int | None:
    if raw is None or not re.fullmatch(r"[+-]?[0-9]+", raw.strip()):
        return None
    try:
        return int(raw)
    except ValueError:
        return None  # Python's digit limit already exceeds the coordinate range.


def _check_size(part: str, size: ET.Element, errors: list, advisories: list) -> None:
    width, height = _integer(size.get("cx")), _integer(size.get("cy"))
    if (
        width is None or height is None
        or not PPTX_SLIDE_EMU_MIN <= width <= PPTX_SLIDE_EMU_MAX
        or not PPTX_SLIDE_EMU_MIN <= height <= PPTX_SLIDE_EMU_MAX
    ):
        errors.append(issue(
            "slide_invalid_size", "Set p:sldSz dimensions to valid integer slide sizes in EMU.",
            part=part, cx=size.get("cx"), cy=size.get("cy"),
        ))
        return
    preset = size.get("type")
    expected = slide_size_type(width, height)
    if preset in SCREEN_RATIOS and preset != expected:
        advisories.append(issue(
            "slide_size_type_mismatch", f"p:sldSz type {preset} conflicts with {width} x {height} EMU.",
            part=part, declared=preset, expected=expected, cx=width, cy=height,
        ))


def _check_sequence(part: str, node: ET.Element, errors: list) -> None:
    order = _SEQUENCES[node.tag]
    children = [child.tag[len(_P):] for child in node if child.tag.startswith(_P)]
    # Every listed child occurs at most once. Only cTn has no required first child.
    required = node.tag != _P + "cTn"
    if children != [tag for tag in order if tag in children] or (required and order[0] not in children):
        name = node.tag[len(_P):]
        errors.append(issue(
            "slide_child_order" if name == "sld" else "timing_child_order",
            f"Invalid p:{name} children. Follow the sequence {', '.join(order)}.",
            part=part, element=name, children=children, id=node.get("id"),
        ))


def _check_coordinates(part: str, node: ET.Element, guides: frozenset[str], errors: list) -> None:
    # a:ext in an extension list is unrelated to an xfrm extent.
    if node.tag == _A + "ext" and "uri" in node.attrib:
        return
    attributes = _COORDINATES[node.tag]
    minimum = OOXML_COORDINATE_MIN if attributes[0] == "x" else 0
    for attr in attributes:
        raw = node.get(attr)
        if raw is None and node.tag == _A + "path":  # Optional local coordinate space.
            continue
        if node.tag == _A + "pt" and raw in guides:
            continue
        number = _integer(raw)
        if number is None or not minimum <= number <= OOXML_COORDINATE_MAX:
            name = node.tag[len(_A):]
            errors.append(issue(
                "drawing_invalid_emu",
                f"Use an integer in {minimum}..{OOXML_COORDINATE_MAX} for a:{name}/@{attr}.",
                part=part, element=name, attribute=attr, value=raw,
            ))


def _site_count(shape: ET.Element) -> int | None:
    """Count declared sites when the target supplies its own geometry."""
    preset = shape.find("p:spPr/a:prstGeom", NS)
    if preset is not None:
        name = preset.get("prst", "")
        registry = get_preset_registry()
        return len(registry.get(name).connections) if name in registry else 0
    custom = shape.find("p:spPr/a:custGeom", NS)
    return len(custom.findall("a:cxnLst/a:cxn", NS)) if custom is not None else None


def _check_connector_preset(part: str, connector: ET.Element, errors: list) -> None:
    """Reject preset geometries that PowerPoint repairs on p:cxnSp."""
    preset = connector.find("p:spPr/a:prstGeom", NS)
    if preset is None:
        return
    prst = preset.get("prst", "")
    if prst not in CXNSP_PRESET_TYPES:
        nv = connector.find("p:nvCxnSpPr/p:cNvPr", NS)
        errors.append(issue(
            "slide_connector_preset",
            f"Use a PowerPoint connector preset on p:cxnSp, not {prst!r}.",
            part=part,
            connector_id=nv.get("id") if nv is not None else None,
            preset=prst,
        ))


def _check_connections(part: str, root: ET.Element, endpoints: list[ET.Element], errors: list) -> None:
    """Resolve forward and backward references against actual shapes on this slide."""
    shapes = {}
    for shape in root.iterfind("p:cSld/p:spTree//p:sp", NS):
        nv = shape.find("p:nvSpPr/p:cNvPr", NS)
        shape_id = _integer(nv.get("id")) if nv is not None else None
        if shape_id is not None and 1 <= shape_id <= MAX_OOXML_UNSIGNED_INT:
            shapes[shape_id] = shape

    owners = {}
    for connector in root.iterfind("p:cSld/p:spTree//p:cxnSp/p:nvCxnSpPr", NS):
        nv = connector.find("p:cNvPr", NS)
        connector_id = nv.get("id") if nv is not None else None
        tags = []
        for end in connector.iterfind("p:cNvCxnSpPr/*", NS):
            if end.tag in _ENDPOINTS:
                owners[end] = connector_id
                tags.append(end.tag)
        if tags != [tag for tag in _ENDPOINTS if tag in tags]:
            errors.append(issue(
                "slide_connector_order", "Use at most one a:stCxn followed by at most one a:endCxn.",
                part=part, connector_id=connector_id, children=[tag[len(_A):] for tag in tags],
            ))

    for end in endpoints:
        name = end.tag[len(_A):]
        details = dict(part=part, connector_id=owners.get(end), endpoint=name, target_id=end.get("id"))
        if end not in owners:
            errors.append(issue(
                "slide_connector_parent", f"Place a:{name} in p:cxnSp/p:nvCxnSpPr/p:cNvCxnSpPr.", **details,
            ))
        shape = shapes.get(_integer(end.get("id")))
        if shape is None:
            errors.append(issue(
                "slide_connector_target", f"Point a:{name}/@id to a p:sp on the same slide.", **details,
            ))
        site = _integer(end.get("idx"))
        count = _site_count(shape) if shape is not None else None
        if site is None or not 0 <= site <= MAX_OOXML_UNSIGNED_INT or (count is not None and site >= count):
            errors.append(issue(
                "slide_connector_site", f"Set a:{name}/@idx to a valid zero-based connection site.",
                **details, idx=end.get("idx"), site_count=count,
            ))


def check_markup(
    part: str, root: ET.Element, errors: list[dict[str, object]], advisories: list[dict[str, object]],
) -> None:
    """Check each XML part once, including slides with nonstandard part names."""
    if root.tag == _P + "presentation":
        for size in root.findall("p:sldSz", NS):
            _check_size(part, size, errors, advisories)
    if root.tag == _P + "sld" and not re.fullmatch(r"ppt/slides/slide\d+\.xml", part):
        # The package animation validator covers numbered slides, even without timing.
        for message in validate_slide_animation_structure(root):
            errors.append(issue("invalid_animation_structure", f"{part}: {message}", part=part))

    endpoints = []
    pending = [(root, frozenset())]
    while pending:
        node, guides = pending.pop()
        if node.tag == _A + "custGeom":
            # Adjust points can also use shape-local or built-in guide names.
            guides = _BUILTIN_GUIDES.union(g.attrib["name"] for g in node.iter(_A + "gd") if g.get("name"))
        elif node.tag in _COORDINATES:
            _check_coordinates(part, node, guides, errors)
        elif node.tag == _A + "srgbClr" and not re.fullmatch(r"[0-9a-fA-F]{6}", node.get("val", "")):
            errors.append(issue(
                "drawing_invalid_color", "Use six hexadecimal digits for a:srgbClr/@val.",
                part=part, value=node.get("val"),
            ))
        elif node.tag in _SEQUENCES:
            _check_sequence(part, node, errors)
        elif node.tag == _P + "cxnSp":
            _check_connector_preset(part, node, errors)
        elif node.tag in _ENDPOINTS:
            endpoints.append(node)
        pending.extend((child, guides) for child in reversed(node))
    if endpoints and root.tag == _P + "sld":
        _check_connections(part, root, endpoints, errors)
