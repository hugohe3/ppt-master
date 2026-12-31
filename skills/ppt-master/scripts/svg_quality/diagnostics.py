#!/usr/bin/env python3
"""PPT Master - Actionable SVG diagnostics

Carry measured values alongside legacy messages and format the report described
in scripts/docs/svg-pipeline.md. Validation and severity stay with each rule.

Usage:
    Import from svg_quality.checker or svg_quality.svg_contracts.

Examples:
    from svg_quality.diagnostics import bounds_metrics

Dependencies:
    Standard library and local SVG helpers.
"""

from __future__ import annotations

import math
import re
from collections import deque
from collections.abc import Iterable
from pathlib import Path
from xml.etree import ElementTree as ET

from .xml_support import local_name

_LABEL_RE = re.compile(r"""<([\w:-]+) id=(['"])(.*?)\2>""")
_BOUNDS = ("left", "top", "right", "bottom")


def bounds_metrics(actual: tuple, declared: tuple) -> dict:
    """Use the checker's root coordinates before rounding for display."""
    metrics = {
        f"{name}_{edge}": value
        for name, rect in (("actual", actual), ("declared", declared))
        for edge, value in zip(_BOUNDS, rect)
    }
    for axis, size in enumerate(("width", "height")):
        origin = min(actual[axis], declared[axis])
        metrics[f"minimum_required_{size}"] = math.ceil(actual[axis + 2] - origin)
    return metrics


def record(
    result: dict, severity: str, message: str, *, rule: str, fix_hint: str,
    repair_kind: str = "semantic_decision", element_id: str | None = None,
    group_id: str | None = None, metrics: dict | None = None,
) -> None:
    """Keep legacy strings intact through deduplication and mirror filtering."""
    result[severity + "s"].append(message)
    # Equal labels can describe different anonymous elements on the same page.
    details = result.setdefault("_details", {}).setdefault((severity, message), deque())
    details.append(dict(
        rule=rule, repair_kind=repair_kind, fix_hint=fix_hint, metrics=metrics or {},
        element_id=element_id, group_id=group_id,
    ))


def contrast_issue(
    result: dict, elem: ET.Element, *, kind: str, text: str, size: float | None,
    source: str | None, foreground: str, alpha: float, effective: str, background: str,
    ratio: float, minimum: float,
) -> None:
    """Keep the original sample message and record the paint before compositing."""
    surface = "backdrop" if source else "solid background"
    if text:
        snippet = text[:24] + ("…" if len(text) > 24 else "")
        subject = f'text "{snippet}" ({size:g}px)'
    else:
        subject = f"icon {elem.get('data-icon')}"
    record(
        result, "warning",
        f"Low contrast on {surface} for {subject}: fg {effective} on bg {background} "
        f"({ratio:.2f}:1 < {minimum:.1f}:1)",
        rule="backdrop_contrast", repair_kind="layout_decision", element_id=elem.get("id"),
        metrics=dict(
            advisory=True, source=source or background, kind=kind, font_size=size,
            foreground=foreground, opacity=alpha, effective_foreground=effective,
            background=background, ratio=round(ratio, 2), minimum_ratio=minimum,
        ),
        fix_hint="Advisory only. Review the shared foreground and backdrop together at the sampled location.",
    )


def warning_summary(results: list[dict], findings: Iterable[dict] = (), all_dir: str | None = None) -> list[dict]:
    """Group by rule and, for contrast, the source and original foreground style."""
    buckets = {}

    def add(item: dict, page: str | None) -> None:
        if item["severity"] != "warning":
            return
        key = (item["rule"], item["repair_kind"])
        style = item["metrics"] if page and item["rule"] == "backdrop_contrast" else None
        if style:
            key += (
                Path(page).parent, style["source"], style["kind"], style["foreground"],
                style["opacity"], style["font_size"], style["minimum_ratio"],
            )
        bucket = buckets.setdefault(key, dict(
            rule=item["rule"], repair_kind=item["repair_kind"], count=0, files=[], sample=item["message"],
        ))
        bucket["count"] += 1
        if page and page not in bucket["files"]:
            bucket["files"].append(page)
        if style and bucket["count"] == 1:
            size = f'{style["font_size"]:g}px ' if style["font_size"] else ""
            opacity = f' at {style["opacity"]:.0%}' if style["opacity"] < 1 else ""
            bucket["advisory"] = True
            bucket["sample"] = (
                f'{size}{style["kind"]} {style["foreground"]}{opacity} over {style["source"]}, '
                f'{style["ratio"]:.2f}:1 < {style["minimum_ratio"]:.1f}:1'
            )

    for result in results:
        page = result["file"]
        if all_dir is not None:
            project = Path(result["path"]).relative_to(all_dir).parts[0]
            page = f"{project}/{page}"
        for item in result["diagnostics"]:
            add(item, page)
    for item in findings:
        if item["page"] is None:
            add(item, None)
    for bucket in buckets.values():
        if bucket.get("advisory"):
            pages = len(bucket["files"])
            bucket["page_count"] = pages
            unit = "page" if pages == 1 else "pages"
            bucket["sample"] = f'Advisory on {pages} {unit}, e.g. {bucket["files"][0]}: {bucket["sample"]}'
    return sorted(buckets.values(), key=lambda entry: (-entry["count"], entry["rule"]))


def body_readability_issue(
    result: dict, *, blocking: bool, mode: str, total: int, median: float, target_pt: float,
    threshold_pt: float, limit_pct: int, below_pct: float,
    canvas_size: tuple[float, float] | None = None,
    is_slide: bool = True,
    surface_id: str | None = None,
) -> None:
    """Show the median and the character share even when only one trips the rule."""
    median_threshold = threshold_pt if blocking else target_pt
    if not is_slide and canvas_size is not None:
        dim = f"{int(round(canvas_size[0]))}x{int(round(canvas_size[1]))}"
        surface_label = f"{surface_id} ({dim})" if surface_id else dim
        target_px = round(target_pt / 0.75, 1)
        hint = (
            f"Target >= {target_px:g} px ({target_pt:g} pt) body copy on {surface_label}; "
            "condense wording, rebalance hierarchy, or reflow layout for viewing distance instead of shrinking text."
        )
    else:
        target = (
            "18-22 px (13.5-16.5 pt, start 20 px)" if mode == "balanced"
            else f"{target_pt / 0.75:g} px ({target_pt:g} pt)"
        )
        if blocking:
            hint = (
                f"Main body copy fell below {threshold_pt:g} pt ({threshold_pt / 0.75:g} px on 1280x720). "
                "Trim slide wordiness, move secondary detail to Speaker Notes, "
                f"or split the slide so body text is {target}."
            )
        else:
            hint = (
                f"Target {target} for {mode} body prose on 1280x720; "
                "tighten wording or move detail to Speaker Notes instead of shrinking text."
            )
    record(
        result, "error" if blocking else "warning",
        f"Body font median {median:g} pt ({mode}, {'floor' if blocking else 'target'} "
        f"{median_threshold:g} pt), {below_pct:g}% of {total} body characters "
        f"below {threshold_pt:g} pt ({limit_pct}% limit).",
        rule="readability_body_too_small" if blocking else "readability_body_small_text",
        repair_kind="layout_decision", fix_hint=hint,
        metrics=dict(
            consumption_mode=mode, body_total=total, body_median_pt=median,
            median_threshold_pt=median_threshold,
            small_threshold_pt=threshold_pt, body_below_pct=below_pct, limit_pct=limit_pct,
        ),
    )


def text_container_issue(
    result: dict, text: ET.Element, group_id: str | None, subject: str, metrics: dict,
) -> None:
    """Put the location and the strongest overflow first in short receipts."""
    edge = max(_BOUNDS, key=lambda side: metrics[f"overflow_{side}_px"])
    amount = metrics[f"overflow_{edge}_px"]
    dimension = "height" if edge in {"top", "bottom"} else "width"
    required, available = metrics[f"required_{dimension}"], metrics[f"available_{dimension}"]
    lines = metrics["line_count"]
    direction = {"top": "down", "bottom": "up", "left": "right", "right": "left"}[edge]
    message = (
        f"{result.get('file', '')} [{group_id or 'anonymous group'}] "
        f"text exceeds {metrics['host_kind']} {edge} by {amount:.2f}px "
        f"({lines} {'line' if lines == 1 else 'lines'}, {dimension} {required:.2f}px required, "
        f"{available:.2f}px available) — {subject}"
    )
    record(
        result, "warning", message, rule="text_container_overflow",
        repair_kind="layout_decision", element_id=text.get("id"), group_id=group_id,
        metrics=metrics, fix_hint=(
            "Center the label with g.text_box((cx-r, cy-r, 2*r, 2*r), label)."
            if metrics["host_kind"] == "circle" else
            f"Increase the rectangle {dimension}, move the text {direction}, "
            "or widen the text box and reflow the lines."
        ),
    )


def dangling_accent_bar(
    result: dict, bounds: tuple, group_id: str | None, element_id: str | None, content_bottom: float,
) -> None:
    """Report the empty tail against the lowest adjacent content."""
    x, y, right, bottom = bounds
    height, dangling = bottom - y, bottom - content_bottom
    hint = 'Measure and place text first, then fit the bar to [text_top, text_bottom] or center the text beside it.'
    record(
        result, 'warning',
        f'Accent bar at ({x:g}, {y:g}), height {height:g}px, extends {dangling:.1f}px '
        f'below adjacent content ending at y={content_bottom:.1f}. {hint}',
        rule='dangling_accent_bar', repair_kind='layout_decision', fix_hint=hint,
        group_id=group_id, element_id=element_id,
        metrics=dict(bar_bounds=[x, y, right - x, height], content_bottom=content_bottom, dangling_px=dangling),
    )


def top_heavy_box_content(
    result: dict, bounds: tuple, group_id: str | None, element_id: str | None,
    top_pad: float, bottom_pad: float, lines: int, single: bool,
) -> None:
    """Distinguish one-line placement from sizing a complete content stack."""
    x, y, right, bottom = bounds
    width, height = right - x, bottom - y
    hint = (
        'Use valign="middle" with box_h or container in g.text().' if single else
        'Use s.measure_text() to shrink the box or vertically center the stack.'
    )
    record(
        result, 'warning',
        f'Top-heavy {width:g} × {height:g}px box at ({x:g}, {y:g}) has '
        f'{top_pad:.1f}px top padding and {bottom_pad:.1f}px bottom padding. {hint}',
        rule='top_heavy_box_content', repair_kind='layout_decision', fix_hint=hint,
        group_id=group_id, element_id=element_id,
        metrics=dict(box_bounds=[x, y, width, height], top_pad=top_pad, bottom_pad=bottom_pad, line_count=lines),
    )


def _chart_length_metrics(marker: ET.Element) -> dict:
    """Locate a mismatched category series using the native payload reader."""
    from svg_to_pptx.native_objects.marker_common import _load_payload

    try:
        payload = _load_payload(marker, "chart")
    except RuntimeError:
        return {}
    categories, series = payload.get("categories"), payload.get("series")
    if isinstance(categories, list) and isinstance(series, list):
        for index, item in enumerate(series):
            values = item.get("values") if isinstance(item, dict) else None
            if isinstance(values, list) and len(values) != len(categories):
                return {"series_index": index, "actual_count": len(values), "expected_count": len(categories)}
    return {}


def native_issue(
    result: dict, severity: str, message: str, marker: ET.Element, kind: str,
) -> None:
    """Point at the active object, even for validator errors without an SVG label."""
    rule = f"native_{kind}_metadata"
    metrics = {}
    if kind == "table" and "cell data attribution mismatch" in message:
        rule = "native_table_cell_attribution"
        cell = re.search(r"\bR(\d+)C(\d+) fallback", message)
        if cell:
            metrics = {"row": int(cell[1]), "column": int(cell[2])}
        hint = (
            "Match <metadata> rows to the grid (column_widths/row_heights). "
            "Place each <text> x/y and text-anchor inside its cell in row order, "
            "using the top-left cell for merges."
        )
    elif kind == "table":
        hint = "Reconcile <metadata> columns/rows and cell styles with the visible SVG table before stamping."
    elif kind == "chart":
        hint = "Reconcile <metadata> categories and series[].values with SVG labels and plotted marks before stamping."
        if "series values must match categories length" in message:
            metrics = _chart_length_metrics(marker)
            if metrics:
                hint = (
                    f"Match series[{metrics['series_index']}].values to all {metrics['expected_count']} "
                    "categories in source order and verify the visible chart."
                )
    else:
        hint = "Check data-pptx-replace-with and the matching formula payload on this group."
    record(
        result, severity, message, rule=rule, fix_hint=hint, metrics=metrics,
        element_id=marker.get("id"), group_id=marker.get("id") if local_name(marker) == "g" else None,
    )


def _legacy_advice(message: str) -> tuple[str, str, str]:
    """Adapt string-only validators without changing their existing output."""
    if "data-pptx-page-role" in message:
        return ("page_role", "semantic_decision",
                "Set data-pptx-page-role on <svg> to cover, toc, section, content or ending.")
    if "foreignObject" in message or "<textPath>" in message:
        return ("unsupported_text", "layout_decision",
                "Preserve the wording in <text> with positioned <tspan> lines.")
    if "forbidden" in message and ("style" in message or "class" in message):
        return ("stylesheet", "semantic_decision",
                "Resolve CSS selectors into explicit SVG presentation attributes on the affected elements.")
    if "data-pptx-bounds" in message:
        return ("module_bounds", "layout_decision",
                'Set data-pptx-bounds="x y width height" on the root <g> in page coordinates.')
    if "Invalid XML" in message:
        return "invalid_xml", "semantic_decision", "Repair the indicated XML line and escape literal & and <."
    if "viewBox" in message:
        return "canvas_viewbox", "layout_decision", "Match the root viewBox to the declared canvas."
    if "attribution" in message:
        return ("image_attribution", "semantic_decision",
                "Add the author and required license from images/image_sources.json to visible <text>.")
    if "image" in message.lower():
        return ("image_reference", "semantic_decision",
                "Check the image href, project images/ file and its source record.")
    if "font" in message.lower():
        return ("typography", "layout_decision",
                "Check inherited font-family and font-size against the intended text role.")
    if "native" in message.lower() or "data-pptx-replace-with" in message:
        return ("native_object", "semantic_decision",
                "Check the native marker, its payload and the visible fallback together.")
    if "Noncanonical compact authoring" in message:
        return ("canonical_authoring", "semantic_decision",
                "Review the cited declaration in the authored SVG. Explicit valid values may stay.")
    if "transform" in message:
        return ("transform", "layout_decision",
                "Check transform on the named node and its ancestors in page coordinates.")
    return ("svg_contract", "semantic_decision",
            "Correct the reported SVG declaration in the named file and rerun the same gate.")


def file_diagnostics(result: dict, root: ET.Element | None) -> list[dict]:
    """Project only surviving errors and warnings into the public schema."""
    pending = result.pop("_details", {})
    findings = []
    groups = {}
    if root is not None and (result["errors"] or result["warnings"]):
        for node in root.iter():
            owner = node.get("id") if local_name(node) == "g" else None
            for child in node:
                groups[child] = owner or groups.get(node)
        groups = {node.get("id"): parent for node, parent in groups.items() if node.get("id")}
    for severity in ("error", "warning"):
        for message in result[severity + "s"]:
            details = pending.get((severity, message))
            if details:
                fields = details.popleft()
                # A missing arrow definition can appear after an anonymous line.
                label = _LABEL_RE.match(message) if fields["rule"] == "line_end_marker" else None
            else:
                rule, kind, hint = _legacy_advice(message)
                fields = dict(rule=rule, repair_kind=kind, fix_hint=hint, metrics={},
                              element_id=None, group_id=None)
                label = _LABEL_RE.search(message)
            if label:
                fields["element_id"] = label[3]
                if label[1] == "g":
                    fields["group_id"] = label[3]
            if not fields["group_id"]:
                fields["group_id"] = groups.get(fields["element_id"])
            findings.append(dict(page=result["file"], severity=severity, message=message, **fields))
    return findings


_PROJECT_HINTS = {
    "input": "Check the target path and permissions, then retry with the current authored files.",
    "source_in_lock": "Check the §VIII Source and derivative rows, then regenerate spec_lock.md with compile-lock.",
    "source_referenced": (
        "Point SVG href to the placed derivative or give the original a placed Type in design_spec.md §VIII."
    ),
    "source_without_derivative": (
        "Place an image_treat.py derivative or set the planned child's §VIII Reference to 'Derived from <filename>'."
    ),
    "svg_image_missing_spec": (
        "Use a planned image or run image_treat.py on its approved original and reference the new file in images/."
    ),
    "planned_image_no_crop_violation": (
        "Regenerate from the no-crop original without --crop-aspect and place the result with an unclipped meet."
    ),
    "locked_image_unreferenced": "Place the image on its binding slide or verify the §VIII resource entry.",
    "locked_image_source_mismatch": "Check §VIII Acquire Via, then rerun project_manager.py compile-lock.",
    "illustration": "Reconcile design_spec.md §VIII placed rows, spec_lock.md ## images and SVG href.",
    "animation": "Align animations.json slide and target IDs with the authored SVG roster.",
    "template": "Reconcile the template roster and placeholders with its design_spec.md.",
    "communication_trace": "Match design_spec.md page IDs and declarations to the authored SVG roster.",
    "pptx_structure": "Check the reported Master/Layout and slot declarations against the selected prototype.",
    "visual_craft": "Upgrade visual variety, surface depth, and native visual carriers before publishing.",
    "deck_table_overuse": (
        "Keep full-page tables within the reported limit. Use maps for regions, diagrams for processes, "
        "and charts for quantitative comparisons."
    ),
}


def project_diagnostic(scope: str, severity: str, message: str, kind: str = "") -> dict:
    """Reuse project rule identifiers. Deck-wide findings have no single page."""
    hint = _PROJECT_HINTS.get(kind, _PROJECT_HINTS[scope])
    if scope == "pptx_structure" and "spec_lock.md" in message:
        hint = "Check design_spec.md and rerun project_manager.py compile-lock followed by validate."
    if scope == "communication_trace" and "Native-ready" in message:
        hint = "Match the design_spec.md Native-ready keys to the page's data-pptx-replace-with markers."
    repair_kind = "layout_decision" if scope == "visual_craft" else "semantic_decision"
    return dict(
        rule=kind or scope, severity=severity, page=None, element_id=None, group_id=None,
        message=message, metrics={}, repair_kind=repair_kind,
        fix_hint=hint,
    )


def repair_line(finding: dict) -> str:
    """Format a short repair line shared by file and project output."""
    return f"[{finding['rule']}|{finding['repair_kind']}] {finding['fix_hint']}"
