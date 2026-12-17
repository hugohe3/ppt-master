#!/usr/bin/env python3
"""
PPT Master - Native Diagram SVG Fragments

Solve a measured diagram in page coordinates and emit a single group.
See docs/diagram-fragment.md for the input and diagnostic contracts.

Usage:
    python3 scripts/diagram_fragment_svg.py describe [KIND]
    python3 scripts/diagram_fragment_svg.py render --input FILE_OR_DASH [--check-only] [--json-summary]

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
from diagram_layout.geometry import LayoutError  # noqa: E402
from diagram_layout.measure import measure  # noqa: E402
from diagram_layout.relation import NETWORK_STYLES  # noqa: E402
from diagram_layout.spec import (  # noqa: E402
    APEXES,
    AXIS_LABELS,
    CONNECTORS,
    DIRECTIONS,
    INPUTS,
    LABEL_MODES,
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
from diagram_layout.verify import verify  # noqa: E402

ENGINES = {"sequence": sequence, "hierarchy": hierarchy, "swimlane": swimlane,
           "cycle": cycle, "quadrant": quadrant, "pyramid": pyramid, "compare": compare,
           "columns": columns, "grid": grid}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Print a native diagram SVG group, or check its layout without writing files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    describe = commands.add_parser("describe", help="Print a compact JSON schema reference.")
    describe.add_argument("kind", choices=tuple(INPUTS), nargs="?")
    render = commands.add_parser("render", help="Solve and verify one diagram.")
    render.add_argument("--input", required=True, metavar="FILE_OR_DASH", help="UTF-8 JSON file or - for stdin.")
    render.add_argument("--check-only", action="store_true", help="Print the layout summary instead of SVG.")
    render.add_argument("--json-summary", action="store_true", help="Also write the layout summary to stderr.")
    return parser


def _describe(kind):
    result = {
        "required": ["id", "kind", "frame", "theme"],
        "style_required": "item_style required except for relation, wordcloud, interaction and filter-mesh",
        "frame": ["x", "y", "width", "height"],
        "item_style": STYLES,
        "theme": ["font_family", "title_font_family?", "title_size", "body_size", "surface or bg",
                  "accent", "text", "secondary_text", "border or connector", "icon_stroke_width?",
                  "palette? (2 to 8 #RRGGBB colors)", "shadow? (boolean)"],
        "node": {"required": ["id", "title or body"], "fields": list(Node.__annotations__),
                 "value": "finite 0 to 100, default 0", "value_label": "display string",
                 "done": "boolean, default true", "side": "left or right, mindmap branches only"},
        "gap": "nonnegative pixels",
    }
    rows = "nonempty array: id, title, body?, icon?, badge?, alt?"
    options = {
        "relation": {
            "edges": "[from, to] or {from, to, label?}",
            "network": dict(nodes="3 to 12, optional hub or center boolean", center="optional node id",
                            layout=["ring", "hub", "force"], item_style=NETWORK_STYLES,
                            edge_options=["accent", "dashed", "bidirectional"]),
            "dagre-flow": dict(nodes="3 to 14, optional shape diamond", edges="acyclic",
                               direction=DIRECTIONS["relation"]),
        },
        "wordcloud": dict(words="6 to 45: text, positive weight, accent?, alt?",
                          orientation=["horizontal", "mixed"], min_font_size="pixels", max_font_size="pixels"),
        "sequence": dict(nodes="ordered array", sizing=SIZINGS, per_row="switchback integer >= 2",
                         row_gap="pixels", roadmap="2 to 8 horizontal or vertical milestones",
                         **{"ascending-steps": "3 to 7 horizontal steps",
                            "zigzag-diamonds": dict(nodes="3 to 7 horizontal", connector=CONNECTORS["zigzag-diamonds"]),
                            "winding-road": "3 to 8 vertical stops, connector none",
                            "funnel": "3 to 7 vertical stages, badge or value_label, line leaders",
                            "color-snake": "3 to 8 horizontal steps, connector none",
                            "stairs-front": "3 to 7 horizontal steps, connector none",
                            "waterfall": dict(nodes="3 to 6 horizontal", connector=CONNECTORS["waterfall"]),
                            "zigzag-vertical": "3 to 8 vertical stops, line arms",
                            "interaction": dict(actors="2 to 3: id, title, subtitle?, icon?, accent?",
                                                steps="2 to 7: id, from, to, title, body?, badge?, bidirectional?",
                                                alias="interactions instead of steps"),
                            "filter-mesh": dict(inputs="3 to 6 nodes", filters="1 to 3 nodes", outputs="1 to 3 nodes"),
                            "ribbon-overlap": "3 to 6 overlapping parallelograms",
                            "cylinders-3d": "3 to 6 ascending cans",
                            "ascending-stairs-3d": "3 to 6 rising cubes",
                            "zigzag-pucks-3d": "3 to 7 alternating discs, dashed line",
                            "mountain": "3 to 6 layered peaks"}),
        "grid": dict(nodes="2 to 12", columns="optional integer 2 to 5", col_gap="pixels", row_gap="pixels"),
        "columns": dict(columns="2 to 5: id, title, subtitle?, emblem? or badge?, accent?, fill?, icon?, items",
                        items=rows + ", item_style?, value?, value_label?, done?"),
        "hierarchy": dict(inputs="tree with children, or nodes + edges [[from, to], ...] and optional root",
                          level_gap="pixels", level_styles="nonempty item_style array, last repeats",
                          mindmap="left-right tree, 2 or 3 levels, optional side on main branches",
                          architecture="2 to 6 top-down layers (alias nodes), 1 to 8 children each, connector none"),
        "swimlane": dict(lanes=list(Lane.__annotations__), nodes="lane id, optional stage on all or none",
                         edges="acyclic pairs [from, to], {from, to} or {source, target}"),
        "cycle": dict(nodes="3 to 8 peers", center="node, required for radial, subtitle aliases body",
                      connector={v: CONNECTORS[v] for v in VARIANTS["cycle"]},
                      label_mode={"segmented-ring": RING_LABEL_MODES},
                      **{"circle-arrows": "3 to 6 peers, optional center"}),
        "quadrant": dict(quadrants="4 nodes with title and optional subtitle, body, items[]",
                         position=POSITIONS, axes=[*AXIS_LABELS, "arrows"]),
        "pyramid": dict(nodes="3 to 6 tiers, top to bottom (alias tiers)", label_mode=LABEL_MODES, apex=APEXES),
        "compare": dict(sides="two objects: id, title, subtitle?, accent?, fill?, icon?, badge?, items",
                        items=rows, center_label="VS for paired-cards and mirror-bars, optional for venn",
                        intersection="venn only: title, body?, icon? or use center_label",
                        **{"hierarchy-left-right": "styled rows as in paired-cards, elbow, center_label defaults to VS",
                           "paired-cards": "rows also accept item_style, value, value_label and done"}),
    }
    for name in ([kind] if kind else INPUTS):
        if name in VARIANTS:
            options[name]["variant"] = VARIANTS[name]
        if name in DIRECTIONS and name != "relation":
            options[name]["direction"] = DIRECTIONS[name]
        if name in CONNECTORS:
            options[name]["connector"] = CONNECTORS[name]
        result[name] = options[name]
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


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "describe":
        print(_json(_describe(args.kind)))
        return 0

    diagnostic = dict(status="error", kind=None, frame=None, min_required=dict(width=None, height=None))
    try:
        data = read_utf8_stdin() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
        raw = json.loads(data, object_pairs_hook=_unique_keys, parse_float=_finite, parse_constant=_finite)
        if isinstance(raw, dict):
            diagnostic.update(kind=raw.get("kind"), frame=raw.get("frame"))
        spec = parse_spec(raw)
        metrics = [measure(node, spec.theme) for node in spec.nodes]
        engine = VARIANT_ENGINES.get(spec.variant or spec.kind) or ENGINES[spec.kind]
        layout = engine.solve(spec, metrics)
        diagnostic["min_required"] = dict(width=math.ceil(layout.bounds.w - 1e-8),
                                          height=math.ceil(layout.bounds.h - 1e-8))
        issues = verify(spec, layout)
        if not issues:
            fragment = items.render(spec, layout)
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
