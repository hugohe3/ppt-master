#!/usr/bin/env python3
"""
PPT Master - Delivery Part Inventory

Inspect package relationships and XML parts without modifying the archive.

Usage:
    Import relationship_inventory and xml_and_font_inventory.

Examples:
    refs, kinds, media, books = relationship_inventory(archive, names, errors, workbook_parts)

Dependencies:
    Standard library and repository OOXML helpers.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from collections import Counter, defaultdict
from xml.etree import ElementTree as ET

from pptx_embedded_fonts import (
    FONT_CONTENT_TYPE,
    FONT_REL_TYPE,
    EmbeddedFontError,
    capture_embedded_fonts,
    embedded_font_summary,
)
from pptx_ooxml.ooxml import (
    CHART_CONTENT_TYPE,
    NS,
    PACKAGE_REL_TYPE,
    _rels_name_for_part,
)
from pptx_opc_validation import PACKAGE_REL_NS, resolve_internal_opc_target
from pptx_to_svg.ooxml_loader import _parse_rels

from . import issue
from .charts import check_charts
from .slides import check_markup


_MEDIA_REL_KINDS = frozenset({"audio", "image", "media", "video"})
ChartInputs = dict[str, tuple[ET.Element, dict[str, dict[str, str]]]]


def embedded_font_inventory(
    archive: zipfile.ZipFile, parts: list[dict], errors: list[dict],
) -> dict:
    """Validate the presentation font graph separately from opaque source preservation."""
    try:
        root = ET.fromstring(archive.read("ppt/presentation.xml"))
        relationships = _parse_rels(archive, "ppt/_rels/presentation.xml.rels")
    except (KeyError, ET.ParseError, RuntimeError, ValueError, LookupError) as exc:
        if parts:
            errors.append(issue("font_relationship", f"Cannot read font declarations: {exc}"))
        return {}
    lists = root.findall("p:embeddedFontLst", NS)
    font_rels = {rid: rel for rid, rel in relationships.items() if rel["type"] == FONT_REL_TYPE}
    if not (parts or lists or font_rels):
        return {}

    from font_subsetting import eot_header_error

    if len(lists) != 1:
        errors.append(issue("font_list", "Expected one p:embeddedFontLst for embedded fonts."))
    else:
        children = list(root)
        position = children.index(lists[0])
        notes = root.find("p:notesSz", NS)
        style = root.find("p:defaultTextStyle", NS)
        if notes is None or children.index(notes) >= position or (
            style is not None and children.index(style) <= position
        ):
            errors.append(issue("font_list_order", "Place embeddedFontLst after notesSz and before defaultTextStyle."))
        for entry in lists[0].findall("p:embeddedFont", NS):
            descriptors = entry.findall("p:font", NS)
            slots = [node.tag for node in entry if node not in descriptors]
            if len(descriptors) != 1 or not slots or len(slots) != len(set(slots)):
                errors.append(issue("font_list", "Each embedded family needs a descriptor and unique style slots."))

    digests = {}

    def read_part(name: str) -> bytes:
        data = archive.read(name)
        digests[name] = (len(data), hashlib.sha256(data).hexdigest())
        problem = eot_header_error(data)
        if problem:
            errors.append(issue("font_invalid_eot", f"{name}: {problem}.", part=name))
        return data

    try:
        bundle = capture_embedded_fonts(root, relationships, read_part)
        used = {item.relationship_id for item in bundle.parts} if bundle else set()
        if used != set(font_rels):
            errors.append(issue("font_relationship", "Presentation has unreferenced font relationships."))
    except EmbeddedFontError as exc:
        errors.append(issue("font_relationship", str(exc)))
    for part in parts:
        name = part["part"]
        if name not in digests:
            errors.append(issue("font_relationship", f"Unlinked embedded font part: {name}.", part=name))
            read_part(name)
        if part["content_type"] != FONT_CONTENT_TYPE:
            errors.append(issue("font_content_type", f"Expected {FONT_CONTENT_TYPE} for {name}.", part=name))
        part["sha256"] = digests[name][1]
    summary = embedded_font_summary(root, digests)
    families = [name.casefold() for name in summary["families"]]
    if len(families) != len(set(families)):
        errors.append(issue("font_list", "Duplicate family in p:embeddedFontLst."))
    return summary


def xml_and_font_inventory(
    archive: zipfile.ZipFile,
    content_types: dict[str, str | None],
    errors: list[dict[str, object]],
    advisories: list[dict[str, object]],
    workbooks: dict[str, dict[str, str]],
    chart_inputs: ChartInputs | None = None,
) -> dict[str, list[dict[str, object]]]:
    """Inspect markup while gathering the existing font inventory."""
    font_counts: dict[str, Counter[str]] = {
        "latin": Counter(),
        "ea": Counter(),
        "cs": Counter(),
    }
    for part_name, content_type in sorted(content_types.items()):
        chart = content_type in {CHART_CONTENT_TYPE, "application/vnd.ms-office.chartex+xml"}
        if part_name == "[Content_Types].xml" or not (chart or part_name.lower().endswith(".xml")):
            continue
        try:
            root = ET.fromstring(archive.read(part_name))
        except (KeyError, ET.ParseError) as exc:
            errors.append(
                issue(
                    "invalid_xml_part",
                    f"Cannot parse XML part {part_name}: {exc}.",
                    part=part_name,
                )
            )
            continue
        check_markup(part_name, root, errors, advisories)
        if (
            chart or root.tag.endswith("}chartSpace")
            or re.fullmatch(r"ppt/charts/chart(?:Ex)?[0-9]+\.xml", part_name)
        ):
            targets = workbooks.get(_rels_name_for_part(part_name), {})
            sheets = check_charts(archive, part_name, root, targets, errors)
            if chart_inputs is not None:
                chart_inputs[part_name] = (root, sheets or {})
        for role in font_counts:
            for element in root.iter(
                f"{{{NS['a']}}}{role}"
            ):
                face = (element.attrib.get("typeface") or "").strip()
                if face:
                    font_counts[role][face] += 1
    return {
        role: [
            {"value": face, "count": count}
            for face, count in sorted(
                counts.items(),
                key=lambda item: (-item[1], item[0].casefold()),
            )
        ]
        for role, counts in font_counts.items()
    }


def _relationship_kind(relationship_type: str) -> str | None:
    kind = relationship_type.rstrip("/").rsplit("/", 1)[-1].lower()
    return kind if kind in _MEDIA_REL_KINDS else None


def relationship_inventory(
    archive: zipfile.ZipFile,
    part_names: set[str],
    errors: list[dict[str, object]],
    workbook_parts: dict[str, str],
) -> tuple[
    Counter[str],
    dict[str, set[str]],
    list[dict[str, object]],
    dict[str, dict[str, str]],
]:
    """Index internal workbook targets alongside the media inventory."""
    workbooks: dict[str, dict[str, str]] = defaultdict(dict)
    reference_counts: Counter[str] = Counter()
    relationship_types: dict[str, set[str]] = defaultdict(set)
    external_counts: Counter[tuple[str, str, str]] = Counter()

    for rels_name in sorted(
        name for name in part_names if name.endswith(".rels")
    ):
        try:
            root = ET.fromstring(archive.read(rels_name))
        except (KeyError, ET.ParseError) as exc:
            errors.append(
                issue(
                    "invalid_relationship_part",
                    f"Cannot parse relationship part {rels_name}: {exc}.",
                    part=rels_name,
                )
            )
            continue
        for relationship in root.findall(
            f"{{{PACKAGE_REL_NS}}}Relationship"
        ):
            relationship_type = (
                relationship.attrib.get("Type") or ""
            ).strip()
            target = (relationship.attrib.get("Target") or "").strip()
            target_mode = (
                relationship.attrib.get("TargetMode") or ""
            ).strip().lower()
            kind = _relationship_kind(relationship_type)
            if target_mode == "external":
                if kind and target:
                    external_counts[(kind, target, relationship_type)] += 1
                continue
            resolved = resolve_internal_opc_target(rels_name, target)
            if resolved is None:
                continue
            if relationship_type == PACKAGE_REL_TYPE and resolved in workbook_parts:
                workbooks[rels_name][relationship.get("Id", "")] = workbook_parts[resolved]
            reference_counts[resolved] += 1
            if relationship_type:
                relationship_types[resolved].add(relationship_type)

    external = [
        {
            "target": target,
            "kind": kind,
            "relationship_type": relationship_type,
            "bytes": None,
            "compressed_bytes": None,
            "reference_count": count,
        }
        for (kind, target, relationship_type), count in sorted(
            external_counts.items()
        )
    ]
    return reference_counts, relationship_types, external, workbooks
