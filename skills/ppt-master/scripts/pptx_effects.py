#!/usr/bin/env python3
"""Native picture and text effects plus imported object diagnostics."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import re
from collections.abc import Mapping
from xml.etree import ElementTree as ET

from pptx_shapes import DRAWINGML_NS, has_relationship_attributes


EFFECT_STATUS_ATTR = "data-pptx-effect-status"
EFFECT_REASON_ATTR = "data-pptx-effect-reason"
SHADOW_ALPHA_ATTR = "data-pptx-shadow-alpha"
NATIVE_EFFECT_ATTR = "data-pptx-effect-ooxml"
NATIVE_EFFECT_SHA256_ATTR = "data-pptx-effect-ooxml-sha256"
UNSUPPORTED_EFFECT_STATUS = "unsupported"
_EFFECT_OBJECT_IDENTITY_ATTRS = (
    "data-pptx-object",
    "data-pptx-shape-id",
    "data-pptx-shape-scope",
)
_DML = f"{{{DRAWINGML_NS}}}"
_TEXT_PROPERTY_TAGS = frozenset(_DML + name for name in ("defRPr", "endParaRPr", "rPr"))
_EFFECT_ROOTS = ("effectLst", "effectDag")
_RUN_EFFECT_CONTAINER_TAGS = frozenset(_DML + name for name in _EFFECT_ROOTS)
_PICTURE_3D_ATTRS = {
    "scene3d": "data-pptx-scene3d-ooxml",
    "sp3d": "data-pptx-sp3d-ooxml",
}
NATIVE_PICTURE_3D_ATTRIBUTES = frozenset(
    key for attr in _PICTURE_3D_ATTRS.values() for key in (attr, attr + "-sha256")
)
PRESERVED_EFFECT_ATTRIBUTES = frozenset({
    EFFECT_REASON_ATTR, EFFECT_STATUS_ATTR, NATIVE_EFFECT_ATTR, NATIVE_EFFECT_SHA256_ATTR,
    *NATIVE_PICTURE_3D_ATTRIBUTES,
})


PICTURE_CONTROLS = {
    "camera": "data-pptx-camera", "reflection": "data-pptx-reflection",
    "soft_edge": "data-pptx-soft-edge", "bevel": "data-pptx-bevel",
    "inner_shadow": "data-pptx-inner-shadow", "yaw": "data-pptx-yaw",
    "depth": "data-pptx-depth", "shadow": "data-pptx-outer-shadow",
}
# DrawingML ST_PresetCameraType. Use the same vocabulary for studies and export.
CAMERAS = frozenset("""
    legacyObliqueTopLeft legacyObliqueTop legacyObliqueTopRight
    legacyObliqueLeft legacyObliqueFront legacyObliqueRight
    legacyObliqueBottomLeft legacyObliqueBottom legacyObliqueBottomRight
    legacyPerspectiveTopLeft legacyPerspectiveTop legacyPerspectiveTopRight
    legacyPerspectiveLeft legacyPerspectiveFront legacyPerspectiveRight
    legacyPerspectiveBottomLeft legacyPerspectiveBottom legacyPerspectiveBottomRight
    orthographicFront isometricTopUp isometricTopDown isometricBottomUp isometricBottomDown
    isometricLeftUp isometricLeftDown isometricRightUp isometricRightDown
    isometricOffAxis1Left isometricOffAxis1Right isometricOffAxis1Top
    isometricOffAxis2Left isometricOffAxis2Right isometricOffAxis2Top
    isometricOffAxis3Left isometricOffAxis3Right isometricOffAxis3Bottom
    isometricOffAxis4Left isometricOffAxis4Right isometricOffAxis4Bottom
    obliqueTopLeft obliqueTop obliqueTopRight obliqueLeft obliqueRight
    obliqueBottomLeft obliqueBottom obliqueBottomRight
    perspectiveFront perspectiveLeft perspectiveRight perspectiveAbove perspectiveBelow
    perspectiveAboveLeftFacing perspectiveAboveRightFacing
    perspectiveContrastingLeftFacing perspectiveContrastingRightFacing
    perspectiveHeroicLeftFacing perspectiveHeroicRightFacing
    perspectiveHeroicExtremeLeftFacing perspectiveHeroicExtremeRightFacing
    perspectiveRelaxed perspectiveRelaxedModerately
""".split())
TEXT_ARCH = "data-pptx-text-arch"


# Field names and units shared by anonymous studies and native authoring.
EFFECT_UNITS = {
    "blurRad": ("blur_pt", 12700), "dist": ("distance_pt", 12700), "dir": ("angle", 60000),
    "rad": ("radius_pt", 12700), "stA": ("start_alpha", 100000), "endPos": ("end", 100000),
    "endA": ("end_alpha", 100000), "stPos": ("start", 100000), "kx": ("skew_x", 60000),
    "ky": ("skew_y", 60000), "sx": ("scale_x", 100000), "sy": ("scale_y", 100000),
    "w": ("width_pt", 12700), "h": ("height_pt", 12700),
}
ALIGNMENTS = frozenset({"tl", "t", "tr", "l", "ctr", "r", "bl", "b", "br"})
BEVELS = frozenset({"circle", "coolSlant"})
LIGHTS = frozenset({"glow", "contrasting", "flat", "threePt", "brightRoom", "freezing"})
MATERIALS = frozenset({"matte", "metal", "plastic"})
THEME_INK = re.compile(r"accent[1-6]|(?:tx|bg|dk|lt)[12]|hlink|folHlink")
INK_MODIFIERS = ("lumMod", "lumOff", "tint", "shade", "alpha")
_STYLE_FIELDS = {
    "shadow": {"blurRad", "dist", "dir", "sx", "sy", "kx", "ky"},
    "inner_shadow": {"blurRad", "dist", "dir"},
    "reflection": {"blurRad", "dist", "dir", "sx", "sy", "kx", "ky", "stA", "stPos", "endA", "endPos"},
    "bevel": {"w", "h"},
}


def _number(value, key, lo, hi, factor):
    if type(value) not in (int, float) or not lo <= value <= hi:
        raise ValueError(f"Use {key} between {lo} and {hi}")
    return round(value * factor)


def _choice(value, choices):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"Choose from {sorted(choices)}")
    return value


def _ink_element(data):
    ink = data.pop("ink", "#000000")
    if isinstance(ink, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", ink):
        tag, value = "srgbClr", ink[1:]
    elif isinstance(ink, str) and THEME_INK.fullmatch(ink):
        tag, value = "schemeClr", ink
    else:
        raise ValueError("Supply a hex color or a named theme color for a picture shadow")
    node = ET.Element(f"a:{tag}", val=value)
    for key in INK_MODIFIERS:
        if key in data:
            # Luminance uses signed ST_Percentage. Tint, shade and alpha are fixed fractions.
            lo, hi = (-(2**31) / 100000, (2**31 - 1) / 100000) if key in ("lumMod", "lumOff") else (0, 1)
            ET.SubElement(node, f"a:{key}", val=str(_number(data.pop(key), key, lo, hi, 100000)))
    return node


def _style_node(kind, data):
    """Encode only supported typed fields. Never insert XML fragments from an input file."""
    node = ET.Element({"shadow": "a:outerShdw", "inner_shadow": "a:innerShdw",
                       "reflection": "a:reflection", "bevel": "a:bevelT"}[kind])
    for attr, (key, factor) in EFFECT_UNITS.items():
        if attr not in _STYLE_FIELDS[kind] or key not in data:
            continue
        lo, hi = 0, 1
        if factor == 12700:
            hi = 2147483647 / factor
        elif attr in ("sx", "sy"):
            lo, hi = -1000, 1000
        elif attr in ("kx", "ky"):
            lo, hi = -89.99998, 89.99998
        elif attr == "dir":
            hi = 359.99998
        node.set(attr, str(_number(data.pop(key), key, lo, hi, factor)))
    if kind in ("reflection", "shadow"):
        if "align" in data:
            node.set("algn", _choice(data.pop("align"), ALIGNMENTS))
        if "rotate" in data:
            if type(data["rotate"]) is not bool:
                raise ValueError("Use a Boolean for rotate")
            node.set("rotWithShape", "1" if data.pop("rotate") else "0")
    if kind == "bevel" and "preset" in data:
        node.set("prst", _choice(data.pop("preset"), BEVELS))
    if kind in ("shadow", "inner_shadow"):
        node.append(_ink_element(data))
    if data:
        raise ValueError(f"Unknown {kind} fields: {sorted(data)}")
    return node


def _style_xml(kind, data):
    return ET.tostring(_style_node(kind, data), encoding="unicode")


def _camera_xml(data):
    preset = _choice(data.pop("preset", "orthographicFront"), CAMERAS)
    scene = ET.Element("a:scene3d")
    camera = ET.SubElement(scene, "a:camera", prst=preset)
    if "fov" in data:
        camera.set("fov", str(_number(data.pop("fov"), "fov", 0, 180, 60000)))
    if data.keys() & {"lat", "lon", "rev"}:
        rot = ET.SubElement(camera, "a:rot")
        for key in ("lat", "lon", "rev"):
            angle = _number(data.pop(key, 0), key, -180, 180, 60000)
            rot.set(key, str(angle % 21600000))
    rig = _choice(data.pop("light", "threePt"), LIGHTS)
    direction = _choice(data.pop("light_dir", "t"), ALIGNMENTS - {"ctr"})
    ET.SubElement(scene, "a:lightRig", rig=rig, dir=direction)
    depth = _number(data.pop("depth_pt", 0), "depth_pt", 0, 2147483647 / 12700, 12700)
    material = _choice(data.pop("material"), MATERIALS) if "material" in data else None
    if data:
        raise ValueError(f"Unknown camera fields: {sorted(data)}")
    return ET.tostring(scene, encoding="unicode"), depth, material


def _native_int(node: ET.Element, key: str, maximum: int = 2147483647) -> int | None:
    raw = node.get(key, "")
    if re.fullmatch(r"[+]?\d{1,15}", raw) and int(raw) <= maximum:
        return int(raw)
    return None


def picture_camera_settings(scene: ET.Element, body: ET.Element | None) -> dict:
    """Project supported Office fields to degrees and points for import and layout studies."""
    camera = scene.find(_DML + "camera")
    if camera is None or camera.get("prst") not in CAMERAS:
        return {}
    result = {"preset": camera.get("prst")}
    if (fov := _native_int(camera, "fov", 10800000)) is not None:
        result["fov"] = round(fov / 60000, 5)
    rotation = camera.find(_DML + "rot")
    if rotation is not None:
        for key in ("lat", "lon", "rev"):
            turn = _native_int(rotation, key, 21599999) or 0
            result[key] = round(((turn + 10800000) % 21600000 - 10800000) / 60000, 5)
    rig = scene.find(_DML + "lightRig")
    if rig is not None and rig.get("rig") in LIGHTS:
        result["light"] = rig.get("rig")
        if rig.get("dir") in ALIGNMENTS - {"ctr"}:
            result["light_dir"] = rig.get("dir")
    if body is not None:
        if (depth := _native_int(body, "extrusionH")) is not None:
            result["depth_pt"] = depth / 12700
        if body.get("prstMaterial") in MATERIALS:
            result["material"] = body.get("prstMaterial")
    return result


def _picture_3d_controls(scene: ET.Element | None, body: ET.Element | None) -> dict:
    """Prefer scalar controls when they express the camera's native defaults."""
    controls = {}
    camera = picture_camera_settings(scene, body) if scene is not None else {}
    if camera:
        preset = camera["preset"]
        if (camera.get("light", "threePt") == "threePt" and camera.get("light_dir", "t") == "t"
                and camera.get("fov") == (60 if preset.startswith("perspective") else None)
                and not camera.get("lat") and not camera.get("rev") and "material" not in camera
                and -90 < camera.get("lon", 0) < 90):
            controls["camera"] = preset
            if camera.get("lon"):
                controls["yaw"] = camera["lon"]
        else:
            controls["camera"] = camera
    if body is not None:
        depth = _native_int(body, "extrusionH")
        if depth is not None and not isinstance(controls.get("camera"), dict):
            controls["depth"] = depth / 9525
        bevel = body.find(_DML + "bevelT")
        if bevel is not None:
            edge = {}
            for key in ("w", "h"):
                field, factor = EFFECT_UNITS[key]
                if (value := _native_int(bevel, key)) is not None:
                    edge[field] = value / factor
            if bevel.get("prst") in BEVELS:
                edge["preset"] = bevel.get("prst")
            controls["bevel"] = edge
    return controls


def native_picture_3d_metadata(sp_pr: ET.Element | None) -> tuple[dict[str, str], list[str]]:
    """Keep each safe 3D sibling independently, including unprojected native details."""
    attrs = {}
    issues = []
    if sp_pr is None:
        return attrs, issues
    nodes = {}
    for name, attr in _PICTURE_3D_ATTRS.items():
        matches = sp_pr.findall("{*}" + name)
        if not matches:
            continue
        if len(matches) != 1:
            issues.append(f"ambiguous picture 3D: multiple {name} nodes")
            continue
        try:
            attrs.update(_native_metadata(matches[0], attr, (name,)))
        except ValueError as exc:
            issues.append(f"{name}: {exc}")
            continue
        nodes[name] = matches[0]
    if nodes:
        attrs.update(_control_attributes(_picture_3d_controls(nodes.get("scene3d"), nodes.get("sp3d"))))
    return attrs, issues


def _picture_settings(elem):
    settings = {}
    for key in (*_STYLE_FIELDS, "camera"):
        raw = elem.get(PICTURE_CONTROLS[key])
        if raw is None:
            continue
        if not raw.startswith("{") and key != "shadow":
            continue
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            raise ValueError(f"Invalid {key} settings") from None
        if not isinstance(data, dict) or (not data and key not in ("bevel", "reflection")):
            raise ValueError(f"Supply individual {key} settings")
        settings[key] = data
    return settings


def arch_geometry(elem: ET.Element) -> str:
    """Return a constrained native text preset for a single editable line."""
    kind = elem.get(TEXT_ARCH)
    if kind is None:
        return ""
    if elem.tag.rsplit("}", 1)[-1] != "text" or kind not in ("textArchUp", "textArchDown"):
        raise ValueError("Use textArchUp or textArchDown on a text element")
    return f'<a:prstTxWarp prst="{kind}"><a:avLst/></a:prstTxWarp>'


def picture_effect_attributes(effects: Mapping, existing: str = "") -> dict[str, str]:
    """Validate typed picture controls through the same path used by native export."""
    attrs = _control_attributes(effects)
    picture_effects(ET.Element("image", attrs), existing)
    return attrs


def _control_attributes(effects: Mapping) -> dict[str, str]:
    if not isinstance(effects, Mapping) or effects.keys() - PICTURE_CONTROLS.keys():
        raise ValueError(f"Choose picture controls from {list(PICTURE_CONTROLS)}")
    attrs = {}
    for key, value in effects.items():
        if isinstance(value, Mapping):
            value = json.dumps(dict(value), separators=(",", ":"), allow_nan=False)
        elif key != "camera" and type(value) not in (float, int):
            raise ValueError(f"Use a numeric picture effect value for {key}")
        attrs[PICTURE_CONTROLS[key]] = str(value)
    return attrs


def picture_effects(elem: ET.Element, existing: str = "") -> str:
    """Construct Office effects from typed options. Never accept arbitrary effect XML."""
    native_3d = not NATIVE_PICTURE_3D_ATTRIBUTES.isdisjoint(elem.attrib)
    if not native_3d and not any(key in elem.attrib for key in PICTURE_CONTROLS.values()):
        return existing
    if elem.tag.rsplit("}", 1)[-1] != "image":
        raise ValueError("Use picture effects only on an image")
    settings = _picture_settings(elem)
    camera = "orthographicFront" if "camera" in settings else elem.get(PICTURE_CONTROLS["camera"], "orthographicFront")
    if camera not in CAMERAS:
        raise ValueError(f"Choose a supported Office camera from {sorted(CAMERAS)}")

    def unit(name, maximum, multiplier):
        if name in settings:
            return 0
        value = float(elem.get(PICTURE_CONTROLS[name], "0"))
        if not math.isfinite(value) or not 0 <= value <= maximum:
            raise ValueError(f"Use {name} between 0 and {maximum}")
        return round(value * multiplier)

    reflection = unit("reflection", 1, 100000)
    soft = unit("soft_edge", 2147483647 / 9525, 9525)
    bevel = unit("bevel", 2147483647 / 9525, 9525)
    shadow = unit("inner_shadow", 2147483647 / 9525, 9525)
    parts = []
    if "inner_shadow" in settings:
        parts.append(_style_xml("inner_shadow", settings["inner_shadow"]))
    elif shadow:
        parts.append(f'<a:innerShdw blurRad="{shadow}" dist="0"><a:srgbClr val="000000">'
                     '<a:alpha val="45000"/></a:srgbClr></a:innerShdw>')
    if "shadow" in settings:
        parts.append(_style_xml("shadow", settings["shadow"]))
    if "reflection" in settings:
        parts.append(_style_xml("reflection", settings["reflection"]))
    elif reflection:
        parts.append(f'<a:reflection blurRad="38100" stA="52000" endA="0" endPos="{reflection}" '
                     'dir="5400000" sy="-100000" algn="bl" rotWithShape="0"/>')
    if soft:
        parts.append(f'<a:softEdge rad="{soft}"/>')
    if parts:
        if existing or elem.get(NATIVE_EFFECT_ATTR):
            raise ValueError("Use a separate layer for a filter or imported effect with picture treatments")
        existing = "<a:effectLst>" + "".join(parts) + "</a:effectLst>"
    depth = unit("depth", 2147483647 / 9525, 9525)
    return existing + _picture_3d_xml(elem, settings, camera, depth, bevel, native_3d)


def _picture_yaw(elem: ET.Element) -> float:
    angle = float(elem.get(PICTURE_CONTROLS["yaw"], "0"))
    if not -90 < angle < 90:
        raise ValueError("Keep the picture facing the viewer with yaw between -90 and 90 degrees")
    return angle


def _changed_3d_controls(elem, settings, projected):
    """Compare typed values. Camera depth and material belong to sp3d alone."""
    changed = set()
    for key in ("camera", "yaw", "depth", "bevel"):
        raw = elem.get(PICTURE_CONTROLS[key])
        if raw is None:
            continue
        value = settings.get(key, raw)
        if isinstance(value, str) and key != "camera":
            value = float(value)
        previous = projected.get(key)
        if value == previous:
            continue
        if key == "camera" and isinstance(value, dict):
            before = previous if isinstance(previous, dict) else {}
            fields = {k for k in value.keys() | before.keys() if value.get(k) != before.get(k)}
            changed.update(fields & {"depth_pt", "material"})
            if isinstance(previous, dict) and not fields - {"depth_pt", "material"}:
                continue
        changed.add(key)
    return changed


def _picture_3d_xml(elem, settings, camera, depth, bevel, native_3d):
    """Replay original 3D unless the image declares a different typed setting."""
    original_scene = original_body = None
    changed = set()
    if native_3d:
        original_scene, original_body = (
            _preserved_container(elem, attr, (name,)) for name, attr in _PICTURE_3D_ATTRS.items()
        )
        projected = _picture_3d_controls(original_scene, original_body)
        changed = _changed_3d_controls(elem, settings, projected)
        if not changed:
            return "".join(
                ET.tostring(node, encoding="unicode")
                for node in (original_scene, original_body) if node is not None
            )

    scene = ""
    material = None
    if "camera" in settings:
        if native_3d:
            # Switching from a scalar to a structured camera supersedes projected
            # yaw/depth. Conversely a new scalar can update a projected camera.
            if "yaw" in changed:
                settings["camera"]["lon"] = _picture_yaw(elem)
            if "depth" in changed:
                settings["camera"]["depth_pt"] = depth / 12700
        elif PICTURE_CONTROLS["yaw"] in elem.attrib or PICTURE_CONTROLS["depth"] in elem.attrib:
            raise ValueError("Use lon and depth_pt inside the camera settings instead of separate yaw or depth")
        scene, depth, material = _camera_xml(settings["camera"])
    elif (bevel or "bevel" in settings or depth or PICTURE_CONTROLS["camera"] in elem.attrib
          or PICTURE_CONTROLS["yaw"] in elem.attrib):
        # Office stores rotations in positive 1/60000th degrees.
        turn = round(_picture_yaw(elem) * 60000) % 21600000
        rotation = f'<a:rot lat="0" lon="{turn}" rev="0"/>' if turn else ""
        fov = ' fov="3600000"' if camera.startswith("perspective") else ""
        scene = (f'<a:scene3d><a:camera prst="{camera}"{fov}>{rotation}</a:camera>'
                 '<a:lightRig rig="threePt" dir="t"/></a:scene3d>')
    if original_scene is not None and not changed.intersection({"camera", "yaw"}):
        scene = ET.tostring(original_scene, encoding="unicode")
    edge = ET.Element("a:bevelT", w=str(bevel), h=str(bevel)) if bevel else None
    if "bevel" in settings:
        edge = _style_node("bevel", settings["bevel"])
    if original_body is not None:
        if changed.intersection({"depth", "depth_pt"}):
            original_body.set("extrusionH", str(depth))
        if "material" in changed:
            if material:
                original_body.set("prstMaterial", material)
            else:
                original_body.attrib.pop("prstMaterial", None)
        if "bevel" in changed:
            old = original_body.find(_DML + "bevelT")
            if old is not None:
                original_body.remove(old)
            if edge is not None:
                edge.tag = _DML + "bevelT"
                original_body.insert(0, edge)
        return scene + ET.tostring(original_body, encoding="unicode")
    if edge is not None or depth or material:
        surface = f' prstMaterial="{material}"' if material else ""
        edge_xml = ET.tostring(edge, encoding="unicode") if edge is not None else ""
        scene += f'<a:sp3d extrusionH="{depth}"{surface}>{edge_xml}</a:sp3d>'
    return scene


def project_effect_status_errors(root: ET.Element) -> list[str]:
    """Return blocking diagnostics for invalid or unsupported effect metadata."""
    errors: set[str] = set()
    parents = {
        child: parent
        for parent in root.iter()
        for child in parent
    }
    for elem in root.iter():
        try:
            picture_effects(elem)
            arch_geometry(elem)
        except ValueError as exc:
            errors.add(f"{_element_label(elem)}: {exc}")
        raw_status = elem.get(EFFECT_STATUS_ATTR)
        raw_reason = elem.get(EFFECT_REASON_ATTR)
        raw_native = elem.get(NATIVE_EFFECT_ATTR)
        raw_native_sha256 = elem.get(NATIVE_EFFECT_SHA256_ATTR)
        if (
            raw_status is None
            and raw_reason is None
            and raw_native is None
            and raw_native_sha256 is None
        ):
            continue
        parent = parents.get(elem)
        if (
            parent is not None
            and parent.get(EFFECT_STATUS_ATTR) == raw_status
            and parent.get(EFFECT_REASON_ATTR) == raw_reason
            and _same_source_object(parent, elem)
        ):
            # Import duplicates the marker on the logical object and carrier
            # so stripping either copy cannot erase the block. Report it once.
            continue
        label = _element_label(elem)
        status = (raw_status or "").strip()
        if status != UNSUPPORTED_EFFECT_STATUS:
            errors.add(
                f'{label} {EFFECT_STATUS_ATTR} must equal '
                f'{UNSUPPORTED_EFFECT_STATUS!r}; got {raw_status!r}'
            )
            continue
        reason = (raw_reason or "").strip()
        if not reason:
            errors.add(
                f'{label} {EFFECT_REASON_ATTR} requires a non-empty reason'
            )
            continue
        if raw_native is not None or raw_native_sha256 is not None:
            try:
                preserved_native_effect_xml(elem)
            except ValueError as exc:
                errors.add(f"{label} has invalid preserved PPTX effect: {exc}")
            else:
                # The complete native effect container is the registered
                # round-trip fallback for effects outside the SVG subset.
                continue
        errors.add(f'{label} has unsupported source PPTX effect: {reason}')
    return sorted(errors)


def native_effect_metadata(effect_container: ET.Element) -> dict[str, str]:
    """Encode one relationship-free DrawingML effect container for round-trip."""
    return _native_metadata(effect_container, NATIVE_EFFECT_ATTR, _EFFECT_ROOTS)


def _native_metadata(container: ET.Element, attr: str, roots: tuple[str, ...]) -> dict[str, str]:
    _validate_native_effect_container(container, roots)
    raw = ET.tostring(container, encoding="utf-8")
    return {
        attr: base64.b64encode(raw).decode("ascii"),
        attr + "-sha256": hashlib.sha256(raw).hexdigest(),
    }


def preserved_native_effect_xml(elem: ET.Element) -> str | None:
    """Decode and validate one preserved DrawingML effect container."""
    node = _preserved_container(elem, NATIVE_EFFECT_ATTR, _EFFECT_ROOTS)
    return ET.tostring(node, encoding="unicode") if node is not None else None


def _preserved_container(elem: ET.Element, attr: str, roots: tuple[str, ...]) -> ET.Element | None:
    encoded = elem.get(attr)
    expected_sha256 = elem.get(attr + "-sha256")
    if encoded is None and expected_sha256 is None:
        return None
    if not encoded or not expected_sha256:
        raise ValueError(f"{attr} and {attr}-sha256 must appear together")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"{attr} must be canonical base64") from exc
    actual_sha256 = hashlib.sha256(raw).hexdigest()
    if actual_sha256 != expected_sha256.strip().lower():
        raise ValueError(f"{attr}-sha256 does not match the preserved payload")
    try:
        effect_container = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"preserved effect OOXML is malformed: {exc}") from exc
    _validate_native_effect_container(effect_container, roots)
    return effect_container


def _validate_native_effect_container(effect_container: ET.Element, roots: tuple[str, ...]) -> None:
    """Require a standalone, relationship-free DrawingML effect container."""
    if effect_container.tag not in {_DML + name for name in roots}:
        raise ValueError(f"preserved effect root must be a DrawingML {' or '.join(roots)}")
    for node in effect_container.iter():
        if not isinstance(node.tag, str) or not node.tag.startswith(_DML):
            raise ValueError("preserved effect payload must contain only DrawingML")
    if has_relationship_attributes(effect_container):
        raise ValueError("preserved effect payload cannot contain relationships")


def unsupported_effect_metadata(*reasons: str) -> dict[str, str]:
    """Build one canonical import marker without dropping compound reasons."""
    normalized: set[str] = set()
    for reason in reasons:
        reason = reason.strip()
        if not reason:
            raise ValueError("Unsupported PPTX effect reason must not be empty")
        items: object = reason
        if reason.startswith("["):
            try:
                items = json.loads(reason)
            except json.JSONDecodeError:
                pass
        if not isinstance(items, list):
            items = [reason]
        if not all(isinstance(item, str) and item.strip() for item in items):
            raise ValueError("Unsupported PPTX effect reasons must be strings")
        normalized.update(item.strip() for item in items)
    if not normalized:
        raise ValueError("Unsupported PPTX effect reason must not be empty")
    ordered = sorted(normalized)
    encoded = (
        ordered[0]
        if len(ordered) == 1
        else json.dumps(ordered, separators=(",", ":"))
    )
    return {
        EFFECT_STATUS_ATTR: UNSUPPORTED_EFFECT_STATUS,
        EFFECT_REASON_ATTR: encoded,
    }


def txbody_has_run_effects(*text_style_roots: ET.Element | None) -> bool:
    """Return whether rebuilding any supplied text style would lose an effect."""
    for root in text_style_roots:
        if root is None:
            continue
        for properties in root.iter():
            if properties.tag not in _TEXT_PROPERTY_TAGS:
                continue
            for child in properties:
                if child.tag in _RUN_EFFECT_CONTAINER_TAGS and any(
                    isinstance(effect.tag, str)
                    for effect in child
                ):
                    return True
    return False


def _element_label(elem: ET.Element) -> str:
    tag = elem.tag.rsplit("}", 1)[-1]
    elem_id = elem.get("id") or elem.get("data-name")
    if elem_id:
        return f'<{tag} id="{elem_id}">'
    shape_id = elem.get("data-pptx-shape-id")
    if shape_id:
        object_kind = elem.get("data-pptx-object") or "object"
        scope = elem.get("data-pptx-shape-scope") or "unknown"
        return (
            f'<{tag} data-pptx-object="{object_kind}" '
            f'data-pptx-shape-id="{shape_id}" '
            f'data-pptx-shape-scope="{scope}">'
        )
    return f"<{tag}>"


def _same_source_object(parent: ET.Element, child: ET.Element) -> bool:
    """Return whether a parent/child marker describes one imported object."""
    return all(
        child.get(attr) is not None
        and child.get(attr) == parent.get(attr)
        for attr in _EFFECT_OBJECT_IDENTITY_ATTRS
    )
