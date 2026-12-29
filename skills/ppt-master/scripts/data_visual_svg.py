#!/usr/bin/env python3
"""
PPT Master - Measured Chart and Table SVG

Generate a fallback and its native projection from one JSON input.
See docs/data-visual.md for the authoring contract.

Usage:
    python3 scripts/data_visual_svg.py describe [TYPE ...]
    python3 scripts/data_visual_svg.py describe TYPE [TYPE ...] (--compact | --example)
    python3 scripts/data_visual_svg.py render --input FILE_OR_DASH [--check-only] [-o PATH]
    python3 scripts/data_visual_svg.py batch --input FILE_OR_DASH [--check-only] [--output-dir DIR]
    python3 scripts/data_visual_svg.py expand PROJECT_OR_SVG
    python3 scripts/data_visual_svg.py verify PROJECT_OR_SVG [--tolerance PX] [--json]

Examples:
    python3 scripts/data_visual_svg.py describe column_chart
    python3 scripts/data_visual_svg.py describe line --example
    python3 scripts/data_visual_svg.py render --input - < chart.json

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio, read_utf8_stdin  # noqa: E402

configure_utf8_stdio()

from fragment_batch import (  # noqa: E402
    add_batch_parser,
    describe_fragments,
    emit_fragment,
    run_batch,
)
from visualization_layout import render  # noqa: E402
from visualization_layout.expand import expand, load_spec  # noqa: E402
from visualization_layout.spec import (  # noqa: E402
    BARS,
    CHARTS,
    DUAL,
    TABLES,
    LayoutError,
    describe,
    describe_compact,
    native_enabled,
)


def _describe_scope(name: str) -> str:
    """Resolve short chart names without changing the JSON render contract."""
    if name in ("column", "bar"):
        raise argparse.ArgumentTypeError(
            f"{name!r} is ambiguous. Choose a single-series, grouped or stacked type from {', '.join(BARS)}"
        )
    if name in ("combo", "combo_chart"):
        return DUAL
    if name in ("box", "boxplot", "box_plot", "box_plot_chart"):
        return "box_plot"
    chart = f"{name}_chart"
    return chart if chart in CHARTS else name


def _describe_inputs(parser, args):
    """Keep template references separate from runnable generator schemas."""
    scopes = args.scope
    if args.example:
        if not scopes or any(name not in CHARTS + TABLES for name in scopes):
            parser.error("--example requires one or more concrete chart or table types")
        examples = [info["example"] for info in describe_compact(scopes)["types"].values()]
        return examples[0] if len(scopes) == 1 else examples
    kinds = [name for name in scopes if name != "box_plot"]
    if args.compact:
        if not scopes or any(k not in CHARTS + TABLES for k in kinds):
            parser.error("--compact requires one or more concrete chart or table types")
        result = describe_compact(kinds) if kinds else {"shared": {"fields": {}, "required": []}, "types": {}}
    elif kinds or not scopes:
        result = describe_fragments(parser, kinds, ("chart", "table", *CHARTS, *TABLES), describe)
        if len(kinds) == 1 and len(scopes) > 1:
            result = {"items": {kinds[0]: result}}
    else:
        result = {}
    if "box_plot" in scopes:
        from visualization_catalog import resolve_visualization_reference, visualization_resolution_payload

        entry = resolve_visualization_reference("chart/box_plot_chart")
        result["templates"] = {"box_plot": dict(visualization_resolution_payload(entry), summary=entry.summary)}
    return result


def _batch_visual(data, result):
    kind = data.get("type")
    if isinstance(kind, str):
        result["type"] = kind
        if kind in CHARTS + TABLES:
            result["kind"] = "chart" if kind in CHARTS else "table"
    try:
        fragment = render(data)
    except LayoutError as exc:
        result["min_required"] = exc.min_required
        raise
    group = ET.fromstring(fragment)
    result["bounds"] = [float(n) for n in group.get("data-pptx-bounds").split()]
    result["native_ready"] = "data-pptx-replace-with" in group.attrib
    return fragment


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    schema = commands.add_parser("describe", help="Print JSON schemas for one or more types or families")
    schema.add_argument("scope", nargs="*", metavar="TYPE", type=_describe_scope,
                        help="chart, table, a shorthand (line, combo, box for the SVG template) or "
                             + ", ".join(CHARTS + TABLES))
    formats = schema.add_mutually_exclusive_group()
    formats.add_argument("--compact", action="store_true", help="Share fields and include runnable examples")
    formats.add_argument("--example", action="store_true",
                         help="Print a render input for one type or a batch array for multiple types")
    generate = commands.add_parser("render", help="Emit one measured SVG group")
    generate.add_argument("--input", required=True, help="JSON file, or - for stdin")
    generate.add_argument("-o", "--output", type=Path, metavar="PATH", help="Write UTF-8 SVG instead of stdout")
    generate.add_argument("--check-only", action="store_true", help="Return only a preflight receipt")
    add_batch_parser(commands)
    apply = commands.add_parser("expand", help="Expand keyed JSON stubs in place")
    apply.add_argument("path", type=Path, help="Project, SVG directory or SVG file")
    verify = commands.add_parser("verify", help="Recompute native chart geometry and compare final SVG marks")
    verify.add_argument("path", type=Path, help="Project, SVG directory or SVG file")
    verify.add_argument("--tolerance", type=float, default=0.5, metavar="PX",
                        help="Maximum coordinate drift in pixels (default 0.5)")
    verify.add_argument("--json", action="store_true", help="Print a compact JSON report")
    args = parser.parse_args(argv)
    if args.command == "batch":
        return run_batch(args, _batch_visual, kind=None, type=None, native_ready=False)
    try:
        if args.command == "describe":
            result = _describe_inputs(schema, args)
        elif args.command == "expand":
            result = expand(args.path)
        elif args.command == "verify":
            from visualization_layout.verify_charts import summary, verify_charts

            report = verify_charts(args.path, args.tolerance)
            print(json.dumps(report, ensure_ascii=False, separators=(",", ":")) if args.json else summary(report))
            return int(not report["ok"])
        else:
            source = read_utf8_stdin() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
            data = load_spec(source)
            group = render(data)
            if not args.check_only:
                emit_fragment(group, args.output)
                return 0
            result = {"ok": True, "key": data["key"], "native": native_enabled(data)}
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0
    except (ValueError, RuntimeError, ET.ParseError, OSError, ArithmeticError) as exc:
        error = {"error": str(exc)}
        if isinstance(exc, LayoutError):
            error["min_required"] = exc.min_required
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
