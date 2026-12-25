#!/usr/bin/env python3
"""
PPT Master - ODP Motion Delivery Checks

Compare the slide roster and visual effects with an Impress round trip.

Usage:
    python3 scripts/pptx_delivery_check.py <deck.pptx> --odp <render.odp>

Examples:
    python3 scripts/pptx_delivery_check.py deck.pptx --odp deck.odp --json

Dependencies:
    Standard library only.
"""

from __future__ import annotations

import zipfile
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

from . import issue


_ODF = "urn:oasis:names:tc:opendocument:xmlns:"
_ANIM = f"{{{_ODF}animation:1.0}}"
_DRAW = f"{{{_ODF}drawing:1.0}}"
_OFFICE = f"{{{_ODF}office:1.0}}"
_PRESENTATION = f"{{{_ODF}presentation:1.0}}"
_SMIL = f"{{{_ODF}smil-compatible:1.0}}"
_STYLE = f"{{{_ODF}style:1.0}}"
_EFFECTS = {_ANIM + tag for tag in ("animate", "animateColor", "animateMotion", "animateTransform", "set")}


def _has_transition(node: ET.Element) -> bool:
    # Legacy presentation:transition-type may describe advance timing only.
    keys = (
        _SMIL + "type", _SMIL + "transitionType",
        _PRESENTATION + "transition-style", _PRESENTATION + "transition-type",
    )
    return any(node.get(key, "") not in {"", "none", "manual", "automatic", "semi-automatic"} for key in keys)


def _page_motion(page: ET.Element, transition_styles: set[str]) -> tuple[bool, int]:
    # Impress can describe a single page transition in both the style and a filter.
    transition = _has_transition(page) or page.get(_DRAW + "style-name") in transition_styles
    page_ids = {page.get(_DRAW + "id"), page.get("{http://www.w3.org/XML/1998/namespace}id")}
    effects = 0
    pending = list(page)
    while pending:
        node = pending.pop()
        if not node.tag.startswith(_ANIM):
            continue
        if node.get(_PRESENTATION + "preset-id") or node.get(_PRESENTATION + "preset-class"):
            # Count an entire preset once, including any nested filters or behaviors.
            effects += 1
        elif node.tag == _ANIM + "transitionFilter":
            target = node.get(_SMIL + "targetElement")
            if not target or target in page_ids:
                transition = True
            else:
                effects += 1
        elif node.tag in _EFFECTS:
            effects += 1
        else:
            pending.extend(node)
    return transition, effects


def _read_pages(path: Path) -> list[tuple[bool, int]]:
    with zipfile.ZipFile(path) as archive, archive.open("content.xml") as stream:
        root = ET.parse(stream).getroot()
    slides = root.find(f"{_OFFICE}body/{_OFFICE}presentation")
    if root.tag != _OFFICE + "document-content" or slides is None:
        raise ValueError("Expected an ODP presentation in content.xml")
    transition_styles = {
        style.attrib[_STYLE + "name"]
        for style in root.iter(_STYLE + "style")
        if _STYLE + "name" in style.attrib
        and any(_has_transition(node) for node in style.findall(_STYLE + "drawing-page-properties"))
    }
    return [_page_motion(page, transition_styles) for page in slides.findall(_DRAW + "page")]


def check_odp(
    path: Path, slide_count: int, motion: dict,
    errors: list[dict[str, object]], advisories: list[dict[str, object]],
) -> dict[str, object]:
    """Compare motion per slide, allowing changes to the number of compound effects."""
    summary: dict[str, object] = {"path": str(path)}
    try:
        pages = _read_pages(path)
    except (ET.ParseError, EOFError, LookupError, OSError, RuntimeError, ValueError,
            zipfile.BadZipFile, zlib.error) as exc:
        errors.append(issue("odp_read_failed", f"Cannot inspect ODP {path}: {exc}"))
        return summary

    transition_slides = [i for i, (transition, _) in enumerate(pages, 1) if transition]
    animation_slides = [i for i, (_, count) in enumerate(pages, 1) if count]
    transitions = motion["transitions"]
    animations = motion["object_animations"]
    summary.update({
        "page_count": len(pages),
        "transition_count": len(transition_slides),
        "transition_slides": transition_slides,
        "animation_count": sum(count for _, count in pages),
        "animation_slides": animation_slides,
        "animations_per_slide": [count for _, count in pages],
        "pptx_transition_count": transitions["visual_effect_slide_count"],
        "pptx_animation_count": animations["effect_count"],
    })
    if len(pages) != slide_count:
        # An omitted page can shift all later comparisons.
        errors.append(issue(
            "odp_page_count_mismatch", f"ODP has {len(pages)} pages for {slide_count} slides.",
            page_count=len(pages), slide_count=slide_count,
        ))
        return summary

    extension_slides = set(transitions.get("extension_effect_slides", ()))
    instant_cut_slides = set(transitions.get("instant_cut_slides", ()))
    missing_transitions = sorted(set(transitions["visual_effect_slides"]) - set(transition_slides))
    hard_missing_transitions = [
        slide for slide in missing_transitions
        if slide not in extension_slides and slide not in instant_cut_slides
    ]
    extension_missing_transitions = [slide for slide in missing_transitions if slide in extension_slides]
    if hard_missing_transitions:
        errors.append(issue(
            "odp_transition_dropped",
            f"No transition survived the ODP round trip on slides {hard_missing_transitions}.",
            slides=hard_missing_transitions,
        ))
    if extension_missing_transitions:
        advisories.append(issue(
            "odp_extension_transition_unpreviewed",
            (
                "LibreOffice ODP round trip dropped PowerPoint extension transition(s) "
                f"on slides {extension_missing_transitions}; PPTX transition XML is valid."
            ),
            slides=extension_missing_transitions,
        ))

    missing_animations = sorted(set(animations["object_animation_slides"]) - set(animation_slides))
    if missing_animations:
        errors.append(issue(
            "odp_animation_dropped",
            f"No animation survived the ODP round trip on slides {missing_animations}.",
            slides=missing_animations,
        ))
    reduced = [
        row["slide"] for row in animations["per_slide"]
        if 0 < 2 * pages[row["slide"] - 1][1] < row["effects"]
    ]
    if reduced:
        advisories.append(issue(
            "odp_animation_count_reduced", "ODP retains fewer than half the PPTX effects on these slides.",
            slides=reduced,
        ))
    return summary
