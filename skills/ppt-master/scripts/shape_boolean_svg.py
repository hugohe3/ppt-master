#!/usr/bin/env python3
"""
PPT Master - Shape Boolean SVG Fragment Tool

Print canonical path fragments or expand inline Boolean groups in svg_output.
See references/native-shape-authoring.md §2 and docs/svg-pipeline.md.

Usage:
    python3 scripts/shape_boolean_svg.py describe
    python3 scripts/shape_boolean_svg.py expand PROJECT [PAGE.svg ...]
    python3 scripts/shape_boolean_svg.py render SVG_FILE_OR_DASH \
        --operation OPERATION --source ID --source ID --id OUTPUT_ID
    python3 scripts/shape_boolean_svg.py render-spec --input FILE_OR_DASH

Examples:
    python3 scripts/shape_boolean_svg.py render slide.svg \
        --operation intersect --source circle --source card --id overlap
    python3 scripts/shape_boolean_svg.py render - \
        --operation subtract --source body --source cutout --id result \
        --fill "#2563EB" --stroke none < scratch.svg
    python3 scripts/shape_boolean_svg.py render-spec --input - <<'EOF'
    {"operation":"subtract","id":"wing-1","fill":"#214695","stroke":"none",
     "operands":[{"type":"rect","frame":[80,180,480,280],"rx":12},
                 {"type":"circle","cx":560,"cy":320,"r":128}]}
    EOF

Dependencies:
    skia-pathops, local PPT Master modules, and uharfbuzz for text operands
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

from console_encoding import configure_utf8_stdio, read_utf8_stdin  # noqa: E402

configure_utf8_stdio()

from slide_roster import discover_slide_svgs  # noqa: E402
from svg_to_pptx.drawingml.utils import parse_project_paint, parse_shape_spec_json  # noqa: E402
from svg_to_pptx.shape_boolean import BOOLEAN_OPERATIONS, render_boolean_spec_fragments  # noqa: E402
from svg_write_guard import guarded_svg_batch, reject_svg_symlinks  # noqa: E402
from svg_xml import (  # noqa: E402
    BOOLEAN_ATTR,
    COMPONENT_ATTR,
    boolean_stubs,
    is_svg_element,
    parse_expansion_svg,
    reject_boolean_stubs,
    svg_element_spans,
)

_EXPANDED = BOOLEAN_ATTR + "-expanded"
_OTHER_STUBS = {COMPONENT_ATTR, "data-pptx-preset", "data-pptx-visual-spec", _EXPANDED}


def describe() -> dict:
    """Show one executable inline example and the shared operand contract."""
    rect = {"type": "rect", "frame": [0, 0, 160, 80]}
    circle = {"type": "circle", "cx": 120, "cy": 40, "r": 20}
    spec = {"operation": "subtract", "fill": "#0F766E", "operands": [rect, circle]}
    payload = json.dumps(spec, separators=(",", ":"))
    return {
        "operations": sorted(BOOLEAN_OPERATIONS),
        "aliases": {"xor": "combine"},
        "operands": {
            "rect": rect, "circle": circle,
            "ellipse": {"type": "ellipse", "cx": 80, "cy": 40, "rx": 60, "ry": 30},
            "polygon": {"type": "polygon", "points": [[0, 0], [80, 0], [40, 80]]},
            "path": {"type": "path", "d": "M0 0H80V80Z"},
            "preset": {"type": "preset", "preset": "chevron", "frame": rect["frame"]},
            "text": {"type": "text", "text": "A", "x": 40, "y": 60, "font_size": 48, "font_family": "Arial"},
        },
        "spec": "Use 2+ closed operands in group coordinates. First is primary for subtract and partition.",
        "paint": "Set fill or stroke. Optional fill_opacity, fill_rule, stroke_width, stroke_opacity.",
        "pieces": "fragment and partition cycle fills. Only partition accepts exclude_cutters.",
        "stub": f"""<g id="cutout" data-pptx-bounds="0 0 160 80" {BOOLEAN_ATTR}='{payload}'/>""",
        "expand": "shape_boolean_svg.py expand <project> [page.svg ...]",
        "render-spec": "shape_boolean_svg.py render-spec --input - takes the same spec plus id, or a batch.",
        "draft": "svg_draft.py Draft.boolean(operation, operands, fill=..., piece_fills=...)",
    }


def _select_pages(project: Path, pages: Sequence[str | Path]) -> list[Path]:
    reject_svg_symlinks(project)
    project = project.resolve()
    if project.is_file():
        if pages or project.parent.name != "svg_output" or project.suffix != ".svg":
            raise ValueError("Select a project or one <project>/svg_output/*.svg")
        return [project]
    directory = project / "svg_output"
    reject_svg_symlinks(directory)
    roster = discover_slide_svgs(directory)
    selected = set()
    for page in map(Path, pages):
        candidate = (directory if page.parent == Path(".") else project) / page
        if candidate not in roster:
            raise ValueError(f"Select a slide in {directory}: {page}")
        selected.add(candidate)
    if not roster:
        raise ValueError(f"No slides in {directory}")
    return [page for page in roster if not selected or page in selected]


def _canonical_paint(path: ET.Element) -> None:
    """Split functional or hex alpha into the corresponding SVG opacity."""
    for channel in ("fill", "stroke"):
        kind, value, alpha = parse_project_paint(path.get(channel), channel)
        if kind == "color":
            path.set(channel, f"#{value}")
            if alpha != 1:
                key = channel + "-opacity"
                opacity = alpha * float(path.get(key, "1"))
                path.set(key, f"{opacity:.8f}".rstrip("0").rstrip("."))


def _render_stub(stub: ET.Element, namespace: str | None) -> bytes:
    try:
        spec = parse_shape_spec_json(stub.get(BOOLEAN_ATTR))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid {BOOLEAN_ATTR} JSON: {exc}") from exc
    if not isinstance(spec, dict) or spec.get("as_clip_path"):
        raise ValueError(f"{BOOLEAN_ATTR} requires one painted Boolean spec object")
    # render-spec requires an output ID. Keep generated paths anonymous unless
    # the spec explicitly names them, preserving the host group's identity.
    fragment = render_boolean_spec_fragments({"id": "boolean", **spec})
    group = ET.fromstring(f"<g>{fragment}</g>")
    group.attrib.update(stub.attrib)
    del group.attrib[BOOLEAN_ATTR]
    group.set(_EXPANDED, spec["operation"].strip().lower())
    if namespace is not None:
        group.set("xmlns", namespace)
    for path in group:
        if "id" not in spec or path.get("id") == stub.get("id"):
            path.attrib.pop("id")
        _canonical_paint(path)
    return ET.tostring(group, encoding="utf-8")


def _materialize(source: bytes, root: ET.Element, stubs: list[ET.Element]) -> bytes:
    spans = svg_element_spans(source, root, stubs, "Boolean stubs")
    parents = {child: node for node in root.iter() for child in node}
    chunks = []
    offset = 0
    for stub, span in spans.items():
        if not is_svg_element(stub, "g", root=root) or len(stub) or (stub.text or "").strip():
            raise ValueError(f"Use {BOOLEAN_ATTR} only on an empty SVG <g>")
        if _OTHER_STUBS.intersection(stub.attrib):
            raise ValueError("Use a separate group for each inline declaration")
        if "style" in stub.attrib or any("rgba(" in stub.get(key, "").lower() for key in ("fill", "stroke")):
            raise ValueError("Use SVG presentation attributes and separate fill-opacity or stroke-opacity")
        parent = parents[stub]
        while parent is not root:
            if (not any(is_svg_element(parent, tag, root=root) for tag in ("g", "a"))
                    or _OTHER_STUBS.intersection(parent.attrib) or BOOLEAN_ATTR in parent.attrib):
                raise ValueError("Place Boolean stubs on the slide outside definitions and other stubs")
            parent = parents[parent]
        chunks.extend((source[offset:span.start], _render_stub(stub, span.namespace)))
        offset = span.end
    result = b"".join([*chunks, source[offset:]])
    host = ET.fromstring(result)
    reject_boolean_stubs(host, source="Expanded SVG")
    ids = Counter(e.get("id") for e in host.iter() if e.get("id"))
    for key, count in ids.items():
        if count > 1:
            raise ValueError(f"Duplicate id {key!r} in expanded slide")
    return result


def expand(project: Path, pages: Sequence[str | Path] = ()) -> dict:
    """Validate the entire selection before publishing any edited SVG."""
    paths = _select_pages(project, pages)
    plans = []
    total = 0
    for path in paths:
        reject_svg_symlinks(path)
        original = path.read_bytes()
        try:
            root = parse_expansion_svg(original, preserve_markup=True)
            stubs = boolean_stubs(root)
            if not stubs:
                continue
            result = _materialize(original, root, stubs)
        except (ValueError, RuntimeError, ET.ParseError, ArithmeticError) as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
        plans.append((path, original, result))
        total += len(stubs)
    guarded_svg_batch(plans)
    return {"expanded": total, "changed": len(plans), "checked": len(paths)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Render Boolean paths to stdout or expand inline Boolean groups in place.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("describe", help="Print the Boolean spec and handoffs as compact JSON.")
    apply = subparsers.add_parser("expand", help="Materialize empty Boolean groups in svg_output.")
    apply.add_argument("project", type=Path, help="Project directory or one svg_output slide.")
    apply.add_argument("pages", type=Path, nargs="*", metavar="PAGE.svg", help="Optional slide filenames.")

    render_parser = subparsers.add_parser(
        "render",
        help="Print SVG-root-coordinate Boolean-result paths to stdout.",
    )
    render_parser.add_argument(
        "svg_file",
        type=str,
        help="Source SVG file containing the operand elements, or - for stdin.",
    )
    render_parser.add_argument(
        "--operation",
        required=True,
        choices=sorted(BOOLEAN_OPERATIONS),
        help=(
            "PowerPoint-compatible merge-shapes operation, or 'partition' to "
            "slice only the first source with later sources as cutters."
        ),
    )
    render_parser.add_argument(
        "--exclude-cutters",
        action="store_true",
        help=(
            "With --operation partition, subtract cutters from the primary "
            "shape and split the remaining disconnected pieces (gapped tiers/rings)."
        ),
    )
    render_parser.add_argument(
        "--source",
        action="append",
        required=True,
        dest="source_ids",
        metavar="ID",
        help=(
            "Operand element id in merge order; repeat at least twice. "
            "The first operand is primary for subtract and style inheritance."
        ),
    )
    render_parser.add_argument(
        "--id",
        required=True,
        dest="output_id",
        help="Stable id for the result, or the base id for fragment results.",
    )
    render_parser.add_argument(
        "--font-dir",
        action="append",
        default=[],
        dest="font_dirs",
        type=Path,
        metavar="PATH",
        help=(
            "Additional font directory for text operands; repeat as needed. "
            "Explicit directories are searched before system font directories."
        ),
    )
    render_parser.add_argument(
        "--fill",
        help="Override the primary shape's solid SVG fill, or use none.",
    )
    render_parser.add_argument(
        "--fill-opacity",
        type=float,
        help="Override fill opacity from 0 to 1.",
    )
    render_parser.add_argument(
        "--stroke",
        help="Override the primary shape's solid SVG stroke, or use none.",
    )
    render_parser.add_argument(
        "--stroke-width",
        type=float,
        help="Override stroke width in SVG page units.",
    )
    render_parser.add_argument(
        "--stroke-miterlimit",
        help="Override the primary shape's unitless SVG miter limit.",
    )
    render_parser.add_argument(
        "--stroke-opacity",
        type=float,
        help="Override stroke opacity from 0 to 1.",
    )
    render_parser.add_argument(
        "--as-clip-path",
        action="store_true",
        help=(
            "Emit a <defs>-ready <clipPath id=...><path d=.../></clipPath> "
            "for <image clip-path='url(#id)' preserveAspectRatio='xMidYMid slice'/> "
            "instead of a painted path. Rejects holes and multi-contour results."
        ),
    )

    spec_parser = subparsers.add_parser(
        "render-spec",
        help="Print Boolean-result paths from an inline JSON spec or batch array.",
    )
    spec_parser.add_argument(
        "--input",
        required=True,
        metavar="FILE_OR_DASH",
        help=(
            "UTF-8 JSON spec object, array of spec objects, or "
            "{shared, items} wrapper; use - to read from stdin."
        ),
    )
    spec_parser.add_argument(
        "--as-clip-path",
        action="store_true",
        help=(
            "Default every spec item to emit a <defs>-ready <clipPath> "
            "instead of a painted path (per-item as_clip_path overrides)."
        ),
    )
    spec_parser.add_argument(
        "--font-dir",
        action="append",
        default=[],
        dest="font_dirs",
        type=Path,
        metavar="PATH",
        help=(
            "Additional font directory for text operands; repeat as needed."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command in {"describe", "expand"}:
        try:
            result = describe() if args.command == "describe" else expand(args.project, args.pages)
        except (OSError, ValueError, RuntimeError) as exc:
            print(json.dumps({"error": str(exc)}), file=sys.stderr)
            return 2
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0

    try:
        for font_dir in args.font_dirs:
            if not font_dir.is_dir():
                raise ValueError(f"--font-dir is not a directory: {font_dir}")

        if args.command == "render-spec":
            payload = _read_spec_input(args.input)
            fragment = render_boolean_spec_fragments(
                payload,
                font_dirs=args.font_dirs,
                as_clip_path=args.as_clip_path,
            )
        else:
            style = _style_from_args(args)
            _validate_render_args(args)
            from svg_to_pptx.shape_boolean import (
                render_boolean_svg_fragments,
                render_boolean_svg_fragments_from_xml,
            )

            if args.svg_file == "-":
                fragment = render_boolean_svg_fragments_from_xml(
                    read_utf8_stdin(),
                    operation=args.operation,
                    source_ids=args.source_ids,
                    output_id=args.output_id,
                    style=style or None,
                    font_dirs=args.font_dirs,
                    exclude_cutters=args.exclude_cutters,
                    as_clip_path=args.as_clip_path,
                )
            else:
                fragment = render_boolean_svg_fragments(
                    Path(args.svg_file),
                    operation=args.operation,
                    source_ids=args.source_ids,
                    output_id=args.output_id,
                    style=style or None,
                    font_dirs=args.font_dirs,
                    exclude_cutters=args.exclude_cutters,
                    as_clip_path=args.as_clip_path,
                )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(fragment)
    return 0


def _read_spec_input(input_path: str) -> object:
    try:
        raw = (
            read_utf8_stdin()
            if input_path == "-"
            else Path(input_path).read_text(encoding="utf-8")
        )
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Cannot read spec input {input_path!r}: {exc}") from exc
    try:
        return parse_shape_spec_json(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid spec JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc


def _validate_render_args(args: argparse.Namespace) -> None:
    if len(args.source_ids) < 2:
        raise ValueError("--source must be repeated at least twice")
    if len(set(args.source_ids)) != len(args.source_ids):
        raise ValueError("--source ids must be unique")
    if not args.output_id.strip():
        raise ValueError("--id must not be empty")
    for font_dir in args.font_dirs:
        if not font_dir.is_dir():
            raise ValueError(f"--font-dir is not a directory: {font_dir}")


def _style_from_args(args: argparse.Namespace) -> dict[str, str]:
    style: dict[str, str] = {}
    if args.fill is not None:
        style["fill"] = args.fill
    if args.fill_opacity is not None:
        _validate_opacity("--fill-opacity", args.fill_opacity)
        style["fill-opacity"] = str(args.fill_opacity)
    if args.stroke is not None:
        style["stroke"] = args.stroke
    if args.stroke_miterlimit is not None:
        style["stroke-miterlimit"] = args.stroke_miterlimit
    if args.stroke_width is not None:
        if not math.isfinite(args.stroke_width) or args.stroke_width < 0:
            raise ValueError("--stroke-width must be greater than or equal to 0")
        style["stroke-width"] = str(args.stroke_width)
    if args.stroke_opacity is not None:
        _validate_opacity("--stroke-opacity", args.stroke_opacity)
        style["stroke-opacity"] = str(args.stroke_opacity)
    return style


def _validate_opacity(option: str, value: float) -> None:
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{option} must be between 0 and 1")


if __name__ == "__main__":
    raise SystemExit(main())
