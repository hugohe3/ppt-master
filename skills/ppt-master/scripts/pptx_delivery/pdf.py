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

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from copy import deepcopy
from itertools import groupby
from pathlib import Path
from types import ModuleType
from xml.etree import ElementTree as ET

from pptx_ooxml.ooxml import NS, _container_geometry, _remove_author_hidden_shapes, _text_containers
from pptx_to_svg.color_resolver import ColorPalette, resolve_color

from . import issue

_EDGE_TOLERANCE_PT = 3.0


def _normalized(text: str) -> str:
    # Ignore line wrapping, decorative symbols and case changes from all-caps styling.
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _has_rtl(text: str) -> bool:
    return any(
        "\u0590" <= c <= "\u08ff"
        or "\ufb50" <= c <= "\ufdff"
        or "\ufe70" <= c <= "\ufeff"
        for c in text
    )


def _rtl_normalized(text: str) -> str:
    """Normalize Arabic/Hebrew PDF extraction quirks (harakat, lam-alef, CMap dupes)."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    base = "".join(
        c for c in folded
        if c.isalnum() and unicodedata.category(c) != "Mn" and c != "\u0640"
    )
    # LibreOffice Cairo PDF ToUnicode maps Arabic lam-alef ligatures in visual
    # order (ال/أل/إل/آل) and occasionally duplicates consonants around marks.
    base = re.sub(r"ل[اأإآ]|[اأإآ]ل", "لا", base)
    return re.sub(r"(.)\1+", r"\1", base)


def _rtl_base_bag(text: str) -> Counter[str]:
    folded = unicodedata.normalize("NFKC", text).casefold()
    base = "".join(
        c for c in folded
        if c.isalnum() and unicodedata.category(c) != "Mn" and c != "\u0640"
    )
    return Counter(re.sub(r"[أإآ]", "ا", base))


def _rtl_run_present(
    key: str,
    text: str,
    owners: list[ET.Element],
    view: ET.Element,
    words: list[tuple],
    rtl_page_text: str,
) -> bool:
    """Verify RTL text when PDF extraction reorders diacritics or ligatures."""
    if not _has_rtl(text):
        return False
    rtl_key = _rtl_normalized(text)
    if rtl_key and rtl_page_text.count(rtl_key) >= len(owners):
        return True
    expected_bag = _rtl_base_bag(text)
    total = sum(expected_bag.values())
    if not total:
        return True
    # Group duplicate occurrences per owning shape so multiplicity is preserved.
    by_shape: dict[int, tuple[ET.Element, int]] = {}
    for shape in owners:
        sid = id(shape)
        by_shape[sid] = (shape, by_shape[sid][1] + 1 if sid in by_shape else 1)
    for shape, count in by_shape.values():
        bounds = _container_geometry(shape, view)
        if None not in bounds.values():
            sx0 = bounds["x"] * 0.75 - 20.0
            sy0 = bounds["y"] * 0.75 - 20.0
            sx1 = (bounds["x"] + bounds["width"]) * 0.75 + 20.0
            sy1 = (bounds["y"] + bounds["height"]) * 0.75 + 20.0
            box_words = [
                w[4] for w in words
                if w[2] >= sx0 and w[0] <= sx1 and w[3] >= sy0 and w[1] <= sy1
            ]
        else:
            box_words = [w[4] for w in words]
        box_bag = _rtl_base_bag("".join(box_words))
        scaled = Counter({ch: n * count for ch, n in expected_bag.items()})
        matched = sum((scaled & box_bag).values())
        if matched / (total * count) < 0.90:
            return False
    return True


def _page_text(words: list[tuple]) -> str:
    """Keep PDF output order for runs that wrap across text blocks."""
    return _normalized("".join(word[4] for word in words))


def _normalized_lines(lines: list[list[str]]) -> str:
    # Normalize before joining so a match cannot cross a line or column break.
    return "\n".join(_normalized("".join(line)) for line in lines)


def _block_text(words: list[tuple]) -> str:
    """Preserve native lines and downward wraps within a PDF text block."""
    blocks = []
    for _, top, _, bottom, text, block, line, _ in words:
        # Separate fragments at the same height can be other columns or late glyphs.
        # Only join a new line here if it starts below the previous word's center.
        if not blocks or block != last_block or (line != last_line and top < last_center):
            blocks.append([])
        blocks[-1].append(text)
        last_block, last_line, last_center = block, line, (top + bottom) / 2
    return _normalized_lines(blocks)


def _visual_text(words: list[tuple]) -> str:
    """Reassemble nearby words on the same visual line, independent of PDF draw order."""
    lines = []
    active = {}
    for left, top, right, bottom, text in sorted(word[:5] for word in words):
        center, height = (top + bottom) / 2, bottom - top
        # Sweep left to right. A gap wider than the last word's height ends a line.
        active = {i: edge for i, edge in active.items() if edge[0] >= left}
        for i, (_, last_center, last_height) in active.items():
            # Font substitution can change box heights and extracted line IDs.
            if abs(center - last_center) <= min(height, last_height) / 3:
                break
        else:
            i = len(lines)
            lines.append([])
        lines[i].append(text)
        active[i] = (right + height, center, height)
    return _normalized_lines(lines)


def _matches_arch_outline(view, shape, paths, glyphs, palette: ColorPalette | None = None):
    """Look for a filled glyph path in the expected position and authored ink."""
    warp = shape.find("p:txBody/a:bodyPr/a:prstTxWarp", NS)
    if warp is None or warp.get("prst") not in ("textArchUp", "textArchDown"):
        return False
    # A compound outline cannot identify individual runs of differing styles.
    if len(shape.findall(".//a:r", NS)) != 1:
        return False
    fill = shape.find(".//a:r/a:rPr/a:solidFill", NS)
    if fill is None or len(fill) != 1:
        return False
    hex_color, alpha = resolve_color(fill[0], palette, strict=False)
    if hex_color is None or alpha <= 0:
        return False
    try:
        rgb = bytes.fromhex(hex_color[1:])
    except ValueError:
        return False
    bounds = _container_geometry(shape, view)
    if None in bounds.values() or len(rgb) != 3:
        return False
    x, y, w, h = (bounds[k] * .75 for k in ("x", "y", "width", "height"))
    for i, path in enumerate(paths):
        color = path.get("fill")
        if not color or len(color) != 3 or any(abs(a * 255 - b) > 1 for a, b in zip(color, rgb)):
            continue
        box = path["rect"]
        items = path["items"]
        # Independent glyphs form distinct subpaths. A nearby divider, solid
        # polygon or single decorative curve cannot account for a whole label.
        contours = 1 + sum(a[-1] != b[1] for a, b in zip(items, items[1:]))
        if (box.width > 0 and box.height > 0 and x - 3 <= box.x0 and box.x1 <= x + w + 3
                and y - .25*h <= box.y0 and box.y1 <= y + 1.25*h
                and contours >= glyphs and len(items) >= max(4, 3 * glyphs)
                and path.get("fill_opacity", 1) > 0):
            paths.pop(i)
            return True
    return False


def _rendered_lines(words: list[tuple]):
    """Yield contiguous lines in PDF order, preserving number punctuation."""
    for (block, _), group in groupby(words, key=lambda word: word[5:7]):
        row = list(group)
        text = unicodedata.normalize("NFKC", "".join(w[4] for w in row)).replace(" ", "")
        left, right = min(w[0] for w in row), max(w[2] for w in row)
        top, bottom = min(w[1] for w in row), max(w[3] for w in row)
        yield block, text, left, right, top, bottom - top


def _rendered_orphans(words: list[tuple], examples: dict[str, str]) -> list[str]:
    """Find a single stranded Han character after reflow of one native run."""
    found = []
    previous = None
    for _, raw, left, right, top, line_height in _rendered_lines(words):
        text = _normalized(raw)
        if previous and len(text) == 1 and "\u4e00" <= text <= "\u9fff":
            head, x0, x1, y, height = previous
            # A renderer can start a new PDF block for the last line. Require
            # adjacent, aligned lines and the complete authored phrase to match.
            if (len(head) >= 7 and head + text in examples and x0 <= (left + right) / 2 <= x1
                    and .55 * height <= top - y <= 1.8 * height and .65 * height <= line_height <= 1.5 * height):
                found.append(examples[head + text])
        previous = (text, left, right, top, line_height)
    return found


def _single_line_figure(shape: ET.Element, text: str) -> str:
    """Keep punctuation and short units in authored, non-wrapping figures."""
    if not any(c.isdecimal() for c in text):
        return ""
    value = unicodedata.normalize("NFKC", text).strip()
    if not re.fullmatch(r"[+−-]?[$€£¥]?\d+(?:[.,]\d+)* *[%‰°A-Za-z\u4e00-\u9fff]{0,4}", value):
        return ""
    if (shape.find("p:txBody/a:bodyPr[@wrap='none']", NS) is None
            or len(shape.findall("p:txBody/a:p", NS)) != 1
            or shape.find("p:txBody/a:p/a:br", NS) is not None
            or shape.find("p:txBody/a:p/a:fld", NS) is not None):
        return ""
    return value.replace(" ", "")


def _split_figures(words: list[tuple], labels: dict[str, str]) -> list[str]:
    """Match aligned, adjacent PDF lines within one block to a single label."""
    if not labels:
        return []
    whole = set()
    split = []
    previous = None
    for block, text, left, right, top, line_height in _rendered_lines(words):
        whole.add(text)
        if previous is not None:
            number, head, x0, x1, y, height = previous
            if (block == number and head + text in labels
                    and .5 * height <= top - y <= 1.6 * height
                    and max(x0, left) < min(x1, right)):
                split.append(head + text)
        previous = (block, text, left, right, top, line_height)
    return [labels[key] for key in split if key not in whole]


def _missing_text(
    slide: ET.Element,
    words: list[tuple],
    *,
    pdf_page=None,
    outlined=None,
    orphans=None,
    figures=None,
    palette: ColorPalette | None = None,
) -> list[str]:
    view = deepcopy(slide)
    _remove_author_hidden_shapes(view)
    expected: Counter[str] = Counter()
    examples: dict[str, str] = {}
    labels: dict[str, str] = {}
    owners: dict[str, list[ET.Element]] = {}
    for shape in _text_containers(view):
        if shape.find(".//c:chart", NS) is not None:
            continue
        # Static runs include table cells. Field values may change during rendering.
        visible = []
        for run in shape.iterfind(".//a:r", NS):
            if (
                run.find("a:rPr/a:noFill", NS) is not None
                or run.find("a:rPr/a:solidFill/*/a:alpha[@val='0']", NS) is not None
            ):
                continue
            text = run.findtext("a:t", default="", namespaces=NS)
            visible.append(text)
            key = _normalized(text)
            if key:
                expected[key] += 1
                examples[key] = text
                owners.setdefault(key, []).append(shape)
        if figures is not None:
            label = "".join(visible)
            if value := _single_line_figure(shape, label):
                labels[value] = label

    if figures is not None:
        figures.extend(_split_figures(words, labels))
    if orphans is not None:
        orphans.extend(_rendered_orphans(words, examples))
    # Retry only misses. Each reading must supply the full count for a key on its own.
    missing = list(expected)
    for read in (_page_text, _block_text, _visual_text):
        if not missing:
            break
        actual = read(words)
        missing = [key for key in missing if actual.count(key) < expected[key]]
    if missing:
        rtl_page = _rtl_normalized("".join(word[4] for word in words))
        missing = [
            key for key in missing
            if not _rtl_run_present(key, examples[key], owners[key], view, words, rtl_page)
        ]
    if missing and pdf_page is not None and outlined is not None and view.find(".//a:prstTxWarp", NS) is not None:
        paths = list(pdf_page.get_drawings())
        for key in missing.copy():
            if expected[key] == 1 and _matches_arch_outline(
                view, owners[key][0], paths, len(key), palette=palette,
            ):
                missing.remove(key)
                outlined.append(examples[key])
    return [examples[key] for key in missing]


def _has_tracked_translucent_text(slide: ET.Element, missing: list[str], palette: ColorPalette | None) -> bool:
    """Identify a possible render clip without changing the missing-text verdict."""
    samples = set(missing)
    for run in slide.iterfind(".//a:r", NS):
        if run.findtext("a:t", namespaces=NS) not in samples:
            continue
        props = run.find("a:rPr", NS)
        if props is None:
            continue
        color = props.find("a:solidFill/*", NS)
        if color is None:
            continue
        try:
            _, alpha = resolve_color(color, palette, strict=False)
            if int(props.get("spc", "0")) > 0 and 0 < alpha < 1:
                return True
        except ValueError:
            continue
    return False


def _check_page(
    index,
    words,
    bounds,
    slide,
    errors,
    page,
    advisories,
    palette: ColorPalette | None = None,
) -> None:
    replacements = sum(word[4].count("\ufffd") for word in words)
    if replacements:
        errors.append(issue(
            "pdf_replacement_character",
            f"PDF page {index} contains U+FFFD replacement characters.",
            page=index, count=replacements,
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
        outlined = []
        orphans = []
        figures = []
        missing = _missing_text(slide, words, pdf_page=page, outlined=outlined,
                                orphans=orphans, figures=figures, palette=palette)
        if figures:
            advisories.append(issue(
                "pdf_figure_wrap",
                f"PDF page {index} splits a non-wrapping number or unit. Check the rendered label.",
                page=index, count=len(figures), samples=list(dict.fromkeys(figures))[:3],
            ))
        if orphans:
            advisories.append(issue(
                "pdf_cjk_orphan_wrap",
                f"PDF page {index} wraps a single Han character onto its own line. Check the rendered copy.",
                page=index, count=len(orphans), samples=list(dict.fromkeys(orphans))[:3],
            ))
        if outlined:
            advisories.append(issue(
                "pdf_outlined_arch",
                f"PDF page {index} has outlines matching arched text. Check glyphs visually.",
                page=index, outlined=outlined,
            ))
        if missing:
            message = f"PDF page {index} lacks extractable slide text."
            if _has_tracked_translucent_text(slide, missing, palette):
                message += " Check for clipping of translucent text with letter spacing. Try opaque fill or zero tracking."
            errors.append(issue(
                "pdf_missing_text",
                message,
                page=index, missing=missing,
            ))


def load_pymupdf() -> ModuleType | None:
    """Load the optional PDF engine under its current or legacy package name."""
    try:
        try:
            import pymupdf
        except ImportError:
            import fitz as pymupdf  # PyMuPDF 1.23
    except (ImportError, OSError):
        return None
    tools = getattr(pymupdf, "TOOLS", None)
    if tools is not None and hasattr(tools, "mupdf_display_errors"):
        tools.mupdf_display_errors(False)
    return pymupdf


def check_pdf(
    path: Path,
    slides: list[ET.Element],
    errors: list[dict[str, object]],
    advisories: list[dict[str, object]],
    *,
    palettes: Sequence[ColorPalette | None] | None = None,
) -> None:
    """Check page count, replacement characters, word bounds and static slide text."""
    pymupdf = load_pymupdf()
    if pymupdf is None:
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
                palette = (
                    palettes[index - 1]
                    if aligned and palettes is not None and index - 1 < len(palettes)
                    else None
                )
                _check_page(
                    index, words, bounds, slides[index - 1] if aligned else None,
                    errors, page, advisories, palette=palette,
                )
    except (OSError, RuntimeError, ValueError, engine_error) as exc:
        errors.append(issue("pdf_read_failed", f"Cannot inspect PDF {path}: {exc}"))
