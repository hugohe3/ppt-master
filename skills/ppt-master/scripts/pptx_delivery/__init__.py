#!/usr/bin/env python3
"""
PPT Master - Delivery Report Helpers

Keep the full delivery report stable and derive a compact view for automation.

Usage:
    Import issue and compact_report from pptx_delivery.

Examples:
    summary = compact_report(report, pdf_requested=False)

Dependencies:
    Standard library only.
"""

from __future__ import annotations


def issue(code: str, message: str, **details: object) -> dict[str, object]:
    """Build a diagnostic in the original delivery report format."""
    return {"code": code, "message": message, **details}


def _category(code: str) -> str:
    if code.startswith("source_"):
        return "source_reconciliation"
    if code.startswith("chart_"):
        return "charts"
    if code.startswith("pdf_"):
        return "pdf"
    if code.startswith("odp_"):
        return "odp"
    if code.startswith("timing_") or "animation" in code:
        return "timing"
    if code.startswith(("slide_", "invalid_slide", "invalid_transition", "transition_", "drawing_")):
        return "slides"
    if code.startswith(("font_", "embedded_font_", "external_media", "hidden_slides", "orphan_notes")):
        return "delivery"
    return "opc"


def render_coverage(report: dict) -> dict:
    """Keep actual render checks and their page mapping in both compact receipts."""
    fields = ("pdf_checked", "odp_checked", "pdf_page_count", "page_scope", "pdf_slide_indices")
    return {name: report[name] for name in fields if name in report}


def compact_report(report: dict, *, pdf_requested: bool, odp_requested: bool = False) -> dict:
    """Summarize the same deduplicated findings and exit status as the full audit."""
    issues = []
    checks = {}
    for severity, key in (("error", "errors"), ("warning", "advisories")):
        for item in report[key]:
            issues.append({"severity": severity, "check": _category(item["code"]), **item})

    # Early exits (missing file, unreadable archive) never reach slide inventory.
    complete = report["package"]["zip_integrity"] == "passed" and not any(
        item["code"] in {
            "invalid_zip_package", "package_read_failed", "unsupported_zip_compression", "invalid_xml_encoding",
        }
        for item in issues
    )
    categories = ["opc", "slides", "timing", "charts", "delivery", "pdf"]
    if odp_requested:
        categories.append("odp")
    source = report.get("source_reconciliation")
    if source is not None:
        categories.append("source_reconciliation")
    for category in categories:
        group = [item for item in issues if item["check"] == category]
        blocking = sum(item["severity"] == "error" for item in group)
        status = "passed"
        if blocking:
            status = "failed"
        elif category == "source_reconciliation":
            status = source["status"]
        elif not complete or (category == "pdf" and (
            not pdf_requested or any(item["code"] == "pdf_unavailable" for item in group)
        )):
            status = "skipped"
        elif group:
            status = "passed-with-advisories"
        checks[category] = {
            "status": status,
            "blocking_count": blocking,
            "warning_count": len(group) - blocking,
        }
    return {
        "status": report["status"],
        "blocking_count": len(report["errors"]),
        "warning_count": len(report["advisories"]),
        "typography": report["typography"],
        **render_coverage(report),
        **({"embedded_fonts": report["fonts"]["embedded"]} if report.get("fonts", {}).get("embedded") else {}),
        "checks": checks,
        "issues": issues,
        **({"source_reconciliation": source} if source is not None else {}),
    }
