#!/usr/bin/env python3
"""
PPT Master - Rendered PDF Delivery Checks

Compare a rendered PDF with slide text in presentation order.

Usage:
    python3 scripts/pptx_delivery_check.py <deck.pptx> --pdf <render.pdf>

Examples:
    python3 scripts/pptx_delivery_check.py deck.pptx --pdf deck.pdf --json

Dependencies:
    PyMuPDF (optional, loaded only for --pdf)
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx_ooxml.ooxml import NS, _remove_author_hidden_shapes, _text_containers

from . import issue

_EDGE_TOLERANCE_PT = 3.0


def _normalized(text: str) -> str:
    # Ignore line wrapping, decorative symbols and case changes from all-caps styling.
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _missing_text(slide: ET.Element, rendered: str) -> list[str]:
    view = deepcopy(slide)
    _remove_author_hidden_shapes(view)
    expected: Counter[str] = Counter()
    examples: dict[str, str] = {}
    for shape in _text_containers(view):
        if shape.find(".//c:chart", NS) is not None:
            continue
        # Static runs include table cells. Field values may change during rendering.
        for run in shape.iterfind(".//a:r", NS):
            if (
                run.find("a:rPr/a:noFill", NS) is not None
                or run.find("a:rPr/a:solidFill/*/a:alpha[@val='0']", NS) is not None
            ):
                continue
            text = run.findtext("a:t", default="", namespaces=NS)
            key = _normalized(text)
            if key:
                expected[key] += 1
                examples[key] = text
    actual = _normalized(rendered)
    return [examples[key] for key, count in expected.items() if actual.count(key) < count]


def _check_page(index, words, bounds, slide, errors) -> None:
    text = "".join(word[4] for word in words)
    if "\ufffd" in text:
        errors.append(issue(
            "pdf_replacement_character",
            f"PDF page {index} contains U+FFFD replacement characters.",
            page=index, count=text.count("\ufffd"),
        ))
    for x0, y0, x1, y1, word, *_ in words:
        overflow = max(bounds.x0 - x0, bounds.y0 - y0, x1 - bounds.x1, y1 - bounds.y1)
        if overflow > _EDGE_TOLERANCE_PT:
            errors.append(issue(
                "pdf_text_out_of_bounds",
                f"Text extends {overflow:.1f} pt beyond PDF page {index}.",
                page=index, text=word, bbox=[x0, y0, x1, y1],
            ))
    if slide is not None:
        missing = _missing_text(slide, text)
        if missing:
            errors.append(issue(
                "pdf_missing_text",
                f"PDF page {index} lacks extractable slide text.",
                page=index, missing=missing,
            ))


def check_pdf(
    path: Path,
    slides: list[ET.Element],
    errors: list[dict[str, object]],
    advisories: list[dict[str, object]],
) -> None:
    """Check page count, replacement characters, word bounds and static slide text."""
    try:
        try:
            import pymupdf
        except ImportError:
            import fitz as pymupdf  # PyMuPDF 1.23
    except (ImportError, OSError):
        advisories.append(issue(
            "pdf_unavailable", "PDF checks skipped. Install PyMuPDF to enable --pdf.",
        ))
        return

    # Avoid substituting glyph IDs for U+FFFD where the PDF lacks Unicode mappings.
    flags = pymupdf.TEXTFLAGS_WORDS & ~getattr(pymupdf, "TEXT_USE_CID_FOR_UNKNOWN_UNICODE", 0)
    engine_error = getattr(getattr(pymupdf, "mupdf", None), "FzErrorBase", RuntimeError)
    try:
        with pymupdf.open(str(path)) as doc:
            if not doc.is_pdf or doc.needs_pass:
                raise ValueError("Provide an unencrypted PDF")
            aligned = len(doc) == len(slides)
            if not aligned:
                errors.append(issue(
                    "pdf_page_count_mismatch",
                    f"PDF has {len(doc)} pages for {len(slides)} slides.",
                    page_count=len(doc), slide_count=len(slides),
                ))
            for index, page in enumerate(doc, start=1):
                # Default extraction clips off-page glyphs. Word boxes are unrotated.
                words = page.get_text("words", clip=pymupdf.INFINITE_RECT(), flags=flags)
                bounds = page.rect * page.derotation_matrix
                # One omitted page can shift every subsequent correspondence.
                _check_page(index, words, bounds, slides[index - 1] if aligned else None, errors)
    except (OSError, RuntimeError, ValueError, engine_error) as exc:
        errors.append(issue("pdf_read_failed", f"Cannot inspect PDF {path}: {exc}"))
