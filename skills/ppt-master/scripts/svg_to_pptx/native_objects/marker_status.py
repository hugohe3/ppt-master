"""Validate native replacement fallback and release-route attributes."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from project_management.project_specs import versioned_design
from project_management.spec_blocks import (
    SLIDE_HEADING_RE,
    is_reference_heading,
    markdown_headings,
    markdown_lines,
    outline_mode,
    split_spec_blocks,
)
from svg_xml import read_svg_root

from ..drawingml.utils import svg_hidden_reason
from .marker_common import _load_payload
from .marker_attributes import (
    FALLBACK_KIND_ATTR,
    IMPORT_SOURCE_ATTR,
    LEGACY_FALLBACK_KIND_ATTR,
    LEGACY_IMPORT_SOURCE_ATTR,
    LEGACY_REPLACEMENT_STATUS_ATTR,
    LEGACY_REPLACE_WITH_ATTR,
    LEGACY_ROUTE_STATUS_ATTR,
    JSON_NATIVE_AUTHORITY,
    NATIVE_AUTHORITY_ATTR,
    PSEUDO_REPLACEMENT_ATTRS,
    REPLACEMENT_STATUS_ATTR,
    REPLACE_WITH_ATTR,
    NativeMarkerAttributeError,
    native_fallback_kind,
    native_import_source,
    native_metadata_payload_matches,
    native_replacement_kind,
    native_replacement_status,
)


VISUAL_STATUSES = frozenset({"source-preview", "normalized", "placeholder"})
ROUTE_STATUSES = frozenset({"reconstruction-only"})
REPLACEMENT_KINDS = frozenset({"chart", "formula", "table"})
# Closed importer outputs from chart_to_svg, chartex_to_svg, and tbl_to_svg.
# This includes codes forwarded through their dynamic ``status`` parameters.
REPLACEMENT_STATUS_CODES = frozenset({
    "unsupported-3d-chart",
    "unsupported-chart-analysis-features",
    "unsupported-chart-axis-number-format",
    "unsupported-chart-axis-options",
    "unsupported-chart-axis-titles",
    "unsupported-chart-bar-options",
    "unsupported-chart-bubble-options",
    "unsupported-chart-cache",
    "unsupported-chart-category-format",
    "unsupported-chart-data-labels",
    "unsupported-chart-data-table",
    "unsupported-chart-doughnut-options",
    "unsupported-chart-legend-position",
    "unsupported-chart-line-style",
    "unsupported-chart-of-pie-options",
    "unsupported-chart-parse",
    "unsupported-chart-part",
    "unsupported-chart-pie-options",
    "unsupported-chart-plot",
    "unsupported-chart-point-labels",
    "unsupported-chart-radar-style",
    "unsupported-chart-reference",
    "unsupported-chart-relationship",
    "unsupported-chart-scatter-style",
    "unsupported-chart-schema",
    "unsupported-chart-series-data-labels",
    "unsupported-chart-series-order",
    "unsupported-chart-series-style",
    "unsupported-chart-type",
    "unsupported-chart-uri",
    "unsupported-chartex-cache",
    "unsupported-chartex-data-id",
    "unsupported-chartex-dimension",
    "unsupported-chartex-parse",
    "unsupported-chartex-part",
    "unsupported-chartex-schema",
    "unsupported-chartex-series",
    "unsupported-chartex-structure",
    "unsupported-chartex-type",
    "unsupported-combo-category-format",
    "unsupported-combo-category-layout",
    "unsupported-combo-chart",
    "unsupported-combo-series-order",
    "unsupported-date-axis",
    "unsupported-date-system",
    "unsupported-formatted-category-cache",
    "unsupported-merge-topology",
    "unsupported-native-transform",
    "unsupported-stock-chart",
    "unsupported-table-direct-formatting",
    "unsupported-table-geometry",
    "unsupported-table-size",
    "unsupported-table-style",
})


def native_marker_status_errors(elem: ET.Element) -> list[str]:
    """Return invalid or contradictory replacement status declarations."""
    errors: list[str] = []
    if elem.get("data-pptx-visual-spec") is not None:
        errors.append(
            "Unexpanded data-pptx-visual-spec requires "
            "`data_visual_svg.py expand <svg-file>` before processing."
        )
    for attr in sorted(PSEUDO_REPLACEMENT_ATTRS):
        if elem.get(attr) is not None:
            kind_hint = attr.rsplit("-", 1)[-1]
            errors.append(
                f"unsupported pseudo-marker attribute {attr!r}; use "
                f'{REPLACE_WITH_ATTR}="{kind_hint}" with a child '
                '<metadata type="application/json"> payload instead'
            )
    native_raw_values = {
        REPLACE_WITH_ATTR: elem.get(REPLACE_WITH_ATTR),
        LEGACY_REPLACE_WITH_ATTR: elem.get(LEGACY_REPLACE_WITH_ATTR),
    }
    fallback_status_raw_values = {
        REPLACEMENT_STATUS_ATTR: elem.get(REPLACEMENT_STATUS_ATTR),
        LEGACY_REPLACEMENT_STATUS_ATTR: elem.get(LEGACY_REPLACEMENT_STATUS_ATTR),
    }
    import_source_raw_values = {
        IMPORT_SOURCE_ATTR: elem.get(IMPORT_SOURCE_ATTR),
        LEGACY_IMPORT_SOURCE_ATTR: elem.get(LEGACY_IMPORT_SOURCE_ATTR),
    }
    visual_raw = elem.get(FALLBACK_KIND_ATTR)
    legacy_visual_raw = elem.get(LEGACY_FALLBACK_KIND_ATTR)
    route_raw = elem.get(LEGACY_ROUTE_STATUS_ATTR)
    authority_raw = elem.get(NATIVE_AUTHORITY_ATTR)
    try:
        visual = native_fallback_kind(elem)
        native = native_replacement_kind(elem)
        fallback = native_replacement_status(elem)
        native_import_source(elem)
    except NativeMarkerAttributeError as exc:
        errors.append(str(exc))
        return errors

    route = route_raw.strip() if route_raw is not None else None

    for attr, raw in (
        *native_raw_values.items(),
        *fallback_status_raw_values.items(),
        *import_source_raw_values.items(),
    ):
        if raw is not None and raw != raw.strip():
            errors.append(f"{attr} must not contain surrounding whitespace")
    canonical_kind_raw = native_raw_values[REPLACE_WITH_ATTR]
    if (
        canonical_kind_raw is not None
        and canonical_kind_raw == canonical_kind_raw.strip()
        and canonical_kind_raw != canonical_kind_raw.lower()
    ):
        errors.append(
            f"{REPLACE_WITH_ATTR} must use lowercase chart, formula, or table"
        )
    if visual_raw is not None and visual_raw != visual_raw.strip():
        errors.append(f"{FALLBACK_KIND_ATTR} must not contain surrounding whitespace")
    if legacy_visual_raw is not None and legacy_visual_raw != legacy_visual_raw.strip():
        errors.append(
            f"{LEGACY_FALLBACK_KIND_ATTR} must not contain surrounding whitespace"
        )
    if route_raw is not None and route_raw != route:
        errors.append(f"{LEGACY_ROUTE_STATUS_ATTR} must not contain surrounding whitespace")
    if authority_raw is not None:
        if authority_raw != authority_raw.strip():
            errors.append(
                f"{NATIVE_AUTHORITY_ATTR} must not contain surrounding whitespace"
            )
        elif authority_raw != JSON_NATIVE_AUTHORITY:
            errors.append(
                f"{NATIVE_AUTHORITY_ATTR} must equal {JSON_NATIVE_AUTHORITY!r}"
            )
    if visual is not None and visual not in VISUAL_STATUSES:
        errors.append(f"unsupported {FALLBACK_KIND_ATTR} value: {visual!r}")
    if route is not None and route not in ROUTE_STATUSES:
        errors.append(f"unsupported {LEGACY_ROUTE_STATUS_ATTR} value: {route!r}")
    if any(raw is not None for raw in native_raw_values.values()):
        if native not in REPLACEMENT_KINDS:
            errors.append(f"unsupported {REPLACE_WITH_ATTR} value: {native!r}")
    if any(raw is not None for raw in fallback_status_raw_values.values()):
        if not fallback:
            errors.append(f"{REPLACEMENT_STATUS_ATTR} must not be empty")
        elif fallback not in REPLACEMENT_STATUS_CODES:
            errors.append(
                f"unsupported {REPLACEMENT_STATUS_ATTR} value: {fallback!r}"
            )
    if any(raw is not None for raw in import_source_raw_values.values()):
        source = native_import_source(elem)
        if source != "pptx":
            errors.append(f"unsupported {IMPORT_SOURCE_ATTR} value: {source!r}")
    if (
        visual_raw is None
        and legacy_visual_raw is not None
        and visual == "placeholder"
        and route != "reconstruction-only"
    ):
        errors.append(
            f"{LEGACY_FALLBACK_KIND_ATTR}='placeholder' requires "
            f"{LEGACY_ROUTE_STATUS_ATTR}='reconstruction-only'"
        )
    if route == "reconstruction-only" and visual != "placeholder":
        errors.append(
            f"{LEGACY_ROUTE_STATUS_ATTR}='reconstruction-only' requires "
            f"{FALLBACK_KIND_ATTR}='placeholder'"
        )
    if native and fallback:
        errors.append(
            f"data-pptx-replace-with and {REPLACEMENT_STATUS_ATTR} are mutually exclusive"
        )
    if authority_raw is not None and native not in {"chart", "table"}:
        errors.append(
            f"{NATIVE_AUTHORITY_ATTR} is allowed only on "
            f"data-pptx-replace-with chart/table markers"
        )
    return errors


def native_marker_release_block_reason(elem: ET.Element) -> str | None:
    """Return invalid status metadata that must block an export.

    A valid ``reconstruction-only`` declaration is diagnostic rather than a
    release block: default export keeps its visible placeholder, while an
    active replacement marker may still reconstruct a native Chart/Table.
    """
    errors = native_marker_status_errors(elem)
    if errors:
        return f"invalid-status: {errors[0]}"
    return None


_NATIVE_READY_LABEL = r"(?:\*\*|__)?Native-ready(?:\*\*|__)?\s*[:：]"
_NATIVE_READY_LINE_RE = re.compile(
    rf"^\s*(?P<bullet>[-*+]\s+)?{_NATIVE_READY_LABEL}\s*(?P<rhs>.*?)\s*$",
    re.IGNORECASE,
)
_EMBEDDED_NATIVE_READY_RE = re.compile(rf"^\s*[-*+]\s+.+?(?<!\w){_NATIVE_READY_LABEL}", re.IGNORECASE)
_VISUALIZATION_LINE_RE = re.compile(
    r"^(?P<indent>\s*)(?:[-*+]\s+)?(?:\*\*|__)?Visualization(?: \(binding\))?"
    r"(?:\*\*|__)?\s*[:：]\s*(?P<value>.+?)\s*$",
    re.IGNORECASE,
)
_DATA_VISUALIZATION_RE = re.compile(r"\b(?:(?:chart|table)/[\w-]+|no-template-match)\b", re.IGNORECASE)
_EMPTY_VISUALIZATION_VALUES = frozenset({
    "",
    "-",
    "—",
    "–",
    "none",
    "n/a",
    "na",
    "not applicable",
    "无",
    "暂无",
    "不适用",
})
_OUTLINE_SECTION_RE = re.compile(
    r"^##[ \t]+IX\.[ \t]+Content Outline\b.*$",
    re.IGNORECASE | re.MULTILINE,
)
_OUTLINE_SLIDE_RE = re.compile(
    r"^#{3,6}[ \t]+Slide[ \t]+([0-9]+)\b.*$",
    re.IGNORECASE | re.MULTILINE,
)
_NON_RENDERED_CONTAINERS = frozenset({
    "clipPath",
    "defs",
    "desc",
    "filter",
    "linearGradient",
    "marker",
    "mask",
    "metadata",
    "pattern",
    "radialGradient",
    "style",
    "symbol",
    "title",
})
_TRAVERSABLE_CONTAINERS = frozenset({"a", "g", "svg", "switch"})


def _parse_native_ready_rhs(
    rhs: str,
    entry: dict[str, Any],
    invalid: list[str],
) -> None:
    """Collect page-local keys and flag entries accepted only by the legacy reader."""
    for raw_token in re.split(r"[;；,，]", rhs):
        token = raw_token.strip().strip("`*_").strip().rstrip(".")
        if not token:
            invalid.append("<empty>")
            continue
        if "=" in token:
            key_raw, val_raw = token.split("=", 1)
            key = key_raw.strip().strip("`*_").strip()
            val = val_raw.strip().strip("`*_").strip().lower()
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key) or val not in {"yes", "no"}:
                invalid.append(token)
            val_head = val.split()[0].rstrip(".,;)") if val else ""
            if key and val_head in {"yes", "no"}:
                keys = entry[f"{val_head}_keys"]
                if key not in keys:
                    keys.append(key)
        else:
            invalid.append(token)
            head = token.split()[0].rstrip(".,;)").lower()
            if head in {"yes", "no"}:
                entry["bare"] = head


def _outline_slides(spec_text: str) -> Iterator[tuple[int, list[str]]]:
    """Yield numbered Slide blocks within a planned (non-Reference) §IX only."""
    if outline_mode(spec_text) == "unrestricted":
        return
    planned = False
    # Versioned plans must assign fields to the same slides as compile-lock.
    slide_heading = SLIDE_HEADING_RE if versioned_design(spec_text) else _OUTLINE_SLIDE_RE
    for block in split_spec_blocks(spec_text, slide_heading_re=slide_heading).blocks:
        if block.kind == "outline":
            planned = bool(_OUTLINE_SECTION_RE.fullmatch(block.title.strip())) and not is_reference_heading(block.title)
        elif block.kind == "slide" and planned:
            slide_num = int(block.key.split(":")[1].partition("~")[0])
            yield slide_num, [line for _, line in markdown_lines(spec_text[block.start:block.end])][1:]


def parse_design_spec_native_ready_by_slide(
    spec_text: str,
    *,
    preflight_errors: list[str] | None = None,
) -> dict[int, dict[str, Any]]:
    """Extract §IX declarations, optionally reporting violations of the planning contract.

    Preserve legacy bare yes/no and permissive extraction for checker and export callers.
    """
    declarations: dict[int, dict[str, Any]] = {}
    for slide_num, block_lines in _outline_slides(spec_text):
        where = f"design_spec.md Slide {slide_num:02d}"
        visual_indent = None
        native_indent = None
        embedded = False
        invalid: list[str] = []
        entry = declarations.setdefault(
            slide_num,
            {"yes_keys": [], "no_keys": [], "bare": None},
        )
        pos = 0
        while pos < len(block_lines):
            line = block_lines[pos]
            match = _NATIVE_READY_LINE_RE.match(line)
            if match is None:
                if preflight_errors is not None:
                    visual = _VISUALIZATION_LINE_RE.match(line)
                    if visual and _DATA_VISUALIZATION_RE.search(visual["value"]):
                        visual_indent = visual.end("indent")
                    if _EMBEDDED_NATIVE_READY_RE.match(line):
                        embedded = True
                pos += 1
                continue
            native_indent = match.start("bullet")
            rhs_parts = [match.group("rhs").strip()]
            pos += 1
            while pos < len(block_lines):
                cont = block_lines[pos]
                if not cont.strip() or not cont.startswith((" ", "\t")):
                    break
                if re.match(r"^\s*[-*+]\s+", cont):
                    break
                rhs_parts.append(cont.strip())
                pos += 1
            _parse_native_ready_rhs(" ".join(rhs_parts), entry, invalid)
        if preflight_errors is not None:
            if embedded:
                preflight_errors.append(
                    f"{where} embeds Native-ready in another bullet. "
                    "Move it to a separate sibling bullet: - **Native-ready**: <object-key>=yes|no"
                )
            elif visual_indent is not None and native_indent != visual_indent:
                preflight_errors.append(
                    f"{where} declares Visualization without a sibling - **Native-ready**: <object-key>=yes|no"
                )
            elif native_indent == -1:
                preflight_errors.append(f"{where} needs a separate - **Native-ready**: sibling bullet.")
            if invalid:
                preflight_errors.append(
                    f"{where} has malformed Native-ready entries ({', '.join(invalid)}). "
                    "Use <object-key>=yes|no with kebab-case keys separated by semicolons."
                )
    return {
        slide_num: decl
        for slide_num, decl in declarations.items()
        if decl["yes_keys"] or decl["no_keys"] or decl["bare"] is not None
    }


def parse_design_spec_native_ready(spec_text: str) -> tuple[list[str], bool]:
    """Extract §IX declared ``Native-ready`` ``<key>=yes`` keys and bare ``yes`` flag."""
    by_slide = parse_design_spec_native_ready_by_slide(spec_text)
    yes_keys: list[str] = []
    seen: set[str] = set()
    has_bare_yes = False
    for slide_num in sorted(by_slide):
        decl = by_slide[slide_num]
        for key in decl["yes_keys"]:
            if key not in seen:
                seen.add(key)
                yes_keys.append(key)
        if decl["bare"] == "yes":
            has_bare_yes = True
    return yes_keys, has_bare_yes


def _slide_number_from_svg_path(svg_path: Path) -> int | None:
    match = re.match(r"^(\d+)(?:[^0-9]|$)", svg_path.stem)
    if match:
        return int(match.group(1))
    match = re.match(r"^slide[_-]?0*([1-9][0-9]*)(?:[^0-9]|$)", svg_path.stem, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None


def _empty_clip_path_ids(root: ET.Element) -> set[str]:
    empty: set[str] = set()
    for elem in root.iter():
        if elem.tag.rsplit("}", 1)[-1] != "clipPath":
            continue
        clip_id = (elem.get("id") or "").strip()
        if not clip_id:
            continue
        has_shape = any(
            child.tag.rsplit("}", 1)[-1] not in _NON_RENDERED_CONTAINERS
            for child in elem
        )
        if not has_shape:
            empty.add(clip_id)
    return empty


def _elem_has_empty_clip(elem: ET.Element, empty_clips: set[str]) -> bool:
    if not empty_clips:
        return False
    clip_ref = (elem.get("clip-path") or "").strip()
    if not clip_ref:
        style = elem.get("style") or ""
        for decl in style.split(";"):
            if ":" not in decl:
                continue
            prop, val = decl.split(":", 1)
            if prop.strip().lower() == "clip-path":
                clip_ref = val.strip()
                break
    match = re.search(r"url\(\s*['\"]?#([^)'\"]+)['\"]?\s*\)", clip_ref)
    return bool(match and match.group(1) in empty_clips)


def visible_active_native_markers(root: ET.Element) -> list[dict[str, str]]:
    """Collect visible, converter-reachable active chart/table replacement markers."""
    parent_by_id = {id(child): parent for parent in root.iter() for child in parent}
    empty_clips = _empty_clip_path_ids(root)
    markers: list[dict[str, str]] = []

    def walk(elem: ET.Element) -> None:
        tag = elem.tag.rsplit("}", 1)[-1]
        if tag in _NON_RENDERED_CONTAINERS:
            return
        if elem.get("data-pptx-part") == "geometry-detail":
            return
        if _elem_has_empty_clip(elem, empty_clips):
            return
        hidden_reason = svg_hidden_reason(
            elem,
            parent_by_id,
            preserve_native_carriers=True,
        )
        if hidden_reason == "display:none":
            return
        if tag == "g" and hidden_reason is None:
            try:
                kind = native_replacement_kind(elem)
            except NativeMarkerAttributeError:
                kind = None
            if kind in {"chart", "table"}:
                elem_id = (elem.get("id") or "").strip()
                meta_name = ""
                for child in elem:
                    if child.tag.rsplit("}", 1)[-1] != "metadata":
                        continue
                    try:
                        matches = native_metadata_payload_matches(child, kind)
                    except NativeMarkerAttributeError:
                        continue
                    if not matches:
                        continue
                    raw_text = (child.text or "").strip()
                    if not raw_text:
                        continue
                    try:
                        payload = json.loads(raw_text)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(payload, dict):
                        name = payload.get("name")
                        if isinstance(name, str) and name.strip():
                            meta_name = name.strip()
                            break
                markers.append({
                    "kind": kind,
                    "id": elem_id,
                    "name": meta_name,
                })
                return
        if tag in _TRAVERSABLE_CONTAINERS:
            for child in elem:
                walk(child)

    walk(root)
    return markers


def collect_active_native_markers(
    svg_files: list[Path],
) -> tuple[int, set[str]]:
    """Count visible, convertible active chart/table replacement markers and their keys."""
    active_count = 0
    identifiers: set[str] = set()
    for svg_path in svg_files:
        try:
            root = read_svg_root(svg_path)
        except (OSError, ET.ParseError):
            continue
        for marker in visible_active_native_markers(root):
            active_count += 1
            if marker["id"]:
                identifiers.add(marker["id"])
            if marker["name"]:
                identifiers.add(marker["name"])
    return active_count, identifiers


def _unplanned_marker_errors(root: ET.Element, filename: str) -> Iterator[str]:
    """Validate every runtime chart/table when there is no planned key map."""
    # The converter imports marker_status before defining its projection check.
    from . import native_object_projection_warnings

    seen: set[str] = set()
    for elem in root.iter():
        if elem.tag.rsplit("}", 1)[-1] == "metadata":
            continue
        elem_id = (elem.get("id") or "").strip()
        where = f"{filename} marker {elem_id or '<unnamed>'}"
        try:
            kind = native_replacement_kind(elem)
            if kind not in {"chart", "table"}:
                continue
            name = _load_payload(elem, kind).get("name")
            if not elem_id or elem_id != name:
                yield f"{where} identity disagrees (id={elem_id!r}, metadata.name={name!r})"
            if elem_id in seen:
                yield f"{where} repeats a marker identity on this slide"
            seen.add(elem_id)
            for finding in native_object_projection_warnings(elem, document_root=root):
                yield f"{where} projection: {finding}"
        except (RuntimeError, ValueError) as exc:
            yield f"{where}: {exc}"


def reconcile_design_spec_native_ready(
    spec_text: str,
    svg_files: list[Path],
    *,
    require_declared_slides: bool = True,
) -> list[str]:
    """Reconcile all active SVG markers against the per-slide §IX declarations."""
    unrestricted = outline_mode(spec_text) == "unrestricted"
    if not unrestricted and not any(
        level == 2 and _OUTLINE_SECTION_RE.fullmatch(line.strip())
        for _, level, line in markdown_headings(spec_text)
    ):
        return []
    by_slide = parse_design_spec_native_ready_by_slide(spec_text)
    errors: list[str] = []
    files_by_slide: dict[int, list[str]] = {}
    markers_by_slide: dict[int, list[dict[str, str]]] = {}
    for svg_path in svg_files:
        slide_num = _slide_number_from_svg_path(svg_path)
        try:
            root = read_svg_root(svg_path)
        except (OSError, ET.ParseError) as exc:
            errors.append(f"Cannot reconcile Native-ready markers in {svg_path.name}: {exc}")
            continue
        if unrestricted:
            errors.extend(_unplanned_marker_errors(root, svg_path.name))
            continue
        markers = visible_active_native_markers(root)
        if slide_num is None or slide_num not in by_slide:
            for marker in markers:
                elem_id, name = marker["id"], marker["name"]
                if not elem_id or elem_id != name:
                    where = (
                        f"Slide {slide_num:02d} ({svg_path.name})"
                        if slide_num is not None else svg_path.name
                    )
                    errors.append(
                        f"design_spec.md {where} marker identity disagrees "
                        f"(id={elem_id!r}, metadata.name={name!r}). Both must be present and equal"
                    )
            continue
        # Multiple input files can share a slide number. Each declaration
        # must have exactly one counterpart across the entire slide.
        files_by_slide.setdefault(slide_num, []).append(svg_path.name)
        markers_by_slide.setdefault(slide_num, []).extend(markers)

    if unrestricted:
        return errors

    for slide_num, decl in sorted(by_slide.items()):
        yes_keys: list[str] = decl["yes_keys"]
        no_keys: list[str] = decl["no_keys"]
        bare: str | None = decl["bare"]
        where = f"design_spec.md Slide {slide_num:02d}"
        overlap = [key for key in yes_keys if key in no_keys]
        if overlap:
            errors.append(
                f"{where} declares conflicting Native-ready=yes and =no for: {', '.join(overlap)}"
            )

        if slide_num not in files_by_slide:
            if require_declared_slides and (yes_keys or bare == "yes"):
                declared = ", ".join(yes_keys) if yes_keys else "yes"
                errors.append(
                    f"{where} declares Native-ready=yes ({declared}), but no matching SVG slide was found"
                )
            continue

        where += f" ({', '.join(files_by_slide[slide_num])})"
        markers = markers_by_slide[slide_num]
        bare_yes = bare == "yes" and not yes_keys
        if bare_yes and len(markers) != 1:
            errors.append(
                f"{where} declares legacy bare Native-ready: yes, which requires "
                f"exactly 1 active marker (found {len(markers)})"
            )

        # Only an exact id/name pair can satisfy a key. Executor may also add
        # well-formed native chart/table markers that do not violate an explicit
        # <key>=no opt-out (or legacy bare Native-ready: yes cardinality).
        counts = dict.fromkeys(yes_keys, 0)
        for marker in markers:
            elem_id, name = marker["id"], marker["name"]
            forbidden = [key for key in no_keys if key in (elem_id, name)]
            for key in forbidden:
                errors.append(
                    f"{where} declares Native-ready {key}=no, but found an active "
                    f'data-pptx-replace-with="chart|table" marker matching {key!r}'
                )
            if not elem_id or elem_id != name:
                errors.append(
                    f"{where} marker identity disagrees (id={elem_id!r}, metadata.name={name!r}). "
                    "Both must be present and equal"
                )
            elif elem_id in counts:
                counts[elem_id] += 1

        missing = [key for key, count in counts.items() if not count]
        if missing:
            errors.append(
                f"{where} declares Native-ready=yes object(s) with no matching active "
                f'data-pptx-replace-with="chart|table" marker: {", ".join(missing)}'
            )
        for key, count in counts.items():
            if count > 1:
                errors.append(
                    f"{where} declares Native-ready {key}=yes, but {count} "
                    f"active markers match {key!r} (expected exactly 1)"
                )
    return errors


def design_spec_missing_native_ready_warnings(spec_text: str) -> list[str]:
    """Warn when a §IX slide declares a Visualization without a Native-ready map."""
    by_slide = parse_design_spec_native_ready_by_slide(spec_text)
    warnings: list[str] = []
    for slide_num, block_lines in _outline_slides(spec_text):
        if slide_num in by_slide:
            continue
        for line in block_lines:
            match = _VISUALIZATION_LINE_RE.match(line)
            if match is None:
                continue
            value = match["value"].strip().strip("`*_").strip().rstrip(".").lower()
            if value not in _EMPTY_VISUALIZATION_VALUES:
                warnings.append(
                    f"design_spec.md Slide {slide_num:02d} declares Visualization "
                    f"({match['value'].strip()}) without a Native-ready declaration; "
                    "add Native-ready: <object-key>=yes|no explicitly so planned "
                    "charts/tables do not silently downgrade to plain shapes"
                )
                break
    return warnings
