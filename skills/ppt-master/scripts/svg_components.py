#!/usr/bin/env python3
"""
PPT Master - Project-local SVG Components

Materialize explicit fragment instances while authoring slides.
See docs/svg-pipeline.md for the manifest and placement contract.

Usage:
    python3 scripts/svg_components.py describe
    python3 scripts/svg_components.py expand PROJECT_OR_SVG

Examples:
    python3 scripts/svg_components.py expand projects/demo/svg_output/01.svg

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from copy import deepcopy
from itertools import chain
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()

from compact_svg_coordinates import format_coordinate  # noqa: E402
from fragment_batch import load_fragment_object  # noqa: E402
from pptx_to_svg.preset_authoring import validate_authored_preset_group, validate_authored_preset_tree  # noqa: E402
from slide_roster import discover_slide_svgs  # noqa: E402
from svg_write_guard import guarded_svg_batch, reject_svg_symlinks  # noqa: E402
from svg_xml import (  # noqa: E402
    COMPONENT_ATTR,
    SVG_NS,
    component_stubs,
    is_svg_element,
    parse_expansion_svg,
    reject_component_stubs,
    svg_defs_edit,
    svg_element_spans,
)

_MANIFEST = "svg_components.json"
_PARAMS = COMPONENT_ATTR + "-params"
_EXPANDED = COMPONENT_ATTR + "-expanded"
_INPUTS = {COMPONENT_ATTR, _PARAMS, COMPONENT_ATTR + "-x", COMPONENT_ATTR + "-y"}
_SHAPE_NAME = "data-pptx-shape-name"
_SHAPE_TAGS = {"g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path"}
_TAGS = _SHAPE_TAGS | {"text", "tspan"}
_CHILDREN = {
    "svg": {"defs", "g"},
    "g": (_TAGS - {"tspan"}) | {"defs"},
    "text": {"tspan"}, "tspan": {"tspan"},
    "defs": {"linearGradient", "radialGradient", "clipPath"},
    "linearGradient": {"stop"}, "radialGradient": {"stop"},
    "clipPath": _SHAPE_TAGS - {"g"},
}
_SLOT_RE = re.compile(r"\{\{([\w.-]+)\}\}|\{\{|\}\}")
_URL_RE = re.compile(r"""url\(\s*(['"]?)#([^)'"\s]+)\1\s*\)""", re.IGNORECASE)


def describe() -> dict:
    """Describe the local declaration format without creating a component library."""
    return {
        "file": f"<project>/{_MANIFEST}",
        "source": 'Use "template" or "file": "fragments/<name>.svg" (e.g. from svg_draft.py), never both.',
        "fragment": "A single <g> or <svg> with optional gradient/clipPath definitions and one visible <g>.",
        "manifest": {"components": {"NAME": {
            "template": '<text x="0" y="0" font-size="{{size}}">{{label}}</text>',
            "params": {"label": {"type": "string", "required": True},
                       "size": {"type": "number", "default": 20}},
            "x": 0, "y": 0,
        }}},
        "stub": """<g data-pptx-component="NAME" data-pptx-component-params='{"label":"A"}'/>""",
        "placement": "Optional numeric x/y in params or data-pptx-component-x/-y override defaults per axis.",
        "slots": "Use {{name}} only in text or attribute values. Supply every parameter without a default.",
        "elements": sorted(_TAGS),
        "output": "Run expand on the project or a slide in svg_output before preview and checking.",
    }


def _check_object(value, allowed, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label}: expected a JSON object")
    unknown = value.keys() - allowed
    if unknown:
        raise ValueError(f"{label}: unknown field(s) {', '.join(sorted(unknown))}")


def _value(value, kind, label):
    if kind == "string" and isinstance(value, str):
        return value
    if kind == "number" and type(value) in (int, float) and math.isfinite(value):
        return str(value)
    raise ValueError(f"{label}: expected {kind}")


def _read_fragment(project, name, value):
    if not isinstance(value, str) or PureWindowsPath(value).anchor or ".." in PureWindowsPath(value).parts:
        raise ValueError(f"{name}: use a project-relative SVG file without '..'")
    path = project / value
    reject_svg_symlinks(path)
    if path.suffix.lower() != ".svg" or not path.resolve().is_relative_to(project) or not path.is_file():
        raise ValueError(f"{name}: expected an existing project-local .svg file, got {value!r}")
    source = path.read_text(encoding="utf-8-sig")
    if "\x00" in source or "<!DOCTYPE" in source or "<!ENTITY" in source:
        raise ValueError(f"{name}: save UTF-8 SVG without DTD or entity declarations")
    root = ET.fromstring(source)
    for node in root.iter():
        node.tag = node.tag.removeprefix(f"{{{SVG_NS}}}")
    if root.tag not in {"svg", "g"}:
        raise ValueError(f"{name}: the file root must be <svg> or <g>")
    return root


def _template(name, spec, project):
    """Normalize both sources to one visible group and a separate definitions tree."""
    if ("template" in spec) == ("file" in spec):
        raise ValueError(f"{name}: specify exactly one of template or file")
    if "file" in spec:
        root = _read_fragment(project, name, spec["file"])
    else:
        if not isinstance(spec["template"], str):
            raise ValueError(f"{name}: supply an SVG fragment string in template")
        root = ET.fromstring(f"<g>{spec['template']}</g>")
    _validate_fragment(name, root)
    defs = ET.Element("defs")
    for parent in [root, *root.findall(".//g")]:
        for block in parent.findall("defs"):
            defs.extend(block)
            parent.remove(block)
    group = root
    inherited = {}
    if root.tag == "svg":
        if len(root) != 1:
            raise ValueError(f"{name}: supply exactly one visible <g> inside <svg>")
        group = root[0]
        group.tail = None
        inherited = root.attrib
    if group.get("data-pptx-authoring") == "preset":
        # Keep inherited SVG attributes, placement and instance metadata off the atomic preset.
        wrapper = ET.Element("g")
        wrapper.append(group)
        group = wrapper
    for key, value in inherited.items():
        if key not in {"id", "viewBox", "width", "height", "x", "y", "version", "preserveAspectRatio"}:
            group.attrib.setdefault(key, value)
    if not any(node.tag not in {"g", "tspan"} for node in group.iter()):
        raise ValueError(f"{name}: template must contain geometry or text")
    if "file" in spec:
        # Only the importer may mark a group. A batch of marks can be one
        # compound path, which the native converter would otherwise flatten.
        for node in group.iter("g"):
            if node.get("id") and len(node) == 1 and node.get("data-pptx-authoring") != "preset":
                node.set("data-pptx-object", "group")
    return group, defs


_PRESET_ATOM_ATTRS = frozenset({
    "data-pptx-authoring",
    "data-pptx-prst",
    "data-pptx-frame",
    "data-pptx-object",
})


def _is_preset_atom_attr(node, attr, in_preset_atom):
    if node.tag == "g" and node.get("data-pptx-authoring") == "preset":
        return attr in _PRESET_ATOM_ATTRS or attr.startswith("data-pptx-av-")
    return in_preset_atom and node.tag == "path" and attr == "data-pptx-path-index"


def _validate_fragment(name, root):
    if component_stubs(root):
        raise ValueError(f"{name}: nested or recursive components are forbidden. Inline the geometry.")
    preset_atoms = {
        node for node in root.iter()
        if node.tag == "g" and node.get("data-pptx-authoring") == "preset"
    }
    preset_children = {child for atom in preset_atoms for child in atom}
    for atom in preset_atoms:
        errors = validate_authored_preset_group(atom)
        if errors:
            raise ValueError(f"{name}: invalid preset fragment: {'; '.join(errors)}")
    for node in root.iter():
        if "data-pptx-preset" in node.attrib:
            raise ValueError(
                f"{name}: unexpanded data-pptx-preset. Use Draft.preset() or run "
                "preset_shape_svg.py expand to create native preset atoms first."
            )
        for child in node:
            if child.tag not in _CHILDREN.get(node.tag, ()):
                raise ValueError(f"{name}: invalid <{child.tag}> inside <{node.tag}>")
        for attr, value in node.items():
            if attr == _SHAPE_NAME and node.tag in _SHAPE_TAGS and value.strip():
                continue
            if _is_preset_atom_attr(node, attr, node in preset_children):
                continue
            if (attr.lower().startswith(("on", "data-pptx-", "{"))
                    or attr.lower() in {"style", "class", "href", "display", "visibility"}):
                raise ValueError(f"{name}: unsupported template attribute {attr!r}")
        if node.tag not in {"text", "tspan"} and (
            (node.text or "").strip() or any((child.tail or "").strip() for child in node)
        ):
            raise ValueError(f"{name}: put text inside <text> or <tspan>")


def _check_param_name(name, key):
    if not isinstance(key, str) or not re.fullmatch(r"[\w.-]+", key) or key in {"x", "y"}:
        raise ValueError(f"{name}: invalid or reserved parameter {key!r}")


def _load_components(path, *, templates=True):
    reject_svg_symlinks(path)
    manifest = load_fragment_object(path.read_text(encoding="utf-8"))
    _check_object(manifest, {"components"}, _MANIFEST)
    components = manifest.get("components")
    if not isinstance(components, dict) or not components:
        raise ValueError(f"{_MANIFEST}: define a nonempty components object")
    for name, spec in components.items():
        if not name.strip():
            raise ValueError(f"{_MANIFEST}: name each component")
        _check_object(spec, {"template", "file", "params", "x", "y"}, name)
        if templates:
            spec["group"], spec["defs"] = _template(name, spec, path.parent)
        for axis in ("x", "y"):
            _value(spec.get(axis, 0), "number", f"{name}.{axis}")
        params = spec.setdefault("params", {})
        if not isinstance(params, dict):
            raise ValueError(f"{name}.params: expected a parameter map")
        for key, field in params.items():
            _check_param_name(name, key)
            label = f"{name}.params.{key}"
            _check_object(field, {"type", "required", "default"}, label)
            kind = field.setdefault("type", "string")
            if kind not in ("string", "number"):
                raise ValueError(f"{label}: choose string or number")
            required = "default" not in field
            if field.get("required", required) is not required:
                raise ValueError(f"{label}: required parameters omit default, optional ones need a default")
            if "default" in field:
                _value(field["default"], kind, label)
    return components


def _position(stub, params, spec, axis):
    attr = f"{COMPONENT_ATTR}-{axis}"
    if attr in stub.attrib:
        if axis in params:
            raise ValueError(f"Set {axis} only once, in params or {attr}")
        return format_coordinate(stub.get(attr))
    value = params.get(axis, spec.get(axis, 0))
    return format_coordinate(_value(value, "number", axis))


def _parameter_values(name, params, components):
    if name not in components:
        raise ValueError(f"Unknown component {name!r}. Define it in {_MANIFEST}.")
    spec = components[name]
    _check_object(params, spec["params"].keys() | {"x", "y"}, f"{name} parameters")
    values = {}
    for key, field in spec["params"].items():
        if key not in params and "default" not in field:
            raise ValueError(f"{name}: missing required parameter {key!r}")
        values[key] = _value(params.get(key, field.get("default")), field["type"], f"{name}.{key}")
    return values


def component_params_json(name: str, params: dict | None, project: Path | None) -> str | None:
    """Validate an explicitly positioned instance, even before its fragment is written."""
    supplied = {} if params is None else params
    if not isinstance(supplied, dict):
        raise ValueError(f"{name}: supply a parameter map")
    for key, value in supplied.items():
        _check_param_name(name, key)
        if not isinstance(value, str):
            _value(value, "number", f"{name}.{key}")
    if project and (project / _MANIFEST).is_file():
        _parameter_values(name, supplied, _load_components(project / _MANIFEST, templates=False))
    if params is None:
        return None
    return json.dumps(params, ensure_ascii=False, separators=(",", ":"))


def _render(stub, components):
    name = stub.get(COMPONENT_ATTR)
    params = load_fragment_object(stub.get(_PARAMS, "{}"))
    values = _parameter_values(name, params, components)
    spec = components[name]

    def substitute(match):
        key = match[1]
        if key not in values:
            raise ValueError(f"{name}: invalid or undeclared slot {match[0]!r}")
        return values[key]

    # Substitute once in parsed values. The XML writer owns escaping and tag boundaries.
    group, defs = deepcopy((spec["group"], spec["defs"]))
    for node in chain(group.iter(), defs.iter()):
        if node.text:
            node.text = _SLOT_RE.sub(substitute, node.text)
        if node.tail:
            node.tail = _SLOT_RE.sub(substitute, node.tail)
        for attr, value in node.items():
            value = _SLOT_RE.sub(substitute, value)
            if attr == _SHAPE_NAME and not value.strip():
                raise ValueError(f"{name}: {_SHAPE_NAME} cannot be blank after substitution")
            node.set(attr, value)
    x, y = (_position(stub, params, spec, axis) for axis in ("x", "y"))
    if (x, y) != ("0", "0"):
        group.set("transform", f"translate({x} {y}) {group.get('transform', '')}".rstrip())
    return group, defs


def _scope_ids(name, group, defs, used, index, repeated):
    """Isolate definitions and repeated or conflicting IDs before copying host attributes."""
    nodes = list(chain(group.iter(), defs.iter()))
    ids = Counter(node.get("id") for node in nodes if node.get("id"))
    if any(count > 1 for count in ids.values()):
        raise ValueError(f"{name}: duplicate id inside one fragment")
    if any(not child.get("id") for child in defs):
        raise ValueError(f"{name}: give each gradient and clipPath a unique id")
    scoped = {node.get("id") for node in defs.iter() if node.get("id")}
    scoped.update(ids if repeated else ids.keys() & used)
    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
    prefix = f"cmp_{safe_name}_{index}_"
    reserved = used.union(ids)
    while any(prefix + key in reserved for key in scoped):
        prefix += "_"
    replacements = {key: prefix + key for key in scoped}
    for node in nodes:
        key = node.get("id")
        if key:
            node.set("id", replacements.get(key, key))
            used.add(node.get("id"))
        for attr, value in node.items():
            if "url(" in value.lower():
                match = _URL_RE.fullmatch(value.strip())
                if not match:
                    raise ValueError(f"{name}: use local url(#id) references only")
                node.set(attr, f"url(#{replacements.get(match[2], match[2])})")


def _place(stub, group, namespace):
    name = stub.get(COMPONENT_ATTR)
    for key, value in stub.items():
        if key not in _INPUTS:
            if key.startswith(COMPONENT_ATTR + "-"):
                raise ValueError(f"{name}: unexpected instance attribute {key!r}")
            if key == "transform" and group.get(key):
                value = f"{value} {group.get(key)}".strip()
            group.set(key, value)
    group.set(_EXPANDED, name)
    if namespace is not None:
        group.set("xmlns", namespace)
    return ET.tostring(group, encoding="utf-8")


def _materialize(source, root, stubs, components):
    container = next((e for e in root if is_svg_element(e, "defs", root=root)), root)
    targets = {container, *stubs}
    spans = svg_element_spans(source, root, [e for e in root.iter() if e in targets], "Component elements")
    parents = {child: node for node in root.iter() for child in node}
    used = {node.get("id") for node in root.iter() if node.get("id")}
    rendered = []
    for stub in stubs:
        if not is_svg_element(stub, "g", root=root) or len(stub) or (stub.text or "").strip():
            raise ValueError(f"Use {COMPONENT_ATTR} only on an empty SVG <g>")
        ancestor = parents[stub]
        while ancestor is not root:
            if not any(is_svg_element(ancestor, tag, root=root) for tag in ("g", "a")):
                raise ValueError("Place component instances directly on the slide or in visible groups")
            ancestor = parents[ancestor]
        group, defs = _render(stub, components)
        scope = "file" in components[stub.get(COMPONENT_ATTR)] or len(defs) > 0
        rendered.append((stub, group, defs, scope))
        if not scope:
            # Legacy template IDs stay literal, even for stubs later in the slide.
            used.update(node.get("id") for node in group.iter() if node.get("id"))

    counts = Counter(stub.get(COMPONENT_ATTR) for stub in stubs)
    definitions, edits = [], []
    for index, (stub, group, defs, scope) in enumerate(rendered, 1):
        name, span = stub.get(COMPONENT_ATTR), spans[stub]
        if scope:
            _scope_ids(name, group, defs, used, index, counts[name] > 1)
            definitions.extend(defs)
        edits.append((span.start, span.end, _place(stub, group, span.namespace)))
    if definitions:
        edits.append(svg_defs_edit(source, spans[container], container, definitions))

    chunks = []
    offset = 0
    for start, end, payload in sorted(edits):
        chunks.extend((source[offset:start], payload))
        offset = end
    result = b"".join([*chunks, source[offset:]])
    host = ET.fromstring(result)
    reject_component_stubs(host, source="Expanded SVG")
    errors = validate_authored_preset_tree(host)
    if errors:
        raise ValueError(f"Invalid preset after component expansion: {'; '.join(errors)}")
    ids = Counter(e.get("id") for e in host.iter() if e.get("id"))
    for key, count in ids.items():
        if count > 1:
            raise ValueError(f"Duplicate id {key!r}. Use a unique parameter per instance.")
    return result


def expand(path: Path) -> dict:
    """Preflight all selected slides, then publish changed siblings under one guard."""
    reject_svg_symlinks(path)
    path = path.resolve()
    if path.is_file():
        if path.parent.name != "svg_output" or path.suffix != ".svg":
            raise ValueError("Select a project or one <project>/svg_output/*.svg")
        directory, pages = path.parent, [path]
    else:
        directory = path / "svg_output"
        reject_svg_symlinks(directory)
        pages = discover_slide_svgs(directory)
    if not pages:
        raise ValueError(f"No slides in {directory}")
    components = None
    plans = []
    total = 0
    for page in pages:
        reject_svg_symlinks(page)
        original = page.read_bytes()
        try:
            root = parse_expansion_svg(original)
            stubs = component_stubs(root)
            if not stubs:
                continue
            if components is None:
                components = _load_components(directory.parent / _MANIFEST)
            result = _materialize(original, root, stubs, components)
        except (ValueError, ET.ParseError) as exc:
            raise ValueError(f"{page.name}: {exc}") from exc
        plans.append((page, original, result))
        total += len(stubs)
    guarded_svg_batch(plans, sync_slide_hashes=True)
    return {"expanded": total, "changed": len(plans), "checked": len(pages)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Materialize project-local SVG components.")
    commands = parser.add_subparsers(dest="command", required=True)
    schema = commands.add_parser("describe", help="Print the manifest and instance contract as JSON")
    schema.add_argument("--compact", action="store_true", help="Print compact JSON (the default)")
    apply = commands.add_parser("expand", help="Expand explicit empty groups in svg_output")
    apply.add_argument("path", type=Path, help="Project directory or one svg_output slide")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = describe() if args.command == "describe" else expand(args.path)
    except (ValueError, OSError, OverflowError, RecursionError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
