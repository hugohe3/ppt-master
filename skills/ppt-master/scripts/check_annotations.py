#!/usr/bin/env python3
"""
PPT Master - SVG Annotation Checker

Scan SVG files for edit annotations (data-edit-target / data-edit-annotation attributes)
or inspect, snapshot, verify and restore the selected slides.

Usage:
    python3 scripts/check_annotations.py <project_dir> [--context | --snapshot | --verify | --rollback] [--json]
    python3 scripts/check_annotations.py <svg_file> [--context] [--json]

Examples:
    python3 scripts/check_annotations.py projects/my-project
    python3 scripts/check_annotations.py projects/my-project/svg_output/slide_01.svg

Dependencies:
    None (only uses standard library)
"""

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402
from slide_roster import discover_slide_svgs  # noqa: E402

configure_utf8_stdio()


def scan_svg_file(svg_path: Path) -> list[dict]:
    """Scan a single SVG file for edit annotations.

    Propagates ``ET.ParseError``: whether one unreadable slide is fatal is
    the caller's call, and an empty annotation list must never stand in for
    a file that could not be read.
    """
    tree = ET.parse(svg_path)

    root = tree.getroot()
    annotations = []

    for elem in root.iter():
        if elem.get('data-edit-target') == 'true':
            tag = elem.tag
            if '}' in tag:
                tag = tag.split('}', 1)[1]

            content_preview = ''
            if tag == 'text' and elem.text:
                content_preview = elem.text.strip()[:50]

            annotations.append({
                'element_id': elem.get('id', '(no id)'),
                'tag': tag,
                'annotation': elem.get('data-edit-annotation', ''),
                'content_preview': content_preview,
            })

    return annotations


def scan_directory(dir_path: Path) -> tuple[dict[str, list[dict]], list[str]]:
    """Scan all SVG files in svg_output/ for edit annotations.

    Returns the annotations found plus one message per slide that could not
    be parsed, so a broken page cannot pass as a page with no annotations.
    """
    svg_dir = dir_path / 'svg_output'
    if not svg_dir.exists():
        return {}, []

    results = {}
    unreadable = []
    for svg_file in discover_slide_svgs(svg_dir):
        try:
            annotations = scan_svg_file(svg_file)
        except ET.ParseError as exc:
            unreadable.append(f"{svg_file}: {exc}")
            continue
        if annotations:
            results[svg_file.name] = annotations

    return results, unreadable


def print_results(results: dict[str, list[dict]]) -> None:
    """Print annotation results in human-readable format."""
    if not results:
        print("[OK] No annotations found.")
        return

    total = sum(len(anns) for anns in results.values())
    file_count = len(results)
    ann_word = "annotation" if total == 1 else "annotations"
    file_word = "file" if file_count == 1 else "files"
    print(f"Found {total} {ann_word} in {file_count} {file_word}:\n")

    for filename, annotations in results.items():
        print(f"{filename}")
        for i, ann in enumerate(annotations, 1):
            content = f' "{ann["content_preview"]}"' if ann['content_preview'] else ''
            print(f"  [{i}] <{ann['tag']} id=\"{ann['element_id']}\">{content}")
            print(f"      → {ann['annotation']}")
        print()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Check SVG files for edit annotations',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument('path', help='Project directory or single SVG file path')
    parser.add_argument('--json', action='store_true', help='Print the result as JSON')
    modes = parser.add_mutually_exclusive_group()
    for mode, description in (
        ('context', 'Show pending targets and their SVG context'),
        ('snapshot', 'Capture annotated project slides before editing'),
        ('verify', 'Check project slides against the snapshot'),
        ('rollback', 'Restore project slides from the snapshot'),
    ):
        modes.add_argument('--' + mode, dest='mode', action='store_const', const=mode, help=description)
    parser.add_argument('--slide', metavar='NAME', help='Limit a project operation to one SVG filename')
    parser.add_argument(
        '--allow-additions', action='store_true',
        help='Allow new siblings outside targets during --verify',
    )
    return parser


def _annotation_report(target: Path) -> dict:
    unreadable: list[str] = []
    if not target.exists():
        raise ValueError(f"Path not found: {target}")

    if target.is_file() and target.suffix == '.svg':
        try:
            annotations = scan_svg_file(target)
        except ET.ParseError as exc:
            unreadable.append(f"{target}: {exc}")
            annotations = []
        results = {target.name: annotations} if annotations else {}
    elif target.is_dir():
        results, unreadable = scan_directory(target)
    else:
        raise ValueError(f"Expected a project directory or .svg file, got: {target}")

    return {'status': 'error' if unreadable else 'ok', 'annotations': results, 'errors': unreadable}


def _scope_report(args: argparse.Namespace) -> dict:
    from svg_editor import scope

    target = Path(args.path).absolute()
    if not target.is_dir() and (args.mode != 'context' or args.slide is not None):
        raise ValueError(f"Expected a project directory, got: {target}")
    if args.mode == 'snapshot':
        return scope.capture_scope_snapshot(target, slide=args.slide)
    if args.mode == 'verify':
        return scope.verify_project_scope(target, slide=args.slide, allow_additions=args.allow_additions)
    if args.mode == 'rollback':
        return scope.rollback_project_scope(target, slide=args.slide)
    return scope.extract_project_scope_context(target, slide=args.slide)


def _print_scope(mode: str, report: dict) -> None:
    if mode == 'context':
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    for warning in report.get('warnings', []):
        print(f"[WARNING] {warning}", file=sys.stderr)
    for page in report['slides']:
        name = page['slide']
        if page.get('error'):
            print(f"[ERROR] {name}: {page['error']}", file=sys.stderr)
        elif mode == 'verify':
            print(
                f"{name}: targets={page['targets_count']} modified={page['targets_modified']} "
                f"out_of_scope={page['out_of_scope_count']}"
            )
            for issue in page['violations'] + page['integrity_warnings']:
                print(f"  {issue['kind']} {issue['element_id']}: {issue['detail']}")
        else:
            action = 'restored' if mode == 'rollback' else 'captured'
            print(f"{name}: {action} targets={len(page['target_ids'])}")
    if not report['slides']:
        print("[OK] No annotations found.")


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.allow_additions and args.mode != 'verify':
        parser.error('--allow-additions requires --verify')
    if args.slide is not None and not args.mode:
        parser.error('--slide requires --context, --snapshot, --verify or --rollback')
    if args.slide == '':
        parser.error('--slide requires a filename')

    try:
        report = _scope_report(args) if args.mode else _annotation_report(Path(args.path).resolve())
    except (OSError, ValueError, ET.ParseError) as exc:
        report = {'status': 'error', 'error': str(exc)}

    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    elif report.get('error'):
        print(f"Error: {report['error']}", file=sys.stderr)
    elif args.mode:
        _print_scope(args.mode, report)
    else:
        for message in report['errors']:
            print(f"[ERROR] Failed to parse SVG {message}", file=sys.stderr)
        if report['annotations'] or not report['errors']:
            print_results(report['annotations'])
    return 0 if report['status'] == 'ok' else 1


if __name__ == '__main__':
    raise SystemExit(main())
