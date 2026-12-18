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
from pptx_shapes.formula import OOXML_COORDINATE_MAX, OOXML_COORDINATE_MIN, build_builtin_guides
from svg_to_pptx.canvas_contract import (
    PPTX_SLIDE_EMU_MAX,
    PPTX_SLIDE_EMU_MIN,
    SCREEN_RATIOS,
    slide_size_type,
)

from . import issue


_A = f"{{{NS['a']}}}"
_P = f"{{{NS['p']}}}"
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
        pending.extend((child, guides) for child in reversed(node))
