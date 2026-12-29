#!/usr/bin/env python3
"""PPT Master - Mermaid subset to native editable SVG

Compile Mermaid into measured Office shapes and bound connectors. See docs/svg-pipeline.md.

Usage:
    python3 scripts/mermaid_to_svg.py describe
    python3 scripts/mermaid_to_svg.py render --input FILE_OR_DASH [-o FILE]
    python3 scripts/mermaid_to_svg.py expand PROJECT [PAGE ...]

Examples:
    python3 scripts/mermaid_to_svg.py render --input diagram.mmd --frame 60,140,1160,480 --check-only

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Sequence
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from cli_args import expand_rect_args  # noqa: E402
from console_encoding import configure_utf8_stdio, read_utf8_stdin  # noqa: E402

configure_utf8_stdio()

from diagram_layout.mermaid import THEME, build  # noqa: E402
from diagram_layout.mermaid_parser import ARROWS, MESSAGES, SHAPES  # noqa: E402
from pptx_to_svg.preset_shorthand import _check_reuse, _local_use_targets  # noqa: E402
from svg_to_pptx.canvas_contract import parse_project_viewbox  # noqa: E402
from svg_to_pptx.drawingml.connectors import resolve_connector_targets  # noqa: E402
from svg_write_guard import guarded_svg_batch, reject_svg_symlinks, select_svg_pages  # noqa: E402
from svg_xml import (  # noqa: E402
    MERMAID_ATTR,
    SVG_NS,
    is_svg_element,
    mermaid_stubs,
    parse_expansion_svg,
    reject_mermaid_stubs,
    svg_defs_edit,
    svg_element_spans,
)
from visualization_layout.expand import load_spec  # noqa: E402
from visualization_layout.spec import LayoutError  # noqa: E402


def describe() -> dict:
    """Return the grammar and a copyable XML-safe declaration."""
    return {
        "kinds": ["flowchart", "sequenceDiagram", "stateDiagram-v2"],
        "aliases": ["graph", "stateDiagram"], "directions": ["LR", "RL", "TD", "TB", "BT"],
        "shapes": {a + "label" + b: preset for a, (b, preset) in SHAPES.items()},
        "edges": ARROWS, "messages": MESSAGES, "theme": THEME,
        "stub": '<g id="arch" data-pptx-bounds="60 140 1160 480" data-pptx-mermaid="1">'
                '<metadata type="application/json">{"frame":[60,140,1160,480],'
                '"code":"flowchart LR\\nA --> B &amp; C"}</metadata></g>',
        "render": "mermaid_to_svg.py render --input FILE_OR_DASH [--frame X,Y,W,H] [--id ID] "
                  "[--theme JSON] [--out FILE] [--check-only]",
        "expand": "mermaid_to_svg.py expand PROJECT [PAGE.svg ...]",
    }


def _materialize(source, root, stubs):
    container = next((e for e in root if is_svg_element(e, "defs", root=root)), root)
    selected = {container, *stubs}
    spans = svg_element_spans(source, root, [e for e in root.iter() if e in selected], "Mermaid stubs")
    width, height = parse_project_viewbox(root.get("viewBox")).pixel_dimensions
    parents = {c: p for p in root.iter() for c in p}
    targets = _local_use_targets(root)
    used = {e.get("id") for e in root.iter() if e.get("id")}
    edits, definitions = [], []
    for stub in stubs:
        key = stub.get("id")
        if (not key or not is_svg_element(stub, "g", root=root) or stub.get(MERMAID_ATTR) != "1"
                or set(stub.attrib) - {"id", "data-pptx-bounds", MERMAID_ATTR}
                or len(stub) != 1 or not is_svg_element(stub[0], "metadata", root=root)
                or stub[0].attrib != {"type": "application/json"} or len(stub[0])
                or (stub.text or "").strip() or (stub[0].tail or "").strip()):
            raise ValueError("expected a keyed Mermaid group with one JSON metadata child")
        _check_reuse(stub, root, parents, targets)
        parent = parents[stub]
        while parent is not None:
            if (parent is not root and not is_svg_element(parent, "g", root=root)
                    or "transform" in parent.attrib or "data-pptx-replace-with" in parent.attrib):
                raise ValueError(f"{key}: use untransformed slide groups")
            parent = parents.get(parent)
        spec = load_spec(stub[0].text or "")
        if spec.setdefault("id", key) != key:
            raise ValueError(f"{key}: mismatched Mermaid id")
        if "data-pptx-bounds" in stub.attrib:
            bounds = list(map(float, stub.get("data-pptx-bounds").split()))
            if spec.setdefault("frame", bounds) != bounds:
                raise ValueError(f"{key}: frame must match data-pptx-bounds")
        prefix = key
        while any(name.startswith(prefix + "--") for name in used):
            prefix += "_"
        group, info = build({**spec, "id": prefix})
        group.set("id", key)
        if parents[stub] is root and not root.get("style") and root.get("font-family") == group.get("font-family"):
            group.attrib.pop("font-family")
        x, y, w, h = map(float, group.get("data-pptx-bounds").split())
        if x + w > width or y + h > height:
            raise ValueError(f"{key}: frame exceeds slide viewBox")
        used.update(e.get("id") for e in group.iter() if e.get("id"))
        defs = group.find("defs")
        if defs is not None:
            definitions.extend(defs)
            group.remove(defs)
        group.set(MERMAID_ATTR + "-expanded", info["kind"])
        span = spans[stub]
        if span.namespace is not None:
            group.set("xmlns", span.namespace)
        edits.append((span.start, span.end, ET.tostring(group, encoding="utf-8")))
    if definitions:
        edits.append(svg_defs_edit(source, spans[container], container, definitions))
    chunks, offset = [], 0
    for start, end, payload in sorted(edits):
        chunks.extend((source[offset:start], payload))
        offset = end
    result = b"".join([*chunks, source[offset:]])
    host = parse_expansion_svg(result)
    reject_mermaid_stubs(host, source="Expanded SVG")
    ids = Counter(e.get("id") for e in host.iter() if e.get("id"))
    if any(n > 1 for n in ids.values()):
        raise ValueError("duplicate id in expanded SVG")
    resolve_connector_targets(host)
    return result


def expand(project: Path, pages: Sequence[str | Path] = ()) -> dict:
    """Preflight all selected slides before publishing any replacement."""
    paths = select_svg_pages(project, pages)
    plans, total = [], 0
    for path in paths:
        reject_svg_symlinks(path)
        source = path.read_bytes()
        try:
            root = parse_expansion_svg(source, preserve_markup=True)
            stubs = mermaid_stubs(root)
            if stubs:
                plans.append((path, source, _materialize(source, root, stubs)))
                total += len(stubs)
        except (ET.ParseError, ValueError, ArithmeticError) as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
    guarded_svg_batch(plans, sync_slide_hashes=True)
    return {"expanded": total, "changed": len(plans), "checked": len(paths)}


def _render(args):
    raw = read_utf8_stdin() if args.input == "-" else Path(args.input).read_text(encoding="utf-8-sig")
    spec = load_spec(raw) if raw.lstrip().startswith("{") else {"code": raw}
    if args.id is not None:
        spec["id"] = args.id
    if args.frame is not None:
        spec["frame"] = args.frame
    if args.theme is not None:
        if not isinstance(spec.get("theme", {}), dict):
            raise ValueError("expected theme object")
        spec.setdefault("theme", {}).update(load_spec(args.theme))
    group, info = build(spec)
    if args.check_only:
        return {"ok": True, **info}
    if args.out is None:
        return ET.tostring(group, encoding="unicode")
    x, y, w, h = map(float, group.get("data-pptx-bounds").split())
    root = ET.Element("svg", xmlns=SVG_NS, viewBox=f"0 0 {math.ceil(x + w)} {math.ceil(y + h)}")
    defs = group.find("defs")
    if defs is not None:
        group.remove(defs)
        root.append(defs)
    root.append(group)
    args.out.write_text(ET.tostring(root, encoding="unicode") + "\n", encoding="utf-8")
    del info["min_required"]
    return {"path": str(args.out), **info}


def main(argv: Sequence[str] | None = None) -> int:
    """Run one Mermaid command."""
    parser = argparse.ArgumentParser(description="Compile Mermaid diagrams into native Office SVG.")
    commands = parser.add_subparsers(dest="command", required=True)
    schema = commands.add_parser("describe", help="Show syntax, defaults and inline stub")
    schema.add_argument("--compact", action="store_true", help="Print compact JSON (the default)")
    render = commands.add_parser("render", help="Compile Mermaid or a JSON spec")
    render.add_argument("--input", required=True, help="Mermaid or JSON file, or - for stdin")
    render.add_argument("--frame", type=float, nargs=4, metavar=("X", "Y", "W", "H"),
                        help="Slide rectangle as X Y W H or X,Y,W,H")
    render.add_argument("--id")
    render.add_argument("--theme", metavar="JSON")
    render.add_argument("-o", "--output", "--out", dest="out", type=Path, metavar="FILE")
    render.add_argument("--check-only", action="store_true")
    inline = commands.add_parser("expand", help="Expand selected inline stubs in svg_output")
    inline.add_argument("project", type=Path)
    inline.add_argument("pages", nargs="*")
    args = parser.parse_args(expand_rect_args(argv, "--frame"))
    try:
        if args.command == "describe":
            result = describe()
        elif args.command == "expand":
            result = expand(args.project, args.pages)
        else:
            result = _render(args)
        print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0
    except (OSError, ValueError, ArithmeticError, ET.ParseError, RuntimeError) as exc:
        error = {"ok": False, "error": str(exc)}
        if isinstance(exc, LayoutError):
            error["min_required"] = exc.min_required
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
