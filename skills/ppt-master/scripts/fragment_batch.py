#!/usr/bin/env python3
"""
PPT Master - Batch SVG Fragments

Run single-object solvers independently and publish only verified groups.

Usage:
    Import add_batch_parser and run_batch from this module.

Examples:
    python3 scripts/data_visual_svg.py batch --input visuals.json --output-dir fragments

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from xml.etree import ElementTree as ET

from console_encoding import read_utf8_stdin
from svg_write_guard import reject_svg_symlinks

FRAME_FIELDS = ("x", "y", "width", "height")


def frame_values(frame: object) -> list:
    """Order frame coordinates before each solver applies its numeric and page bounds."""
    if isinstance(frame, list) and len(frame) == len(FRAME_FIELDS):
        return frame
    if isinstance(frame, dict) and frame.keys() == set(FRAME_FIELDS):
        return [frame[key] for key in FRAME_FIELDS]
    raise ValueError("frame must be [x, y, width, height] or an object with exactly those fields")


def describe_fragments(
    parser: argparse.ArgumentParser,
    names: list[str],
    choices: tuple[str, ...],
    describe: Callable[[str | None], dict],
) -> dict:
    """Keep the original catalog and single-schema outputs, grouping only multi-name requests."""
    for name in names:
        if name not in choices:
            parser.error(f"invalid choice: {name!r} (choose from {', '.join(choices)})")
    if len(names) < 2:
        return describe(names[0] if names else None)
    return {"items": {name: describe(name) for name in names}}


def add_batch_parser(commands: argparse._SubParsersAction) -> None:
    """Register the same fragment options for both solvers."""
    batch = commands.add_parser("batch", help="Solve keyed objects and print one compact JSON report.")
    batch.add_argument("--input", required=True, metavar="FILE_OR_DASH",
                       help='UTF-8 JSON array or {"objects":[...]}, or - for stdin.')
    batch.add_argument("--check-only", action="store_true", help="Verify without writing any files.")
    batch.add_argument("--output-dir", type=Path, metavar="DIR", help="Write each verified group as KEY.svg.")


class _Object(dict):
    """Defer duplicate-field errors until the owning item is processed."""

    def __init__(self, pairs):
        super().__init__()
        self.duplicate = None
        for name, value in pairs:
            if name in self:
                self.duplicate = name
            self[name] = value

    def check_fields(self) -> None:
        if self.duplicate is not None:
            raise ValueError(f"Duplicate JSON field {self.duplicate!r}")


def _check_values(value):
    if isinstance(value, _Object):
        value.check_fields()
        for child in value.values():
            _check_values(child)
    elif isinstance(value, list):
        for child in value:
            _check_values(child)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Expected a finite number")


def load_fragment_object(text: str) -> dict:
    """Parse one JSON object with unique fields and finite values."""
    value = json.loads(text, object_pairs_hook=_Object)
    if not isinstance(value, dict):
        raise ValueError("Expected one JSON object")
    _check_values(value)
    return value


def _read_objects(source):
    text = read_utf8_stdin() if source == "-" else Path(source).read_text(encoding="utf-8")
    objects = json.loads(text, object_pairs_hook=_Object)
    if isinstance(objects, _Object):
        objects.check_fields()
        objects = objects.get("objects")
    if not isinstance(objects, list) or not objects:
        raise ValueError('Expected a nonempty array or {"objects":[...]}')
    return objects


def emit_fragment(fragment: str, path: Path | None) -> None:
    """Print a verified group or publish it atomically as UTF-8."""
    if path is None:
        print(fragment)
        return
    reject_svg_symlinks(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(fragment + "\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def run_batch(args: argparse.Namespace, solve: Callable[[dict, dict], str], **defaults: object) -> int:
    """Let each solver annotate its receipt, then publish its verified SVG fragment."""
    try:
        objects = _read_objects(args.input)
    except (ValueError, OSError, RecursionError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    results = []
    seen = set()
    for raw in objects:
        if isinstance(raw, dict) and "key" not in raw and "id" in raw:
            raw["key"] = raw.pop("id")
        key = raw.get("key") if isinstance(raw, dict) else None
        result = dict(key=key if isinstance(key, str) else None, status="error",
                      bounds=None, output_path=None, **defaults)
        results.append(result)
        try:
            if not isinstance(key, str) or not re.fullmatch(r"[\w-][\w.-]*", key):
                raise ValueError("Supply a filename-safe object key or id without path separators")
            _check_values(raw)
            if key.casefold() in seen:
                raise ValueError(f"Duplicate key {key!r}. Use a unique key per object")
            seen.add(key.casefold())
            fragment = solve(raw, result)
            if args.output_dir is not None and not args.check_only:
                path = args.output_dir / f"{key}.svg"
                emit_fragment(fragment, path)
                result["output_path"] = str(path)
            result["status"] = "ok"
        except (ValueError, RuntimeError, ET.ParseError, OSError, ArithmeticError) as exc:
            size = result.get("min_required")
            if size:
                hint = f"Retry with a {size['width']} x {size['height']} px frame."
            elif isinstance(exc, OSError):
                hint = "Choose a writable output directory."
            else:
                hint = "Check this object's fields against describe and retry."
            result.update(error=str(exc), min_required=size, fix_hint=hint)
    failed = sum(item["status"] == "error" for item in results)
    report = dict(results=results, ok=len(results) - failed, failed=failed)
    print(json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    return int(bool(failed))
