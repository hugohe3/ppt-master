#!/usr/bin/env python3
"""
PPT Master - Native Connector Targets

Resolve slide-local SVG references and compare directed endpoints with the
Office preset's connection table before allocating DrawingML shape ids.

Usage:
    Import resolve_connector_targets for checker and export preflight.

Examples:
    targets = resolve_connector_targets(root)

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import math
import re
from xml.etree import ElementTree as ET

from pptx_shapes import CONNECTOR_PRESET_TYPES, get_preset_registry
from pptx_to_svg.preset_authoring import CONNECTOR_ENDPOINT_ATTRS, connector_target
from svg_xml import is_svg_element

from .utils import (
    accumulated_transform_matrix,
    is_thick_circle_shorthand,
    parse_svg_length,
    resolve_project_radii,
    svg_hidden_reason,
    transform_point,
)


STRAIGHT_PRESETS = frozenset({None, "line", "lineInv", "straightConnector1"})


def _frame(element):
    frame = re.split(r"[\s,]+", element.get("data-pptx-frame", "").strip())
    if len(frame) != 4:
        raise ValueError("Use data-pptx-frame with x y width height")
    return tuple(map(float, frame))


def connection_sites(
    element: ET.Element, parents: dict[int, ET.Element] | None = None,
) -> list[tuple[float, float]]:
    """Return page coordinates in Office site order for a native shape."""
    tag = element.tag.rsplit("}", 1)[-1]
    preset = element.get("data-pptx-prst")
    if element.get("data-pptx-object") not in (None, "shape"):
        return []
    if preset:
        if preset in CONNECTOR_PRESET_TYPES or tag not in ("g", "path", "rect", "ellipse", "circle"):
            return []
        if tag == "g" and element.get("data-pptx-object") != "shape":
            return []
        if tag == "g" and element.get("data-pptx-authoring") != "preset" and not any(
            child.get("data-pptx-part") == "geometry" for child in element
        ):
            return []
        x, y, w, h = _frame(element)
    elif tag == "rect":
        x, y, w, h = (parse_svg_length(element.get(k)) for k in ("x", "y", "width", "height"))
        rx, ry = resolve_project_radii(element)
        if rx and ry and min(rx, w / 2) != min(ry, h / 2):
            return []  # Elliptical corners compile to custom geometry without sites.
        preset = "roundRect" if rx and ry else "rect"
    elif tag in ("ellipse", "circle"):
        rx = parse_svg_length(element.get("r" if tag == "circle" else "rx"))
        ry = rx if tag == "circle" else parse_svg_length(element.get("ry"))
        if tag == "circle" and is_thick_circle_shorthand(
            element.get("stroke-dasharray"), element.get("stroke"), element.get("fill"),
            parse_svg_length(element.get("stroke-width"), 1), rx,
        ):
            return []
        x, y = parse_svg_length(element.get("cx")) - rx, parse_svg_length(element.get("cy")) - ry
        w, h, preset = 2 * rx, 2 * ry, "ellipse"
    else:
        return []
    if w <= 0 or h <= 0:
        return []
    adjustments = {key.removeprefix("data-pptx-av-"): value for key, value in element.attrib.items()
                   if key.startswith("data-pptx-av-")}
    registry = get_preset_registry()
    if preset not in registry:
        raise ValueError(f"Unknown connector target preset {preset!r}")
    geometry = registry.evaluate(preset, w, h, adjustments=adjustments)
    matrix = accumulated_transform_matrix(element, parents or {})
    return [transform_point(matrix, x + site.position.x, y + site.position.y)
            for site in geometry.connections]


def connection_tolerance(element: ET.Element) -> float:
    """Allow a route ending on the outer stroke and independent SVG rounding."""
    paint = next((c for c in element if c.get("data-pptx-part") == "geometry"), element)
    half = parse_svg_length(paint.get("stroke-width"), 1) / 2
    if paint.get("stroke", "none") == "none":
        half = 0
    if element.get("data-pptx-prst") == "diamond" and paint.get("stroke-linejoin") == "miter":
        _, _, w, h = _frame(element)
        if min(w, h) > 0:
            half *= math.hypot(w, h) / min(w, h)
    return half + 0.02


def _endpoint(element, end, parents):
    preset = element.get("data-pptx-prst")
    tag = element.tag.rsplit("}", 1)[-1]
    if tag == "line" and preset in STRAIGHT_PRESETS:
        suffix = "1" if end == "start" else "2"
        x, y = (parse_svg_length(element.get(axis + suffix)) for axis in ("x", "y"))
    elif preset in CONNECTOR_PRESET_TYPES and tag in ("g", "path"):
        if tag == "g" and element.get("data-pptx-authoring") != "preset":
            raise ValueError("Use a preset_shape_svg.py connector group or an SVG line")
        x, y, w, h = _frame(element)
        if end == "end":
            x += w
        if (end == "end") != (preset == "lineInv"):
            y += h
    else:
        raise ValueError("Use an SVG line or a native connector preset")
    return transform_point(accumulated_transform_matrix(element, parents), x, y)


def _require_slide_object(element, root, parents, label):
    if not is_svg_element(element, root=root) or svg_hidden_reason(element, parents):
        raise ValueError(f"{label} must be visible on the slide")
    current = element
    while current is not root:
        if current.get("data-pptx-layer") in {"master", "layout"}:
            raise ValueError(f"{label} must stay on the slide")
        current = parents[id(current)]
        if current is not root and current.tag.rsplit("}", 1)[-1] not in ("g", "a"):
            raise ValueError(f"{label} must be a slide shape outside definitions")


def resolve_connector_targets(root: ET.Element) -> dict[str, ET.Element]:
    """Validate authored attachments and collect the shapes to reserve in advance."""
    bound = [el for el in root.iter() if any(k in el.attrib for k in CONNECTOR_ENDPOINT_ATTRS)
             and is_svg_element(el, root=root)]
    if not bound:
        return {}
    parents = {id(child): parent for parent in root.iter() for child in parent}
    by_id = {}
    imported = {}
    for el in root.iter():
        if el.get("id"):
            by_id.setdefault(el.get("id"), []).append(el)
        if el.get("data-pptx-shape-id"):
            imported.setdefault((el.get("data-pptx-shape-scope", "slide"), el.get("data-pptx-shape-id")), el)

    targets = {}
    for el in bound:
        parent = parents.get(id(el))
        if el.get("data-pptx-part") == "geometry" and parent is not None and (
            parent.get("data-pptx-object") == "connector"
        ):
            # Imported semantic carriers inherit their object kind from the owner.
            if any(el.get(k) != parent.get(k) for k in CONNECTOR_ENDPOINT_ATTRS):
                raise ValueError("Connector group and geometry carrier endpoint bindings differ")
            continue
        for end in ("start", "end"):
            binding = connector_target(el.attrib, end)
            if binding is None:
                continue
            name, site = binding
            label = f"Connector {el.get('id', '<unnamed>')!r} {end} target {name!r}"
            if name.isdecimal():
                # Source refs are restored, detached or remapped by the round-trip
                # overlay. A numeric reference on an addition still needs a shape.
                scope = el.get(f"data-pptx-{end}-shape-scope") or el.get("data-pptx-shape-scope", "slide")
                target = imported.get((scope, name))
                if target is None:
                    if el.get("data-pptx-source-ref") and el.get(f"data-pptx-{end}-shape-scope"):
                        continue
                    raise ValueError(f"{label} is missing in scope {scope!r}")
                if target.get("data-pptx-roundtrip-object") == "native-restore-placeholder":
                    continue
            else:
                matches = by_id.get(name, [])
                if len(matches) != 1:
                    raise ValueError(f"{label} needs one same-page SVG id, found {len(matches)}")
                target = matches[0]
            _require_slide_object(el, root, parents, label)
            _require_slide_object(target, root, parents, label)
            sites = connection_sites(target, parents)
            if not sites:
                raise ValueError(f"{label} must be a visible p:sp shape with native connection sites")
            if site >= len(sites):
                raise ValueError(f"{label} has invalid site {site}, use 0..{len(sites) - 1}")
            if name.isdecimal():
                continue  # Keep the original frame of an imported reference.
            point = _endpoint(el, end, parents)
            a, b, c, d, _, _ = accumulated_transform_matrix(target, parents)
            tolerance = connection_tolerance(target) * max(1, math.hypot(a, b), math.hypot(c, d))
            if math.dist(point, sites[site]) > tolerance:
                x, y = sites[site]
                raise ValueError(f"{label} misses site {site} at ({x:.2f}, {y:.2f}). "
                                 "Align the endpoint or choose the matching site.")
            targets[name] = target
    return targets
