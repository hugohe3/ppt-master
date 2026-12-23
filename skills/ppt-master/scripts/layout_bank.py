#!/usr/bin/env python3
"""PPT Master - Native Layout Bank

Compile a local reference deck into reusable pages, inspect slots and assemble a deck.

Usage:
    python3 scripts/layout_bank.py learn input.pptx [--name my-deck] [--overwrite]
    python3 scripts/layout_bank.py learn decks_dir/ [--overwrite]
    python3 scripts/layout_bank.py capture input.pptx -o local.pptbank
    python3 scripts/layout_bank.py inspect local.pptbank --page 4
    python3 scripts/layout_bank.py build local.pptbank -o proof.pptx

Examples:
    python3 scripts/layout_bank.py learn reference.pptx --name editorial
    python3 scripts/layout_bank.py learn templates/local/compositions/ --overwrite
    python3 scripts/layout_bank.py build local.pptbank --pages 4 2 --bindings rows.json -o study.pptx

Dependencies:
    lxml, Pillow, and the local PPT Master scripts.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zlib
from collections import Counter
from pathlib import Path
from zipfile import BadZipFile, ZipFile

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from attribution_guard import require_skill_integrity  # noqa: E402
from console_encoding import configure_utf8_stdio  # noqa: E402

_BANK_ERRORS = (ValueError, TypeError, KeyError, RuntimeError, ArithmeticError, OSError, BadZipFile, SyntaxError,
                zlib.error, EOFError)


def _safe_study_stem(raw: str) -> str:
    stem = raw.strip()
    if stem.endswith(".regions.json"):
        stem = stem[: -len(".regions.json")]
    if not stem or Path(stem).name != stem or ".." in stem or re.search(r'[\\/:*?"<>|]', stem):
        raise ValueError(f"Choose a plain study name without path separators: {raw!r}")
    return stem


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[2])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("capture", "inspect", "build", "catalog", "learn"):
        tool = commands.add_parser(name)
        tool.add_argument("source", type=Path)
        if name == "inspect":
            tool.add_argument("--page", type=int, help="Show one page's bindable slots")
        elif name == "learn":
            tool.add_argument("--name", help="Study catalog id under templates/local/compositions/")
            tool.add_argument("-o", "--output", type=Path, help="Explicit output .regions.json path")
            tool.add_argument("--labels", type=Path,
                              help="Optional partial page-to-job overrides (set a page to null to skip)")
            tool.add_argument("--include-hidden", action="store_true", help="Include hidden slides")
            tool.add_argument("--overwrite", action="store_true", help="Replace an existing study catalog")
        else:
            tool.add_argument("-o", "--output", required=True, type=Path)
        if name == "catalog":
            tool.add_argument("--labels", type=Path, required=True,
                              help="Page numbers mapped to job and optional items")
        if name == "build":
            tool.add_argument("--pages", nargs="+", type=int, help="One-based source pages in output order")
            tool.add_argument("--bindings", type=Path, help="Per-source-page changes to individual slots")
    return parser


def _learn(args: argparse.Namespace) -> int:
    from composition_recall import _STUDIES
    from pptx_ooxml.layout_bank import write_learned_catalog

    batch = args.source.is_dir()
    if batch and (args.output or args.name is not None or args.labels):
        raise ValueError("Directory learning does not accept --name, -o/--output, or --labels")
    if args.output and args.name is not None:
        raise ValueError("Pass either --name or -o/--output, not both")
    if not batch and args.source.suffix.lower() != ".pptx":
        raise ValueError("Supply a .pptx file or a directory of presentations")
    decks = sorted(
        path for path in args.source.iterdir()
        if path.is_file() and path.suffix.lower() == ".pptx" and not path.name.startswith(("~$", "."))
    ) if batch else [args.source]
    if not decks:
        raise ValueError(f"No .pptx files found in {args.source}")
    labels = json.loads(args.labels.read_text(encoding="utf-8-sig")) if args.labels else {}
    if not isinstance(labels, dict):
        raise ValueError("Supply a labels object keyed by page number")

    learned, skipped = [], []
    targets = {}
    for deck in decks:
        try:
            if args.output:
                targets[deck] = args.output
            else:
                stem = _safe_study_stem(args.name if args.name is not None else deck.stem)
                targets[deck] = _STUDIES / f"{stem}.regions.json"
        except ValueError as exc:
            if not batch:
                raise
            skipped.append({"source": deck.name, "reason": str(exc)})
    counts = Counter(path.name.casefold() for path in targets.values())
    for deck, target in targets.items():
        record = {"source": deck.name} if batch else {}
        skipped_pages = []
        try:
            if counts[target.name.casefold()] > 1:
                raise ValueError(f"conflicting stem: {target.name}")
            catalog = write_learned_catalog(
                deck, target, labels=labels, labels_path=args.labels, include_hidden=args.include_hidden,
                overwrite=args.overwrite, skipped=skipped_pages,
            )
        except _BANK_ERRORS as exc:
            if not batch:
                raise
            record["reason"] = str(exc)
            skipped.append(record)
        else:
            jobs = dict(sorted(Counter(row["job"] for row in catalog).items()))
            record.update(pages=len(catalog), jobs=jobs, output=str(target.resolve()))
            learned.append(record)
        if skipped_pages:
            record["skipped_pages"] = skipped_pages
    print(json.dumps({"learned": learned, "skipped": skipped} if batch else learned[0], ensure_ascii=False))
    return 0 if learned else 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    require_skill_integrity()
    from pptx_ooxml.layout_bank import bank_pages, capture_layouts, compose_layouts

    try:
        if args.command == "learn":
            return _learn(args)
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
    except _BANK_ERRORS as exc:
        print(f"Layout bank failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    configure_utf8_stdio()
    raise SystemExit(main())
