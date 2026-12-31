#!/usr/bin/env python3
"""
PPT Master - Beautify Inventory Builder

Mechanically merge a source deck's extracts into one per-slide ledger for the
beautify-pptx profile: text blocks + tables + charts + SmartArt structure (from a
`<stem>.slide_library.json` produced by `pptx_intake.py`) joined with the images
bound to each slide (from a `ppt_to_md.py` image_manifest.json). The deterministic
join only — `ignored` and `needs_confirmation` are emitted empty for the agent
to fill with judgment (hidden shapes, combo charts, overcrowded pages, ...).

Usage:
    python3 scripts/beautify_inventory.py <slide_library.json> [--images <image_manifest.json>] [-o inventory.json]
    python3 scripts/beautify_inventory.py <inventory.json> --summary
    python3 scripts/beautify_inventory.py <inventory.json> --page N [--with-geometry]
    python3 scripts/beautify_inventory.py <inventory.json> --verify <exported.pptx>

Examples:
    python3 scripts/beautify_inventory.py projects/x/analysis/<stem>.slide_library.json \
        --images projects/x/images/image_manifest.json -o projects/x/analysis/beautify_inventory.json
    python3 scripts/beautify_inventory.py projects/x/analysis/beautify_inventory.json --summary
    python3 scripts/beautify_inventory.py projects/x/analysis/beautify_inventory.json --page 7

Dependencies:
    None (standard library only).

See workflows/profiles/beautify-pptx.md Step 4 for how the inventory is consumed.
"""

from __future__ import annotations

import argparse
import heapq
import json
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Optional

from console_encoding import configure_utf8_stdio

configure_utf8_stdio()


_GEOMETRY_KEYS = {
    "geometry",
    "display_ratio",
    "display_left_emu",
    "display_top_emu",
    "display_width_emu",
    "display_height_emu",
}


def _images_by_slide(manifest: list) -> dict[int, list[dict]]:
    """Map slide_index -> [image entries on that slide], from ppt_to_md occurrences."""
    by_slide: dict[int, list[dict]] = {}
    for entry in manifest:
        filename = entry.get("filename")
        for occ in entry.get("occurrences", []):
            idx = occ.get("slide_index")
            if idx is None:
                continue
            by_slide.setdefault(idx, []).append({
                "filename": filename,
                "shape_name": occ.get("shape_name"),
                "pixel_width": entry.get("pixel_width"),
                "pixel_height": entry.get("pixel_height"),
                "display_ratio": occ.get("display_ratio"),
                "display_left_emu": occ.get("display_left_emu"),
                "display_top_emu": occ.get("display_top_emu"),
                "display_width_emu": occ.get("display_width_emu"),
                "display_height_emu": occ.get("display_height_emu"),
                "usage_count": entry.get("usage_count"),
            })
    return by_slide


def _table_cells(table: dict) -> list[list[str]]:
    """Row-major 2D grid of cell text from a slide_library table."""
    grid = []
    for row in table.get("rows", []):
        grid.append([c.get("text", "") for c in row.get("cells", [])])
    return grid


def build_inventory(slide_library: dict, images_by_slide: dict[int, list[dict]]) -> dict:
    """Join slide_library slides with per-slide images into one ledger."""
    slides_out = []
    for slide in slide_library.get("slides", []):
        idx = slide.get("slide_index")
        text_blocks = [
            {
                "slot_id": s.get("slot_id"),
                "role": s.get("role"),
                "text": s.get("text", ""),
                "paragraph_count": s.get("paragraph_count"),
                "geometry": s.get("geometry"),
            }
            for s in slide.get("slots", [])
        ]
        tables = [
            {
                "table_id": t.get("table_id"),
                "row_count": t.get("row_count"),
                "column_count": t.get("column_count"),
                "cells": _table_cells(t),  # 2D text grid — convenient for diff
                "rows": t.get("rows", []),  # raw row/col cells — preserves merged / multi-header fidelity
            }
            for t in slide.get("tables", [])
        ]
        charts = [
            {
                "chart_id": c.get("chart_id"),
                "chart_type": c.get("chart_type"),
                "title": c.get("title", ""),
                "axis_titles": c.get("axis_titles", []),
                "category_count": c.get("category_count"),
                "series_count": c.get("series_count"),
                "categories": c.get("categories", []),  # frozen data
                "series": c.get("series", []),           # frozen data (name + values)
            }
            for c in slide.get("charts", [])
        ]
        diagrams = [
            {
                "diagram_id": diagram.get("diagram_id"),
                "shape_name": diagram.get("shape_name"),
                "geometry": diagram.get("geometry"),
                "layout": diagram.get("layout", {}),
                "root_ids": diagram.get("root_ids", []),
                "nodes": diagram.get("nodes", []),
                "connections": diagram.get("connections", []),
                "status": diagram.get("status"),
                "warnings": diagram.get("warnings", []),
            }
            for diagram in slide.get("diagrams", [])
        ]
        slides_out.append({
            "slide_index": idx,
            "page_type": slide.get("page_type"),
            "text_blocks": text_blocks,
            "tables": tables,
            "charts": charts,
            "diagrams": diagrams,
            "images": images_by_slide.get(idx, []),
            "ignored": [],            # agent fills: hidden shapes, master-only text, image crop/rotation
            "needs_confirmation": [],  # agent fills: combo/dual-axis charts, merged-cell tables, overcrowded pages
        })

    return {
        "schema": "beautify_inventory.v1",
        "source": slide_library.get("source_pptx"),
        "slide_count": slide_library.get("slide_count", len(slides_out)),
        "canvas_px": slide_library.get("canvas_px"),
        "slides": slides_out,
    }


def _view_payload(inventory: dict, view: str, slides: list[dict]) -> dict:
    """Wrap projected slides with the canonical deck-level facts."""
    return {
        "schema": "beautify_inventory.view.v1",
        "inventory_schema": inventory.get("schema", "beautify_inventory.v1"),
        "view": view,
        "source": inventory.get("source"),
        "slide_count": inventory.get("slide_count", len(inventory.get("slides", []))),
        "canvas_px": inventory.get("canvas_px"),
        "slides": slides,
    }


def _summary_view(inventory: dict) -> dict:
    """Project the whole roster into compact per-slide counts and review flags."""
    slides = []
    for slide in inventory.get("slides", []):
        slides.append({
            "slide_index": slide.get("slide_index"),
            "page_type": slide.get("page_type"),
            "text_block_count": len(slide.get("text_blocks", [])),
            # Blocks include empty and decorative frames; the non-space
            # character count is the density signal.
            "text_char_count": sum(
                len("".join(str(block.get("text") or "").split()))
                for block in slide.get("text_blocks", [])
            ),
            "table_count": len(slide.get("tables", [])),
            "chart_count": len(slide.get("charts", [])),
            "diagram_count": len(slide.get("diagrams", [])),
            "image_count": len(slide.get("images", [])),
            "ignored": slide.get("ignored", []),
            "needs_confirmation": slide.get("needs_confirmation", []),
        })
    return _view_payload(inventory, "summary", slides)


def _without_geometry(value: Any) -> Any:
    """Remove explicit source-layout geometry while preserving content and data."""
    if isinstance(value, dict):
        return {
            key: _without_geometry(item)
            for key, item in value.items()
            if key not in _GEOMETRY_KEYS
        }
    if isinstance(value, list):
        return [_without_geometry(item) for item in value]
    return value


def _page_view(inventory: dict, slide_index: int, with_geometry: bool) -> Optional[dict]:
    """Project one slide by its canonical slide_index."""
    for slide in inventory.get("slides", []):
        if slide.get("slide_index") != slide_index:
            continue
        projected = slide if with_geometry else _without_geometry(slide)
        return _view_payload(inventory, "page", [projected])
    return None


def _positive_int(value: str) -> int:
    """Parse a positive slide index for argparse."""
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("page must be a positive integer")
    return parsed


_WHITESPACE_RE = re.compile(r"\s+")


def _compact(text: str) -> str:
    """Whitespace-free form for containment checks: layout may rewrap, never reword."""
    return _WHITESPACE_RE.sub("", text or "")


def _shape_paragraphs(slide: dict, skip_slots: set[str] | None = None) -> list[str]:
    """Return ordinary slide text, excluding the duplicate native table frame slots."""
    # Intake also emits a whole-frame text slot for each native table.
    # The cells below already own those occurrences, including in older inventories.
    skip = {t["table_id"].replace("_tbl", "_sh") for t in slide.get("tables", []) if t.get("table_id")}
    skip.update(skip_slots or ())
    return [
        line for block in slide.get("text_blocks", []) if block.get("slot_id") not in skip
        for line in (block.get("text") or "").split("\n") if line.strip()
    ]


def _chart_labels(chart: dict) -> list[str]:
    """Collect visible chart labels, counting a shared category axis only once."""
    labels = [chart["title"]] if chart.get("title") else []
    labels.extend(chart.get("axis_titles", []))
    shared = [str(c) for c in chart.get("categories", []) if c is not None and str(c).strip()]
    labels.extend(shared)
    counts = Counter(shared)
    for series in chart.get("series", []):
        if "categories" in series:
            own = Counter(str(c) for c in series["categories"] if c is not None and str(c).strip())
            labels.extend((own - counts).elements())
            counts |= own
        if series.get("name"):
            labels.append(str(series["name"]))
    return labels


def _frozen_strings(slide: dict, skip_slots: set[str] | None = None) -> list[str]:
    """Every source string a slide must still carry: paragraphs, table cells, chart labels, SmartArt nodes."""
    strings = _shape_paragraphs(slide, skip_slots)
    for table in slide.get("tables", []):
        for row in table.get("cells", []):
            strings.extend(cell for cell in row if cell and cell.strip())
    for chart in slide.get("charts", []):
        strings.extend(_chart_labels(chart))
    for diagram in slide.get("diagrams", []):
        strings.extend(node.get("text") for node in diagram.get("nodes", []) if node.get("text"))
    return strings


def _shape_evidence(objects: list[tuple[str, list[str]]], slide: dict) -> tuple[list[str], int]:
    """Place each redrawn object's visible labels on distinct shape-text occurrences."""
    if not objects:
        return [], 0
    parts = [_compact(text) for text in _shape_paragraphs(slide)]
    claimed: list[str] = []
    errors = []
    evidenced = 0
    for label, texts in objects:
        if not texts:
            errors.append(f"{label}: no visible labels to identify the shape drawing")
            continue
        missing = _missing_strings(claimed + texts, parts)
        if missing is None:
            errors.append(f"{label}: ambiguous shape text placement")
        elif missing:
            errors.append(f"{label}: missing shape text {missing[0]!r}")
        else:
            claimed.extend(texts)
            evidenced += 1
    return errors, evidenced


def _verify_tables(source: dict, exported: dict) -> tuple[list[str], int]:
    """Pair native grids independent of draw order; use shape text for redrawn tables."""
    before = source.get("tables", [])
    after = exported.get("tables", [])

    def shape_evidence(tables: list[dict], slide: dict) -> tuple[list[str], int]:
        return _shape_evidence([
            (f"table {table.get('table_id') or '(unnamed)'}",
             [cell for row in table["cells"] for cell in row if _compact(cell)])
            for table in tables
        ], slide)

    if not before:
        # A shape-only source can also be promoted to a native table.
        return shape_evidence(after, source)

    def grid(table: dict) -> tuple:
        return tuple(tuple(_compact(cell) for cell in row) for row in table["cells"])

    remaining = {i: grid(table) for i, table in enumerate(before)}
    changed = []
    for table in after:
        actual = grid(table)
        match = next((i for i, expected in remaining.items() if expected == actual), None)
        if match is None:
            changed.append(actual)
        else:
            del remaining[match]

    errors = []
    if len(after) > len(before):
        errors.append(f"native table count: expected at most {len(before)}, got {len(after)}")
    for actual in changed:
        if not remaining:
            break
        actual_cells = Counter(cell for row in actual for cell in row if cell)

        def similarity(i: int) -> tuple:
            expected = remaining[i]
            expected_cells = Counter(cell for row in expected for cell in row if cell)
            return (
                expected[:1] == actual[:1],
                tuple(map(len, expected)) == tuple(map(len, actual)),
                sum((expected_cells & actual_cells).values()),
                sum(a == b for old, new in zip(expected, actual) for a, b in zip(old, new)),
            )

        index = max(remaining, key=similarity)
        expected = remaining.pop(index)
        label = f"table {before[index].get('table_id') or index + 1}"
        if len(expected) != len(actual):
            errors.append(f"{label} row count: expected {len(expected)}, got {len(actual)}")
        for r, (old, new) in enumerate(zip(expected, actual), 1):
            if len(old) != len(new):
                errors.append(f"{label} row {r} column count: expected {len(old)}, got {len(new)}")
            for c, (a, b) in enumerate(zip(old, new), 1):
                if a != b:
                    errors.append(f"{label} row {r}, column {c}: expected {a!r}, got {b!r}")

    shape_errors, evidenced = shape_evidence([before[i] for i in remaining], exported)
    return errors + shape_errors, evidenced


_CHART_NUMBER_RE = re.compile(
    r"(?P<accounting>\()?[-+−]?\s*[$£€¥￥]?\s*(?:\d{1,3}(?:[,\u00a0\u202f ]\d{3})+|\d+)"
    r"(?:[.,]\d+)?(?:[eE][+\-]?\d+)?\s*[%％‰]?(?(accounting)\))"
)
_PAGE_CHROME_RE = re.compile(r"footer|(?:page|slide)[ _-]?(?:num|no\b)|sldnum|页码|页脚", re.I)


def _export_slide_root(pptx_path: Path, slide_index: int):
    import zipfile

    from pptx_ooxml.ooxml import _parse_slide_refs, _read_xml

    with zipfile.ZipFile(pptx_path) as archive:
        ref = next(ref for ref in _parse_slide_refs(archive) if ref.index == slide_index)
        return _read_xml(archive, ref.part_name)


def _round_chart_companions(pptx_path: Path, page: dict, root, texts: dict[str, str]) -> set[str]:
    """Match editable pie legend and center notes to their own chart cache, once per label."""
    import zipfile

    from pptx_ooxml.ooxml import (
        NS,
        _normalize_part,
        _parse_slide_refs,
        _read_xml,
        _slide_relationships,
    )

    charts = {c["chart_id"]: c for c in page["charts"] if c["chart_type"] in {"pieChart", "doughnutChart"}}
    if not charts:
        return set()
    prefix = f"s{page['slide_index']:02d}_"
    matched = set()
    with zipfile.ZipFile(pptx_path) as archive:
        ref = next(r for r in _parse_slide_refs(archive) if r.index == page["slide_index"])
        rels = _slide_relationships(archive, ref.rels_name)
        for group in root.findall(".//p:grpSp", NS):
            frames = group.findall("p:graphicFrame", NS)
            if len(frames) != 1:
                continue
            props = frames[0].find("p:nvGraphicFramePr/p:cNvPr", NS)
            node = frames[0].find(".//c:chart", NS)
            if props is None or node is None:
                continue
            chart = charts.get(prefix + "ch" + props.get("id", ""))
            rel = rels.get(node.get(f"{{{NS['r']}}}id"))
            if not chart or not rel:
                continue
            part = _read_xml(archive, _normalize_part(rel["target"], ref.part_name))
            if part.find("c:chart/c:legend", NS) is not None:
                continue
            # The renderer substitutes positioned notes for the native legend.
            # Cache labels still own the data. Never exempt arbitrary siblings.
            labels = Counter(_compact(str(c)) for c in chart["categories"] if c is not None)
            labels.update(_compact(s.get("name")) for s in chart["series"] if s.get("name"))
            for shape in group.findall("p:sp/p:nvSpPr/p:cNvPr", NS):
                shape_id = shape.get("id", "")
                slot = prefix + "sh" + shape_id
                word = _compact(texts.get(slot, ""))
                if shape.get("name") == f"Chart Note {shape_id}" and word and labels[word]:
                    matched.add(slot)
                    labels[word] -= 1
    return matched


def _shape_chart_label_slots(
    pptx_path: Path, page: dict, charts: list[dict],
) -> set[str]:
    """Find numeric rendering labels and cache-backed round-chart companions."""
    from pptx_ooxml.ooxml import NS

    slide_index = page["slide_index"]
    slots = page["text_blocks"]
    texts = {slot["slot_id"]: slot.get("text", "").strip() for slot in slots if slot.get("slot_id")}
    numbers = {key for key, text in texts.items() if _CHART_NUMBER_RE.fullmatch(text)}
    if not numbers and not page["charts"]:
        return set()

    # The analyzer flattens group ancestry. Join its visible slots to shape IDs
    # to recover chart-local labels without exempting every number on the page.
    root = _export_slide_root(pptx_path, slide_index)
    anchors = [
        {_compact(text) for text in _chart_labels(chart) if text.strip()}
        for chart in charts
    ]
    prefix = f"s{slide_index:02d}_sh"
    native_frames = {c["chart_id"] for c in page["charts"]}
    eligible = _round_chart_companions(pptx_path, page, root, texts)
    protected: set[str] = set()
    grouped = set()
    for shape in root.findall(".//p:sp", NS):
        props = shape.find("p:nvSpPr/p:cNvPr", NS)
        if props is None:
            continue
        placeholder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
        if (
            _PAGE_CHROME_RE.search(props.get("name", ""))
            or (placeholder is not None and placeholder.get("type") in {"ftr", "sldNum", "dt"})
            or shape.find(".//a:fld[@type='slidenum']", NS) is not None
        ):
            protected.add(prefix + props.get("id", ""))
    for group in root.findall(".//p:grpSp", NS):
        members = {
            prefix + props.get("id", "") for props in group.findall(".//p:sp/p:nvSpPr/p:cNvPr", NS)
        } & texts.keys()
        props = group.find("p:nvGrpSpPr/p:cNvPr", NS)
        name = props.get("name", "") if props is not None else ""
        if _PAGE_CHROME_RE.search(name):
            protected.update(members)
            continue
        frames = group.findall("p:graphicFrame/p:nvGraphicFramePr/p:cNvPr", NS)
        if any(f"s{slide_index:02d}_ch{f.get('id')}" in native_frames for f in frames):
            # Only direct siblings of the frame are native chart companions.
            direct = group.findall("p:sp/p:nvSpPr/p:cNvPr", NS)
            eligible.update(numbers.intersection(prefix + prop.get("id", "") for prop in direct))
            continue
        words = {_compact(texts[key]) for key in members if texts[key]}
        text_labels = {_compact(texts[key]) for key in members - numbers if texts[key]}
        for i, labels in enumerate(anchors):
            anchored = bool(text_labels & labels) or len(words & labels) >= 2
            if anchored and members & numbers and (text_labels <= labels or "chart" in name.lower()):
                eligible.update(members & numbers)
                grouped.add(i)

    if len(grouped) == len(charts):
        return eligible - protected

    # In an ungrouped drawing use only the area outlined by multiple distinct
    # frozen chart labels. An isolated number beyond them has no chart provenance.
    boxes = {}
    for slot in slots:
        box = slot.get("geometry") or {}
        coords = tuple(box.get(key) for key in ("x", "y", "width", "height"))
        if slot.get("slot_id") in texts and all(isinstance(value, (float, int)) for value in coords):
            x, y, w, h = coords
            boxes[slot["slot_id"]] = (x, y, x + w, y + h)
    for i, chart_labels in enumerate(anchors):
        if i in grouped:
            continue
        keys = {key for key in boxes if key not in protected and _compact(texts[key]) in chart_labels}
        if len({_compact(texts[key]) for key in keys}) < 2:
            continue
        left, top, right, bottom = zip(*(boxes[key] for key in keys))
        x_min, y_min, x_max, y_max = min(left), min(top), max(right), max(bottom)
        for key in (numbers & boxes.keys()) - eligible:
            x1, y1, x2, y2 = boxes[key]
            if x_min <= (x1 + x2) / 2 <= x_max and y_min <= (y1 + y2) / 2 <= y_max:
                eligible.add(key)
    return eligible - protected


_TEXT_PLACEMENT_STATE_LIMIT = 4096


def _placement_components(page: str, words: list[str]) -> list[list[str]]:
    """Connect words only when some candidate spans share exported characters."""
    def spans(word: str, index: int):
        start = page.find(word)
        while start >= 0:
            yield start, start + len(word), index
            start = page.find(word, start + 1)

    parents = list(range(len(words)))

    def root(i: int) -> int:
        while i != parents[i]:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    # Sweep occurrences in start order. The interval extending furthest right
    # belongs to the current overlap component; touching endpoints do not overlap.
    right, owner = -1, 0
    components = len(words)
    for start, end, i in heapq.merge(*(spans(word, i) for i, word in enumerate(words))):
        if start < right:
            left_root, right_root = root(i), root(owner)
            if left_root != right_root:
                parents[left_root] = right_root
                components -= 1
                if components == 1:
                    return [words]
        if end > right:
            right, owner = end, i
    groups = defaultdict(list)
    for i, word in enumerate(words):
        groups[root(i)].append(word)
    return list(groups.values())


def _can_place_all(page: str, counts: Counter[str]) -> bool | None:
    """Place each independent component. None means the shared search budget ran out."""
    if any(page.count(word) < count for word, count in counts.items()):
        return False
    if len(counts) <= 1:
        return True
    visited = 0
    for words in _placement_components(page, list(counts)):
        if len(words) == 1:
            continue  # str.count already proved non-overlapping occurrences.
        initial = (0, tuple(counts[word] for word in words))
        if visited >= _TEXT_PLACEMENT_STATE_LIMIT:
            return None
        pending = [initial]
        seen = {initial}
        visited += 1
        while pending:
            pos, remaining = pending.pop()
            if not any(remaining):
                break
            for i, word in enumerate(words):
                if not remaining[i]:
                    continue
                # For a chosen next word its earliest occurrence leaves the most
                # space for every suffix. Only the order of words can matter.
                start = page.find(word, pos)
                if start < 0:
                    continue
                rest = remaining[:i] + (remaining[i] - 1,) + remaining[i + 1:]
                state = (start + len(word), rest)
                if state in seen:
                    continue
                if visited >= _TEXT_PLACEMENT_STATE_LIMIT:
                    return None
                seen.add(state)
                visited += 1
                pending.append(state)
        else:
            return False
    return True


def _missing_strings(frozen: list[str], parts: list[str]) -> list[str] | None:
    """Report unplaced occurrences, or None if an ambiguous placement was inconclusive."""
    counts = Counter(word for text in frozen if (word := _compact(text)))
    left = counts.copy()
    unmatched = []
    for part in parts:
        if left[part]:
            left[part] -= 1
            unmatched.append("\0")  # A consumed span must keep its neighbors apart.
        else:
            unmatched.append(part)
    loose = "".join(unmatched)
    for word in sorted(+left, key=len, reverse=True):
        used = min(left[word], loose.count(word))
        loose = loose.replace(word, "\0", used)
        left[word] -= used
    if not +left:
        return []

    page = "".join(parts)
    if not (Counter(_compact("".join(frozen))) - Counter(page)):
        placed = _can_place_all(page, counts)
        if placed is None:
            return None
        if placed:
            return []
    missing = []
    for text in frozen:
        word = _compact(text)
        if left[word]:
            missing.append(text)
            left[word] -= 1
    return missing


def _verified_text_parts(pptx_path: Path, page: dict, charts: list[dict], frozen: list[str]) -> list[str]:
    """Exclude chart rendering labels while keeping every frozen text occurrence."""
    parts = [_compact(t) for t in _frozen_strings(page)]
    if not (charts or page["charts"]) or not (Counter("".join(parts)) - Counter(_compact("".join(frozen)))):
        return parts
    candidates = _shape_chart_label_slots(pptx_path, page, charts)
    if not candidates:
        return parts
    outside = Counter(_compact(t) for t in _frozen_strings(page, candidates))
    needed = Counter(_compact(t) for t in frozen) - outside
    needed |= Counter(_compact(t) for chart in charts for t in _chart_labels(chart))
    skip = set()
    for block in page["text_blocks"]:
        if block["slot_id"] not in candidates:
            continue
        word = _compact(block["text"])
        if needed[word]:
            needed[word] -= 1
        else:
            skip.add(block["slot_id"])

    def kept_parts(excluded: set[str]) -> list[str]:
        return [_compact(t) for t in _frozen_strings(page, excluded)]

    kept = kept_parts(skip)
    missing = _missing_strings(frozen, kept)
    if missing:
        # A wrapped sentence can put its numeric fragment in a separate shape.
        # Omit only labels whose removal preserves the source occurrences.
        original_missing = _missing_strings(frozen, parts)
        if original_missing is not None and Counter(missing) - Counter(original_missing):
            excluded: set[str] = set()
            for block in page["text_blocks"]:
                slot = block["slot_id"]
                if slot in skip:
                    trial = kept_parts(excluded | {slot})
                    if _missing_strings(frozen, trial) == original_missing:
                        excluded.add(slot)
            return kept_parts(excluded)
    return kept


def _chart_value(value: Any) -> Any:
    try:
        numeric = Decimal(str(value))
    except InvalidOperation:
        return value
    return numeric if numeric.is_finite() else str(value)


_CHART_DIMENSIONS = ("values", "x", "y", "sizes")


def _category_differences(label: str, categories: list, observed: list):
    if len(categories) != len(observed):
        yield f"{label} category count: expected {len(categories)}, got {len(observed)}"
    for index, (old, new) in enumerate(zip(categories, observed), 1):
        if old != new and (old is None or new is None or _compact(str(old)) != _compact(str(new))):
            yield f"{label} category {index}: expected {old!r}, got {new!r}"


def _chart_differences(before: dict, after: dict):
    """Yield differences in ordered category slots and each named series' point dimensions."""
    chart = before.get("chart_id") or before.get("title") or "(untitled)"
    categories, observed_categories = before.get("categories", []), after.get("categories", [])
    yield from _category_differences(f"chart {chart}", categories, observed_categories)

    def series_name(series: dict) -> str:
        return _compact(series.get("name") or "")

    expected = sorted(before.get("series", []), key=series_name)
    actual = sorted(after.get("series", []), key=series_name)
    if len(expected) != len(actual):
        yield f"chart {chart} series count: expected {len(expected)}, got {len(actual)}"
    for original, result in zip(expected, actual):
        label = f"chart {chart} series {original.get('name')!r}"
        if series_name(original) != series_name(result):
            yield f"{label}: got series {result.get('name')!r}"
        if "categories" in original or "categories" in result:
            yield from _category_differences(
                label, original.get("categories", categories), result.get("categories", observed_categories)
            )
        for dimension in _CHART_DIMENSIONS:
            has_before = dimension in original and any(p is not None and p != "" for p in original[dimension])
            has_after = dimension in result and any(p is not None and p != "" for p in result[dimension])
            if not has_before or not has_after:
                continue
            values, observed = original[dimension], result[dimension]
            if len(values) != len(observed):
                yield f"{label} {dimension} count: expected {len(values)}, got {len(observed)}"
            for point, (old, new) in enumerate(zip(values, observed), 1):
                if _chart_value(old) != _chart_value(new):
                    yield f"{label} {dimension} point {point}: expected {old!r}, got {new!r}"


def _companion_chart_titles(pptx_path: Path, page: dict, source: list[dict]) -> dict[str, str]:
    """Identify a moved title when its group contains one chart and one known title."""
    from pptx_ooxml.ooxml import NS

    known = {_compact(chart["title"]) for chart in source if chart.get("title")}
    untitled = {chart["chart_id"] for chart in page["charts"] if not chart.get("title")}
    if not known or not untitled:
        return {}
    prefix = f"s{page['slide_index']:02d}_"
    slots = {slot["slot_id"]: _compact(slot.get("text")) for slot in page["text_blocks"]}
    root = _export_slide_root(pptx_path, page["slide_index"])
    titles = {}
    for group in root.findall(".//p:grpSp", NS):
        frames = group.findall("p:graphicFrame/p:nvGraphicFramePr/p:cNvPr", NS)
        if len(frames) != 1:
            continue
        frame = prefix + "ch" + frames[0].get("id", "")
        if frame in untitled:
            shapes = group.findall("p:sp/p:nvSpPr/p:cNvPr", NS)
            labels = known.intersection(slots.get(prefix + "sh" + shape.get("id", "")) for shape in shapes)
            if len(labels) == 1:
                titles[frame] = labels.pop()
    return titles


def _empty_chart_dimensions(chart: dict) -> list[str]:
    """Identify series dimensions whose cached points cannot be verified."""
    if not chart.get("series"):
        return ["all series"]
    empty = []
    for series in chart["series"]:
        kind = series.get("chart_type") or chart.get("chart_type")
        dimensions = {
            "scatterChart": ("x", "y"),
            "bubbleChart": ("x", "y", "sizes"),
        }.get(kind, ("values",))
        for dimension in dimensions:
            if not any(point is not None and point != "" for point in series.get(dimension, [])):
                empty.append(f"{series.get('name')!r}.{dimension}")
    return empty


def _verify_native_charts(source: list[dict], page: dict, pptx_path: Path) -> tuple[list[str], list[str], list[dict]]:
    """Pair native frames one-to-one, reserving known titles and exact datasets first."""
    exported = page["charts"]
    if not exported:
        return [], [], source
    titles = _companion_chart_titles(pptx_path, page, source)
    candidates = []
    for j, after in enumerate(exported):
        title = _compact(after.get("title") or titles.get(after["chart_id"], ""))
        for i, before in enumerate(source):
            source_title = _compact(before.get("title"))
            # A group identifies its chart even if its values changed. If the
            # title is unassociated, look for an exact dataset across draw order.
            title_rank = 1
            if source_title and title:
                title_rank = 0 if source_title == title else 2
            differences = _chart_differences(before, after)
            different = next(differences, None) is not None
            different_axes = before.get("axis_titles", []) != after.get("axis_titles", [])
            candidates.append((title_rank, different, different_axes, i, j))

    unused = set(range(len(source)))
    matched = set()
    errors = []
    notes = []
    if len(exported) > len(source):
        errors.append(f"native chart count: expected {len(source)}, got {len(exported)}")
    for title_rank, different, _, i, j in sorted(candidates):
        if i not in unused or j in matched:
            continue
        unused.remove(i)
        matched.add(j)
        before, after = source[i], exported[j]
        chart = before.get("chart_id") or before.get("title") or "(untitled)"
        if title_rank == 2:
            actual_title = after.get("title") or titles[after["chart_id"]]
            errors.append(f"chart {chart} title: expected {before['title']!r}, got {actual_title!r}")
        if "axis_titles" in before and "axis_titles" in after:
            before_axes = [_compact(t) for t in before.get("axis_titles", []) if _compact(t)]
            after_axes = [_compact(t) for t in after.get("axis_titles", []) if _compact(t)]
            if before_axes != after_axes:
                errors.append(
                    f"chart {chart} axis titles: expected {before.get('axis_titles', [])!r}, "
                    f"got {after.get('axis_titles', [])!r}"
                )
        if different:
            errors.extend(_chart_differences(before, after))
        absent = [
            f"{side} ({', '.join(dimensions)})" for side, obj in (("source", before), ("export", after))
            if (dimensions := _empty_chart_dimensions(obj))
        ]
        if absent:
            kind = after.get("chart_type") or before.get("chart_type") or "unknown chart type"
            notes.append(f"chart {chart} ({kind}): no point values extracted from {' and '.join(absent)}")
    return errors, notes, [source[i] for i in sorted(unused)]


def verify_against_export(inventory: dict, pptx_path: Path) -> tuple[list[dict], bool]:
    """Verify frozen text occurrences, chart points, and table cells on their own slide."""
    from pptx_ooxml.analyzer import analyze_pptx

    library = build_inventory(analyze_pptx(pptx_path), {})
    exported = {s["slide_index"]: s for s in library["slides"]}
    rows: list[dict] = []
    clean = True
    for slide in inventory.get("slides", []):
        idx = int(slide.get("slide_index"))
        page = exported.get(idx)
        frozen = _frozen_strings(slide)
        if page is None:
            rows.append({"slide_index": idx, "frozen": len(frozen), "missing": frozen, "exported_page": False})
            clean = False
            continue
        charts = slide.get("charts", [])
        mismatches, chart_notes, shape_charts = _verify_native_charts(charts, page, pptx_path)
        shape_errors, shape_count = _shape_evidence([
            (f"chart {chart.get('chart_id') or chart.get('title') or '(untitled)'}",
             _chart_labels(chart))
            for chart in shape_charts
        ], page)
        mismatches.extend(shape_errors)
        table_mismatches, unverified_tables = _verify_tables(slide, page)
        parts = _verified_text_parts(pptx_path, page, shape_charts, frozen)
        missing = _missing_strings(frozen, parts)
        added = Counter("".join(parts)) - Counter(_compact("".join(frozen)))
        rows.append({
            "slide_index": idx,
            "frozen": len(frozen),
            "missing": missing or [],
            "unverified_text_placement": missing is None,
            "added_chars": sum(added.values()),
            "added_sample": "".join(sorted(added.elements()))[:40],
            "chart_value_mismatches": mismatches,
            "chart_value_notes": chart_notes,
            "unverified_chart_values": shape_count + len(chart_notes),
            "table_mismatches": table_mismatches,
            "unverified_table_grids": unverified_tables,
        })
        if missing != [] or added or mismatches or table_mismatches:
            clean = False
    extra_pages = sorted(set(exported) - {int(s.get("slide_index")) for s in inventory.get("slides", [])})
    if extra_pages:
        clean = False
        rows.append({"slide_index": None, "extra_exported_pages": extra_pages})
    return rows, clean


def _print_verify(rows: list[dict], clean: bool, pptx_path: Path) -> None:
    print(f"[VERIFY] frozen content vs {pptx_path.name}")
    for row in rows:
        if row.get("slide_index") is None:
            print(f"  extra exported page(s) with no source slide: {row['extra_exported_pages']}")
            continue
        if not row.get("exported_page", True):
            print(f"  slide {row['slide_index']:02d}: no exported page; {row['frozen']} frozen string(s) unplaced")
            continue
        issues = []
        if row["missing"]:
            issues.append(f"MISSING {len(row['missing'])}")
        if row["unverified_text_placement"]:
            issues.append("ambiguous text placement: search limit reached")
        if row["added_chars"]:
            issues.append(f"+{row['added_chars']} char(s) not in source: {row['added_sample']!r}")
        if row["chart_value_mismatches"]:
            issues.append(f"{len(row['chart_value_mismatches'])} chart mismatch(es)")
        if row["table_mismatches"]:
            issues.append(f"{len(row['table_mismatches'])} table mismatch(es)")
        print(f"  slide {row['slide_index']:02d}: {row['frozen']} frozen, {', '.join(issues) or 'ok'}")
        for text in row["missing"][:5]:
            print(f"      - {text[:80]}")
        for mismatch in row["chart_value_mismatches"][:5]:
            print(f"      - {mismatch}")
        for mismatch in row["table_mismatches"][:5]:
            print(f"      - {mismatch}")
        for note in row["chart_value_notes"]:
            print(f"      NOTE: {note}")
        shape_count = row["unverified_chart_values"] - len(row["chart_value_notes"])
        if shape_count:
            print(f"      NOTE: {shape_count} shape chart(s): point values unverified; "
                  "export with --native-charts-and-tables for machine verification")
        if row["unverified_table_grids"]:
            print(f"      NOTE: {row['unverified_table_grids']} table(s): shape text found; cell grid unverified")
    if not clean:
        print("[VERIFY] FAILED: frozen content or page mismatch")
    else:
        warnings = []
        if any(row.get("unverified_chart_values") for row in rows):
            native = any(row.get("chart_value_notes") for row in rows)
            warnings.append("chart values unverified" if native else "shape chart values unverified")
        if any(row.get("unverified_table_grids") for row in rows):
            warnings.append("table grids unverified")
        print("[VERIFY] passed" + (f" ({', '.join(warnings)})" if warnings else ""))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Build a beautify inventory from a slide library, or print a read-only "
            "model view from a canonical beautify inventory."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "input_json",
        help="slide_library.json in builder mode, or beautify_inventory.v1 JSON in a view mode",
    )
    parser.add_argument(
        "--images",
        help="image_manifest.json for a slide_library input (optional)",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Write the full built inventory here (builder mode only; default: stdout)",
    )
    view_group = parser.add_mutually_exclusive_group()
    view_group.add_argument(
        "--summary",
        action="store_true",
        help="Print deck facts, per-slide object counts, and review flags to stdout",
    )
    view_group.add_argument(
        "--page",
        type=_positive_int,
        metavar="N",
        help="Print one slide's frozen content/data by slide_index to stdout",
    )
    view_group.add_argument(
        "--verify",
        metavar="EXPORTED_PPTX",
        help="Check page correspondence, verbatim text, native chart points and table cells; exit 1 on a mismatch",
    )
    parser.add_argument(
        "--with-geometry",
        action="store_true",
        help="Retain source-layout geometry in a --page view",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    view_requested = args.summary or args.page is not None or args.verify is not None
    if view_requested and args.output:
        parser.error("--summary/--page write to stdout and cannot be combined with --output")
    if args.with_geometry and args.page is None:
        parser.error("--with-geometry requires --page")

    input_path = Path(args.input_json)
    if not input_path.is_file():
        print(f"[ERROR] input JSON not found: {input_path}", file=sys.stderr)
        return 1
    input_data = json.loads(input_path.read_text(encoding="utf-8"))

    input_schema = input_data.get("schema")
    if input_schema == "beautify_inventory.view.v1":
        parser.error(
            "beautify_inventory.view.v1 is a read-only stdout projection and "
            "cannot be used as input"
        )
    is_inventory = input_schema == "beautify_inventory.v1"
    if is_inventory and not view_requested:
        parser.error(
            "beautify_inventory.v1 input requires --summary or --page; "
            "builder mode requires slide_library.json"
        )
    if is_inventory and args.images:
        parser.error("--images cannot be combined with a beautify_inventory.v1 input")
    if view_requested and not is_inventory:
        parser.error("--summary/--page require a canonical beautify_inventory.v1 input")

    manifest: list = []
    if args.images and not is_inventory:
        img_path = Path(args.images)
        if not img_path.is_file():
            print(f"[ERROR] image manifest not found: {img_path}", file=sys.stderr)
            return 1
        manifest = json.loads(img_path.read_text(encoding="utf-8"))

    inventory = input_data if is_inventory else build_inventory(
        input_data,
        _images_by_slide(manifest),
    )

    if args.verify is not None:
        pptx_path = Path(args.verify)
        if not pptx_path.is_file():
            print(f"[ERROR] exported deck not found: {pptx_path}", file=sys.stderr)
            return 1
        rows, clean = verify_against_export(inventory, pptx_path)
        _print_verify(rows, clean, pptx_path)
        return 0 if clean else 1

    if args.summary:
        print(json.dumps(_summary_view(inventory), ensure_ascii=False, indent=2))
        return 0
    if args.page is not None:
        page_view = _page_view(inventory, args.page, args.with_geometry)
        if page_view is None:
            available = ", ".join(
                str(slide.get("slide_index"))
                for slide in inventory.get("slides", [])
            )
            print(
                f"[ERROR] slide_index {args.page} not found; available: {available or 'none'}",
                file=sys.stderr,
            )
            return 1
        print(json.dumps(page_view, ensure_ascii=False, indent=2))
        return 0

    payload = json.dumps(inventory, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n", encoding="utf-8")
        print(f"[OK] inventory written to: {out}", file=sys.stderr)
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
