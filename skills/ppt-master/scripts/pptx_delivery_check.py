#!/usr/bin/env python3
"""
PPT Master - PPTX Delivery Check

Inspect a finished PPTX without modifying it and report package integrity,
delivery portability, media footprint, hidden slides, motion and native charts.
Optionally compare rendered PDF text and ODP motion. See scripts/docs/svg-pipeline.md.

Usage:
    python3 scripts/pptx_delivery_check.py <presentation.pptx> [--json] [--pdf render.pdf] [--odp render.odp]
        [--source-report export.report.json] [--receipt-out receipt.json]

Examples:
    python3 scripts/pptx_delivery_check.py projects/demo/exports/demo.pptx

Dependencies:
    Same repository dependencies as beautify_identity.py and svg_to_pptx.py.
    PyMuPDF is optional for --pdf.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import re
import sys
import tempfile
import unicodedata
import zipfile
import zlib
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from console_encoding import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()

from beautify_identity import extract_identity  # noqa: E402
from delivery_artifacts import file_sha256, utc_timestamp, write_atomic_json  # noqa: E402
from font_assets import get_cached_font_path  # noqa: E402
from font_resolver import resolve_font_face  # noqa: E402
from font_subsetting import (  # noqa: E402
    FontSubsettingUnavailableError,
    collect_font_usage,
    font_codepoints,
    theme_font_map,
)
from pptx_delivery import compact_report, issue as _issue, render_coverage  # noqa: E402
from pptx_delivery.odp import check_odp  # noqa: E402
from pptx_delivery.parts import embedded_font_inventory, relationship_inventory, xml_and_font_inventory  # noqa: E402
from pptx_delivery.pdf import check_pdf  # noqa: E402
from pptx_delivery.slides import slide_typography  # noqa: E402
from pptx_embedded_fonts import FONT_EMBED_MODES, curated_font_slot, embedded_font_slots  # noqa: E402
from pptx_ooxml.ooxml import NS, XLSX_CONTENT_TYPE  # noqa: E402
from pptx_ooxml.package import unused_slide_relationship_problems  # noqa: E402
from pptx_ooxml.slideshow import custom_show_problems  # noqa: E402
from pptx_opc_validation import (  # noqa: E402
    canonical_opc_part_path,
    verify_internal_relationships,
)
from pptx_animations import (  # noqa: E402
    _select_supported_timing_branch,
    object_animation_fingerprint,
    read_slide_animation_sequence,
    validate_pptx_animation_package,
)
from pptx_to_svg.color_resolver import ColorPalette  # noqa: E402
from pptx_to_svg.ooxml_loader import (  # noqa: E402
    OoxmlPackage,
    SlideRef,
    inherited_shape_visibility,
    parse_ooxml_boolean,
)
from pptx_transitions import (  # noqa: E402
    is_instant_cut_transition,
    is_valid_extension_transition_xml,
    read_slide_transition_xml,
    validate_slide_transition_xml,
)
from svg_to_pptx.drawingml.utils import PPT_SAFE_FONTS  # noqa: E402
from svg_to_pptx.text_outline import _is_default_ignorable  # noqa: E402
from typography_summary import format_typography, summarize_typography  # noqa: E402


REPORT_SCHEMA = "ppt-master.pptx-delivery-check.v1"
CONTENT_TYPES_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
PRESENTATION_NS = (
    "http://schemas.openxmlformats.org/presentationml/2006/main"
)
_PRESENTATION_PART_TYPES = {
    key: f"application/vnd.openxmlformats-officedocument.presentationml.{kind}+xml"
    for key, kind in (
        ("slides", "slide"), ("notes", "notesSlide"),
        ("masters", "slideMaster"), ("layouts", "slideLayout"),
    )
}
_PPT_SAFE_FONT_ALIASES = {
    "等线": "DengXian",
    "等线 light": "DengXian Light",
    "宋体": "SimSun",
    "新細明體": "PMingLiU",
    "맑은 고딕": "Malgun Gothic",
    "ms pゴシック": "MS PGothic",
}
_PPT_DELIVERY_SAFE_FONTS = PPT_SAFE_FONTS | frozenset(
    {"dengxian light", "pmingliu"}
)


def _empty_report(path: Path) -> dict[str, object]:
    return {
        "schema": REPORT_SCHEMA,
        "status": "failed",
        "pdf_checked": False,
        "odp_checked": False,
        "file": {
            "path": str(path),
            "bytes": path.stat().st_size if path.is_file() else None,
        },
        "package": {
            "zip_integrity": "not-checked",
            "corrupt_member": None,
            "duplicate_parts": [],
            "canonical_part_collisions": [],
            "parts": {},
            "relationships": {"problems": []},
        },
        "slides": {
            "count": 0,
            "hidden_count": 0,
            "hidden": [],
        },
        "typography": summarize_typography({}, include_unresolved=True),
        "fonts": {
            "theme": {},
            "declared": {},
            "embedded_parts": [],
            "portability_advisory_faces": [],
        },
        "media": {
            "embedded_count": 0,
            "external_count": 0,
            "embedded": [],
            "external": [],
            "uncompressed_bytes": 0,
            "archive_compressed_bytes": 0,
            "share_of_archive": 0.0,
            "share_of_uncompressed_parts": 0.0,
            "top_contributors": [],
        },
        "motion": {
            "transitions": {
                "carrier_slide_count": 0,
                "visual_effect_slide_count": 0,
                "timed_advance_slide_count": 0,
                "carrier_slides": [],
                "visual_effect_slides": [],
                "extension_effect_slides": [],
                "instant_cut_slides": [],
                "timed_advance_slides": [],
                "effects": {},
            },
            "object_animations": {
                "timing_slide_count": 0,
                "object_animation_slide_count": 0,
                "audio_timing_slide_count": 0,
                "timing_slides": [],
                "object_animation_slides": [],
                "audio_timing_slides": [],
                "total_clicks": 0,
                "total_targets": 0,
                "effect_count": 0,
                "per_slide": [],
            },
        },
        "errors": [],
        "advisories": [],
    }


def _content_type_maps(
    archive: zipfile.ZipFile,
    errors: list[dict[str, object]],
) -> tuple[dict[str, str], dict[str, str]]:
    try:
        root = ET.fromstring(archive.read("[Content_Types].xml"))
    except KeyError:
        errors.append(
            _issue(
                "missing_content_types",
                "PPTX package is missing [Content_Types].xml.",
            )
        )
        return {}, {}
    except ET.ParseError as exc:
        errors.append(
            _issue(
                "invalid_content_types",
                f"PPTX content-types XML is invalid: {exc}.",
            )
        )
        return {}, {}
    expected_root = f"{{{CONTENT_TYPES_NS}}}Types"
    if root.tag != expected_root:
        errors.append(
            _issue(
                "invalid_content_types",
                "PPTX content-types XML uses an invalid Types namespace.",
            )
        )
        return {}, {}

    defaults: dict[str, str] = {}
    overrides: dict[str, str] = {}
    default_tag = f"{{{CONTENT_TYPES_NS}}}Default"
    override_tag = f"{{{CONTENT_TYPES_NS}}}Override"
    for node in root:
        if node.tag == default_tag:
            raw_extension = (node.attrib.get("Extension") or "").strip()
            content_type = (node.attrib.get("ContentType") or "").strip()
            extension = raw_extension.lower()
            if not extension or extension.startswith(".") or not content_type:
                errors.append(
                    _issue(
                        "invalid_content_types",
                        "PPTX content-types Default entry is incomplete.",
                    )
                )
                continue
            if extension in defaults:
                errors.append(
                    _issue(
                        "invalid_content_types",
                        "PPTX content-types XML has a duplicate Default extension.",
                        extension=raw_extension,
                    )
                )
                continue
            defaults[extension] = content_type
            continue
        if node.tag == override_tag:
            raw_part_name = (node.attrib.get("PartName") or "").strip()
            content_type = (node.attrib.get("ContentType") or "").strip()
            part_name = raw_part_name.lstrip("/")
            if (
                not raw_part_name.startswith("/")
                or not part_name
                or ".." in PurePosixPath(part_name).parts
                or not content_type
            ):
                errors.append(
                    _issue(
                        "invalid_content_types",
                        "PPTX content-types Override entry is incomplete or invalid.",
                        part=raw_part_name or None,
                    )
                )
                continue
            if part_name in overrides:
                errors.append(
                    _issue(
                        "invalid_content_types",
                        "PPTX content-types XML has a duplicate Override part.",
                        part=raw_part_name,
                    )
                )
                continue
            overrides[part_name] = content_type
            continue
        errors.append(
            _issue(
                "invalid_content_types",
                "PPTX content-types XML contains an unexpected child.",
                child=node.tag,
            )
        )
    return defaults, overrides


def _content_type_for_part(
    part_name: str,
    defaults: dict[str, str],
    overrides: dict[str, str],
) -> str:
    declared = _declared_content_type_for_part(
        part_name,
        defaults,
        overrides,
    )
    if declared is not None:
        return declared
    guessed, _encoding = mimetypes.guess_type(part_name)
    return guessed or "application/octet-stream"


def _declared_content_type_for_part(
    part_name: str,
    defaults: dict[str, str],
    overrides: dict[str, str],
) -> str | None:
    if part_name in overrides:
        return overrides[part_name]
    filename = PurePosixPath(part_name).name
    extension = (
        "rels"
        if filename == ".rels" or filename.endswith(".rels")
        else PurePosixPath(part_name).suffix.lstrip(".").lower()
    )
    return defaults.get(extension)


def _embedded_part_record(
    info: zipfile.ZipInfo,
    *,
    content_type: str,
    reference_counts: Counter[str],
    relationship_types: dict[str, set[str]],
) -> dict[str, object]:
    kind = content_type.split("/", 1)[0]
    if kind not in {"audio", "image", "video"}:
        kind = "media"
    part_key = canonical_opc_part_path(info.filename)
    return {
        "part": info.filename,
        "kind": kind,
        "content_type": content_type,
        "bytes": info.file_size,
        "compressed_bytes": info.compress_size,
        "reference_count": (
            reference_counts.get(part_key, 0)
            if part_key is not None
            else 0
        ),
        "relationship_types": sorted(
            relationship_types.get(part_key, set())
            if part_key is not None
            else set()
        ),
    }


def _archive_member_problems(
    infos: list[zipfile.ZipInfo],
) -> list[str]:
    problems: list[str] = []
    for info in infos:
        name = info.filename
        path = PurePosixPath(name)
        if (
            name.startswith("/")
            or "\\" in name
            or ".." in path.parts
        ):
            problems.append(name)
    return sorted(set(problems))


def _relationship_problem_code(problem: str) -> str:
    if "unreferenced relationship" in problem:
        return "unreferenced_slide_relationship"
    if "<invalid relationships XML:" in problem:
        return "invalid_relationship_xml"
    if " -> <" in problem:
        return "invalid_internal_relationship"
    return "dangling_internal_relationship"


def _font_faces_for_advisory(
    theme_fonts: object,
    declared_fonts: object,
) -> list[str]:
    faces: set[str] = set()
    if isinstance(theme_fonts, dict):
        for role in ("title", "body"):
            value = theme_fonts.get(role)
            if not isinstance(value, dict):
                continue
            for field in ("latin", "ea", "cs"):
                face = value.get(field)
                if isinstance(face, str) and face.strip():
                    faces.add(face.strip())
            scripts = value.get("scripts")
            if isinstance(scripts, dict):
                for face in scripts.values():
                    if isinstance(face, str) and face.strip():
                        faces.add(face.strip())
    if isinstance(declared_fonts, dict):
        for role in ("latin", "ea", "cs"):
            values = declared_fonts.get(role)
            if not isinstance(values, list):
                continue
            for value in values:
                if not isinstance(value, dict):
                    continue
                face = value.get("value")
                if isinstance(face, str) and face.strip():
                    faces.add(face.strip())
    return sorted(faces, key=str.casefold)


def _unsafe_font_faces(faces: list[str]) -> list[str]:
    unsafe: list[str] = []
    for face in faces:
        normalized = unicodedata.normalize("NFKC", face).strip().casefold()
        canonical = _PPT_SAFE_FONT_ALIASES.get(normalized, normalized)
        canonical = unicodedata.normalize(
            "NFKC",
            canonical,
        ).strip().casefold()
        if canonical.startswith("+") or canonical in _PPT_DELIVERY_SAFE_FONTS:
            continue
        unsafe.append(face)
    return unsafe


def _font_usage_by_page(package: OoxmlPackage, slots: dict) -> dict:
    """Reuse the exporter's run collector for each visible part in presentation order."""
    themes = {}
    inherited = {}
    usage = defaultdict(lambda: defaultdict(set))
    for slide in package.iter_slides():
        theme = package.resolve_theme(slide.master)
        theme_path = theme.path if theme else None
        if theme_path not in themes:
            themes[theme_path] = theme_font_map(package.zip.read(theme_path)) if theme else {}
        parts = [slide.part.path]
        for part, visible in zip((slide.layout, slide.master), inherited_shape_visibility(slide)):
            if part and visible:
                parts.append(part.path)
        parts.extend(
            rel["target"] for rel in slide.part.rels.values()
            if not rel.get("external") and rel["type"].endswith(("/chart", "/chartEx"))
        )
        for path in parts:
            runs = inherited.get((path, theme_path))
            if runs is None:
                runs = collect_font_usage(package.zip.read(path), themes[theme_path], reserve_numbers=False)
                if path != slide.part.path:
                    inherited[path, theme_path] = runs
            for (family, bold, italic), codes in runs.items():
                key = family.casefold(), bold, italic
                if key not in slots:
                    resolved = curated_font_slot(family, bold, italic)
                    if not resolved:
                        continue
                    key = resolved[0].casefold(), resolved[1], resolved[2]
                if key in slots:
                    usage[key][slide.index].update(codes)
    return usage


def _check_font_coverage(package: OoxmlPackage, errors: list, advisories: list) -> None:
    """Block only when a verified catalog source proves that the embedded face lost a character."""
    listing = package.presentation.xml.find("p:embeddedFontLst", NS)
    if listing is None or any(item["code"].startswith("font_") for item in errors):
        return
    slots = embedded_font_slots(listing)
    sources = {}
    try:
        usage = _font_usage_by_page(package, slots)
    except (KeyError, RuntimeError, ValueError, ET.ParseError) as exc:
        advisories.append(_issue("font_coverage_unavailable", f"Cannot resolve font usage: {exc}."))
        return
    for key, pages in usage.items():
        family, style, rid = slots[key]
        part = package.presentation.resolve_rel(rid)
        if not part:
            continue
        try:
            embedded = font_codepoints(package.zip.read(part))
        except FontSubsettingUnavailableError:
            advisories.append(_issue("font_coverage_unavailable", "Install fontTools to check embedded glyphs."))
            return
        if embedded is None:
            advisories.append(_issue(
                "font_coverage_unavailable", f"Cannot read the embedded cmap for {family} ({style}).",
                family=family, slot=style, part=part,
            ))
            continue
        missing = {
            cp for cp in set().union(*pages.values()) - embedded
            if not chr(cp).isspace() and unicodedata.category(chr(cp)) != "Cc"
            and not _is_default_ignorable(chr(cp)) and cp not in (0x034F, 0x180F)
        }
        if not missing:
            continue
        _, bold, italic = key
        face = resolve_font_face(family, 700 if bold else None, italic=italic)
        if face.availability == "curated-ofl" and face.catalog_id not in sources:
            path = get_cached_font_path(face.catalog_id, allow_download=False)
            sources[face.catalog_id] = font_codepoints(path) if path else None
        source = sources.get(face.catalog_id)
        lost = missing.intersection(source or ())
        fallback = "Source font lacks these characters" if source is not None else "Source coverage unverified"
        for codes, target, code, reason in (
            (lost, errors, "embedded_font_missing_glyph", "Present in the source font. Rebuild the embedded font"),
            (missing - lost, advisories, "font_glyph_coverage", f"{fallback}. Font fallback may occur"),
        ):
            if not codes:
                continue
            affected = [page for page, used in pages.items() if not codes.isdisjoint(used)]
            sample = "".join(map(chr, sorted(codes)[:8]))
            target.append(_issue(
                code, f"{family} ({style}) missing {len(codes)} glyph(s) on slide(s) {affected}: {sample}. {reason}.",
                family=family, slot=style, part=part, pages=affected, count=len(codes), sample=sample,
            ))


def _animation_metrics(root: ET.Element, index: int) -> dict[str, int]:
    """Count slide-local targets and clicks in just one active timing branch."""
    if root.find("p:timing", NS) is None and root.find(".//p:timing", NS) is not None:
        root = _select_supported_timing_branch(root)
    targets = {node.attrib["spid"] for node in root.iterfind("p:timing//p:spTgt[@spid]", NS)}
    clicks = len(root.findall('p:timing//p:cTn[@nodeType="clickEffect"]', NS))
    # Count compound presets once, plus any standalone behaviors.
    presets = root.findall("p:timing//p:cTn[@presetClass]", NS)
    standalone = set(root.iterfind("p:timing//p:cBhvr", NS))
    for preset in presets:
        standalone.difference_update(preset.iterfind(".//p:cBhvr", NS))
    effects = len(presets) + len(standalone)
    return {"slide": index, "clicks": clicks, "targets": len(targets), "effects": effects}


def _animation_advisories(motion: dict, slide_count: int, advisories: list[dict[str, object]]) -> None:
    animations = motion["object_animations"]
    metrics = animations["per_slide"]
    total_clicks = animations["total_clicks"]
    overloaded = [row["slide"] for row in metrics if row["clicks"] > 8]
    if overloaded or total_clicks > 2.5 * slide_count:
        advisories.append(_issue(
            "animation_click_overload",
            f"{total_clicks} click effects across {slide_count} slides. "
            "Review slides with more than 8 clicks or decks averaging over 2.5 clicks per slide.",
            slides=overloaded or [row["slide"] for row in metrics if row["clicks"]],
            total_clicks=total_clicks,
        ))
    fragmented = [row["slide"] for row in metrics if row["targets"] > 30]
    if fragmented:
        advisories.append(_issue(
            "animation_target_fragmentation",
            "More than 30 distinct animation targets on a slide. Check whether related shapes can animate together.",
            slides=fragmented, total_targets=animations["total_targets"],
        ))


def _slide_palette(
    package: OoxmlPackage,
    slide: SlideRef,
    cache: dict[str | None, ColorPalette | None],
) -> ColorPalette | None:
    master_key = slide.master.path if slide.master is not None else None
    if master_key not in cache:
        try:
            theme = package.resolve_theme(slide.master) if slide.master is not None else None
            cache[master_key] = ColorPalette(slide.master, theme, strict=False)
        except (ValueError, LookupError, RuntimeError, ET.ParseError):
            cache[master_key] = None
    palette = cache[master_key]
    if palette is None:
        return None
    return palette.with_clr_map_override(slide.part, fallback_part=slide.layout)


def _slide_summary(
    path: Path,
    errors: list[dict[str, object]],
    advisories: list[dict[str, object]],
    pdf_slides: list[ET.Element] | None = None,
    pdf_palettes: list[ColorPalette | None] | None = None,
) -> tuple[int, list[dict[str, object]], dict, dict]:
    hidden: list[dict[str, object]] = []
    typography = {}
    transition_carriers: list[int] = []
    visual_transitions: list[int] = []
    extension_transitions: list[int] = []
    instant_cut_transitions: list[int] = []
    timed_advances: list[int] = []
    transition_effects: Counter[str] = Counter()
    timing_slides: list[int] = []
    object_animation_slides: list[int] = []
    audio_timing_slides: list[int] = []
    metrics: list[dict[str, int]] = []
    slide_count = 0

    try:
        validate_pptx_animation_package(
            path,
            require_supported_effects=False,
            check_sound_payloads=False,  # Preserved source media need only structural checks.
        )
    except ValueError as exc:
        errors.append(
            _issue(
                "invalid_animation_structure",
                str(exc),
            )
        )

    try:
        with OoxmlPackage(path) as package:
            if package.zip is None:
                raise RuntimeError("PPTX package closed during slide audit")
            if package.presentation is None:
                raise RuntimeError("PPTX package has no presentation part")
            _check_font_coverage(package, errors, advisories)
            slide_roster = package.presentation.xml.find(
                f"{{{PRESENTATION_NS}}}sldIdLst"
            )
            roster_count = (
                len(
                    slide_roster.findall(
                        f"{{{PRESENTATION_NS}}}sldId"
                    )
                )
                if slide_roster is not None
                else 0
            )
            loaded_count = package.slide_count
            inspected_count = 0
            slide_count = roster_count
            master_palettes: dict[str | None, ColorPalette | None] = {}
            for slide in package.iter_slides():
                inspected_count += 1
                if pdf_slides is not None:
                    pdf_slides.append(slide.part.xml)
                if pdf_palettes is not None:
                    pdf_palettes.append(_slide_palette(package, slide, master_palettes))
                try:
                    visible = parse_ooxml_boolean(
                        slide.part.xml.attrib.get("show"),
                        default=True,
                        context=f"{slide.part.path} show",
                    )
                except RuntimeError as exc:
                    errors.append(
                        _issue(
                            "invalid_slide_visibility",
                            str(exc),
                            slide_index=slide.index,
                            part=slide.part.path,
                        )
                    )
                    visible = True
                if not visible:
                    hidden.append(
                        {
                            "index": slide.index,
                            "part": slide.part.path,
                        }
                    )
                else:
                    try:
                        typography[slide.index] = slide_typography(slide, package.presentation.xml)
                    except (ValueError, LookupError, ArithmeticError, RuntimeError, ET.ParseError):
                        # An unreadable style or deeply nested shape tree must not
                        # turn optional metrics into a slide_inventory_failed finding.
                        pass

                slide_xml = package.zip.read(slide.part.path)
                transition_problems = validate_slide_transition_xml(slide_xml)
                for problem in transition_problems:
                    errors.append(
                        _issue(
                            "invalid_transition_structure",
                            f"{slide.part.path}: {problem}",
                            slide_index=slide.index,
                            part=slide.part.path,
                        )
                    )
                try:
                    transition = read_slide_transition_xml(slide_xml)
                except (ET.ParseError, ValueError) as exc:
                    if not transition_problems:
                        errors.append(
                            _issue(
                                "transition_readback_failed",
                                f"{slide.part.path}: {exc}",
                                slide_index=slide.index,
                                part=slide.part.path,
                            )
                        )
                else:
                    if transition.logical_count:
                        transition_carriers.append(slide.index)
                        effect = (
                            transition.canonical_effect
                            or transition.effect
                            or "timing-only"
                        )
                        transition_effects[effect] += 1
                    if transition.effect is not None or transition.fallback_effect is not None:
                        visual_transitions.append(slide.index)
                        if (not transition_problems and transition.carrier == "alternate-content"
                                and is_valid_extension_transition_xml(slide_xml)):
                            extension_transitions.append(slide.index)
                        if (not transition_problems and transition.effect == "cut"
                                and is_instant_cut_transition(slide.part.xml)):
                            instant_cut_transitions.append(slide.index)
                    if transition.advance_after_ms is not None:
                        timed_advances.append(slide.index)

                try:
                    animation = read_slide_animation_sequence(
                        slide_xml,
                        require_supported_effects=False,
                    )
                except (ET.ParseError, ValueError):
                    animation = None

                try:
                    has_object_animation = (
                        object_animation_fingerprint(slide_xml) is not None
                    )
                except ValueError as exc:
                    errors.append(
                        _issue(
                            "animation_presence_readback_failed",
                            f"{slide.part.path}: {exc}",
                            slide_index=slide.index,
                            part=slide.part.path,
                        )
                    )
                    has_object_animation = False

                root = slide.part.xml
                metrics.append(_animation_metrics(root, slide.index))
                has_timing = any(
                    node.tag == f"{{{PRESENTATION_NS}}}timing"
                    for node in root
                )
                has_audio_timing = any(
                    node.tag == f"{{{PRESENTATION_NS}}}audio"
                    for node in root.iter()
                )
                if animation is not None:
                    has_timing = has_timing or bool(animation.timing_count)
                    has_object_animation = (
                        has_object_animation or bool(animation.rows)
                    )
                    has_audio_timing = (
                        has_audio_timing or bool(animation.audio_target_ids)
                    )
                if has_timing:
                    timing_slides.append(slide.index)
                if has_object_animation:
                    object_animation_slides.append(slide.index)
                if has_audio_timing:
                    audio_timing_slides.append(slide.index)
            if (
                roster_count != loaded_count
                or loaded_count != inspected_count
            ):
                errors.append(
                    _issue(
                        "slide_inventory_failed",
                        (
                            f"Presentation declares {roster_count} slides, "
                            f"but the loader resolved {loaded_count} and the "
                            f"delivery audit inspected {inspected_count}."
                        ),
                        roster_count=roster_count,
                        loaded_count=loaded_count,
                        inspected_count=inspected_count,
                    )
                )
    except (KeyError, OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
        errors.append(
            _issue(
                "slide_inventory_failed",
                f"Cannot inspect presentation slides: {exc}.",
            )
        )

    motion = {
        "transitions": {
            "carrier_slide_count": len(transition_carriers),
            "visual_effect_slide_count": len(visual_transitions),
            "timed_advance_slide_count": len(timed_advances),
            "carrier_slides": transition_carriers,
            "visual_effect_slides": visual_transitions,
            "extension_effect_slides": extension_transitions,
            "instant_cut_slides": instant_cut_transitions,
            "timed_advance_slides": timed_advances,
            "effects": dict(sorted(transition_effects.items())),
        },
        "object_animations": {
            "timing_slide_count": len(timing_slides),
            "object_animation_slide_count": len(object_animation_slides),
            "audio_timing_slide_count": len(audio_timing_slides),
            "timing_slides": timing_slides,
            "object_animation_slides": object_animation_slides,
            "audio_timing_slides": audio_timing_slides,
            "total_clicks": sum(row["clicks"] for row in metrics),
            "total_targets": sum(row["targets"] for row in metrics),
            "effect_count": sum(row["effects"] for row in metrics),
            "per_slide": metrics,
        },
    }
    return slide_count, hidden, motion, summarize_typography(typography, include_unresolved=True)


def _deduplicate_issues(
    issues: list[dict[str, object]],
) -> list[dict[str, object]]:
    seen: set[str] = set()
    output: list[dict[str, object]] = []
    for issue in issues:
        key = json.dumps(issue, ensure_ascii=False, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        output.append(issue)
    return output


def audit_pptx_delivery(
    path: str | Path, *, pdf: str | Path | None = None, odp: str | Path | None = None,
    source_report: str | Path | None = None, pdf_page_scope: str = "auto",
) -> dict[str, object]:
    """Return a JSON-safe, read-only delivery audit for one PPTX file."""
    pptx_path = Path(path).expanduser().resolve()
    report = _empty_report(pptx_path)
    if source_report is not None:
        from pptx_delivery.source_reconcile import reconcile_source_expectations, source_summary

        report["source_reconciliation"] = source_summary()
    errors = report["errors"]
    advisories = report["advisories"]
    if not isinstance(errors, list) or not isinstance(advisories, list):
        raise AssertionError("delivery report issue containers are invalid")

    if not pptx_path.is_file():
        errors.append(
            _issue(
                "file_not_found",
                f"PPTX file not found: {pptx_path}.",
            )
        )
        return report

    try:
        with zipfile.ZipFile(pptx_path) as archive:
            infos = archive.infolist()
            file_infos = [info for info in infos if not info.is_dir()]
            names = [info.filename for info in file_infos]
            name_counts = Counter(names)
            duplicate_parts = sorted(
                name for name, count in name_counts.items() if count > 1
            )
            info_by_name = {info.filename: info for info in file_infos}
            part_names = set(info_by_name)
            canonical_names: dict[str, set[str]] = defaultdict(set)
            invalid_part_names: list[str] = []
            for name in part_names:
                canonical = canonical_opc_part_path(name)
                if canonical is None:
                    invalid_part_names.append(name)
                else:
                    canonical_names[canonical].add(name)
            canonical_collisions = sorted(
                sorted(raw_names)
                for raw_names in canonical_names.values()
                if len(raw_names) > 1
            )

            package = report["package"]
            if not isinstance(package, dict):
                raise AssertionError("delivery report package container is invalid")
            try:
                corrupt_member = archive.testzip()
            except (EOFError, zlib.error) as exc:
                package["zip_integrity"] = "failed"
                errors.append(_issue("zip_integrity_failed", f"Cannot decompress PPTX ZIP member: {exc}."))
                return report
            except (NotImplementedError, RuntimeError) as exc:
                package["zip_integrity"] = "failed"
                errors.append(
                    _issue(
                        "unsupported_zip_compression",
                        f"PPTX ZIP members cannot be decoded: {exc}.",
                    )
                )
                report["errors"] = _deduplicate_issues(errors)
                return report
            package["zip_integrity"] = (
                "passed" if corrupt_member is None else "failed"
            )
            package["corrupt_member"] = corrupt_member
            package["duplicate_parts"] = duplicate_parts
            package["canonical_part_collisions"] = canonical_collisions
            package["parts"] = {
                "entries": len(file_infos),
                "unique": len(part_names),
                **dict.fromkeys(_PRESENTATION_PART_TYPES, 0),
                "media": sum(
                    (canonical_opc_part_path(name) or "").startswith(
                        "ppt/media/"
                    )
                    for name in part_names
                ),
            }
            if corrupt_member is not None:
                errors.append(
                    _issue(
                        "zip_integrity_failed",
                        f"PPTX ZIP integrity failed at {corrupt_member}.",
                        part=corrupt_member,
                    )
                )
            if duplicate_parts:
                errors.append(
                    _issue(
                        "duplicate_package_parts",
                        "PPTX package contains duplicate part names.",
                        parts=duplicate_parts,
                    )
                )
            if canonical_collisions:
                errors.append(
                    _issue(
                        "duplicate_opc_part_names",
                        (
                            "PPTX package contains case- or encoding-equivalent "
                            "part names."
                        ),
                        parts=canonical_collisions,
                    )
                )
            if invalid_part_names:
                errors.append(
                    _issue(
                        "invalid_opc_part_name",
                        "PPTX package contains invalid OPC part names.",
                        parts=sorted(invalid_part_names),
                    )
                )

            defaults, overrides = _content_type_maps(archive, errors)
            content_types = {
                name: _declared_content_type_for_part(name, defaults, overrides)
                for name in part_names
            }
            declared_types = Counter(content_types.values())
            package["parts"].update({
                key: declared_types[content_type]
                for key, content_type in _PRESENTATION_PART_TYPES.items()
            })
            content_type_registry_valid = not any(
                issue.get("code") in {
                    "missing_content_types",
                    "invalid_content_types",
                }
                for issue in errors
                if isinstance(issue, dict)
            )
            if content_type_registry_valid:
                missing_content_types = sorted(
                    name
                    for name, content_type in content_types.items()
                    if name != "[Content_Types].xml" and content_type is None
                )
                if missing_content_types:
                    errors.append(
                        _issue(
                            "missing_part_content_type",
                            (
                                "PPTX package parts are missing a declared "
                                "Default or Override content type."
                            ),
                            parts=missing_content_types,
                        )
                    )
            workbook_parts = {
                key: name for name, content_type in content_types.items()
                if name.lower().endswith(".xlsx")
                and content_type == XLSX_CONTENT_TYPE
                and (key := canonical_opc_part_path(name)) is not None
            }
            reference_counts, relationship_types, external_media, workbooks = relationship_inventory(
                archive, part_names, errors, workbook_parts,
            )
            chart_inputs = {} if source_report is not None else None
            declared_fonts = xml_and_font_inventory(
                archive, content_types, errors, advisories, workbooks, chart_inputs,
            )
            if source_report is not None and chart_inputs is not None:
                report["source_reconciliation"] = reconcile_source_expectations(
                    archive, source_report, charts=chart_inputs, errors=errors,
                )
            orphan_notes = sorted(
                name for name in part_names
                if _content_type_for_part(name, defaults, overrides) in {
                    'application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml',
                    'application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml',
                }
                and reference_counts.get(canonical_opc_part_path(name) or '', 0) == 0
            )
            if orphan_notes:
                advisories.append(_issue(
                    "orphan_notes_parts",
                    "Unreferenced speaker notes parts remain in the package; remove them if no longer needed.",
                    parts=orphan_notes,
                ))

            media_infos = [
                info_by_name[name]
                for name in sorted(part_names)
                if (
                    canonical_opc_part_path(name) or ""
                ).startswith("ppt/media/")
            ]
            embedded_media = [
                _embedded_part_record(
                    info,
                    content_type=_content_type_for_part(
                        info.filename,
                        defaults,
                        overrides,
                    ),
                    reference_counts=reference_counts,
                    relationship_types=relationship_types,
                )
                for info in media_infos
            ]
            embedded_media.sort(
                key=lambda item: (
                    -int(item["bytes"]),
                    str(item["part"]),
                )
            )

            embedded_font_infos = [
                info_by_name[name]
                for name in sorted(part_names)
                if name.startswith("ppt/fonts/")
                or name.lower().endswith(".fntdata")
            ]
            embedded_fonts = [
                {
                    "part": info.filename,
                    "content_type": _content_type_for_part(
                        info.filename,
                        defaults,
                        overrides,
                    ),
                    "bytes": info.file_size,
                    "compressed_bytes": info.compress_size,
                    "reference_count": reference_counts.get(
                        canonical_opc_part_path(info.filename) or "",
                        0,
                    ),
                }
                for info in embedded_font_infos
            ]

            media_bytes = sum(info.file_size for info in media_infos)
            media_compressed_bytes = sum(
                info.compress_size for info in media_infos
            )
            total_uncompressed_bytes = sum(
                info.file_size for info in info_by_name.values()
            )
            file_bytes = pptx_path.stat().st_size
            media = report["media"]
            if not isinstance(media, dict):
                raise AssertionError("delivery report media container is invalid")
            media.update(
                {
                    "embedded_count": len(embedded_media),
                    "external_count": len(external_media),
                    "embedded": embedded_media,
                    "external": external_media,
                    "uncompressed_bytes": media_bytes,
                    "archive_compressed_bytes": media_compressed_bytes,
                    "share_of_archive": (
                        round(media_compressed_bytes / file_bytes, 6)
                        if file_bytes
                        else 0.0
                    ),
                    "share_of_uncompressed_parts": (
                        round(media_bytes / total_uncompressed_bytes, 6)
                        if total_uncompressed_bytes
                        else 0.0
                    ),
                    "top_contributors": embedded_media[:10],
                }
            )
            fonts = report["fonts"]
            if not isinstance(fonts, dict):
                raise AssertionError("delivery report fonts container is invalid")
            fonts["embedded_parts"] = embedded_fonts
            summary = embedded_font_inventory(archive, embedded_fonts, errors)
            if summary:
                fonts["embedded"] = summary
            fonts["declared"] = declared_fonts

            unsafe_members = _archive_member_problems(infos)
            if unsafe_members:
                errors.append(
                    _issue(
                        "unsafe_package_member",
                        "PPTX package contains unsafe member paths.",
                        parts=unsafe_members,
                    )
                )
                relationship_problems: list[str] = []
            else:
                with tempfile.TemporaryDirectory(
                    prefix="pptx-delivery-check-"
                ) as tmp:
                    extract_dir = Path(tmp) / "pptx"
                    archive.extractall(extract_dir)
                    relationship_problems = verify_internal_relationships(
                        extract_dir
                    )
                    relationship_problems.extend(unused_slide_relationship_problems(extract_dir))
                    for problem in custom_show_problems({
                        name: archive.read(name) for name in archive.namelist() if name.endswith('.xml')
                    }):
                        errors.append(_issue("dangling_custom_show_reference", problem))
            relationships = package["relationships"]
            if not isinstance(relationships, dict):
                raise AssertionError(
                    "delivery report relationships container is invalid"
                )
            relationships["problems"] = relationship_problems
            for problem in relationship_problems:
                code = _relationship_problem_code(problem)
                if code == "unreferenced_slide_relationship":
                    # The target exists and PowerPoint ignores the entry; it
                    # is dead weight, not a broken package.
                    advisories.append(_issue(code, problem))
                    continue
                errors.append(
                    _issue(
                        code,
                        problem,
                    )
                )
    except (LookupError, ValueError) as exc:
        # ElementTree can reject the XML declaration before raising ParseError.
        errors.append(_issue("invalid_xml_encoding", f"Cannot decode package XML: {exc}."))
        return report
    except zipfile.BadZipFile as exc:
        errors.append(
            _issue(
                "invalid_zip_package",
                f"File is not a readable PPTX ZIP package: {exc}.",
            )
        )
        return report
    except (NotImplementedError, RuntimeError) as exc:
        errors.append(
            _issue(
                "unsupported_zip_compression",
                f"PPTX ZIP members cannot be decoded: {exc}.",
            )
        )
        return report
    except OSError as exc:
        errors.append(
            _issue(
                "package_read_failed",
                f"Cannot read PPTX package: {exc}.",
            )
        )
        return report

    try:
        identity = extract_identity(pptx_path)
    except (KeyError, OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
        advisories.append(
            _issue(
                "font_inventory_unavailable",
                f"Could not resolve theme and declared font facts: {exc}.",
            )
        )
    else:
        identity_theme = identity.get("theme")
        theme_fonts = (
            identity_theme.get("fonts", {})
            if isinstance(identity_theme, dict)
            else {}
        )
        fonts = report["fonts"]
        if not isinstance(fonts, dict):
            raise AssertionError("delivery report fonts container is invalid")
        declared_fonts = fonts.get("declared", {})
        if not isinstance(declared_fonts, dict):
            declared_fonts = {}
        fonts["theme"] = theme_fonts
        portable = set()
        if not any(item["code"].startswith("font_") for item in errors):
            portable.update(face.casefold() for face in fonts.get("embedded", {}).get("families", []))
        unsafe_faces = _unsafe_font_faces([
            face for face in _font_faces_for_advisory(theme_fonts, declared_fonts)
            if face.casefold() not in portable
        ])
        fonts["portability_advisory_faces"] = unsafe_faces
        if unsafe_faces:
            advisories.append(
                _issue(
                    "font_portability",
                    (
                        "Some fonts declared or referenced by the presentation "
                        "are outside the common Office/OS portability set; "
                        "target-system availability was not verified."
                    ),
                    faces=unsafe_faces,
                )
            )

    pdf_slides = [] if pdf is not None else None
    pdf_palettes: list[ColorPalette | None] | None = [] if pdf is not None else None
    slide_count, hidden_slides, motion, typography = _slide_summary(
        pptx_path, errors, advisories, pdf_slides, pdf_palettes,
    )
    report["typography"] = typography
    _animation_advisories(motion, slide_count, advisories)
    if odp is not None:
        report["odp"] = check_odp(Path(odp).expanduser(), slide_count, motion, errors, advisories)
        report["odp_checked"] = "page_count" in report["odp"]
    if pdf is not None and pdf_slides is not None:
        if len(pdf_slides) == slide_count:
            report.update(check_pdf(
                Path(pdf).expanduser(), pdf_slides, errors, advisories, palettes=pdf_palettes,
                hidden_slides=[item["index"] for item in hidden_slides], page_scope=pdf_page_scope,
            ))
            report["pdf_checked"] = "pdf_page_count" in report
        else:
            errors.append(_issue("pdf_slide_inventory_failed", "Cannot align PDF pages with unresolved slides."))
    slides = report["slides"]
    if not isinstance(slides, dict):
        raise AssertionError("delivery report slides container is invalid")
    slides.update(
        {
            "count": slide_count,
            "hidden_count": len(hidden_slides),
            "hidden": hidden_slides,
        }
    )
    report["motion"] = motion
    if hidden_slides:
        advisories.append(
            _issue(
                "hidden_slides",
                "The presentation contains hidden slides; their state was not changed.",
                slides=[item["index"] for item in hidden_slides],
            )
        )

    media = report["media"]
    if isinstance(media, dict) and media.get("external_count"):
        advisories.append(
            _issue(
                "external_media",
                (
                    "The presentation contains externally linked media; "
                    "offline delivery may depend on those targets."
                ),
                targets=[
                    item["target"]
                    for item in media.get("external", [])
                    if isinstance(item, dict) and "target" in item
                ],
            )
        )

    report["errors"] = _deduplicate_issues(errors)
    report["advisories"] = _deduplicate_issues(advisories)
    report["status"] = (
        "failed"
        if report["errors"]
        else (
            "passed-with-advisories"
            if report["advisories"]
            else "passed"
        )
    )
    return report


def _input_hashes(inputs: dict[str, Path]) -> dict[str, str | None]:
    """Keep failed checks reportable even when an input is missing or unreadable."""
    hashes = {}
    for name, path in inputs.items():
        try:
            digest = file_sha256(path) if path.is_file() else None
        except OSError:
            digest = None
        hashes[name] = digest
    return hashes


def _font_receipt(inputs: dict[str, Path], hashes: dict, summary: dict) -> dict:
    """Bind the actual embedded bytes to the export mode, which EOT cannot distinguish."""
    result = {}
    if "embedded_fonts" in summary:
        result["embedded_fonts"] = summary["embedded_fonts"]
    source = inputs.get("source_report")
    draft_meta = inputs["pptx"].with_name("draft_meta.json")
    if not source and (inputs["pptx"].name != "draft.pptx" or draft_meta.is_symlink() or not draft_meta.is_file()):
        return result
    try:
        data = json.loads((source or draft_meta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return result  # Failed source reconciliation still needs a receipt.
    if not isinstance(data, dict) or (not source and data.get("draft_sha256") != hashes["pptx"]):
        return result
    options = data.get("build_options")
    if isinstance(options, dict) and options.get("font_embed") in FONT_EMBED_MODES:
        result["font_embed"] = options["font_embed"]
    warnings = data.get("warning_summaries", [])
    if isinstance(warnings, list):
        problems = [item for item in warnings if isinstance(item, str) and item.startswith("font_embedding=")]
        if problems:
            result["font_warnings"] = problems
    return result


def _write_receipt(
    target: Path, inputs: dict[str, Path], hashes: dict, summary: dict,
) -> None:
    """Bind the compact check result to inputs that stayed stable during the audit."""
    destination = target.parent.resolve() / target.name
    if any(path.resolve() == destination for path in inputs.values()):
        raise ValueError("Choose a --receipt-out path separate from all checked files.")
    fonts = _font_receipt(inputs, hashes, summary)
    if hashes != _input_hashes(inputs) or (
        hashes["pptx"] is None and summary["status"] != "failed"
    ):
        raise ValueError("Delivery inputs changed or became unreadable. Run the check again.")
    write_atomic_json(target, {
        "schema_version": 1,
        "pptx_path": str(inputs["pptx"].resolve()),
        "pptx_sha256": hashes["pptx"],
        "pdf_sha256": hashes.get("pdf"),
        "odp_sha256": hashes.get("odp"),
        **({"source_report_sha256": hashes["source_report"]} if "source_report" in hashes else {}),
        "status": summary["status"],
        "blocking_count": summary["blocking_count"],
        "warning_count": summary["warning_count"],
        **render_coverage(summary),
        "typography": summary["typography"],
        **fonts,
        "checked_at": utc_timestamp(),
    })


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Inspect a finished PPTX for delivery risks without modifying it.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("pptx", help="Finished .pptx file to inspect")
    parser.add_argument("--json", action="store_true", help="Print a compact JSON summary with issue counts")
    parser.add_argument("--source-report", type=Path, help="Reconcile native objects with an export report")
    parser.add_argument("--pdf", type=Path, help="Check a rendered PDF against the slide roster and text")
    parser.add_argument(
        "--pdf-page-scope", choices=("auto", "visible", "all"), default="auto",
        help="Expect visible slides only or all slides (default: infer from PDF page count).",
    )
    parser.add_argument("--odp", type=Path, help="Check an Impress ODP round trip for lost transitions and animations")
    parser.add_argument("--receipt-out", type=Path, help="Atomically write a compact JSON receipt with input hashes")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.receipt_out is not None:
        inputs = {
            name: Path(path).expanduser()
            for name, path in (("pptx", args.pptx), ("pdf", args.pdf), ("odp", args.odp),
                               ("source_report", args.source_report))
            if path is not None
        }
        hashes = _input_hashes(inputs)
    report = audit_pptx_delivery(
        args.pptx, pdf=args.pdf, odp=args.odp, source_report=args.source_report, pdf_page_scope=args.pdf_page_scope,
    )
    if args.json or args.receipt_out is not None:
        summary = compact_report(report, pdf_requested=args.pdf is not None, odp_requested=args.odp is not None)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    else:
        # Keep the full report on stdout parseable as JSON.
        print(format_typography(report["typography"]), file=sys.stderr)
        if "source_reconciliation" in report:
            from pptx_delivery.source_reconcile import format_source_summary

            print(format_source_summary(report["source_reconciliation"]), file=sys.stderr)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.receipt_out is not None:
        try:
            _write_receipt(args.receipt_out.expanduser(), inputs, hashes, summary)
        except (OSError, ValueError) as exc:
            print(f"Cannot write delivery receipt {args.receipt_out}: {exc}", file=sys.stderr)
            return 1
    return 1 if report["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
