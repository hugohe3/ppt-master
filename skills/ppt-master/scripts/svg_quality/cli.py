#!/usr/bin/env python3
"""PPT Master SVG quality-check CLI implementation.

Parses the legacy command-line contract and delegates validation to the checker.

Usage:
    python3 scripts/svg_quality_checker.py <svg_file_or_project> [options]

Examples:
    python3 scripts/svg_quality_checker.py projects/demo --stage final --receipt json

Dependencies:
    Standard library plus local PPT Master validation modules.
"""

from __future__ import annotations

import argparse
import json
import shlex
import shutil
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from xml.etree import ElementTree as ET

from attribution_guard import require_skill_integrity
from compact_svg_styles import compact_mechanical
from project_utils import normalize_canvas_format
from slide_roster import discover_slide_svgs
from svg_write_guard import reject_svg_symlinks

from .checker import SVGQualityChecker

_KEEP_ZERO_TOTALS = frozenset({"icons", "preset_shapes"})
_KEEP_ZERO_NATIVE_OBJECTS = frozenset({"chart", "table"})


def _first_page_target(target: str) -> str:
    """Resolve a project/directory target to its first authored SVG page."""
    path = Path(target)
    if path.is_file():
        return str(path)
    svg_root = path / "svg_output" if (path / "svg_output").is_dir() else path
    svg_files = discover_slide_svgs(svg_root) if svg_root.is_dir() else []
    return str(svg_files[0]) if svg_files else target


def _early_targets(target: str) -> list[Path]:
    """Resolve a project/directory target to every authored SVG page so far."""
    path = Path(target)
    if path.is_file():
        return [path]
    svg_root = path / "svg_output" if (path / "svg_output").is_dir() else path
    return discover_slide_svgs(svg_root) if svg_root.is_dir() else []


def _page_target(target: str, page: str, *, writing: bool = False) -> str:
    """Resolve one requested page while keeping it inside ``svg_output/``."""
    target_path = Path(target).resolve()
    svg_root = (
        target_path
        if target_path.is_dir() and target_path.name == "svg_output"
        else target_path / "svg_output"
    )
    if not svg_root.is_dir():
        raise ValueError(
            "--stage page requires a project or svg_output directory target"
        )
    svg_root = svg_root.resolve()

    requested = Path(page)
    if requested.is_absolute():
        candidates = [requested]
    else:
        candidates = [svg_root / requested]
        if requested.parts and requested.parts[0] == "svg_output":
            candidates.append(svg_root.parent / requested)
        candidates.append(Path.cwd() / requested)

    inside_candidates: list[Path] = []
    for candidate in candidates:
        resolved = candidate.resolve()
        try:
            resolved.relative_to(svg_root)
        except ValueError:
            continue
        if resolved not in inside_candidates:
            inside_candidates.append(resolved)
        if resolved.is_file() and resolved.suffix.casefold() == ".svg":
            if writing:
                reject_svg_symlinks(candidate)
            return str(resolved)

    if not inside_candidates:
        raise ValueError("--page must resolve to a path under svg_output/")
    candidate = inside_candidates[0]
    if candidate.suffix.casefold() != ".svg":
        raise ValueError(f"--page must name an SVG file: {page}")
    raise ValueError(f"--page SVG does not exist: {page}")


def _fix_mechanical(files: list[Path], checker: SVGQualityChecker) -> None:
    """Normalize only the selected pages before computing any roster facts or hashes."""
    changed = 0
    for path in files:
        try:
            changed += compact_mechanical(path, write=True)
        except (OSError, ValueError) as exc:
            checker.input_error(f"Cannot compact {path}: {exc}")
    print(f"[FIX] --fix-mechanical: {changed}/{len(files)} SVG file(s) changed (styles only)")


def _default_json_report_path(
    checker: SVGQualityChecker,
    target: str,
    stage: str,
    *,
    roundtrip: bool = False,
) -> Path:
    """Choose a stage-specific report path without overwriting the final gate."""
    target_path = Path(target)
    project_path = checker._resolve_project_path(target_path)
    report_name = {
        "final": "svg_quality_report.json",
        "first-page": "svg_quality_first_page_report.json",
        "early": "svg_quality_early_report.json",
        "page": "svg_quality_page_report.json",
    }[stage]
    if roundtrip:
        return target_path / "validation" / report_name
    if (
        (project_path / "svg_output").is_dir()
        or (project_path / "design_spec.md").is_file()
    ):
        return project_path / "validation" / report_name
    base = target_path if target_path.is_dir() else target_path.parent
    return base / report_name


def _receipt_warnings(
    findings: list[dict], results: list[dict], all_dir: str | None,
) -> Iterator[tuple[dict, str | None]]:
    """Keep each file's diagnostics with its path, even when projects share basenames."""
    for result in results:
        page = result["file"]
        if all_dir is not None:
            project = Path(result["path"]).relative_to(all_dir).parts[0]
            page = f"{project}/{page}"
        for item in result["diagnostics"]:
            if item["severity"] == "warning":
                yield item, page
    for item in findings:
        if item["page"] is None and item["severity"] == "warning":
            yield item, None


def _compact_receipt(
    report: dict, path: Path, args: argparse.Namespace, results: list[dict],
) -> dict:
    """Group identical errors and retain only deck-level facts on success."""
    findings = report["diagnostics"]
    groups = Counter(
        (item["page"], item["rule"], item["message"], item["fix_hint"])
        for item in findings if item["severity"] == "error"
    )
    mechanical = sum(item["repair_kind"] == "mechanical_auto" for item in findings)
    fix_cmd = None
    if mechanical and args.all is None and not (args.template_mode or args.roundtrip):
        script = Path(__file__).resolve().parents[1] / "svg_quality_checker.py"
        flags = [] if args.fix_mechanical else ["--fix-mechanical"]
        fix_cmd = shlex.join([sys.executable, str(script), *sys.argv[1:], *flags])
    categories = report["categories"]
    blocking = categories["blocking"]["count"]
    warning_buckets: dict[tuple[str, str], dict[str, object]] = {}
    # Inherited and source-import issues are separate from warning diagnostics.
    for item, page in _receipt_warnings(findings, results, args.all):
        key = (item["rule"], item["repair_kind"])
        bucket = warning_buckets.setdefault(
            key,
            {
                "rule": item["rule"],
                "repair_kind": item["repair_kind"],
                "count": 0,
                "files": [],
                "sample": item["message"],
            },
        )
        bucket["count"] = int(bucket["count"]) + 1
        if page and page not in bucket["files"]:
            bucket["files"].append(page)
    warning_summary = sorted(
        warning_buckets.values(),
        key=lambda entry: (-int(entry["count"]), str(entry["rule"])),
    )
    carriers = {}
    for key, value in report["carrier_receipt"].items():
        if isinstance(value, dict):
            # Keep zero page counts and key capability totals visible at composition review.
            value = {
                name: count for name, count in value.items()
                if count or (
                    isinstance(count, int)
                    and not isinstance(count, bool)
                    and (
                        (key == "framing" and name.endswith("_pages"))
                        or (key == "totals" and name in _KEEP_ZERO_TOTALS)
                        or (key == "native_objects" and name in _KEEP_ZERO_NATIVE_OBJECTS)
                    )
                )
            }
        if value is not None:
            carriers[key] = value
    return {
        "stage": report["stage"],
        "status": "failed" if blocking else "passed",
        "ok": not blocking,
        "report_path": str(path.resolve()),
        "files_checked": report["summary"]["total"],
        "blocking_count": blocking,
        "warning_count": categories["introduced"]["count"],
        "warning_summary": warning_summary,
        "blocking": [
            dict(file=file, rule=rule, message=message, fix_hint=hint, count=count)
            for (file, rule, message, hint), count in groups.items()
        ],
        "mechanical_auto_count": mechanical,
        "mechanical_fix_cmd": fix_cmd,
        "carriers": carriers,
        "typography": report["typography"],
    }


def print_usage() -> None:
    """Print CLI usage information."""
    print("PPT Master - SVG Quality Check Tool\n")
    print("Usage:")
    print("  python3 scripts/svg_quality_checker.py <svg_file>")
    print("  python3 scripts/svg_quality_checker.py <directory>")
    print("  python3 scripts/svg_quality_checker.py <roundtrip-workspace> --roundtrip")
    print("  python3 scripts/svg_quality_checker.py <workspace>/templates --template-mode")
    print("  python3 scripts/svg_quality_checker.py --all projects")
    print("\nExamples:")
    print("  python3 scripts/svg_quality_checker.py projects/project/svg_output/slide_01.svg")
    print("  python3 scripts/svg_quality_checker.py projects/project/svg_output")
    print("  python3 scripts/svg_quality_checker.py projects/project")
    print("  python3 scripts/svg_quality_checker.py templates/layouts/presentation_core/templates --template-mode")
    print("  python3 scripts/svg_quality_checker.py templates/decks/中国电信/templates --template-mode")
    print("\nOptions:")
    print("  --format <ppt169|ppt43|...>   Expected canvas format")
    print("  --no-animations                Check only slide advance timings in animations.json")
    print("  --animation-config <path>      Check the selected project animation sidecar")
    print("  --stage <early|first-page|page|final>")
    print("                                  early checks every authored SVG so far, each")
    print("                                  under the partial structure rules (the mid-roster")
    print("                                  gate); first-page checks only the first authored")
    print("                                  SVG; page checks only --page with the same partial")
    print("                                  structure rules; final (default) requires the")
    print("                                  complete page roster. With no outline, check")
    print("                                  unique page numbers early and continuous")
    print("                                  numbering within Page Count at the final gate.")
    print("  --page <basename|path>         Required with --stage page; must resolve under")
    print("                                  the target project's svg_output/ directory.")
    print("  --json                         Write the JSON report and keep the default text summary")
    print("  --receipt {text,json}          --receipt json prints only a compact receipt with report_path.")
    print("                                  Read diagnostics from the full JSON report at report_path.")
    print("  --fix-mechanical               Compact safe inherited styles in place before checking")
    print("                                  the selected authored SVGs. Never adjust layout or data.")
    print("  --slot-capacity-report         With --template-mode: print advisory slot JSON only")
    print("  --json-output <path>           Override the report path (extra copy with --receipt json)")
    print("  --export                       Write a plain-text quality report")
    print("  --output <path>                Override the plain-text report path")
    print("  --quick-generate               Validate Quick Mode SVGs. Ignore design_spec.md")
    print("                                  and spec_lock.md. Infer flat or structured output")
    print("                                  from the complete roster.")
    print("  --roundtrip                    Validate edited-text capacity on the resolved")
    print("                                  authoring-svg-flat/ output roster; uses")
    print("                                  page_plan.json when present and skips")
    print("                                  generated-project/template-only contracts.")
    print("  --canonical-authoring          Check compact syntax and require data-pptx-bounds")
    print("                                  on visible root groups (except compact preset atoms).")
    print("                                  Read-only unless --fix-mechanical is requested.")
    print("  --template-mode               Validate a template workspace's templates/ directory:")
    print("                                  Brand/Style validate their portable workspace contracts;")
    print("                                  Layout/Deck glob *.svg directly, skip spec_lock checks,")
    print("                                  enforce roster consistency, and emit placeholder hints.")
    print("                                  native_structure_mode: structured also enables complete")
    print("                                  per-file and cross-page structure validation. Legacy")
    print("                                  native_structure_mode: template fails and must be")
    print("                                  re-created through create-template before validation.")
    print("  Warnings are advisory: they require no modification and do not affect exit status;")
    print("  only errors make the command exit with status 1.")


def _options() -> argparse.Namespace:
    """Resolve all arguments before a write, including --stage=page and report paths."""
    parser = argparse.ArgumentParser(allow_abbrev=False, add_help=False)
    targets = parser.add_mutually_exclusive_group(required=True)
    targets.add_argument("target", nargs="?")
    targets.add_argument("--all", nargs="?", const="projects", metavar="DIR")
    parser.add_argument("--stage", choices=("early", "first-page", "page", "final"))
    parser.add_argument("--page")
    parser.add_argument("--format", type=normalize_canvas_format)
    motion = parser.add_mutually_exclusive_group()
    motion.add_argument("--no-animations", action="store_true")
    motion.add_argument("--animation-config")
    parser.add_argument("--receipt", choices=("text", "json"), default="text")
    parser.add_argument("--json-output", type=Path)
    parser.add_argument("--output", type=Path, default=Path("svg_quality_report.txt"))
    for option in (
        "--json", "--export", "--fix-mechanical", "--canonical-authoring",
        "--template-mode", "--quick-generate", "--roundtrip", "--slot-capacity-report",
    ):
        parser.add_argument(option, action="store_true")
    return parser.parse_args()


def main() -> None:
    """Run the CLI entry point."""
    require_skill_integrity()
    if len(sys.argv) < 2:
        print_usage()
        sys.exit(0)

    if sys.argv[1] == "help" or {"-h", "--help"}.intersection(sys.argv[1:]):
        print_usage()
        sys.exit(0)

    if sys.argv[1].startswith("--") and sys.argv[1] != "--all" and not any(
        option.split("=", 1)[0] == "--receipt" for option in sys.argv[1:]
    ):
        print(f"[ERROR] Missing target before option: {sys.argv[1]}")
        print_usage()
        sys.exit(1)

    args = _options()
    template_mode = args.template_mode
    fix = args.fix_mechanical
    compact = args.receipt == "json"
    error_stream = sys.stderr if compact else sys.stdout
    if fix and (args.all is not None or template_mode or args.roundtrip or args.slot_capacity_report):
        print("[ERROR] --fix-mechanical requires a single authored project, directory or SVG", file=sys.stderr)
        sys.exit(1)
    if args.slot_capacity_report:
        if compact:
            print("[ERROR] --slot-capacity-report already emits its own JSON. Omit --receipt json.", file=sys.stderr)
            sys.exit(1)
        if not template_mode or args.target is None:
            print("[ERROR] --slot-capacity-report requires --template-mode", file=sys.stderr)
            sys.exit(1)
        from .slot_capacity import slot_capacity_report

        target = Path(args.target)
        source = target / "templates" if (target / "templates").is_dir() else target
        files = [source] if source.is_file() else sorted(source.glob("*.svg"))
        if not files:
            print(f"[ERROR] No template SVG files found: {source}", file=sys.stderr)
            sys.exit(1)
        try:
            print(json.dumps(slot_capacity_report(files), ensure_ascii=False, indent=2))
        except (OSError, ValueError, KeyError, TypeError, ET.ParseError) as exc:
            print(f"[ERROR] Cannot read template slots: {exc}", file=sys.stderr)
            sys.exit(1)
        sys.exit(0)
    quick_generate = args.quick_generate
    canonical_authoring = args.canonical_authoring
    roundtrip = args.roundtrip
    if template_mode and quick_generate:
        print("[ERROR] --template-mode cannot be combined with --quick-generate", file=error_stream)
        sys.exit(1)
    if roundtrip and (template_mode or quick_generate or canonical_authoring):
        print(
            "[ERROR] --roundtrip cannot be combined with --template-mode, "
            "--quick-generate, or --canonical-authoring", file=error_stream,
        )
        sys.exit(1)
    checker = SVGQualityChecker(
        template_mode=template_mode,
        quick_generate=quick_generate,
        canonical_authoring=canonical_authoring,
        no_animations=args.no_animations,
        animation_config=args.animation_config,
    )

    target = args.target if args.all is None else "--all"
    expected_format = args.format
    stage = args.stage or "final"
    page = args.page
    if stage == "page" and page is None:
        print("[ERROR] --stage page requires --page <basename or path under svg_output/>", file=error_stream)
        sys.exit(1)
    if stage != "page" and page is not None:
        print("[ERROR] --page is supported only with --stage page", file=error_stream)
        sys.exit(1)
    if roundtrip and any(value is not None for value in (expected_format, args.stage, page)):
        print("[ERROR] --roundtrip does not support --format, --stage, or --page", file=error_stream)
        sys.exit(1)

    json_output = args.json_output
    if compact or (args.json and json_output is None):
        json_output = _default_json_report_path(checker, target, stage, roundtrip=roundtrip)

    if target == "--all":
        if roundtrip:
            print("[ERROR] --roundtrip does not support --all", file=error_stream)
            sys.exit(1)
        if quick_generate:
            print("[ERROR] --quick-generate does not support --all", file=error_stream)
            sys.exit(1)
        if stage != "final":
            print(f"[ERROR] --stage {stage} does not support --all", file=error_stream)
            sys.exit(1)

    # Scans, repairs and report writers all print progress in legacy text mode.
    with redirect_stdout(None) if compact else nullcontext():
        _check(args, checker, target, stage, json_output)
        if not compact:
            checker.print_summary()
        if args.export:
            checker.export_report(str(args.output))
        if json_output is not None:
            report = checker.export_json_report(str(json_output), target=target, stage=stage)

    if compact:
        if args.json_output and args.json_output.resolve() != json_output.resolve():
            args.json_output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(json_output, args.json_output)
        receipt = _compact_receipt(report, json_output, args, checker.results)
        print(json.dumps(receipt, ensure_ascii=False, separators=(",", ":")))
        sys.exit(0 if receipt["ok"] else 1)
    sys.exit(1 if checker.summary["errors"] else 0)


def _check(
    args: argparse.Namespace, checker: SVGQualityChecker, target: str, stage: str, json_output: Path | None,
) -> None:
    expected_format = args.format
    fix = args.fix_mechanical
    roundtrip = args.roundtrip
    if target == "--all":
        base_dir = args.all
        from project_utils import find_all_projects

        projects = find_all_projects(base_dir)

        for project in projects:
            checker.typography_prefix = f"{project.name}/"
            print(f"\n{'=' * 80}")
            print(f"Checking project: {project.name}")
            print("=" * 80)
            checker.check_directory(str(project), expected_format)
    else:
        checker.partial_roster = stage in {"early", "page", "first-page"}
        if fix:
            try:
                reject_svg_symlinks(Path(target))
                if (Path(target) / "svg_output").is_dir():
                    reject_svg_symlinks(Path(target) / "svg_output")
                for report in {json_output, args.json_output, args.output if args.export else None}:
                    if report is None:
                        continue
                    reject_svg_symlinks(report)
                    if report.suffix.lower() == ".svg" or report.is_dir():
                        raise ValueError(f"Expected a non-SVG report file: {report}")
            except ValueError as exc:
                print(f"[ERROR] {exc}", file=sys.stderr)
                sys.exit(1)
        if roundtrip:
            checker.check_roundtrip_workspace(target)
        elif stage == "early":
            early_files = _early_targets(target)
            if not early_files:
                if args.receipt == "json":
                    checker.input_error("--stage early found no authored SVG pages")
                    return
                print("[ERROR] --stage early found no authored SVG pages")
                sys.exit(1)
            if fix:
                _fix_mechanical(early_files, checker)
            print(
                f"\n[SCAN] Checking {len(early_files)} authored SVG page(s) "
                "for the early gate...\n"
            )
            checker.scan_banner = False
            for svg_file in early_files:
                checker.check_directory(str(svg_file), expected_format)
            checker.scan_banner = True
        else:
            if stage == "first-page":
                check_target = _first_page_target(target)
            elif stage == "page":
                try:
                    check_target = _page_target(target, args.page, writing=fix)
                except ValueError as exc:
                    if args.receipt == "json":
                        checker.input_error(str(exc))
                        return
                    print(f"[ERROR] {exc}")
                    sys.exit(1)
            else:
                check_target = target
            if fix:
                _fix_mechanical(_early_targets(check_target), checker)
            checker.check_directory(check_target, expected_format)

    if not roundtrip and stage == "final" and Path(target).is_dir():
        if checker._structured_native_slots:
            print(
                "[TIP] Structured "
                + "/".join(checker._structured_native_slots)
                + " placeholder slot(s) are filled by native objects: this deck "
                "exports only with --native-charts-and-tables and the standard "
                "export fails, and the object inside the slot is no top-level animation "
                "anchor; for both forms author it as a Slide-local marker group "
                "beside the slots instead."
            )
        if checker._has_incomplete_page_roster:
            print(
                "[TIP] This final-stage run found an incomplete page roster. "
                "During serial authoring, use --stage early for the mid-roster "
                "gate; keep --stage final for the complete deck."
            )
