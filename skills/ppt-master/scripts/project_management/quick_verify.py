#!/usr/bin/env python3
"""
PPT Master - Quick and Guided Mode Draft Verification

Run the existing project tools in order and summarize their receipts. See docs/project.md.

Usage:
    python3 scripts/project_manager.py quick-verify <project_path> [options]

Examples:
    python3 scripts/project_manager.py quick-verify projects/demo --json

Dependencies:
    The bundled checker, exporter and delivery tools, with optional PPTX rendering.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from config import CANVAS_FORMATS
from pptx_delivery import renderers
from pptx_effects import PICTURE_CONTROLS, TEXT_ARCH
from pptx_embedded_fonts import FONT_EMBED_MODES
from project_utils import initialized_canvas, missing_design_error
from slide_roster import discover_slide_svgs
from svg_to_pptx.animation_config import resolve_animation_config_source
from svg_to_pptx.pptx_package.export_artifacts import DRAFT, REPORT
from svg_to_pptx.pptx_package.playback_options import add_playback_arguments
from pptx_to_svg.preset_shorthand import CONNECT_SHORTHAND_ATTR
from svg_xml import BOOLEAN_ATTR, COMPONENT_ATTR, DIAGRAM_ATTR, MERMAID_ATTR, VISUAL_SPEC_ATTR

from .commands import script_command
from .paths import REPO_ROOT, SCRIPTS_DIR
from .project_specs import versioned_design
from .spec_blocks import project_information

_EXPANDERS = {
    COMPONENT_ATTR: "svg_components",
    BOOLEAN_ATTR: "shape_boolean_svg",
    "data-pptx-preset": "preset_shape_svg",
    CONNECT_SHORTHAND_ATTR: "preset_shape_svg",
    MERMAID_ATTR: "mermaid_to_svg",
    DIAGRAM_ATTR: "diagram_fragment_svg",
    VISUAL_SPEC_ATTR: "data_visual_svg",
}
_UNPREVIEWED = {
    **{PICTURE_CONTROLS[key]: key for key in ("camera", "reflection", "bevel", "soft_edge")},
    TEXT_ARCH: "warp",
}
_TEXT_FLOW_SWITCHES = {
    "--reflow-text": "Enable text reflow in the draft",
    "--no-merge": "Keep separate text lines in the draft",
}
_KEEP_ZERO_CARRIERS = frozenset({"icons", "preset_shapes", "chart", "table"})


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register draft verification controls and supported export options."""
    parser.add_argument("project_path", type=Path, help="Project directory")
    parser.add_argument(
        "--mode", choices=("auto", "quick", "guided"), default="auto",
        help="Auto selects Guided Mode for a versioned design or an existing lock",
    )
    parser.add_argument("--native-charts-and-tables", action="store_true",
                        help="Export declared native charts and tables")
    text_flow = parser.add_mutually_exclusive_group()
    for flag, help_text in _TEXT_FLOW_SWITCHES.items():
        text_flow.add_argument(flag, action="store_true", help=help_text)
    add_playback_arguments(parser, draft=True)
    parser.add_argument("--image-sizing", choices=("cap", "display"), help="Draft image sizing mode")
    parser.add_argument("--font-embed", choices=FONT_EMBED_MODES, help="Embed catalog fonts (default: subset)")
    parser.add_argument("--no-font-download", action="store_true", help="Use only cached catalog fonts")
    preview = parser.add_mutually_exclusive_group()
    preview.add_argument("--skip-preview", action="store_true", help="Skip renderer discovery and preview")
    preview.add_argument("--require-preview", action="store_true", help="Fail if automatic preview is unavailable")
    parser.add_argument("--preview-backend", choices=renderers.BACKENDS, default="auto",
                        help="Prefer LibreOffice, then Windows PowerPoint, or require an explicit backend")
    parser.add_argument("--skip-expand", action="store_true", help="Skip scanning and expanding inline declarations")
    parser.add_argument("--json", action="store_true", help="Print one compact JSON receipt")


def _export_options(args: argparse.Namespace) -> list[str]:
    switches = ("--native-charts-and-tables", *_TEXT_FLOW_SWITCHES, "--no-notes", "--no-animations",
                "--with-notes", "--kiosk", "--use-narration-timings", "--no-font-download")
    flags = [flag for flag in switches if getattr(args, flag[2:].replace("-", "_"))]
    values = {
        "-a": args.animation, "-t": args.transition, "--image-sizing": args.image_sizing,
        "--transition-duration": args.transition_duration, "--auto-advance": args.auto_advance,
        "--animation-duration": args.animation_duration, "--animation-trigger": args.animation_trigger,
        "--animation-stagger": args.animation_stagger, "--animation-config": args.animation_config,
        "--narration-audio-dir": args.narration_audio_dir, "--recorded-narration": args.recorded_narration,
        "--narration-padding": args.narration_padding, "--narration-start-floor": args.narration_start_floor,
        "--inherit-motion-from": args.inherit_motion_from, "--font-embed": args.font_embed,
    }
    for flag, value in values.items():
        if value is not None:
            flags.extend([flag, str(value)])
    if args.conversion_trace is not None:
        flags.append("--conversion-trace")
        if args.conversion_trace:
            flags.append(args.conversion_trace)
    return flags


def _scan_slides(slides: list[Path], *, skip_expand: bool) -> tuple[list[str], dict[str, list[int]]]:
    """Inspect exact attribute names once, ignoring comments and expanded provenance."""
    expanders = {} if skip_expand else _EXPANDERS
    markers = tuple(key.encode() for key in (*expanders, *_UNPREVIEWED))
    found = set()
    pages = {name: [] for name in _UNPREVIEWED.values()}
    for page, slide in enumerate(slides, 1):
        source = slide.read_bytes()
        if not any(marker in source for marker in markers):
            continue
        try:
            root = ET.fromstring(source)
        except ET.ParseError:
            # Let the final checker report malformed pages with the other diagnostics.
            continue
        effects = set()
        for element in root.iter():
            found.update(expanders.keys() & element.attrib.keys())
            for key in _UNPREVIEWED.keys() & element.attrib.keys():
                name, value = _UNPREVIEWED[key], element.get(key)
                if name in ("reflection", "bevel", "soft_edge") and not value.startswith("{"):
                    try:
                        if not float(value):
                            continue  # A zero scalar emits no native effect.
                    except ValueError:
                        continue  # The checker diagnoses invalid controls.
                effects.add(name)
        for name in effects:
            pages[name].append(page)
    scripts = list(dict.fromkeys(script for marker, script in expanders.items() if marker in found))
    return scripts, {name: ids for name, ids in pages.items() if ids}


def _take(items: list, limit: int, summary: dict | None, *, tail: bool = False) -> list:
    """Record omissions even when the resulting receipt fits the byte budget."""
    if len(items) > limit and summary is not None:
        summary["truncated"] = True
    return items[-limit:] if tail else items[:limit]


def _run(script: str, *args: str | Path, receipt: bool = False, summary: dict | None = None) -> dict:
    """Keep child logs private. Failed gates can still supply structured diagnostics."""
    result = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script), *map(str, args)],
        cwd=REPO_ROOT, capture_output=True, encoding="utf-8", errors="replace",
    )
    if receipt:
        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict) and (not result.returncode or data.get("status") == "failed"):
            return data
        if not result.returncode:
            raise RuntimeError(f"{script} returned an invalid JSON receipt")
    if result.returncode:
        lines = (result.stderr.strip() or result.stdout.strip()).splitlines()
        errors = [line for line in lines if "error" in line.lower() or "Missing notes:" in line]
        selected = _take(errors or lines, 3, summary, tail=not errors)
        detail = " | ".join(_truncate_text(line.strip(), 200, summary) for line in selected)
        raise RuntimeError(f"{script} (exit {result.returncode}) {detail}")
    return {}


def _compact_typography(report: dict, summary: dict | None = None) -> dict:
    """Report deck metrics and only name pages when readability needs attention."""
    typo = report.get("typography")
    if not isinstance(typo, dict):
        return {}
    out = {
        key: typo[key]
        for key in ("p10_pt", "p50_pt", "p90_pt", "pct_below_11pt", "pct_below_12pt", "by_category")
        if typo.get(key) is not None
    }
    readability_issue = any(
        isinstance(diag, dict) and diag.get("severity") in {"warning", "error"}
        and (str(diag.get("rule")).startswith("readability_") or diag.get("rule") == "native_table_small_font")
        for diag in report.get("diagnostics") or []
    )
    if not (
        readability_issue
        or ("p50_pt" in out and out["p50_pt"] < 11.5)
        or out.get("pct_below_12pt", 0) > 45.0
        or out.get("pct_below_11pt", 0) > 35.0
    ):
        return out

    smallest = [
        {k: row[k] for k in ("slide", "p50_pt", "pct_below_11pt") if k in row}
        for row in _take(typo.get("smallest_slides") or [], 3, summary)
        if isinstance(row, dict)
    ]
    if smallest:
        out["smallest_slides"] = smallest
    densest = [
        {k: row[k] for k in ("slide", "visible_chars", "p50_pt") if k in row}
        for row in _take(typo.get("densest_slides") or [], 3, summary)
        if isinstance(row, dict)
    ]
    if densest:
        out["densest_slides"] = densest
    return out


def _font_notes(report: dict, summary: dict | None = None) -> list[str]:
    """Check each painted stack once, sharing local face probes across the deck."""
    from text_measure import _font_diagnostics

    roles = {row["family"]: row for row in report.get("font_usage", [])}
    notes = []
    for info in _font_diagnostics(roles, []):
        target = info["target"]
        if info["substituted"]:
            preview = _truncate_text(info["preview"], 48, summary)
            notes.append(f"Local preview substitutes {preview} for {_truncate_text(target, 48, summary)}")
        if info.get("old_style_numerals") and roles[info["role"]]["digits"]:
            notes.append(f"{_truncate_text(target, 48, summary)} uses old-style numerals")
    return _take(list(dict.fromkeys(notes)), 3, summary)


def _truncate_text(text: str, limit: int, summary: dict | None = None, *, separator: str = "") -> str:
    """Shorten a sample at a sentence or length boundary and flag either omission."""
    if separator and separator in text:
        text = text.partition(separator)[0]
        if summary is not None:
            summary["truncated"] = True
    if len(text) <= limit:
        return text
    if summary is not None:
        summary["truncated"] = True
    if limit <= 1:
        return text[:limit]
    cut = limit - 1
    if (
        cut > 0
        and (text[cut - 1].isalnum() or text[cut - 1] == ".")
        and (text[cut].isalnum() or text[cut] == ".")
    ):
        boundary = cut
        while boundary > limit // 2 and (text[boundary - 1].isalnum() or text[boundary - 1] == "."):
            boundary -= 1
        if boundary > limit // 2:
            cut = boundary
    return text[:cut].rstrip() + "…"


def _raw_warning_items(receipt: dict, report: dict) -> list[dict]:
    raw = receipt.get("warning_summary")
    if isinstance(raw, list) and raw:
        return [item for item in raw if isinstance(item, dict)]
    buckets: dict[str, dict] = {}
    for diag in report.get("diagnostics") or []:
        if not isinstance(diag, dict) or diag.get("severity") != "warning":
            continue
        rule = str(diag.get("rule") or "warning")
        bucket = buckets.setdefault(
            rule, {"rule": rule, "count": 0, "files": [], "sample": str(diag.get("message") or "")},
        )
        bucket["count"] += 1
        page = diag.get("page")
        if page and page not in bucket["files"]:
            bucket["files"].append(page)
    return sorted(buckets.values(), key=lambda entry: (-int(entry["count"]), str(entry["rule"])))


def _compact_warnings_detail(receipt: dict, report: dict) -> tuple[list[dict], bool]:
    """Keep local overflow and panel spacing visible ahead of frequent deck-wide rules."""
    items = _raw_warning_items(receipt, report)
    layout_rules = (
        "crowded_sibling_panels", "crowded_text_blocks", "misaligned_accent_bar",
        "dangling_accent_bar", "top_heavy_box_content", "chamfered_top_rect_band",
        "table_column_alignment", "map_callout", "shared_slide_jump", "cjk_orphan_wrap",
    )
    priority = {
        "pptx_structure": -1,
        "text_container_overflow": 0,
        "image_over_text": 1,
        "image_stretch": 1,
        **dict.fromkeys(layout_rules, 2),
        "near_axis_slanted_line": 3,
        "rule_crosses_text": 4,
        "readability_body_small_text": 5,
        "production_copy": 6,
    }
    ordered = sorted(
        items,
        key=lambda item: priority.get(item.get("rule"), len(priority)),
    )
    flags = {}
    compact = []
    for entry in _take(ordered, 5, flags):
        files = [str(f) for f in _take(entry.get("files") or [], 4, flags)]
        sample = str(entry.get("sample") or "")
        separator = ""
        if entry.get("rule") == "text_container_overflow":
            separator = " — "
        elif entry.get("rule") in (*layout_rules, "image_over_text", "near_axis_slanted_line", "rule_crosses_text"):
            separator = ". "
        record = {
            "rule": str(entry.get("rule") or "warning"),
            "count": int(entry.get("count") or 0),
            "files": files,
            "sample": _truncate_text(sample, 140, flags, separator=separator),
        }
        if entry.get("advisory") and "page_count" in entry:
            record.update(advisory=True, page_count=entry["page_count"])
        compact.append(record)
    return compact, flags.get("truncated", False)


def _compact_warnings(receipt: dict, report: dict) -> list[dict]:
    """Keep local overflow and panel spacing visible ahead of frequent deck-wide rules."""
    return _compact_warnings_detail(receipt, report)[0]


def _json_receipt(summary: dict) -> str:
    """Trim optional samples to the UTF-8 budget, keeping counts and the first location."""
    checker = summary.get("checker") or {}
    warnings = checker.get("warning_summary") or []
    typography = checker.get("typography") or {}
    delivery = summary.get("delivery") or {}
    fonts = delivery.get("fonts") or {}

    def encode() -> str:
        return json.dumps(summary, ensure_ascii=False, separators=(",", ":"))

    output = encode()

    # Reserve a byte for the newline. Keep both layout warnings ahead of repeated
    # page names. The complete lists remain in svg_quality_report.json.
    def over_budget() -> bool:
        return len(output.encode("utf-8")) + 1 >= 2400

    def mark_truncated() -> None:
        nonlocal output
        if not summary.get("truncated"):
            summary["truncated"] = True
        output = encode()

    def trim(rows: list, keep: int) -> None:
        while len(rows) > keep and over_budget():
            rows.pop()
            mark_truncated()

    # Trim advisory and overly long handle lists early, but keep a compact sample
    # of adopted handles ahead of optional framing/preview fields.
    studies = summary.get("studies") or {}
    if over_budget() and "advisory" in studies:
        studies.pop("advisory")
        mark_truncated()
    if over_budget() and studies.get("handles"):
        studies["handles"] = _take(studies["handles"], 6, summary)
        output = encode()
        trim(studies["handles"], 3)

    # Reference filenames are predictable from the page list and preview note.
    references = summary.get("chartex_svg_previews") or []
    if len(references) > 1 and over_budget():
        del references[1:]
        mark_truncated()
    framing = checker.get("framing")
    if isinstance(framing, dict) and framing.get("repeated_panel_pages"):
        trim(framing["repeated_panel_pages"], 1)
        if over_budget():
            framing.pop("repeated_panel_pages", None)
            mark_truncated()
    # Observations must never displace a diagnostic or a delivery field.
    native_obj = summary.get("native_objects")
    if over_budget() and isinstance(native_obj, dict) and native_obj.get("advisory"):
        native_obj.pop("advisory", None)
        mark_truncated()
    if over_budget() and "framing" in checker:
        checker.pop("framing")
        mark_truncated()
    if over_budget() and studies.get("handles"):
        trim(studies["handles"], 0)
    if over_budget() and "studies" in summary:
        summary.pop("studies")
        mark_truncated()
    if over_budget() and "sample" in fonts:
        fonts.pop("sample")
        mark_truncated()
    for entry in reversed(warnings):
        trim(entry.get("files") or [], 1)
    trim(delivery.get("wraps") or [], 1)
    trim(warnings, 2)
    trim(checker.get("font_notes") or [], 1)
    page_lists = ("densest_slides", "smallest_slides")
    for key in page_lists:
        trim(typography.get(key) or [], 1)
    for key in page_lists:
        if key in typography and over_budget():
            del typography[key]
            mark_truncated()
    if over_budget() and (effects := summary.get("unpreviewed_effects")):
        effects_trimmed = False
        for name, ids in effects["pages"].items():
            if len(ids) > 8:
                effects["pages"][name] = ids[:4] + ids[-4:]
                effects["truncated"] = True
                effects_trimmed = True
        if effects_trimmed:
            mark_truncated()
        else:
            output = encode()
    trim(warnings, 1)
    pages = summary.get("chartex_slides") or []
    if over_budget() and len(pages) > 8:
        summary["chartex_slides"] = pages[:4] + pages[-4:]
        mark_truncated()
    trim(references, 0)
    if not over_budget():
        return output

    # Long translated errors and project paths can exhaust the budget even
    # without samples. Preserve the result and never print a partial command.
    mark_truncated()
    if summary.get("error"):
        summary["error"] = _truncate_text(summary["error"], 180)
        output = encode()
    if over_budget() and "mechanical_fix_cmd" in checker:
        checker.pop("mechanical_fix_cmd")
        output = encode()
    if over_budget() and warnings:
        checker.pop("warning_summary")
        output = encode()
    for key in ("contact_sheet", "postflight", "draft_pptx"):
        if summary.get(key) and over_budget():
            summary[key] = None
            output = encode()
    # JSON escaping can still expand a short error to six bytes per character.
    if over_budget():
        checker.pop("carriers", None)
        checker.pop("framing", None)
        summary.pop("native_objects", None)
        if summary.get("error"):
            summary["error"] = _truncate_text(summary["error"], 64)
        if checker.get("fix_hint"):
            checker["fix_hint"] = _truncate_text(checker["fix_hint"], 64)
        output = encode()
    # Keep the command intact even when an optional nested report is unbounded.
    if over_budget():
        summary = {key: summary[key] for key in (
            "status", "failed_step", "error", "slide_count", "publish_command", "truncated",
            "preview_status", "preview_backend", "preview_rasterizer", "odp_status",
        ) if key in summary}
        if delivery:
            summary["delivery"] = {key: delivery[key] for key in (
                "status", "blockers", "warnings", "fonts", "pdf_checked", "odp_checked",
            ) if key in delivery}
        output = encode()
    if over_budget() and "delivery" in summary:
        summary["delivery"].pop("fonts", None)
        output = encode()
    if over_budget():
        summary["publish_command"] = None
        output = encode()
    if over_budget():
        return json.dumps({"status": "passed" if summary.get("status") == "passed" else "failed", "truncated": True})
    return output


def _recall_preview_count(project: Path) -> int:
    """Count named composition previews without requiring an accessible analysis directory."""
    count = 0
    try:
        for path in (project / "analysis").glob("*"):
            if path.suffix.lower() not in {".png", ".svg"}:
                continue
            stem = path.stem.lower().replace("-", "_")
            preview = "recall" in stem or stem.startswith(("composition_preview", "composition_options"))
            if preview and path.is_file():
                count += 1
    except OSError:
        return 0
    return count


def _check(project: Path, summary: dict, mode_flags: tuple[str, ...]) -> None:
    if not (project / "svg_output").is_dir():
        raise RuntimeError(f"Expected a project with an svg_output directory at {project}")
    format_flags: tuple[str, ...] = ()
    if "--quick-generate" in mode_flags and "--format" not in mode_flags:
        pinned = initialized_canvas(project)
        if pinned and pinned in CANVAS_FORMATS:
            format_flags = ("--format", pinned)
    receipt = _run(
        "svg_quality_checker.py", project, *mode_flags, *format_flags, "--canonical-authoring",
        "--stage", "final", "--receipt", "json", receipt=True, summary=summary,
    )
    path = project / "validation/svg_quality_report.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    counts = report["summary"]
    carriers = report["carrier_receipt"]
    studies = carriers.get("studies") or {}
    pages = studies.get("pages", 0)
    previews = _recall_preview_count(project)
    if pages or previews:
        summary["studies"] = {
            "pages": pages, "handles": studies.get("handles", []), "recall_previews": previews,
        }
        if previews and not pages:
            summary["studies"]["advisory"] = (
                "Recall previews exist with no declared studies. Check rejections for content or fidelity reasons."
            )
    totals = {**carriers["totals"], **carriers.get("native_objects", {})}
    typo = report.get("typography") or {}
    summary["slide_count"] = counts["total"]
    checker_summary: dict = {
        "passed": counts["passed"],
        "total": counts["total"],
        "errors": counts.get("file_errors", counts["errors"]),
        "warnings": counts.get("file_warnings", counts["warnings"]),
        "p50_pt": typo.get("p50_pt"),
        "carriers": {
            name: count for name, count in totals.items()
            if count or (
                name in _KEEP_ZERO_CARRIERS
                and isinstance(count, int)
                and not isinstance(count, bool)
            )
        },
    }
    if framing := carriers.get("framing"):
        compact_framing: dict = {
            "content_panels": framing.get("content_panels", 0),
            "stroked_panels": framing.get("stroked_panels", 0),
            "stroked_per_slide": framing.get("stroked_per_slide", 0.0),
            "enclosed_text_pct": framing.get("enclosed_text_pct", 0.0),
            "shared_rules": framing.get("shared_rules", 0),
            "edge_bleed_photos": framing.get("edge_bleed_photos", 0),
            "content_pages": framing.get("content_pages", 0),
            "shared_top_header_pages": framing.get("shared_top_header_pages", 0),
            "non_rect_visual_pages": framing.get("non_rect_visual_pages", 0),
        }
        repeated = framing.get("repeated_panel_pages") or []
        if repeated:
            compact_framing["repeated_panel_pages"] = _take(list(repeated), 6, summary)
        checker_summary["framing"] = compact_framing
    compact_typo = _compact_typography(report, summary)
    if compact_typo:
        checker_summary["typography"] = compact_typo
    if notes := _font_notes(report, summary):
        checker_summary["font_notes"] = notes
    raw_warnings = _raw_warning_items(receipt, report)
    compact_warnings, warnings_truncated = _compact_warnings_detail(receipt, report)
    warning_diagnostics = sum(int(item.get("count") or 0) for item in raw_warnings)
    if warning_diagnostics:
        checker_summary["warning_diagnostics"] = warning_diagnostics
    if compact_warnings:
        checker_summary["warning_summary"] = compact_warnings
    if warnings_truncated:
        summary["truncated"] = True
    summary["checker"] = checker_summary
    tasks = [
        issue["message"] for issue in report.get("project_issues", {}).get("illustration", [])
        if issue.get("kind") == "quick_image_task"
    ]
    if tasks or receipt["status"] != "passed" or counts["errors"]:
        blocking = receipt.get("blocking", [])
        for item in blocking:
            hint = item.get("fix_hint")
            if isinstance(hint, str) and hint.strip():
                checker_summary["fix_hint"] = _truncate_text(hint.strip(), 220, summary)
                break
        command = receipt.get("mechanical_fix_cmd")
        if isinstance(command, str) and command.strip():
            checker_summary["mechanical_fix_cmd"] = command
        if tasks:
            checker_summary["unfinished_image_tasks"] = len(tasks)
            raise RuntimeError(" | ".join(_take(tasks, 3, summary)))
        errors = []
        for item in _take(blocking, 3, summary):
            raw_item = f"{item['file'] or 'project'} [{item['rule']}] {item['message']}"
            errors.append(_truncate_text(raw_item, 220, summary))
        raise RuntimeError(" | ".join(errors) or f"Check failed. See {path}")


def _postflight(project: Path) -> tuple[dict, int | None, dict[str, int]]:
    """Retain the exporter's compact warnings, embedded notes count, and native object totals."""
    report = json.loads((project / REPORT).read_text(encoding="utf-8"))
    warnings = report["warning_summaries"]
    package = report["package"]
    embedded_notes = package.get("notes")
    notes_count = (
        embedded_notes
        if isinstance(embedded_notes, int) and not isinstance(embedded_notes, bool)
        else None
    )
    exported_native = {
        key: int(package.get(key) or 0)
        for key in ("charts", "tables", "workbooks")
    }
    return {
        "status": report["status"], "quality_gate": report["checks"]["quality_gate"],
        "slides": package["slides"],
        "warning_categories": [warning.partition("=")[0] for warning in warnings],
        "warnings": warnings,
    }, notes_count, exported_native


def _preview(
    draft: Path, skip: bool, summary: dict, *, check_motion: bool, requested: str = "auto", required: bool = False,
) -> list[str]:
    """Pin the renderer in the child and pass only its current artifacts to delivery."""
    summary["odp_status"] = "not_run" if check_motion else "not_requested"
    if skip:
        summary["preview_status"] = "skipped"
        return []
    plan = renderers.select_preview_backend(renderers.probe_preview_capabilities(), requested)
    summary["preview_backend"] = plan.backend
    if not plan.backend:
        if required:
            raise RuntimeError(plan.reason)
        summary.update(preview_status="skipped_no_renderer", preview_reason=plan.reason)
        return []
    options = ["--backend", plan.backend]
    if check_motion and plan.supports_impress_odp:
        options.append("--odp")
    elif check_motion:
        summary["odp_status"] = "skipped_backend_unsupported"
    preview = _run("pptx_preview.py", draft, *options, "--json", receipt=True, summary=summary)
    if preview.get("status") == "failed":
        if requested == "auto" and not required and preview.get("error_code") == "powerpoint_busy":
            summary.update(preview_status="skipped_renderer_busy", preview_reason=preview["error"])
            return []
        raise RuntimeError(preview.get("error") or "Preview failed")
    if preview["backend"] != plan.backend or preview["status"] != "passed":
        raise RuntimeError("Preview receipt does not match the selected backend.")
    formats = ("pdf", "odp") if "--odp" in options else ("pdf",)
    for key in (*formats, "contact_sheet"):
        if not Path(preview[key]).is_file():
            raise RuntimeError(f"Missing preview output {preview[key]}")
    summary["preview_status"] = "passed"
    summary["preview_rasterizer"] = preview["rasterizer"]
    summary["contact_sheet"] = preview["contact_sheet"]
    for key in ("chartex_slides", "chartex_svg_previews", "chartex_preview_note"):
        if key in preview:
            summary[key] = preview[key]
    artifacts = [arg for key in formats for arg in (f"--{key}", preview[key])]
    return ["--pdf-page-scope", preview["page_scope"], *artifacts]


def _delivery_fonts(path: Path, result: dict, summary: dict) -> dict:
    """Combine the receipt's export settings with the checker's per-slot diagnostics."""
    try:
        receipt = json.loads(path.read_bytes())
    except (OSError, ValueError):
        receipt = {}  # A failed check may only have stdout diagnostics.
    mode = receipt.get("font_embed") or result.get("font_embed", "subset")
    embedded = result.get("embedded_fonts") or receipt.get("embedded_fonts") or {}
    warnings = list(receipt.get("font_warnings") or result.get("font_warnings") or [])
    gaps = []
    for item in result.get("issues", []):
        code = item["code"]
        if code in ("font_glyph_coverage", "embedded_font_missing_glyph"):
            gaps.append(item)
        elif code.startswith("font_"):
            warnings.append(", ".join(item.get("faces", [])) or item["message"])
    if not (embedded.get("part_count") or mode != "subset" or warnings or gaps):
        return {}
    fonts = {
        "mode": mode, "families": len(embedded.get("families", [])),
        "parts": embedded.get("part_count", 0), "kb": round(embedded.get("bytes", 0) / 1024),
    }
    if warnings:
        fonts["warnings"] = len(warnings)
    if gaps:
        fonts["missing_glyphs"] = sum(item["count"] for item in gaps)
        first = gaps[0]
        pages = ",".join(map(str, _take(first["pages"], 3, summary)))
        if len(first["pages"]) > 3:
            pages += "…"
        sample = f"p{pages} {first['family']} ({first['slot']}): {first['sample']}"
    elif warnings:
        sample = warnings[0].removeprefix("font_embedding=")
    if gaps or warnings:
        fonts["sample"] = _truncate_text(" ".join(sample.split()), 96, summary)
    return fonts


def _delivery(draft: Path, renders: list[str], summary: dict) -> None:
    path = draft.with_name("delivery_receipt.json")
    report = draft.with_name(REPORT.name)
    source = ["--source-report", report] if report.is_file() else []
    try:
        result = _run(
            "pptx_delivery_check.py", draft, "--receipt-out", path, "--json", *source, *renders,
            receipt=True, summary=summary,
        )
    finally:
        if "--odp" in renders:
            # Only the verifier's own round-trip file is disposable.
            odp = draft.with_suffix(".odp")
            try:
                odp.unlink(missing_ok=True)
            except OSError as exc:
                print(f"Warning: could not remove {odp}: {exc}", file=sys.stderr)
    summary["delivery"] = {
        "status": result["status"], "blockers": result["blocking_count"], "warnings": result["warning_count"],
        "pdf_checked": result.get("pdf_checked", False), "odp_checked": result.get("odp_checked", False),
    }
    if "--odp" in renders and result.get("odp_checked"):
        summary["odp_status"] = "checked"
    if fonts := _delivery_fonts(path, result, summary):
        summary["delivery"]["fonts"] = fonts
    reconciliation = result.get("source_reconciliation")
    if reconciliation and reconciliation["status"] != "skipped":
        summary["delivery"]["source_reconciliation"] = reconciliation
    wraps = [
        {"rule": item["code"], "page": item.get("slide_index", item["page"]),
         "sample": _truncate_text(" / ".join(item["samples"]), 48, summary)}
        for item in result.get("issues", [])
        if item.get("code") in {"pdf_cjk_orphan_wrap", "pdf_figure_wrap"}
    ]
    if wraps:
        summary["delivery"]["wraps"] = _take(wraps, 3, summary)
    if result["status"] not in ("passed", "passed-with-advisories") or result["blocking_count"]:
        errors = [item for item in result.get("issues", []) if item["severity"] == "error"]
        parts = []
        for item in _take(errors, 3, summary):
            msg = f"[{item['code']}] {item['message']}"
            missing = item.get("missing")
            if isinstance(missing, list) and missing:
                shown = _take(missing, 4, summary)
                sample = ", ".join(repr(str(tok)) for tok in shown)
                suffix = f", +{len(missing) - len(shown)} more" if len(missing) > len(shown) else ""
                msg = f"{msg} missing=[{sample}{suffix}]"
            parts.append(_truncate_text(msg, 220, summary))
        detail = " | ".join(parts)
        raise RuntimeError(detail or "Delivery check failed")
    if not path.is_file():
        raise RuntimeError(f"Missing delivery receipt {path}")


def _finalize_svg(project: Path) -> str:
    """Build the optional Guided Mode preview. Native export always reads svg_output."""
    try:
        _run("finalize_svg.py", project)
        if any((project / "svg_final").glob("*.svg")):
            return "generated"
    except (OSError, RuntimeError):
        return "skipped"
    return "skipped"


def _switch(info: dict[str, str], key: str) -> str:
    """Ignore the rationale after a setting such as 'enabled — default'."""
    words = info.get(key, "").casefold().split()
    return words[0] if words else ""


def _verify(args: argparse.Namespace) -> dict:
    project = args.project_path.resolve()
    mode = args.mode
    if mode == "auto":
        mode = "guided" if (project / "spec_lock.md").exists() else "quick"
    draft = project / DRAFT
    summary = {
        "mode": mode, "svg_final": "skipped",
        "status": "failed", "failed_step": None, "expanded": [], "slide_count": 0,
        "checker": None, "notes": {"status": "not_run", "pages": 0}, "animations": "not_run",
        "draft_pptx": None, "postflight": None, "preview_status": "not_run", "contact_sheet": None,
        "delivery": None, "publish_command": None,
    }
    step = "checker"
    try:
        design_path = project / "design_spec.md"
        if mode == "guided" and (error := missing_design_error(project)):
            raise RuntimeError(error)
        info = {}
        if args.mode != "quick" and design_path.is_file():
            design = design_path.read_text(encoding="utf-8-sig")
            if versioned_design(design):
                summary["mode"] = mode = "guided"
                if not (project / "spec_lock.md").is_file():
                    raise RuntimeError("Missing spec_lock.md. Run project_manager.py compile-lock first.")
            if mode == "guided":
                info = project_information(design)
        mode_flags = ("--quick-generate",) if mode == "quick" else ()
        notes = _switch(info, "Speaker Notes")
        motion = _switch(info, "Custom Animations")
        if notes == "disabled" and not args.with_notes:
            args.no_notes = True
        config = resolve_animation_config_source(
            project, args.animation_config, recorded_narration=bool(args.recorded_narration),
            no_animations=args.no_animations, roundtrip=False,
        )
        if motion == "disabled" and not (
            args.no_animations or args.with_animations or args.animation or args.inherit_motion_from
            or config or (project / "animations.json").is_file()
        ):
            args.animation = "none"
        config_flags = ("--animation-config", config) if config is not None else ()
        checker_flags = ("--no-animations",) if args.no_animations else config_flags

        step = "expand"
        slides = discover_slide_svgs(project / "svg_output")
        summary["slide_count"] = len(slides)
        scripts, effects = _scan_slides(slides, skip_expand=args.skip_expand)
        for script in scripts:
            _run(f"{script}.py", "expand", project, summary=summary)
            summary["expanded"].append(script)

        step = "checker"
        _check(project, summary, mode_flags + checker_flags)

        step = "notes"
        if not args.no_notes and (project / "notes/total.md").is_file():
            _run("total_md_split.py", project, summary=summary)
            summary["notes"] = {"status": "split", "pages": summary["slide_count"]}
        elif not args.no_notes and (notes == "enabled" or args.with_notes):
            raise RuntimeError("Speaker Notes enabled. Write notes/total.md with a non-empty body for each page.")
        else:
            summary["notes"]["status"] = "disabled" if args.no_notes else "absent"

        step = "animations"
        sidecar = config if config is not None else "animations.json"
        if not args.no_animations and (project / sidecar).is_file():
            options = ("-c", config) if config is not None else ()
            _run("animation_config.py", "validate", project, *options, summary=summary)
            summary["animations"] = "passed"
        elif config is not None:
            raise RuntimeError(f"Missing animation config {config!r}. Supply an existing file even with -a none.")
        elif not args.no_animations and args.animation != "none" and (motion == "enabled" or args.with_animations):
            raise RuntimeError(
                "Custom Animations enabled. Missing animations.json. Provide it for --with-animations, "
                "use -a none for transitions only, or use --no-animations for fully static slides."
            )
        else:
            summary["animations"] = "disabled" if args.no_animations or args.animation == "none" else "absent"

        step = "draft"
        if mode == "guided":
            summary["svg_final"] = _finalize_svg(project)
        _run("svg_to_pptx.py", project, *mode_flags, "--draft", *_export_options(args), summary=summary)
        if not draft.is_file():
            raise RuntimeError(f"Missing draft {draft}")
        summary["draft_pptx"] = str(draft)
        summary["postflight"], embedded_notes, exported_native = _postflight(project)
        carriers = (summary.get("checker") or {}).get("carriers") or {}
        decl_charts = int(carriers.get("chart") or 0)
        decl_tables = int(carriers.get("table") or 0)
        from visualization_layout.verify_charts import scan_unannotated_visuals

        unannotated = scan_unannotated_visuals(slides)
        unann_items = [
            f"{row['page']}#{row['key']} (chart)" for row in unannotated["charts"]
        ] + [
            f"{row['page']}#{row['key']} (table)" for row in unannotated["tables"]
        ]
        if decl_charts or decl_tables or exported_native["charts"] or exported_native["tables"] or unann_items:
            native_receipt: dict = {
                "declared": {"charts": decl_charts, "tables": decl_tables},
                "activated": bool(args.native_charts_and_tables),
                "exported": exported_native,
            }
            advisories: list[str] = []
            if (decl_charts or decl_tables) and not args.native_charts_and_tables:
                advisories.append(
                    f"SVG declares {decl_charts} chart(s) and {decl_tables} table(s), exported as shapes "
                    "because --native-charts-and-tables was omitted; rerun with --native-charts-and-tables "
                    "if editable Excel charts/tables are intended."
                )
            if unann_items:
                native_receipt["unannotated"] = unann_items[:6]
                sample = ", ".join(unann_items[:4])
                extra = f" (+{len(unann_items) - 4} more)" if len(unann_items) > 4 else ""
                advisories.append(
                    f"hand-drawn data visual(s) without native payload: {sample}{extra}; "
                    "consider data_visual_svg.py for natively editable Excel/PowerPoint objects."
                )
            if advisories:
                native_receipt["advisory"] = " | ".join(advisories)
            summary["native_objects"] = native_receipt
        if embedded_notes is not None:
            if summary["notes"]["status"] == "split":
                summary["notes"]["pages"] = embedded_notes
            elif summary["notes"]["status"] == "absent" and embedded_notes > 0:
                summary["notes"] = {"status": "embedded", "pages": embedded_notes}

        step = "preview"
        # A sidecar or inherited settings can supply per-slide motion even with -t none.
        check_motion = not args.no_animations and (
            args.transition != "none" or args.animation not in (None, "none")
            or summary["animations"] == "passed" or args.inherit_motion_from is not None
        )
        renders = _preview(draft, args.skip_preview, summary, check_motion=check_motion,
                           requested=args.preview_backend, required=args.require_preview)
        if effects and summary.get("preview_backend") != "powerpoint":
            summary["unpreviewed_effects"] = {
                "pages": effects,
                "note": "LibreOffice may omit native PowerPoint effects. Check them in PowerPoint before editing.",
            }
        step = "delivery"
        _delivery(draft, renders, summary)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, ImportError) as exc:
        summary["failed_step"] = step
        raw_error = " ".join(str(exc).split())
        summary["error"] = _truncate_text(raw_error, 700, summary)
        if step == "notes":
            summary["notes"]["status"] = "failed"
        elif step == "animations":
            summary["animations"] = "failed"
        elif step == "preview":
            summary["preview_status"] = "failed"
    else:
        summary["status"] = "passed"
        font_flags = ("--font-embed", args.font_embed) if args.font_embed not in (None, "subset") else ()
        summary["publish_command"] = script_command(
            "svg_to_pptx.py", project.as_posix(), "--publish-draft", *font_flags,
        )
    return summary


def run(args: argparse.Namespace) -> int:
    """Print one bounded receipt and leave publication to the caller."""
    if args.skip_preview and args.preview_backend != "auto":
        print("--skip-preview conflicts with an explicit --preview-backend.", file=sys.stderr)
        return 2
    summary = _verify(args)
    if args.json:
        print(_json_receipt(summary))
    else:
        for key, value in summary.items():
            if value is not None:
                if key == "chartex_slides" and "chartex_preview_note" in summary:
                    print(f"Slides {value}: {summary['chartex_preview_note']}")
                    continue
                if key in {"chartex_svg_previews", "chartex_preview_note"}:
                    continue
                if key == "delivery" and "fonts" in value:
                    value = value.copy()
                    fonts = value.pop("fonts")
                    print("[FONTS] " + " ".join(f"{name}={item}" for name, item in fonts.items()))
                if key == "postflight":
                    print(f"[POSTFLIGHT] status={value['status']} quality_gate={value['quality_gate']} "
                          f"slides={value['slides']} warning_categories={len(value['warning_categories'])}")
                    if value["warnings"]:
                        print("[POSTFLIGHT][WARNING] " + " | ".join(value["warnings"]))
                    continue
                if key == "studies":
                    line = f"[STUDIES] pages={value['pages']} recall_previews={value['recall_previews']}"
                    if value["handles"]:
                        line += " handles=" + _truncate_text(", ".join(value["handles"]), 96)
                    if value.get("advisory"):
                        line += f" — {value['advisory']}"
                    print(line)
                    continue
                if key == "native_objects":
                    decl, exp = value["declared"], value["exported"]
                    line = (
                        f"[NATIVE] declared={decl['charts']}c/{decl['tables']}t "
                        f"activated={'yes' if value['activated'] else 'no'} "
                        f"exported={exp['charts']}c/{exp['tables']}t/{exp['workbooks']}w"
                    )
                    if value.get("advisory"):
                        line += f" — {value['advisory']}"
                    print(line)
                    continue
                if isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False)
                print(f"{key}: {value}")
    return 0 if summary["status"] == "passed" else 1
