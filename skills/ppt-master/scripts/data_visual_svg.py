#!/usr/bin/env python3
"""
PPT Master - Measured Chart and Table SVG

Generate a fallback and its native projection from one JSON input.
See docs/data-visual.md for the authoring contract.

Usage:
    python3 scripts/data_visual_svg.py describe [chart|table|TYPE]
    python3 scripts/data_visual_svg.py render --input FILE_OR_DASH [--check-only]
    python3 scripts/data_visual_svg.py expand PROJECT_OR_SVG

Examples:
    python3 scripts/data_visual_svg.py describe column_chart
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

from console_encoding import configure_utf8_stdio, read_utf8_stdin

configure_utf8_stdio()

from visualization_layout import render
from visualization_layout.expand import expand, load_spec
from visualization_layout.spec import CHARTS, TABLES, LayoutError, describe


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    schema = commands.add_parser("describe", help="Print a JSON Schema for a type or family")
    schema.add_argument("scope", nargs="?", choices=("chart", "table", *CHARTS, *TABLES))
    generate = commands.add_parser("render", help="Emit one measured SVG group")
    generate.add_argument("--input", required=True, help="JSON file, or - for stdin")
    generate.add_argument("--check-only", action="store_true", help="Return only a preflight receipt")
    apply = commands.add_parser("expand", help="Expand keyed JSON stubs in place")
    apply.add_argument("path", type=Path, help="Project, SVG directory or SVG file")
    args = parser.parse_args(argv)
    try:
        if args.command == "describe":
            result = describe(args.scope)
        elif args.command == "expand":
            result = expand(args.path)
        else:
            source = read_utf8_stdin() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
            data = load_spec(source)
            group = render(data)
            if not args.check_only:
                print(group)
                return 0
            result = {"ok": True, "key": data["key"], "native": data.get("native", True)}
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
