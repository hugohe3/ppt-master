#!/usr/bin/env python3
"""
PPT Master - Native Diagram SVG Fragments

Solve a measured diagram in page coordinates and emit a single group.
See docs/diagram-fragment.md for the input and diagnostic contracts.

Usage:
    python3 scripts/diagram_fragment_svg.py recall --tag TAG [--tag TAG ...] [--limit 5]
    python3 scripts/diagram_fragment_svg.py describe [KIND ...]
    python3 scripts/diagram_fragment_svg.py render --input FILE_OR_DASH [--check-only] [--json-summary]
    python3 scripts/diagram_fragment_svg.py batch --input FILE_OR_DASH [--check-only] [--output-dir DIR]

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
from pathlib import Path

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
    run_batch,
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
    search.add_argument("--tag", action="append", required=True, help="Repeat for additional semantic tags.")
    search.add_argument("--limit", type=int, default=5, help="Maximum matches (default 5).")
    describe = commands.add_parser("describe", help="Print JSON schemas for one or more diagram kinds.")
    describe.add_argument("kind", nargs="*", metavar="KIND", help=", ".join(INPUTS))
    render = commands.add_parser("render", help="Solve and verify one diagram.")
    render.add_argument("--input", required=True, metavar="FILE_OR_DASH", help="UTF-8 JSON file or - for stdin.")
    render.add_argument("--check-only", action="store_true", help="Print the layout summary instead of SVG.")
    render.add_argument("--json-summary", action="store_true", help="Also write the layout summary to stderr.")
    add_batch_parser(commands)
    return parser


def _describe_options(kind, variant, details):
    caps = capability(kind, variant)
    details.update(fields=caps.options, required=caps.required)
    if caps.default_style:
        details["default_item_style"] = caps.default_style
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
        "theme": ["font_family", "title_font_family?", "title_size", "body_size", "surface or bg",
                  "accent", "text", "secondary_text", "border or connector", "icon_stroke_width?",
                  "palette? (2 to 8 #RRGGBB colors)", "shadow? (boolean)"],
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


def _preflight(raw, diagnostic):
    spec, layout, fragment, issues = _solve(raw)
    if issues and (spec.kind == "relation" or layout.bounds.w > spec.frame.w + 1e-6
                   or layout.bounds.h > spec.frame.h + 1e-6):
        retry = _retry_size(raw, spec.frame, layout.bounds)
        if retry:
            diagnostic["min_required"] = retry
        else:
            issues.append({"message": "No verified retry size found. Revise the layout or content."})
    return spec, layout, fragment, issues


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
        raise ValueError(" | ".join(dict.fromkeys(issue["message"] for issue in issues)))
    return fragment


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "batch":
        return run_batch(args, _batch_diagram, layout=None)
    if args.command == "recall":
        from diagram_layout.recall import recall

        try:
            print(_json(recall(args.tag, args.limit)))
        except ValueError as exc:
            print(_json(dict(status="error", issues=[{"message": str(exc)}])), file=sys.stderr)
            return 2
        return 0
    if args.command == "describe":
        print(_json(describe_fragments(parser, args.kind, INPUTS, _describe)))
        return 0

    diagnostic = dict(status="error", kind=None, frame=None, min_required=dict(width=None, height=None))
    try:
        data = read_utf8_stdin() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
        raw = json.loads(data, object_pairs_hook=_unique_keys, parse_float=_finite, parse_constant=_finite)
        if isinstance(raw, dict):
            diagnostic.update(kind=raw.get("kind"), frame=raw.get("frame"))
        spec, layout, fragment, issues = _preflight(raw, diagnostic)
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
    print(summary if args.check_only else fragment)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
