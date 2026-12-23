#!/usr/bin/env python3
"""PPT Master - Explicit visual treatments in an authored slide

Read direct DrawingML declarations as design evidence. Keep slide-local object
numbers while omitting literal copy, original images and raw XML.

Usage:
    Import treatment_study from pptx_ooxml.layout_techniques.

Examples:
    study = treatment_study(slide_xml)

Dependencies:
    lxml and local OOXML helpers.
"""

from __future__ import annotations

import re

from lxml import etree as ET

from pptx_effects import (
    ALIGNMENTS,
    BEVELS,
    EFFECT_UNITS,
    LIGHTS,
    MATERIALS,
)
from .ooxml import NS

# These names describe observable properties, not inferred creative intent.
TREATMENTS = {
    "outerShdw": "shadow", "innerShdw": "inner-shadow", "glow": "glow",
    "softEdge": "soft-edge", "reflection": "reflection", "scene3d": "camera",
    "bevelT": "bevel", "gradFill": "gradient", "duotone": "duotone",
    "alphaModFix": "picture-opacity", "prstTxWarp": "warped-type",
}
TAGS = {f"{{{NS['a']}}}{name}": value for name, value in TREATMENTS.items()}
OWNERS = {f"{{{NS['p']}}}{name}": role for name, role in (
    ("pic", "picture"), ("sp", "shape"), ("cxnSp", "line"), ("grpSp", "group"),
    ("graphicFrame", "graphic"), ("bg", "background"),
)}


def _number(element, key, factor, default=0):
    value = element.get(key, "")
    if not re.fullmatch(r"[+-]?\d{1,15}", value):
        return default
    return round(int(value) / factor, 5)


def _ink(parent):
    """Preserve palette roles instead of locking the source's resolved theme."""
    value = {}
    for child in parent:
        if child.tag == f"{{{NS['a']}}}schemeClr" and re.fullmatch(
                r"accent[1-6]|(?:tx|bg|dk|lt)[12]|phClr|hlink|folHlink", child.get("val", "")):
            value["ink"] = child.get("val")
        elif child.tag == f"{{{NS['a']}}}srgbClr" and re.fullmatch(r"[\da-fA-F]{6}", child.get("val", "")):
            value["ink"] = "#" + child.get("val")
        elif child.tag == f"{{{NS['a']}}}prstClr" and child.get("val") in ("black", "white"):
            value["ink"] = "#000000" if child.get("val") == "black" else "#FFFFFF"
        for mod in ("alpha", "lumMod", "lumOff", "tint", "shade"):
            item = child.find("a:" + mod, NS)
            if item is not None:
                value[mod] = _number(item, "val", 100000)
    return value


def _parameters(node, kind):
    if kind in ("shadow", "inner-shadow", "glow", "soft-edge", "reflection", "bevel"):
        result = {field: _number(node, key, unit) for key, (field, unit) in EFFECT_UNITS.items()
                  if key in node.attrib} | _ink(node)
        if node.get("algn") in ALIGNMENTS:
            result["align"] = node.get("algn")
        if "rotWithShape" in node.attrib:
            result["rotate"] = node.get("rotWithShape") in ("1", "true", "on")
        if kind == "bevel" and node.get("prst") in BEVELS:
            result["preset"] = node.get("prst")
        return result
    if kind == "gradient":
        linear = node.find("a:lin", NS)
        info = {"angle": _number(linear, "ang", 60000)} if linear is not None else {}
        stops = [{"at": _number(stop, "pos", 100000), **_ink(stop)}
                 for stop in node.findall("a:gsLst/a:gs", NS)]
        return dict(info, stops=sorted(stops, key=lambda s: s["at"]))
    if kind == "picture-opacity":
        return {"opacity": _number(node, "amt", 100000, 1)}
    if kind == "camera":
        camera = node.find("a:camera", NS)
        rotation = node.find("a:camera/a:rot", NS)
        result = {}
        if camera is not None and re.fullmatch(r"(?:perspective|orthographic|isometric|oblique|legacy)[A-Za-z0-9]{1,36}",
                                                camera.get("prst", "")):
            result["preset"] = camera.get("prst")
            if "fov" in camera.attrib:
                result["fov"] = _number(camera, "fov", 60000)
        rig = node.find("a:lightRig", NS)
        if rig is not None and rig.get("rig") in LIGHTS:
            result["light"] = rig.get("rig")
            if rig.get("dir") in ALIGNMENTS - {"ctr"}:
                result["light_dir"] = rig.get("dir")
        body = node.getparent().find("a:sp3d", NS) if node.getparent() is not None else None
        if body is not None:
            if "extrusionH" in body.attrib:
                result["depth_pt"] = _number(body, "extrusionH", 12700)
            if body.get("prstMaterial") in MATERIALS:
                result["material"] = body.get("prstMaterial")
        if rotation is not None:
            result.update({k: round((_number(rotation, k, 60000) + 180) % 360 - 180, 5) for k in ("lat", "lon", "rev")})
        return result
    if kind == "warped-type" and node.get("prst") in ("textArchUp", "textArchDown"):
        return {"preset": node.get("prst")}
    return {}


def _target(node):
    role = None
    for parent in node.iterancestors():
        if parent.tag in OWNERS:
            if role is None and parent.find("p:spPr/a:blipFill", NS) is not None:
                role = "picture-fill"
            if role is None and parent.find("p:txBody//a:t", NS) is not None:
                role = "text-box"
            nv = parent.find("*/p:cNvPr", NS)
            shape_id = nv.get("id", "") if nv is not None else ""
            return role or OWNERS[parent.tag], int(shape_id) if re.fullmatch(r"[0-9]{1,10}", shape_id) else None
        if parent.tag == f"{{{NS['a']}}}ln":
            role = "line"
        if parent.tag == f"{{{NS['p']}}}txBody":
            role = role or "text"
    return role or "other", None


def treatment_study(root: ET._Element) -> dict:
    """Keep distinct parameter sets per target, including opposing light directions.

    Master defaults and theme effects are not inferred. Alternate representations
    may both contain declarations. Verify the rendered output before drawing conclusions.
    """
    treatments = {}
    for node in root.iter(*TAGS):
        kind = TAGS[node.tag]
        if kind == "warped-type" and node.get("prst") in (None, "textNoShape", "textPlain"):
            continue
        params = _parameters(node, kind)
        if kind == "gradient" and any(s.get("alpha", 1) < 1 for s in params["stops"]):
            kind = "alpha-gradient"
        target, shape_id = _target(node)
        variants = treatments.setdefault(kind, {}).setdefault(target, [])
        variant = next((v for v in variants if v["settings"] == params), None)
        if variant is None:
            variant = {"settings": params, "objects": []}
            variants.append(variant)
        variant["objects"].append(shape_id)
    sizes = {_number(run, "sz", 100) for run in root.iter(f"{{{NS['a']}}}rPr") if run.get("sz")}
    sizes.discard(0)
    return {"treatments": treatments, "explicit_pt": sorted(sizes, reverse=True)}
