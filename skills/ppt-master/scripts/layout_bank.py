#!/usr/bin/env python3
"""PPT Master - Native Layout Bank

Compile a local reference deck into reusable pages, inspect slots and assemble a deck.

Usage:
    python3 scripts/layout_bank.py capture input.pptx -o local.pptbank
    python3 scripts/layout_bank.py inspect local.pptbank --page 4
    python3 scripts/layout_bank.py build local.pptbank -o proof.pptx

Examples:
    python3 scripts/layout_bank.py build local.pptbank --pages 4 2 --bindings rows.json -o study.pptx

Dependencies:
    lxml, Pillow, and the local PPT Master scripts.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from attribution_guard import require_skill_integrity  # noqa: E402
from console_encoding import configure_utf8_stdio  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[2])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("capture", "inspect", "build", "catalog"):
        tool = commands.add_parser(name)
        tool.add_argument("source", type=Path)
        if name == "inspect":
            tool.add_argument("--page", type=int, help="Show one page's bindable slots")
        else:
            tool.add_argument("-o", "--output", required=True, type=Path)
        if name == "catalog":
            tool.add_argument("--labels", type=Path, required=True,
                              help="Page numbers mapped to job and optional items")
        if name == "build":
            tool.add_argument("--pages", nargs="+", type=int, help="One-based source pages in output order")
            tool.add_argument("--bindings", type=Path, help="Per-source-page changes to individual slots")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    require_skill_integrity()
    from pptx_ooxml.layout_bank import bank_pages, capture_layouts, compose_layouts

    try:
        if args.command == "capture":
            count = len(capture_layouts(args.source, args.output))
        elif args.command == "catalog":
            from composition_recall import catalog_pages
            from pptx_ooxml.layout_bank import add_catalog_regions

            labels = json.loads(args.labels.read_text(encoding="utf-8-sig"))
            with ZipFile(args.source) as bank:
                catalog = catalog_pages(bank_pages(bank), labels)
                add_catalog_regions(bank, catalog)
            with args.output.open("x", encoding="utf-8") as target:
                json.dump(catalog, target, ensure_ascii=False, separators=(",", ":"))
            count = len(catalog)
        elif args.command == "inspect":
            with ZipFile(args.source) as bank:
                pages = bank_pages(bank)
                result = pages
                if args.page is not None:
                    if not 1 <= args.page <= len(pages):
                        raise ValueError(f"Choose a page from 1 to {len(pages)}")
                    slots = json.loads(bank.read(f"slots/{args.page}.json"))
                    slots.pop("placements")
                    from pptx_ooxml.chart_read import read_chart_data
                    from pptx_ooxml.layout_bank import parse_xml
                    from pptx_ooxml.layout_techniques import treatment_study
                    for chart in slots["charts"].values():
                        chart["data"] = read_chart_data(parse_xml(bank.read("base/" + chart["part"])))
                    frame = parse_xml(bank.read(f"frames/{args.page}.xml"))
                    result = dict(pages[args.page - 1], slots=slots, design=treatment_study(frame))
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
        else:
            changes = None
            if args.bindings:
                changes = json.loads(args.bindings.read_text(encoding="utf-8-sig"))
                if not isinstance(changes, dict):
                    raise ValueError("Supply an object keyed by source page")
                for slots in changes.values():
                    if not isinstance(slots, dict):
                        raise ValueError("Supply an object of slot overrides per page")
                    for key, value in slots.items():
                        if key.startswith("p") and isinstance(value, str):
                            slots[key] = str(args.bindings.parent / value)
            count = compose_layouts(args.source, args.output, tuple(args.pages) if args.pages else None, changes)
        print(json.dumps({"pages": count, "output": str(args.output.resolve())}, ensure_ascii=False))
        return 0
    except (ValueError, TypeError, KeyError, RuntimeError, OSError, BadZipFile, SyntaxError) as exc:
        print(f"Layout bank failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    configure_utf8_stdio()
    raise SystemExit(main())
