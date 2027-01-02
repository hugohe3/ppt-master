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
_ARABIC_POSITION_RE = re.compile(r"[\u064b٠-٩۰-۹]")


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


def _rtl_normalized(text: str, *, extracted: bool = False) -> str:
    """Account for Cairo's visual lam-alef, shadda and tanwin mappings."""
    text = unicodedata.normalize("NFKC", text)
    if extracted:
        # A duplicated Arabic consonant straddles the shadda. Never collapse
        # ordinary doubled letters, or change the authored spelling.
        text = re.sub(r"([ء-غف-ي])\u0651\1", r"\1", text)
        text = re.sub(r"(?<!\w)ا([ء-غف-ي]+)\u064b(?!\w)", r"\1ا", text)
    return re.sub(r"ل[اأإآ]|[اأإآ]ل", "لا", _normalized(text).replace("\u0640", ""))


def _positioned_rtl_words(words: list[tuple], page) -> list[tuple]:
    """Recover Cairo glyph order from the PDF itself, independently of the slide values."""
    # PyMuPDF's word extraction can detach an alef from its tanwin or
    # return Arabic-Indic digits in descending x order. Never guess from
    # the expected number, or change the order of distinct digit strings.
    lines = {}
    for index, word in enumerate(words):
        lines.setdefault(word[5:7], []).append(index)
    result = words.copy()
    for block in page.get_text("rawdict", flags=0)["blocks"]:
        for number, line in enumerate(block.get("lines", ())):
            indices = lines.get((block["number"], number))
            if not indices or line["dir"] != (1, 0):
                continue
            glyphs = [(c["c"], c["origin"][0]) for span in line["spans"] for c in span["chars"]
                      if not c.get("synthetic")]
            text = "".join(c for c, _ in glyphs)
            if len(text) != len(glyphs) or not _ARABIC_POSITION_RE.search(text):
                continue
            original = " ".join(words[i][4] for i in indices)
            if (re.findall(r"\d+", text) != re.findall(r"\d+", original)
                    or _normalized(text).replace("ا", "") != _normalized(original).replace("ا", "")):
                continue
            # A detached alef and its mark share the exact same glyph origin.
            marks = {x: i for i, (c, x) in enumerate(glyphs) if c == "\u064b"}
            chars = list(text)
            for i, (c, x) in enumerate(glyphs):
                if c == "ا" and x in marks and marks[x] > i + 1:
                    chars[i] = ""
                    chars[marks[x]] += c
            for match in re.finditer(r"[٠-٩۰-۹]{2,}", text):
                start, end = match.span()
                if all(glyphs[j][1] > glyphs[j + 1][1] for j in range(start, end - 1)):
                    chars[start:end] = reversed(chars[start:end])
            tokens = "".join(chars).split()
            if len(tokens) == len(indices):
                for i, token in zip(indices, tokens):
                    result[i] = (*words[i][:4], token, *words[i][5:])
    return result


def _rtl_run_present(
    text: str,
    shape: ET.Element,
    view: ET.Element,
    words: list[tuple],
    consumed: set[int],
) -> bool:
    """Consume a matching span of PDF words at this run's slide position."""
    bounds = _container_geometry(shape, view)
    indices = [i for i in range(len(words)) if i not in consumed]
    if None not in bounds.values():
        x, y, width, height = (bounds[k] * .75 for k in ("x", "y", "width", "height"))
        # Prefer the closest match when tolerance bands on adjacent boxes overlap.
        distances = {}
        for i in indices:
            left, top, right, bottom = words[i][:4]
            dx = (left + right - width) / 2 - x
            dy = (top + bottom - height) / 2 - y
            if abs(dx) <= width / 2 + _EDGE_TOLERANCE_PT and abs(dy) <= height / 2 + _EDGE_TOLERANCE_PT:
                distances[i] = dx * dx + dy * dy
        indices = list(distances)
        starts = sorted(range(len(indices)), key=lambda i: distances[indices[i]])
    else:
        starts = range(len(indices))

    expected = _rtl_normalized(text)
    numbers = re.findall(r"\d+", unicodedata.normalize("NFKC", text))
    for start in starts:
        fragments = []
        for end in range(start, len(indices)):
            fragments.append(words[indices[end]][4])
            candidate = " ".join(fragments)
            # Compare complete Unicode decimal runs before punctuation or
            # whitespace removal can merge digits or turn a suffix into a hit.
            actual = re.findall(r"\d+", unicodedata.normalize("NFKC", candidate))
            if actual != numbers[:len(actual)]:
                break
            corrected = _rtl_normalized(candidate, extracted=True)
            if actual == numbers and (
                corrected == expected
                or _rtl_normalized(candidate) == expected
                # Visual-order words may run left to right in the PDF. Never
                # reverse the numeric evidence used to qualify this span.
                or _rtl_normalized(" ".join(reversed(fragments)), extracted=True) == expected
            ):
                consumed.update(indices[start:end + 1])
                return True
            if len(corrected) >= len(expected):
                break
    return False


def _static_text_runs(shape: ET.Element):
    """Keep the numeric sequence of an RTL line intact across formatting changes."""
    for paragraph in shape.iterfind(".//a:p", NS):
        properties = paragraph.find("a:pPr", NS)
        right_to_left = properties is not None and properties.get("rtl") in {"1", "true"}
        # Explicit breaks, fields and inline formulas separate static text.
        for is_run, group in groupby(paragraph, key=lambda node: node.tag == f"{{{NS['a']}}}r"):
            if not is_run:
                continue
            texts = [
                run.findtext("a:t", default="", namespaces=NS) for run in group
                if run.find("a:rPr/a:noFill", NS) is None
                and run.find("a:rPr/a:solidFill/*/a:alpha[@val='0']", NS) is None
            ]
            if right_to_left or any(map(_has_rtl, texts)):
                yield "".join(texts), True
            else:
                for text in texts:
                    yield text, False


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
    rtl_runs: list[tuple[str, ET.Element, str]] = []
    for shape in _text_containers(view):
        if shape.find(".//c:chart", NS) is not None:
            continue
        # Static runs include table cells. Field values may change during rendering.
        visible = []
        for text, rtl in _static_text_runs(shape):
            visible.append(text)
            key = _normalized(text)
            if key:
                expected[key] += 1
                examples[key] = text
                owners.setdefault(key, []).append(shape)
                if rtl:
                    rtl_runs.append((key, shape, text))
        if figures is not None:
            label = "".join(visible)
            if value := _single_line_figure(shape, label):
                labels[value] = label

    if figures is not None:
        figures.extend(_split_figures(words, labels))
    if orphans is not None:
        orphans.extend(_rendered_orphans(words, examples))
    # Page-wide substring matches cannot prove which RTL box supplied a word.
    positional = Counter(key for key, _, _ in rtl_runs)
    missing = [key for key in expected if expected[key] > positional[key]]
    for read in (_page_text, _block_text, _visual_text):
        if not missing:
            break
        actual = read(words)
        missing = [key for key in missing if actual.count(key) < expected[key]]
    if rtl_runs:
        if pdf_page is not None and any(_ARABIC_POSITION_RE.search(text) for _, _, text in rtl_runs):
            words = _positioned_rtl_words(words, pdf_page)
        consumed: set[int] = set()
        absent = set(missing)
        for key, shape, text in rtl_runs:
            if not _rtl_run_present(text, shape, view, words, consumed):
                absent.add(key)
        missing = [key for key in expected if key in absent]
    if missing and pdf_page is not None and outlined is not None and view.find(".//a:prstTxWarp", NS) is not None:
        paths = list(pdf_page.get_drawings())
        for key in missing.copy():
            if key in positional and re.search(r"\d", key):
                continue  # Outline counts cannot establish the value or order of RTL numbers.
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
    *,
    slide_index: int | None,
    palette: ColorPalette | None = None,
) -> None:
    location = {"page": index}
    if slide_index is not None:
        location["slide_index"] = slide_index
    replacements = sum(word[4].count("\ufffd") for word in words)
    if replacements:
        errors.append(issue(
            "pdf_replacement_character",
            f"PDF page {index} contains U+FFFD replacement characters.",
            **location, count=replacements,
        ))
    for x0, y0, x1, y1, word, *_ in words:
        overflow = max(bounds.x0 - x0, bounds.y0 - y0, x1 - bounds.x1, y1 - bounds.y1)
        if overflow > _EDGE_TOLERANCE_PT:
            errors.append(issue(
                "pdf_text_out_of_bounds",
                f"Text extends {overflow:.1f} pt beyond PDF page {index}.",
                **location, text=word, bbox=[x0, y0, x1, y1],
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
                **location, count=len(figures), samples=list(dict.fromkeys(figures))[:3],
            ))
        if orphans:
            advisories.append(issue(
                "pdf_cjk_orphan_wrap",
                f"PDF page {index} wraps a single Han character onto its own line. Check the rendered copy.",
                **location, count=len(orphans), samples=list(dict.fromkeys(orphans))[:3],
            ))
        if outlined:
            advisories.append(issue(
                "pdf_outlined_arch",
                f"PDF page {index} has outlines matching arched text. Check glyphs visually.",
                **location, outlined=outlined,
            ))
        if missing:
            message = f"PDF page {index} lacks extractable slide text."
            if _has_tracked_translucent_text(slide, missing, palette):
                message += " Check for clipping of translucent text with letter spacing. Try opaque fill or zero tracking."
            errors.append(issue(
                "pdf_missing_text",
                message,
                **location, missing=missing,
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


def resolve_pdf_page_map(
    slide_count: int, hidden_slides: list[int], pdf_page_count: int, *, expected_scope: str = "auto",
) -> tuple[str, list[int]]:
    """Map PDF pages to 1-based presentation positions without guessing missing slides."""
    if expected_scope not in {"auto", "visible", "all"}:
        raise ValueError(f"Unknown PDF page scope: {expected_scope}")
    hidden = set(hidden_slides)
    if len(hidden) != len(hidden_slides) or any(i < 1 or i > slide_count for i in hidden):
        raise ValueError("Invalid hidden slide roster.")
    indices = range(1, slide_count + 1)
    if pdf_page_count > 0:
        if expected_scope != "visible" and pdf_page_count == slide_count:
            return "all", list(indices)
        if expected_scope != "all" and pdf_page_count == slide_count - len(hidden):
            return "visible", [i for i in indices if i not in hidden]
    raise ValueError(
        f"PDF has {pdf_page_count} pages for {slide_count} slides "
        f"({len(hidden)} hidden, requested scope: {expected_scope})."
    )


def check_pdf(
    path: Path,
    slides: list[ET.Element],
    errors: list[dict[str, object]],
    advisories: list[dict[str, object]],
    *,
    palettes: Sequence[ColorPalette | None] | None = None,
    hidden_slides: list[int] | None = None,
    page_scope: str = "auto",
) -> dict:
    """Check PDF content and return the verified page correspondence when available."""
    pymupdf = load_pymupdf()
    if pymupdf is None:
        advisories.append(issue(
            "pdf_unavailable", "PDF checks skipped. Install PyMuPDF to enable --pdf.",
        ))
        return {}

    # Avoid substituting glyph IDs for U+FFFD where the PDF lacks Unicode mappings.
    flags = pymupdf.TEXTFLAGS_WORDS & ~getattr(pymupdf, "TEXT_USE_CID_FOR_UNKNOWN_UNICODE", 0)
    engine_error = getattr(getattr(pymupdf, "mupdf", None), "FzErrorBase", RuntimeError)
    try:
        with pymupdf.open(str(path)) as doc:
            if not doc.is_pdf or doc.needs_pass:
                raise ValueError("Provide an unencrypted PDF")
            result = {"pdf_page_count": len(doc)}
            try:
                scope, indices = resolve_pdf_page_map(
                    len(slides), hidden_slides or [], len(doc), expected_scope=page_scope,
                )
            except ValueError as exc:
                # Still inspect PDF-only defects, but never assume a shifted text match.
                indices = []
                errors.append(issue(
                    "pdf_page_count_mismatch", str(exc),
                    page_count=len(doc), slide_count=len(slides),
                ))
            else:
                result.update(page_scope=scope, pdf_slide_indices=indices)
            for index, page in enumerate(doc, start=1):
                # Default extraction clips off-page glyphs. Word boxes are unrotated.
                words = page.get_text("words", clip=pymupdf.INFINITE_RECT(), flags=flags)
                bounds = page.rect * page.derotation_matrix
                slide_index = indices[index - 1] if indices else None
                palette = None
                if slide_index is not None and palettes is not None and slide_index <= len(palettes):
                    palette = palettes[slide_index - 1]
                _check_page(
                    index, words, bounds, slides[slide_index - 1] if slide_index is not None else None,
                    errors, page, advisories, slide_index=slide_index, palette=palette,
                )
            return result
    except (OSError, RuntimeError, ValueError, engine_error) as exc:
        errors.append(issue("pdf_read_failed", f"Cannot inspect PDF {path}: {exc}"))
        return {}
