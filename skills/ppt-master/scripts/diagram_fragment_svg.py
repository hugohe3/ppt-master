#!/usr/bin/env python3
"""
PPT Master - Native Diagram SVG Fragments

Solve a measured diagram in page coordinates and emit a single group.
See docs/diagram-fragment.md for the input and diagnostic contracts.

Usage:
    python3 scripts/diagram_fragment_svg.py recall [TAG ...] [--tag TAG ...] [--limit 5]
    python3 scripts/diagram_fragment_svg.py describe [KIND ...] [--compact]
    python3 scripts/diagram_fragment_svg.py render --input FILE_OR_DASH [-o PATH] [--check-only] [--json-summary]
    python3 scripts/diagram_fragment_svg.py batch --input FILE_OR_DASH [--check-only] [--output-dir DIR]
    python3 scripts/diagram_fragment_svg.py expand PROJECT_OR_SVG [PAGE.svg ...] [--check] [--json]

Examples:
    python3 scripts/diagram_fragment_svg.py render --input - < stages.json
    python3 scripts/diagram_fragment_svg.py render --input tree.json --check-only

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio, read_utf8_stdin  # noqa: E402

configure_utf8_stdio()

from diagram_layout import (  # noqa: E402
    columns,
    compare,
    cycle,
    grid,
    hierarchy,
    items,
    pyramid,
    quadrant,
    sequence,
    swimlane,
)
from diagram_layout.capabilities import STRUCTURAL_STYLES, capability  # noqa: E402
from diagram_layout.geometry import LayoutError  # noqa: E402
from diagram_layout.measure import measure  # noqa: E402
from diagram_layout.spec import (  # noqa: E402
    APEXES,
    AXIS_LABELS,
    INPUTS,
    LABEL_MODES,
    MAX_PAGE_PX,
    POSITIONS,
    RING_LABEL_MODES,
    SIZINGS,
    STYLES,
    VARIANTS,
    Lane,
    Node,
    parse_spec,
)
from diagram_layout.variants import VARIANT_ENGINES  # noqa: E402
from diagram_layout.verify import verify, verify_rendered  # noqa: E402
from fragment_batch import (  # noqa: E402
    FRAME_FIELDS,
    add_batch_parser,
    describe_fragments,
    emit_fragment,
    frame_values,
    run_batch,
)
from hyperlink_contract import anchor_wrapped_group, parse_hyperlink_target, svg_hyperlink_href  # noqa: E402
from pptx_to_svg.preset_shorthand import _check_reuse, _local_use_targets, resolve_expand_targets  # noqa: E402
from svg_to_pptx.canvas_contract import parse_project_viewbox  # noqa: E402
from svg_to_pptx.drawingml.connectors import resolve_connector_targets  # noqa: E402
from svg_to_pptx.native_objects.marker_attributes import LEGACY_REPLACE_WITH_ATTR, REPLACE_WITH_ATTR  # noqa: E402
from svg_write_guard import guarded_svg_batch, reject_svg_symlinks, select_svg_pages  # noqa: E402
from svg_xml import (  # noqa: E402
    DIAGRAM_ATTR,
    diagram_stubs,
    is_svg_element,
    parse_expansion_svg,
    reject_diagram_stubs,
    svg_defs_edit,
    svg_element_spans,
)

ENGINES = {"sequence": sequence, "hierarchy": hierarchy, "swimlane": swimlane,
           "cycle": cycle, "quadrant": quadrant, "pyramid": pyramid, "compare": compare,
           "columns": columns, "grid": grid}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Print a native diagram SVG group, or check its layout without writing files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("recall", help="Rank offline diagram matches for English or Chinese tags.")
    search.add_argument("tags", nargs="*", metavar="TAG", help="One or more semantic tags or phrases.")
    search.add_argument("--tag", action="append", default=[], help="Repeat for additional semantic tags.")
    search.add_argument("--limit", type=int, default=5, help="Maximum matches (default 5).")
    describe = commands.add_parser("describe", help="Print JSON schemas for one or more diagram kinds.")
    describe.add_argument("kind", nargs="*", metavar="KIND", help=", ".join(INPUTS))
    describe.add_argument("--compact", action="store_true",
                          help="List variants and show required fields and a runnable example for the default.")
    render = commands.add_parser("render", help="Solve and verify one diagram.")
    render.add_argument("--input", required=True, metavar="FILE_OR_DASH", help="UTF-8 JSON file or - for stdin.")
    render.add_argument("-o", "--output", type=Path, metavar="PATH", help="Write the SVG group instead of stdout.")
    render.add_argument("--check-only", action="store_true", help="Print the layout summary instead of SVG.")
    render.add_argument("--json-summary", action="store_true", help="Also write the layout summary to stderr.")
    add_batch_parser(commands)
    inline = commands.add_parser("expand", help="Materialize inline diagram declarations in place.")
    inline.add_argument("path", type=Path, help="Project, SVG directory or SVG file.")
    inline.add_argument("pages", nargs="*", metavar="PAGE.svg", help="Select pages or add sibling SVG files.")
    inline.add_argument("--check", "--check-only", action="store_true", help="Preflight without writing.")
    inline.add_argument("--json", action="store_true", help="Print a compact JSON receipt (default).")
    return parser


def _describe_options(kind, variant, details):
    caps = capability(kind, variant)
    details.update(fields=caps.options, required=caps.required)
    if caps.default_style:
        details["default_item_style"] = caps.default_style
    else:
        details["required"] = (*caps.required, "item_style")
    if caps.styles != STYLES:
        details["item_style"] = caps.styles
    if caps.styles == STRUCTURAL_STYLES:
        details["style_scope"] = "fixed geometry, no card indicators"
    if caps.directions:
        details.update(direction=caps.directions, default_direction=caps.directions[0])
    if caps.connectors:
        details.update(connector=caps.connectors, default_connector=caps.connectors[0])
    elif caps.fixed_connector != "none":
        details["fixed_connector"] = caps.fixed_connector
    if caps.min_nodes:
        details["min_nodes"] = caps.min_nodes
    if caps.max_nodes:
        details["max_nodes"] = caps.max_nodes
    if kind != "wordcloud":
        details["node_required"] = ["id", "title" if caps.title_required else "title or body"]
    return details


def _describe(kind):
    result = {
        "required": ["id", "kind", "frame", "theme"],
        "options": "Only listed fields apply beyond shared fields. The first variant is the default.",
        "style_required": "Supply item_style unless default_item_style is listed. Variant choices take precedence.",
        "frame": list(FRAME_FIELDS),
        "item_style": STYLES,
        "theme": ["font_family?", "title_font_family?", "title_size?", "body_size?",
                  "surface? (defaults to bg or white)", "bg?", "accent?", "text?", "secondary_text?",
                  "border?", "connector?", "icon_stroke_width?", "palette? (2 to 8 #RRGGBB colors)",
                  "shadow? (boolean)"],
        "node": {"fields": list(Node.__annotations__),
                 "value": "progress-card or circular-progress only, finite 0 to 100, default 0",
                 "value_label": "progress-card, circular-progress or funnel metric",
                 "done": "done-list only, boolean, default true",
                 "side": "left or right, mindmap branches only",
                 "text": "nonempty lines only"},
        "gap": "nonnegative pixels",
    }
    rows = "nonempty array of id, title, body?, icon?, badge?, alt?"
    styled = rows + ", item_style?, value?, value_label?, done?"
    tree = dict(inputs="tree with children or nodes + edges with optional root", level_gap="pixels",
                level_styles="nonempty style array, last repeats")
    options = {
        "relation": {
            "edges": "nonempty array of [from, to] or {from, to, label?}",
            "network": dict(nodes="optional hub or center boolean", center="optional node id",
                            layout=["ring", "hub", "force"], edge_options=["accent", "dashed", "bidirectional"]),
            "dagre-flow": dict(nodes="optional shape diamond with fixed geometry", edges="acyclic"),
        },
        "wordcloud": dict(words="6 to 45: text, positive weight, accent?, alt?",
                          orientation=["horizontal", "mixed"], min_font_size="pixels", max_font_size="pixels"),
        "sequence": {
            "standard": dict(nodes="ordered array", sizing=SIZINGS, per_row="switchback integer >= 2",
                             row_gap="pixels", interlock="horizontal chevron or homePlate nodes only"),
            "funnel": dict(metric="badge or value_label"),
            "interaction": dict(actors="2 to 3: id, title, subtitle?, icon?, stroke_width?, accent?, alt?",
                                steps="2 to 7: id, from, to, title, body?, badge?, bidirectional?, alt?",
                                alias="interactions instead of steps"),
            "filter-mesh": dict(inputs="3 to 6", filters="1 to 3", outputs="1 to 3",
                                entries="id, title, body?, icon?, badge?, stroke_width?, accent?, alt?"),
        },
        "grid": dict(columns="optional integer 2 to 5", col_gap="pixels", row_gap="pixels"),
        "columns": dict(columns="2 to 5: id, title, subtitle?, emblem? or badge?, accent?, fill?, icon?, items",
                        items=styled),
        "hierarchy": dict(standard=tree, mindmap=dict(tree, levels="fixed root pill, branches, optional leaves"),
                          architecture=dict(layers="2 to 6 (alias nodes), id, title and 1 to 8 children each",
                                            styles="leaf modules only")),
        "swimlane": dict(lanes=list(Lane.__annotations__), nodes="lane id, optional stage on all or none",
                         edges="acyclic pairs [from, to], {from, to} or {source, target}"),
        "cycle": {"center": "requires id and title, subtitle aliases body",
                  "segmented-ring": dict(label_mode=RING_LABEL_MODES, inside="title required, subtitle aliases body"),
                  "circle-arrows": dict(styles="peer cards only, fixed center disc")},
        "quadrant": dict(quadrants="4 nodes with title and optional subtitle, body, items[]",
                         position=POSITIONS, axes=[*AXIS_LABELS, "arrows"],
                         automatic_connector="none without axes, line with axes, arrow with axes.arrows"),
        "pyramid": dict(nodes="top to bottom (alias tiers)", label_mode=LABEL_MODES, apex=APEXES,
                        automatic_connector="line for side labels, none for inside"),
        "compare": {
            "sides": "two objects: id, title, subtitle?, accent?, fill?, icon?, badge?, items",
            "paired-cards": dict(items=styled, center_label="defaults to VS"),
            "hierarchy-left-right": dict(items=styled, center_label="defaults to VS"),
            "mirror-bars": dict(items=rows, center_label="defaults to VS"),
            "opposing-arrows": dict(items=rows),
            "venn": dict(items=rows, intersection="optional title, body?, icon? or use center_label"),
        },
    }
    for name in ([kind] if kind else INPUTS):
        section = result[name] = options[name]
        if name in VARIANTS:
            section["variant"] = VARIANTS[name]
            for variant in VARIANTS[name]:
                section[variant] = _describe_options(name, variant, section.get(variant, {}))
        else:
            _describe_options(name, "", section)
    return result


def _describe_compact(kind):
    """Show one minimal input for the first (default) variant of each kind."""
    if kind is None:
        return {"items": {name: _describe_compact(name) for name in INPUTS}}
    variants = VARIANTS.get(kind, ())
    caps = capability(kind, variants[0] if variants else "")
    example = dict(id="demo", kind=kind, frame=[0, 0, 800, 450], theme={"accent": "#097E74"})
    if not caps.default_style:
        example["item_style"] = caps.styles[0]
    nodes = [dict(id=key, title=key.upper()) for key in "abcd"]
    if kind == "wordcloud":
        words = ("Plan", "Build", "Test", "Ship", "Learn", "Repeat")
        example["words"] = [dict(text=word, weight=i) for i, word in enumerate(words, 1)]
    elif kind in ("columns", "compare"):
        key = "columns" if kind == "columns" else "sides"
        example[key] = [dict(nodes[0], items=[nodes[2]]), dict(nodes[1], items=[nodes[3]])]
    elif kind == "quadrant":
        example["quadrants"] = nodes
    elif kind == "hierarchy":
        example["tree"] = dict(nodes[0], children=[nodes[1]])
    elif kind == "swimlane":
        example.update(lanes=[dict(id="team", label="Team")],
                       nodes=[dict(n, lane="team") for n in nodes[:2]], edges=[["a", "b"]])
    else:
        example["nodes"] = nodes[:caps.min_nodes]
        if kind == "relation":
            example["edges"] = [["a", "b"], ["a", "c"]]
    return dict(kind=kind, required=list(example), variants=variants, example=example)


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON field {key!r}")
        result[key] = value
    return result


def _finite(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(f"Expected a finite number, got {token}")
    return value


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _load_spec(data):
    return json.loads(data, object_pairs_hook=_unique_keys, parse_float=_finite, parse_constant=_finite)


def _box(box):
    return [round(value, 6) for value in box]


def _solve(raw):
    """Run the same preflight on the requested frame and every proposed retry."""
    spec = parse_spec(raw)
    metrics = [measure(node, spec.theme) for node in spec.nodes]
    engine = VARIANT_ENGINES.get(spec.variant or spec.kind) or ENGINES[spec.kind]
    layout = engine.solve(spec, metrics)
    issues = verify(spec, layout)
    fragment = "" if issues else items.render(spec, layout)
    if not issues:
        verify_rendered(raw, spec, layout, fragment)
    return spec, layout, fragment, issues


def _retry_size(raw, frame, bounds):
    """Re-solve at integer sizes because wrapping, routes and labels depend on both axes."""
    x, y, width, height = frame
    limit = (math.floor(MAX_PAGE_PX - x), math.floor(MAX_PAGE_PX - y))
    previous = (width, height)
    for attempt in range(8):
        size = tuple(math.ceil(n - 1e-8) for n in bounds[2:])
        # Try the exact measured size first. Grow geometrically when a label
        # is still blocked or the new aspect ratio keeps moving the bounds.
        if attempt > 1 or all(n <= p for n, p in zip(size, previous)):
            size = tuple(min(cap, max(n, math.ceil(p * 1.25))) for n, p, cap in zip(size, previous, limit))
        if size[0] > limit[0] or size[1] > limit[1] or size == previous:
            break
        try:
            _, layout, _, issues = _solve(dict(raw, frame=[x, y, *size]))
        except (ValueError, OverflowError, RecursionError):
            break
        if not issues:
            return dict(width=size[0], height=size[1])
        previous, bounds = size, layout.bounds
    return None


def _compact_layout_hint(spec):
    if spec.variant == "segmented-ring" and spec.label_mode == "outside":
        return ('Try "label_mode": "inside" with a short title on each node, or remove label_mode '
                'and try "variant": "ring" or "radial" (requires center) with an explicit item_style '
                'and the default connector.')
    if spec.variant == "circle-arrows":
        return 'Try "variant": "ring" to free the space used by the arrow segments.'
    if spec.variant == "quarter-circular":
        return 'Try "variant": "grid" with "item_style": "card" to free the space used by the central disc.'
    return None


def _preflight(raw, diagnostic):
    spec, layout, fragment, issues = _solve(raw)
    if issues and (spec.kind == "relation" or layout.bounds.w > spec.frame.w + 1e-6
                   or layout.bounds.h > spec.frame.h + 1e-6):
        retry = _retry_size(raw, spec.frame, layout.bounds)
        if retry:
            diagnostic["min_required"] = retry
            hint = _compact_layout_hint(spec)
            if hint:
                diagnostic["fix_hint"] = hint
        else:
            issues.append({"message": "No verified retry size found. Revise the layout or content."})
    return spec, layout, fragment, issues


def _issue_message(issues, diagnostic):
    messages = list(dict.fromkeys(issue["message"] for issue in issues))
    if "fix_hint" in diagnostic:
        messages.append(diagnostic["fix_hint"])
    return " | ".join(messages)


def _batch_diagram(data, result):
    raw = dict(data)
    raw.setdefault("id", raw.pop("key"))
    if isinstance(raw.get("kind"), str):
        result["layout"] = raw["kind"]
    try:
        _, layout, fragment, issues = _preflight(raw, result)
    except LayoutError as exc:
        result["nodes"] = exc.nodes
        raise
    result["bounds"] = _box(layout.bounds)
    if issues:
        raise ValueError(_issue_message(issues, result))
    return fragment


def _inline_spec(stub, root, parents, targets):
    key = stub.get("id")
    allowed = {"id", DIAGRAM_ATTR, "data-pptx-bounds", "href", "data-pptx-alt"}
    if (not key or not is_svg_element(stub, "g", root=root) or stub.get(DIAGRAM_ATTR) != "1"
            or set(stub.attrib) - allowed or len(stub) != 1 or not is_svg_element(stub[0], "metadata", root=root)
            or stub[0].attrib != {"type": "application/json"} or len(stub[0])
            or (stub.text or "").strip() or (stub[0].tail or "").strip()):
        raise ValueError(f'Expected a keyed <g {DIAGRAM_ATTR}="1"> with one JSON metadata child')
    try:
        _check_reuse(stub, root, parents, targets)
    except ValueError as exc:
        raise ValueError("Place diagram declarations outside <symbol> and local <use> targets") from exc
    parent = parents[stub]
    if anchor_wrapped_group(parent) is stub:
        if "href" in stub.attrib:
            raise ValueError("Supply the diagram hyperlink only once")
        parse_hyperlink_target(svg_hyperlink_href(parent))
        parent = parents[parent]
    top_level = parent is root
    while parent is not None:
        if REPLACE_WITH_ATTR in parent.attrib or LEGACY_REPLACE_WITH_ATTR in parent.attrib:
            raise ValueError("Place diagram declarations outside native replacement groups")
        if (parent is not root and not is_svg_element(parent, "g", root=root)
                or "transform" in parent.attrib):
            raise ValueError("Place absolute diagram frames in untransformed slide groups")
        parent = parents.get(parent)

    try:
        raw = _load_spec(stub[0].text or "")
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid diagram JSON: {exc}") from exc
    if not isinstance(raw, dict) or raw.setdefault("id", key) != key:
        raise ValueError("Expected a diagram object whose id matches the group id")
    if "data-pptx-bounds" in stub.attrib:
        bounds = list(map(float, stub.get("data-pptx-bounds").split()))
        if frame_values(raw.setdefault("frame", bounds)) != bounds:
            raise ValueError("Diagram frame must match data-pptx-bounds")
    return raw, top_level


def _inline_group(stub, root, raw, top_level, used, canvas):
    # Scope all generated IDs at the source, including paint servers and connector bindings.
    prefix = key = raw["id"]
    while any(name.startswith(prefix + "--") for name in used):
        prefix += "_"
    if prefix != key:
        parse_spec(raw)  # Validate the original id too, including reserved suffixes.
    diagnostic = {}
    spec, _, fragment, issues = _preflight(dict(raw, id=prefix), diagnostic)
    if issues:
        hint = f" (min_required={diagnostic['min_required']})" if "min_required" in diagnostic else ""
        raise ValueError(_issue_message(issues, diagnostic) + hint)
    if spec.frame.right > canvas[0] or spec.frame.bottom > canvas[1]:
        raise ValueError("Diagram frame exceeds slide viewBox")
    group = ET.fromstring(fragment)
    group.set("id", key)
    group.set(DIAGRAM_ATTR + "-expanded", spec.kind)
    for attr in ("data-pptx-bounds", "data-pptx-alt"):
        if attr in stub.attrib:
            group.set(attr, stub.get(attr))
    if not top_level or root.get("style") or root.get("font-family") != spec.theme.font_family:
        group.set("font-family", spec.theme.font_family)
    if spec.kind == "wordcloud":
        from compact_svg_styles import compact_svg_style_tree
        from visualization_layout.geometry import plot_comment

        area = ET.Element("g", id=key + "-chartArea")
        area.append(plot_comment(key, dict(zip(FRAME_FIELDS, spec.frame))))
        area.extend(child for child in group if child.tag != "defs")
        group[:] = group.findall("defs")
        ET.SubElement(group, "metadata", type="application/json").text = _json({"words": raw["words"]})
        group.append(area)
        host = ET.Element("svg")
        host.append(group)
        compact_svg_style_tree(host, promote_root_font=False)
    if "href" in stub.attrib:
        parse_hyperlink_target(stub.get("href"))
        anchor = ET.Element("a", href=stub.get("href"))
        anchor.append(group)
        return anchor
    return group


def _materialize(source, root, stubs):
    container = next((e for e in root if is_svg_element(e, "defs", root=root)), root)
    selected = {container, *stubs}
    spans = svg_element_spans(source, root, [e for e in root.iter() if e in selected], "Diagram stubs")
    canvas = parse_project_viewbox(root.get("viewBox")).pixel_dimensions
    parents = {child: parent for parent in root.iter() for child in parent}
    targets = _local_use_targets(root)
    used = targets | {e.get("id") for e in root.iter() if e.get("id")}
    definitions, edits = [], []
    for stub in stubs:
        try:
            raw, top_level = _inline_spec(stub, root, parents, targets)
            group = _inline_group(stub, root, raw, top_level, used, canvas)
        except (ValueError, ArithmeticError, RuntimeError) as exc:
            raise ValueError(f"{stub.get('id', DIAGRAM_ATTR)}: {exc}") from exc
        used.update(e.get("id") for e in group.iter() if e.get("id"))
        # Variants may define gradients inside individual nodes.
        for parent in group.iter():
            for defs in parent.findall("defs"):
                definitions.extend(defs)
                parent.remove(defs)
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
    reject_diagram_stubs(host, source="Expanded SVG")
    ids = [e.get("id") for e in host.iter() if e.get("id")]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate id in expanded SVG")
    resolve_connector_targets(host)
    return result


def expand(path: Path, pages: Sequence[str | Path] = (), *, check: bool = False) -> dict:
    """Preflight all selected diagrams before publishing any slide or authoring hash."""
    if pages and path.is_dir():
        paths = select_svg_pages(path.parent if path.name == "svg_output" else path, pages)
    else:
        paths = resolve_expand_targets([str(path), *map(str, pages)])
    if not paths:
        raise ValueError(f"No SVG files in {path}")
    plans, total = [], 0
    for svg in paths:
        reject_svg_symlinks(svg)
        source = svg.read_bytes()
        try:
            root = parse_expansion_svg(source, preserve_markup=True)
            stubs = diagram_stubs(root)
            if stubs:
                plans.append((svg, source, _materialize(source, root, stubs)))
                total += len(stubs)
        except (ValueError, ArithmeticError, RuntimeError, ET.ParseError) as exc:
            raise ValueError(f"{svg.name}: {exc}") from exc
    if not check:
        guarded_svg_batch(plans, sync_slide_hashes=True)
    return {"expanded": total, "changed": 0 if check else len(plans), "checked": len(paths)}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args, trailing = parser.parse_known_args(argv)
    # argparse stops collecting positional tags at the first intervening option.
    if trailing and (args.command != "recall" or any(arg.startswith("-") for arg in trailing)):
        parser.error(f"unrecognized arguments: {' '.join(trailing)}")
    if args.command == "batch":
        return run_batch(args, _batch_diagram, layout=None)
    if args.command == "expand":
        try:
            print(_json(expand(args.path, args.pages, check=args.check)))
        except (OSError, ValueError, RuntimeError, ArithmeticError, ET.ParseError) as exc:
            print(_json({"ok": False, "error": str(exc)}), file=sys.stderr)
            return 2
        return 0
    if args.command == "recall":
        from diagram_layout.recall import recall

        tags = args.tags + args.tag + trailing
        if not tags:
            parser.error("recall requires at least one positional TAG or --tag TAG")
        try:
            print(_json(recall(tags, args.limit)))
        except ValueError as exc:
            print(_json(dict(status="error", issues=[{"message": str(exc)}])), file=sys.stderr)
            return 2
        return 0
    if args.command == "describe":
        describe = _describe_compact if args.compact else _describe
        print(_json(describe_fragments(parser, args.kind, INPUTS, describe)))
        return 0

    diagnostic = dict(status="error", kind=None, frame=None, min_required=dict(width=None, height=None))
    try:
        data = read_utf8_stdin() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
        raw = _load_spec(data)
        if isinstance(raw, dict):
            diagnostic.update(kind=raw.get("kind"), frame=raw.get("frame"))
        spec, layout, fragment, issues = _preflight(raw, diagnostic)
        if not issues and not args.check_only:
            emit_fragment(fragment, args.output)
    except LayoutError as exc:
        issues = [{"nodes": exc.nodes, "message": str(exc)}]
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        issues = [{"message": str(exc)}]
    if issues:
        print(_json(dict(diagnostic, issues=issues)), file=sys.stderr)
        return 2

    summary = _json(dict(status="ok", kind=spec.kind, frame=spec.frame, used_bounds=_box(layout.bounds),
                         node_count=len(layout.nodes), edge_count=len(layout.routes),
                         nodes=[dict(id=n.id, box=_box(layout.nodes[n.id].box)) for n in spec.nodes]))
    if args.json_summary:
        print(summary, file=sys.stderr)
    if args.check_only:
        print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
