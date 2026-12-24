"""DrawingML <p:txBody> -> SVG <text> conversion.

Reverse of svg_to_pptx/drawingml/elements.py convert_text.

Strategy (v1):
- Each <a:p> paragraph emits one <text> element (one line of baseline).
  Multiple <a:r> runs in one paragraph become <tspan>s sharing the text
  element's x.
- Vertical layout: y of first paragraph is determined by anchor (t/ctr/b)
  and tIns/bIns. Subsequent paragraphs stack downward with line height
  derived from the largest font in the paragraph * 1.2 (default leading).
- Horizontal layout: text-anchor follows pPr@algn. x is computed from the
  text frame plus lIns/rIns and the alignment.
- No automatic word wrap (PPT's wrap is layout-time; v1 trusts the existing
  text frame width and emits text as-is). a:br produces an explicit linebreak.
- Bullet points (a:buChar / a:buAutoNum) are rendered as literal prefixes
  so the visual lands without relying on PowerPoint list semantics.

Missing run attributes fall back to paragraph, list, shape and document defaults.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable
from unicodedata import east_asian_width
from xml.etree import ElementTree as ET

from hyperlink_contract import SOURCE_HREF_ATTR
from svg_to_pptx.drawingml.text_baseline import drawingml_text_baseline_offset
from svg_to_pptx.drawingml.utils import PROJECT_TEXT_IMAGE_FILL_ATTR, detect_text_lang, is_cjk_char

from .color_resolver import ColorPalette, find_color_elem, resolve_color
from .emu_units import (
    NS, Xfrm, fmt_num, emu_to_px, format_ooxml_alpha,
    hundredths_pt_to_px, ooxml_bool,
)
from .fill_to_svg import resolve_fill
from .formula_import import FormulaImport


# ---------------------------------------------------------------------------
# Defaults (matches DrawingML spec)
# ---------------------------------------------------------------------------

# Default body insets when bodyPr omits them: 0.1 inch left/right, 0.05 top/bot.
DEFAULT_INSETS_EMU = {"l": 91440, "t": 45720, "r": 91440, "b": 45720}

# Default font size = 1800 (= 18 pt = 24 px). Spec is actually 1800 (18pt).
DEFAULT_FONT_SIZE_PX = 24.0
DEFAULT_LINE_HEIGHT_RATIO = 1.2  # leading multiplier
DEFAULT_FILL_HEX = "#000000"


@dataclass
class TextRun:
    """A single run with resolved style + text."""

    text: str
    font_size_px: float
    font_family: str  # full font-family stack (latin, ea fallback joined)
    fill: str
    fill_opacity: float = 1.0
    defs: list[str] = field(default_factory=list)
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strikethrough: bool = False
    letter_spacing_px: float = 0.0
    is_break: bool = False  # marks an a:br within a paragraph
    hyperlink_href: str | None = None
    formula_latex: str | None = None
    font_faces: dict[str, str] = field(default_factory=dict)
    baseline_shifted: bool = False


HyperlinkResolver = Callable[[str, str], str | None]
InlineFormulaResolver = Callable[[ET.Element], tuple[FormulaImport | None, str]]
TextDiagnosticSink = Callable[[str, str, str], None]


class TextImportError(ValueError):
    """Report malformed DrawingML text in strict import mode."""


@dataclass
class TextParagraph:
    """One <a:p>: a list of runs sharing alignment + level."""

    runs: list[TextRun] = field(default_factory=list)
    align: str = "l"  # l / ctr / r / just / dist
    level: int = 0
    indent_px: float = 0.0
    margin_left_px: float = 0.0
    line_height_ratio: float = DEFAULT_LINE_HEIGHT_RATIO
    line_spacing_px: float | None = None
    space_before_px: float = 0.0
    space_after_px: float = 0.0
    empty_line_font_size_px: float = DEFAULT_FONT_SIZE_PX
    bullet_prefix: str = ""  # rendered prefix like '• ' or '1. '
    bullet_fill: str | None = None
    bullet_fill_opacity: float = 1.0


@dataclass
class TextResult:
    """Resolved text body ready for SVG emission.

    `svg` is one or more <text> elements, already absolutely positioned
    inside the slide coordinate system. `defs` holds text gradient fills.
    `frame` carries the source box used by separately positioned vertical text.
    """

    svg: str = ""
    defs: list[str] = field(default_factory=list)
    contains_inline_formula: bool = False
    frame: tuple[float, float, float, float] | None = None


VERTICAL_TEXT_MODES = {"eaVert", "vert", "wordArtVert", "wordArtVertRtl"}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def convert_txbody(
    tx_body: ET.Element | None,
    xfrm: Xfrm,
    palette: ColorPalette | None,
    *,
    theme_fonts: dict[str, str] | None = None,
    slide_number: int | None = None,
    default_fill: str = DEFAULT_FILL_HEX,
    default_font_size_px: float = DEFAULT_FONT_SIZE_PX,
    fallback_lst_styles: tuple[ET.Element, ...] = (),
    fallback_run_props: tuple[ET.Element, ...] = (),
    default_text_styles: tuple[ET.Element, ...] = (),
    id_prefix: str = "txt",
    id_seq: list[int] | None = None,
    hyperlink_resolver: HyperlinkResolver | None = None,
    inline_formula_resolver: InlineFormulaResolver | None = None,
    strict: bool = False,
    diagnostic_sink: TextDiagnosticSink | None = None,
) -> TextResult:
    """Convert <p:txBody> under the given shape geometry to SVG <text>(s)."""
    if tx_body is None:
        return TextResult()

    body_pr = tx_body.find("a:bodyPr", NS)
    paragraphs = _parse_paragraphs(
        tx_body, palette, theme_fonts or {}, default_fill=default_fill,
        default_font_size_px=default_font_size_px,
        fallback_lst_styles=fallback_lst_styles,
        fallback_run_props=fallback_run_props,
        default_text_styles=default_text_styles,
        slide_number=slide_number, id_prefix=id_prefix, id_seq=id_seq,
        hyperlink_resolver=hyperlink_resolver,
        inline_formula_resolver=inline_formula_resolver,
        strict=strict,
        diagnostic_sink=diagnostic_sink,
    )
    if not paragraphs or not _has_visible_text(paragraphs):
        return TextResult()
    _apply_norm_autofit(body_pr, paragraphs)

    # Insets + anchor + wrap
    lins = _read_emu_attr(body_pr, "lIns", DEFAULT_INSETS_EMU["l"])
    tins = _read_emu_attr(body_pr, "tIns", DEFAULT_INSETS_EMU["t"])
    rins = _read_emu_attr(body_pr, "rIns", DEFAULT_INSETS_EMU["r"])
    bins = _read_emu_attr(body_pr, "bIns", DEFAULT_INSETS_EMU["b"])
    anchor = body_pr.attrib.get("anchor", "t") if body_pr is not None else "t"
    wrap_mode = body_pr.attrib.get("wrap", "square") if body_pr is not None else "square"
    # DrawingML defaults to overflow: a fixed frame does not hide later lines.
    clip_vertical = (
        body_pr is not None
        and body_pr.attrib.get("vertOverflow") in {"clip", "ellipsis"}
    )
    respect_edge_spacing = (
        body_pr is not None
        and body_pr.attrib.get("spcFirstLastPara") in {"1", "true"}
    )

    inner_x = xfrm.x + lins
    inner_y = xfrm.y + tins
    inner_w = max(xfrm.w - lins - rins, 1.0)
    inner_h = max(xfrm.h - tins - bins, 1.0)

    # Pre-wrap each paragraph into concrete display lines.
    wrap_width = inner_w if wrap_mode == "square" else float("inf")
    para_lines: list[list[list[TextRun]]] = [
        _wrap_paragraph_into_lines(p, wrap_width) for p in paragraphs
    ]

    # Pre-compute heights to support anchor=ctr / b
    para_heights = [
        _paragraph_height_from_lines(p, lines)
        for p, lines in zip(paragraphs, para_lines)
    ]
    space_before = [paragraph.space_before_px for paragraph in paragraphs]
    space_after = [paragraph.space_after_px for paragraph in paragraphs]
    if not respect_edge_spacing:
        space_before[0] = 0.0
        space_after[-1] = 0.0
    total_h = sum(
        before + height + after
        for before, height, after in zip(
            space_before,
            para_heights,
            space_after,
        )
    )
    anchor_space = inner_h - total_h
    # Overflow stays anchored: centered text grows both ways, bottom text up.
    # Explicit clipping keeps the leading lines inside the frame instead.
    if clip_vertical:
        anchor_space = max(0.0, anchor_space)
    if anchor == "ctr":
        cursor_y = inner_y + anchor_space / 2.0
    elif anchor == "b":
        cursor_y = inner_y + anchor_space
    else:
        cursor_y = inner_y

    bottom_y = inner_y + inner_h
    text_blocks: list[str] = []
    # Semantic rebuilding can merge paragraphs back into one native body.
    # Keep one baseline convention throughout that body when math or shifted
    # runs require the exporter's separate vertical-extent model.
    metrics_baseline = not any(
        run.formula_latex is not None or run.baseline_shifted
        for para in paragraphs for run in para.runs
    )
    for para, lines, height, before, after in zip(
        paragraphs,
        para_lines,
        para_heights,
        space_before,
        space_after,
    ):
        cursor_y += before
        visible_lines = (
            _clip_lines_to_bottom(para, lines, cursor_y, bottom_y)
            if clip_vertical else lines
        )
        if visible_lines:
            text_blocks.append(
                _emit_paragraph(
                    para, visible_lines, inner_x, inner_w, cursor_y,
                    metrics_baseline=metrics_baseline,
                )
            )
        cursor_y += height + after
        if clip_vertical and cursor_y >= bottom_y:
            break

    svg = "\n".join(text_blocks)
    return TextResult(
        svg=svg,
        defs=_collect_text_defs(paragraphs),
        contains_inline_formula="data-pptx-inline-formula=" in svg,
    )


def is_vertical_txbody(tx_body: ET.Element | None, xfrm: Xfrm | None = None) -> bool:
    if tx_body is None:
        return False
    body_pr = tx_body.find("a:bodyPr", NS)
    if body_pr is None:
        return False
    if body_pr.attrib.get("vert") in VERTICAL_TEXT_MODES:
        return True
    return _looks_like_auto_stacked_cjk(tx_body, body_pr, xfrm)


def convert_vertical_txbody(
    tx_body: ET.Element | None,
    xfrm: Xfrm,
    palette: ColorPalette | None,
    *,
    theme_fonts: dict[str, str] | None = None,
    slide_number: int | None = None,
    default_fill: str = DEFAULT_FILL_HEX,
    default_font_size_px: float = DEFAULT_FONT_SIZE_PX,
    fallback_lst_styles: tuple[ET.Element, ...] = (),
    fallback_run_props: tuple[ET.Element, ...] = (),
    default_text_styles: tuple[ET.Element, ...] = (),
    id_prefix: str = "txt",
    id_seq: list[int] | None = None,
    hyperlink_resolver: HyperlinkResolver | None = None,
    inline_formula_resolver: InlineFormulaResolver | None = None,
    strict: bool = False,
    diagnostic_sink: TextDiagnosticSink | None = None,
) -> TextResult:
    """Render East Asian vertical text as upright stacked glyphs.

    PowerPoint often combines ``bodyPr@vert=eaVert`` with a rotated text box.
    Rendering the text inside the rotated shape group makes Chinese glyphs lie
    sideways. This helper computes the final rotated box and places glyphs
    upright in slide coordinates.
    """
    if tx_body is None:
        return TextResult()

    body_pr = tx_body.find("a:bodyPr", NS)
    paragraphs = _parse_paragraphs(
        tx_body, palette, theme_fonts or {}, default_fill=default_fill,
        default_font_size_px=default_font_size_px,
        fallback_lst_styles=fallback_lst_styles,
        fallback_run_props=fallback_run_props,
        default_text_styles=default_text_styles,
        slide_number=slide_number, id_prefix=id_prefix, id_seq=id_seq,
        hyperlink_resolver=hyperlink_resolver,
        inline_formula_resolver=inline_formula_resolver,
        strict=strict,
        diagnostic_sink=diagnostic_sink,
    )
    _apply_norm_autofit(body_pr, paragraphs)
    if body_pr is not None and body_pr.attrib.get("vert") == "eaVert":
        return _convert_east_asian_vertical(
            paragraphs,
            xfrm,
            body_pr,
        )

    runs = [
        run
        for para in paragraphs
        for run in para.runs
        if not run.is_break and run.text
    ]
    if not runs:
        return TextResult()

    box_x, box_y, box_w, box_h = _rotated_bbox(xfrm)
    center_x = box_x + box_w / 2.0
    clip_vertical = (
        body_pr is not None
        and body_pr.attrib.get("vertOverflow") in {"clip", "ellipsis"}
    )

    glyphs: list[tuple[str, TextRun]] = []
    for run in runs:
        for char in run.text:
            glyphs.append((" " if char in "\t\r\n" else char, run))

    if not glyphs:
        return TextResult()

    advances = [glyph_run.font_size_px * 1.05 for _, glyph_run in glyphs]
    total_h = sum(advances)
    top_y = box_y + max(0.0, (box_h - total_h) / 2.0)

    bottom_y = box_y + box_h
    spans: list[str] = []
    cursor_y = top_y
    first_run: TextRun | None = None
    first_baseline: float | None = None
    previous_baseline: float | None = None
    for (char, run), advance in zip(glyphs, advances):
        if clip_vertical and cursor_y + advance > bottom_y:
            break
        baseline_y = cursor_y + run.font_size_px * 0.85
        tspan_attrs = _run_tspan_attrs(run)
        if first_run is None:
            first_run = run
            first_baseline = baseline_y
            run_span = f"<tspan{tspan_attrs}>{_xml_escape(char)}</tspan>"
            spans.append(_wrap_run_hyperlink(run_span, run))
        else:
            dy = baseline_y - (previous_baseline or baseline_y)
            run_span = f"<tspan{tspan_attrs}>{_xml_escape(char)}</tspan>"
            linked_span = _wrap_run_hyperlink(run_span, run)
            spans.append(
                f'<tspan x="{fmt_num(center_x)}" dy="{fmt_num(dy)}">'
                f"{linked_span}</tspan>"
            )
        previous_baseline = baseline_y
        cursor_y += advance

    if first_run is None or first_baseline is None:
        return TextResult()

    attrs = _text_base_attrs(first_run, center_x, first_baseline, "middle")
    return TextResult(
        svg=f"<text{attrs}>{''.join(spans)}</text>",
        defs=_collect_text_defs(paragraphs),
        contains_inline_formula=False,
        frame=(box_x, box_y, box_w, box_h),
    )


def _convert_east_asian_vertical(
    paragraphs: list[TextParagraph],
    xfrm: Xfrm,
    body_pr: ET.Element,
) -> TextResult:
    """Render eaVert columns with upright CJK and sideways Latin runs."""
    columns: list[list[tuple[bool, str, TextRun]]] = []
    for paragraph in paragraphs:
        column: list[tuple[bool, str, TextRun]] = []
        for run in paragraph.runs:
            if run.is_break:
                if column:
                    columns.append(column)
                    column = []
                continue
            start = 0
            while start < len(run.text):
                upright = _is_east_asian_vertical_upright(run.text[start])
                end = start + 1
                while (
                    end < len(run.text)
                    and _is_east_asian_vertical_upright(run.text[end]) == upright
                ):
                    end += 1
                column.append((upright, run.text[start:end], run))
                start = end
        if column:
            columns.append(column)

    if not columns:
        return TextResult()

    box_x, box_y, box_w, box_h = _rotated_bbox(xfrm)
    lins = _read_emu_attr(body_pr, "lIns", DEFAULT_INSETS_EMU["l"])
    tins = _read_emu_attr(body_pr, "tIns", DEFAULT_INSETS_EMU["t"])
    rins = _read_emu_attr(body_pr, "rIns", DEFAULT_INSETS_EMU["r"])
    bins = _read_emu_attr(body_pr, "bIns", DEFAULT_INSETS_EMU["b"])
    inner_x = box_x + lins
    inner_y = box_y + tins
    inner_w = max(box_w - lins - rins, 1.0)
    inner_h = max(box_h - tins - bins, 1.0)

    column_widths = [
        max(run.font_size_px * 1.05 for _upright, _text, run in column)
        for column in columns
    ]
    total_width = sum(column_widths)
    right_x = inner_x + min(inner_w, (inner_w + total_width) / 2.0)
    column_centers: list[float] = []
    for width in column_widths:
        column_centers.append(right_x - width / 2.0)
        right_x -= width

    anchor = body_pr.attrib.get("anchor", "t")
    clip_vertical = body_pr.attrib.get("vertOverflow") in {"clip", "ellipsis"}
    bottom_y = inner_y + inner_h
    text_blocks: list[str] = []
    for column, center_x in zip(columns, column_centers):
        content_height = sum(
            _east_asian_vertical_segment_height(upright, text, run)
            for upright, text, run in column
        )
        if anchor == "ctr":
            cursor_y = inner_y + max(0.0, (inner_h - content_height) / 2.0)
        elif anchor == "b":
            cursor_y = inner_y + max(0.0, inner_h - content_height)
        else:
            cursor_y = inner_y

        for upright, text, run in column:
            available = bottom_y - cursor_y
            if clip_vertical and available <= 0:
                break
            if upright:
                advance = run.font_size_px * 1.05
                visible_count = (
                    min(len(text), int(available // advance))
                    if clip_vertical else len(text)
                )
                visible = text[:visible_count]
                if not visible:
                    break
                text_blocks.append(
                    _emit_upright_vertical_segment(
                        visible,
                        run,
                        center_x,
                        cursor_y,
                        advance,
                    )
                )
                cursor_y += advance * visible_count
                if visible_count < len(text):
                    break
                continue

            visible = (
                _fit_sideways_vertical_text(text, run, available)
                if clip_vertical else text
            )
            if not visible:
                break
            text_blocks.append(
                _emit_sideways_vertical_segment(
                    visible,
                    run,
                    center_x,
                    cursor_y,
                )
            )
            cursor_y += _estimate_run_width(visible, run)
            if len(visible) < len(text):
                break

    return TextResult(
        svg="\n".join(text_blocks),
        defs=_collect_text_defs(paragraphs),
        contains_inline_formula=False,
        frame=(box_x, box_y, box_w, box_h),
    )


def _is_east_asian_vertical_upright(char: str) -> bool:
    """Keep East Asian wide/full-width glyphs upright in eaVert text."""
    return _is_cjk(char) or east_asian_width(char) in {"W", "F"}


def _east_asian_vertical_segment_height(
    upright: bool,
    text: str,
    run: TextRun,
) -> float:
    if upright:
        return len(text) * run.font_size_px * 1.05
    return _estimate_run_width(text, run)


def _fit_sideways_vertical_text(
    text: str,
    run: TextRun,
    available: float,
) -> str:
    end = 0
    for index in range(1, len(text) + 1):
        if _estimate_run_width(text[:index], run) > available:
            break
        end = index
    return text[:end]


def _emit_upright_vertical_segment(
    text: str,
    run: TextRun,
    center_x: float,
    top_y: float,
    advance: float,
) -> str:
    first_baseline = top_y + run.font_size_px * 0.85
    attrs = _text_base_attrs(run, center_x, first_baseline, "middle")
    spans = [_xml_escape(text[0])]
    for char in text[1:]:
        spans.append(
            f'<tspan x="{fmt_num(center_x)}" dy="{fmt_num(advance)}">'
            f"{_xml_escape(char)}</tspan>"
        )
    markup = f"<text{attrs}>{''.join(spans)}</text>"
    return _wrap_run_hyperlink(markup, run)


def _emit_sideways_vertical_segment(
    text: str,
    run: TextRun,
    center_x: float,
    top_y: float,
) -> str:
    baseline_x = center_x - run.font_size_px * 0.3
    start_y = top_y + run.font_size_px * 0.1
    attrs = _text_base_attrs(run, baseline_x, start_y, "start")
    transform = (
        f' transform="rotate(90 {fmt_num(baseline_x)} {fmt_num(start_y)})"'
    )
    markup = f"<text{attrs}{transform}>{_xml_escape(text)}</text>"
    return _wrap_run_hyperlink(markup, run)


def _rotated_bbox(xfrm: Xfrm) -> tuple[float, float, float, float]:
    rot = round(xfrm.rot) % 360
    cx = xfrm.x + xfrm.w / 2.0
    cy = xfrm.y + xfrm.h / 2.0
    if rot in (90, 270):
        return cx - xfrm.h / 2.0, cy - xfrm.w / 2.0, xfrm.h, xfrm.w
    return xfrm.x, xfrm.y, xfrm.w, xfrm.h


def _looks_like_auto_stacked_cjk(
    tx_body: ET.Element,
    body_pr: ET.Element,
    xfrm: Xfrm | None,
) -> bool:
    """Detect PowerPoint's narrow-box CJK vertical layout without vert=eaVert."""
    if xfrm is None or xfrm.w <= 0 or xfrm.h <= 0:
        return False
    if body_pr.attrib.get("wrap", "square") != "square":
        return False
    if xfrm.w > 64 or xfrm.h < xfrm.w * 2.4:
        return False

    text = _plain_text(tx_body)
    chars = [ch for ch in text if not ch.isspace()]
    if len(chars) < 3 or len(chars) > 16:
        return False
    cjk_count = sum(1 for ch in chars if _is_cjk(ch))
    if cjk_count / len(chars) < 0.8:
        return False

    lins = _read_emu_attr(body_pr, "lIns", DEFAULT_INSETS_EMU["l"])
    rins = _read_emu_attr(body_pr, "rIns", DEFAULT_INSETS_EMU["r"])
    inner_w = max(xfrm.w - lins - rins, 1.0)
    return inner_w <= DEFAULT_FONT_SIZE_PX


def _plain_text(tx_body: ET.Element) -> str:
    """Return concatenated literal text for layout heuristics."""
    parts: list[str] = []
    for text_elem in tx_body.findall(".//a:t", NS):
        if text_elem.text:
            parts.append(text_elem.text)
    return "".join(parts)


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _read_emu_attr(elem: ET.Element | None, attr: str, default_emu: int) -> float:
    """Read an EMU integer attribute and return px."""
    if elem is None:
        return emu_to_px(default_emu)
    val = elem.attrib.get(attr)
    if val is None:
        return emu_to_px(default_emu)
    try:
        return emu_to_px(int(val))
    except ValueError:
        return emu_to_px(default_emu)


def _parse_paragraphs(
    tx_body: ET.Element,
    palette: ColorPalette | None,
    theme_fonts: dict[str, str],
    *,
    default_fill: str = DEFAULT_FILL_HEX,
    default_font_size_px: float = DEFAULT_FONT_SIZE_PX,
    fallback_lst_styles: tuple[ET.Element, ...] = (),
    fallback_run_props: tuple[ET.Element, ...] = (),
    default_text_styles: tuple[ET.Element, ...] = (),
    slide_number: int | None = None,
    id_prefix: str = "txt",
    id_seq: list[int] | None = None,
    hyperlink_resolver: HyperlinkResolver | None = None,
    inline_formula_resolver: InlineFormulaResolver | None = None,
    strict: bool = False,
    diagnostic_sink: TextDiagnosticSink | None = None,
) -> list[TextParagraph]:
    """Walk <a:p> children producing TextParagraph objects."""
    paragraphs: list[TextParagraph] = []
    autonum_state: dict[int, int] = {}
    lst_style = tx_body.find("a:lstStyle", NS)
    lst_styles = (
        (lst_style,) + fallback_lst_styles
        if lst_style is not None else fallback_lst_styles
    )

    for p_elem in tx_body.findall("a:p", NS):
        para = _parse_paragraph(
            p_elem, palette, theme_fonts, autonum_state,
            lst_styles=lst_styles,
            fallback_run_props=fallback_run_props,
            default_text_styles=default_text_styles,
            default_fill=default_fill,
            default_font_size_px=default_font_size_px,
            slide_number=slide_number,
            id_prefix=id_prefix, id_seq=id_seq,
            hyperlink_resolver=hyperlink_resolver,
            inline_formula_resolver=inline_formula_resolver,
            strict=strict,
            diagnostic_sink=diagnostic_sink,
        )
        paragraphs.append(para)

    return paragraphs


def _parse_paragraph(
    p_elem: ET.Element,
    palette: ColorPalette | None,
    theme_fonts: dict[str, str],
    autonum_state: dict[int, int],
    *,
    lst_styles: tuple[ET.Element, ...] = (),
    fallback_run_props: tuple[ET.Element, ...] = (),
    default_text_styles: tuple[ET.Element, ...] = (),
    default_fill: str = DEFAULT_FILL_HEX,
    default_font_size_px: float = DEFAULT_FONT_SIZE_PX,
    slide_number: int | None = None,
    id_prefix: str = "txt",
    id_seq: list[int] | None = None,
    hyperlink_resolver: HyperlinkResolver | None = None,
    inline_formula_resolver: InlineFormulaResolver | None = None,
    strict: bool = False,
    diagnostic_sink: TextDiagnosticSink | None = None,
) -> TextParagraph:
    para = TextParagraph()

    p_pr = p_elem.find("a:pPr", NS)
    if p_pr is not None:
        try:
            para.level = int(p_pr.attrib.get("lvl", "0"))
        except ValueError:
            para.level = 0

    local_prs = (p_pr,) + _lst_style_level_prs(lst_styles, para.level)
    document_prs = _lst_style_level_prs(default_text_styles, para.level)
    para_style_chain = local_prs + document_prs
    para.align = _attr_chain(para_style_chain, "algn") or "l"
    para.margin_left_px = _emu_px_attr_chain(para_style_chain, "marL", 0.0)
    para.indent_px = _emu_px_attr_chain(para_style_chain, "indent", 0.0)
    para.line_height_ratio = _line_height_ratio(para_style_chain)
    line_spacing = _child_chain(para_style_chain, "a:lnSpc")
    if line_spacing is not None and line_spacing.find("a:spcPts", NS) is not None:
        para.line_spacing_px = _spacing_points_px((line_spacing,), "a:spcPts")
    para.space_before_px = _spacing_points_px(para_style_chain, "a:spcBef/a:spcPts")
    para.space_after_px = _spacing_points_px(para_style_chain, "a:spcAft/a:spcPts")
    para.bullet_prefix = _resolve_bullet_prefix(
        para_style_chain, para.level, autonum_state,
    )
    para.bullet_fill, para.bullet_fill_opacity = _resolve_bullet_fill(
        para_style_chain, palette,
    )

    # Inherit each property independently. A local size alone cannot mask
    # a color from the shape's fontRef, master or presentation.
    run_defaults = (
        _default_run_props(local_prs) + fallback_run_props + _default_run_props(document_prs)
    )
    # endParaRPr describes the insertion point, not the existing runs (§21.1.2.2.3).
    end_rpr = p_elem.find("a:endParaRPr", NS)
    para.empty_line_font_size_px = _font_size_px(
        (end_rpr, *run_defaults),
        default_font_size_px,
    )

    def resolved_run(text: str, rpr: ET.Element | None) -> TextRun:
        return _build_run(
            text, rpr, palette, theme_fonts,
            run_defaults=run_defaults,
            default_fill=default_fill,
            default_font_size_px=default_font_size_px,
            id_prefix=id_prefix, id_seq=id_seq,
            hyperlink_resolver=hyperlink_resolver,
            strict=strict,
            diagnostic_sink=diagnostic_sink,
        )

    def append_resolved_text(text: str, rpr: ET.Element | None) -> None:
        """Preserve literal newlines inside a:t as explicit DrawingML breaks."""
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        segments = normalized.split("\n")
        for index, segment in enumerate(segments):
            if segment or len(segments) == 1:
                para.runs.append(resolved_run(segment, rpr))
            if index < len(segments) - 1:
                line_break = resolved_run("", rpr)
                line_break.is_break = True
                para.runs.append(line_break)

    for child in list(p_elem):
        if not isinstance(child.tag, str):
            continue
        local = child.tag.split("}", 1)[-1]
        if local == "r":
            rpr = child.find("a:rPr", NS)
            text_elem = child.find("a:t", NS)
            text = text_elem.text or "" if text_elem is not None else ""
            append_resolved_text(text, rpr)
        elif local == "br":
            break_rpr = child.find("a:rPr", NS)
            para.runs.append(TextRun(
                text="",
                font_size_px=_font_size_px(
                    (break_rpr, *run_defaults),
                    default_font_size_px,
                ),
                font_family="sans-serif",
                fill=default_fill,
                is_break=True,
            ))
        elif local == "fld":
            # Slide SVGs have a concrete page context, so resolve slide-number
            # fields there. Standalone master/layout renders keep the literal
            # fallback because one shared part can serve many slide numbers.
            rpr = child.find("a:rPr", NS)
            text_elem = child.find("a:t", NS)
            text = text_elem.text or "" if text_elem is not None else ""
            field_type = child.attrib.get("type", "").strip().lower()
            if field_type == "slidenum" and slide_number is not None:
                text = str(slide_number)
            if text:
                append_resolved_text(text, rpr)
        elif (
            child.tag
            == "{http://schemas.microsoft.com/office/drawing/2010/main}m"
            and inline_formula_resolver is not None
        ):
            formula, preview = inline_formula_resolver(child)
            if preview:
                formula_rpr = next(
                    child.iter(f"{{{NS['a']}}}rPr"),
                    None,
                )
                run = resolved_run(preview, formula_rpr)
                if formula is not None:
                    run.formula_latex = formula.latex
                    run.fill = formula.color
                    run.fill_opacity = formula.opacity
                para.runs.append(run)

    return para


def _apply_norm_autofit(
    body_pr: ET.Element | None,
    paragraphs: list[TextParagraph],
) -> None:
    """Scale runs by the stored shrink-on-overflow result PowerPoint renders with."""
    autofit = body_pr.find("a:normAutofit", NS) if body_pr is not None else None
    if autofit is None:
        return

    def fraction(attr: str, default: float) -> float:
        try:
            value = int(autofit.attrib.get(attr, "")) / 100000.0
        except ValueError:
            return default
        return value if 0.0 < value <= 1.0 else default

    font_scale = fraction("fontScale", 1.0)
    line_scale = 1.0 - fraction("lnSpcReduction", 0.0)
    if font_scale == 1.0 and line_scale == 1.0:
        return
    for para in paragraphs:
        para.empty_line_font_size_px *= font_scale
        para.line_height_ratio *= line_scale
        if para.line_spacing_px is not None:
            para.line_spacing_px *= line_scale
        for run in para.runs:
            run.font_size_px *= font_scale


def _font_size_px(
    sources: tuple[ET.Element | None, ...],
    default_font_size_px: float,
) -> float:
    """Resolve one effective DrawingML run size into SVG pixels."""
    return hundredths_pt_to_px(
        _attr_chain(sources, "sz"),
        default_font_size_px,
    )


def _build_run(
    text: str,
    rpr: ET.Element | None,
    palette: ColorPalette | None,
    theme_fonts: dict[str, str],
    *,
    run_defaults: tuple[ET.Element, ...],
    default_fill: str = DEFAULT_FILL_HEX,
    default_font_size_px: float = DEFAULT_FONT_SIZE_PX,
    id_prefix: str = "txt",
    id_seq: list[int] | None = None,
    hyperlink_resolver: HyperlinkResolver | None = None,
    strict: bool = False,
    diagnostic_sink: TextDiagnosticSink | None = None,
) -> TextRun:
    """Resolve a single <a:r> run from its rPr and fallback run properties."""
    style_chain = (rpr, *run_defaults)
    font_size_px = _font_size_px(style_chain, default_font_size_px)
    # Bold / italic
    bold = ooxml_bool(_attr_chain(style_chain, "b"))
    italic = ooxml_bool(_attr_chain(style_chain, "i"))
    # Underline / strike
    u_val = _attr_chain(style_chain, "u")
    underline = u_val not in (None, "", "none")
    strike_val = _attr_chain(style_chain, "strike")
    strikethrough = strike_val in ("sngStrike", "dblStrike")

    # Letter spacing (rPr@spc, in 1/100 pt)
    spc = _attr_chain(style_chain, "spc")
    letter_spacing_px = 0.0
    if spc is not None:
        try:
            letter_spacing_px = float(spc) / 100.0 * 4.0 / 3.0  # pt -> px
        except ValueError as exc:
            message = (
                f"Invalid DrawingML a:rPr@spc value {spc!r}; expected a numeric "
                "hundredths-of-a-point value"
            )
            if strict:
                raise TextImportError(message) from exc
            if diagnostic_sink is not None:
                diagnostic_sink(
                    "text-letter-spacing-normalized",
                    message,
                    "use zero letter spacing for this run",
                )

    # Color
    fill = default_fill
    fill_opacity = 1.0
    defs: list[str] = []
    color_source = None
    for src in style_chain:
        if src is None:
            continue
        picture = src.find("a:blipFill", NS)
        if picture is not None and picture.get(PROJECT_TEXT_IMAGE_FILL_ATTR):
            fill = picture.attrib[PROJECT_TEXT_IMAGE_FILL_ATTR]
            fill_opacity = float(picture.get("fill-opacity", "1"))
            break
        grad = src.find("a:gradFill", NS)
        if grad is not None:
            grad_fill = resolve_fill(
                grad, palette,
                id_prefix=id_prefix,
                id_seq=id_seq,
            )
            if grad_fill.attrs.get("fill"):
                fill = grad_fill.attrs["fill"]
                fill_opacity = 1.0
                defs.extend(grad_fill.defs)
                color_source = None
                break
        solid = src.find("a:solidFill", NS)
        if solid is not None:
            color_source = solid
            break
    if color_source is not None:
        color_elem = find_color_elem(color_source)
        hex_, alpha = resolve_color(color_elem, palette)
        if hex_:
            fill = hex_
            fill_opacity = alpha

    # Font typeface
    latin_face = _typeface_chain(style_chain, "latin")
    ea_face = _typeface_chain(style_chain, "ea")
    cs_face = _typeface_chain(style_chain, "cs")
    lang = _attr_chain(style_chain, "lang")
    alt_lang = _attr_chain(style_chain, "altLang")

    # Resolve theme refs (e.g. typeface="+mn-lt" / "+mj-ea")
    latin_face = _resolve_theme_typeface(
        latin_face,
        theme_fonts,
        text=text,
        lang=lang,
        alt_lang=alt_lang,
    )
    ea_face = _resolve_theme_typeface(
        ea_face,
        theme_fonts,
        text=text,
        lang=lang,
        alt_lang=alt_lang,
    )
    cs_face = _resolve_theme_typeface(
        cs_face,
        theme_fonts,
        text=text,
        lang=lang,
        alt_lang=alt_lang,
    )

    # No typeface anywhere in the chain means the theme's minor font pair.
    latin_face = latin_face or theme_fonts.get("minorLatin") or None
    ea_face = ea_face or theme_fonts.get("minorEastAsia") or None
    font_family = _build_font_stack(latin_face, ea_face, cs_face)
    hyperlink_href: str | None = None
    if rpr is not None and hyperlink_resolver is not None:
        hyperlink = rpr.find("a:hlinkClick", NS)
        if hyperlink is not None:
            hyperlink_href = hyperlink_resolver(
                hyperlink.attrib.get(f"{{{NS['r']}}}id", ""),
                hyperlink.attrib.get("action", ""),
            )

    return TextRun(
        text=text,
        font_size_px=font_size_px,
        font_family=font_family,
        fill=fill,
        fill_opacity=fill_opacity,
        defs=defs,
        bold=bold,
        italic=italic,
        underline=underline,
        strikethrough=strikethrough,
        letter_spacing_px=letter_spacing_px,
        hyperlink_href=hyperlink_href,
        font_faces={
            "latin": latin_face or "Segoe UI",
            "ea": ea_face or latin_face or "Microsoft YaHei",
        },
        baseline_shifted=_attr_chain(style_chain, "baseline") not in {None, "0"},
    )


def _lst_style_level_prs(
    lst_styles: tuple[ET.Element, ...],
    level: int,
) -> tuple[ET.Element, ...]:
    """Read the matching level before the general defaults of each list style."""
    level_idx = min(max(level, 0), 8) + 1
    level_prs: list[ET.Element] = []
    for lst_style in lst_styles:
        for path in (f"a:lvl{level_idx}pPr", "a:defPPr"):
            props = lst_style.find(path, NS)
            if props is not None:
                level_prs.append(props)
    return tuple(level_prs)


def _default_run_props(
    sources: tuple[ET.Element | None, ...],
) -> tuple[ET.Element, ...]:
    return tuple(
        props for source in sources
        if source is not None and (props := source.find("a:defRPr", NS)) is not None
    )


def _child_chain(
    sources: tuple[ET.Element | None, ...],
    *paths: str,
) -> ET.Element | None:
    """Choose the nearest declaration across mutually exclusive properties."""
    for src in sources:
        if src is None:
            continue
        for path in paths:
            child = src.find(path, NS)
            if child is not None:
                return child
    return None


def _emu_px_attr_chain(
    sources: tuple[ET.Element | None, ...],
    attr: str,
    default: float,
) -> float:
    value = _attr_chain(sources, attr)
    if value is None:
        return default
    try:
        return emu_to_px(int(value))
    except ValueError:
        return default


def _line_height_ratio(sources: tuple[ET.Element | None, ...]) -> float:
    ln_spc = _child_chain(sources, "a:lnSpc")
    if ln_spc is None:
        return DEFAULT_LINE_HEIGHT_RATIO
    spc_pct = ln_spc.find("a:spcPct", NS)
    if spc_pct is None:
        return DEFAULT_LINE_HEIGHT_RATIO
    try:
        return DEFAULT_LINE_HEIGHT_RATIO * float(spc_pct.attrib.get("val", "100000")) / 100000.0
    except ValueError:
        return DEFAULT_LINE_HEIGHT_RATIO


def _spacing_points_px(
    sources: tuple[ET.Element | None, ...],
    path: str,
) -> float:
    spacing = _child_chain(sources, path)
    if spacing is None:
        return 0.0
    try:
        return hundredths_pt_to_px(int(spacing.attrib.get("val", "0")))
    except ValueError:
        return 0.0


def _attr_chain(sources: tuple[ET.Element | None, ...], attr: str) -> str | None:
    """Return the first non-empty value of `attr` from any source element."""
    for src in sources:
        if src is None:
            continue
        v = src.attrib.get(attr)
        if v is not None:
            return v
    return None


def _typeface(rpr: ET.Element | None, child_tag: str) -> str | None:
    if rpr is None:
        return None
    elem = rpr.find(f"a:{child_tag}", NS)
    if elem is None:
        return None
    val = elem.attrib.get("typeface")
    return val or None


def _typeface_chain(
    sources: tuple[ET.Element | None, ...],
    child_tag: str,
) -> str | None:
    for src in sources:
        face = _typeface(src, child_tag)
        if face:
            return face
    return None


def _theme_script_from_lang(lang: str | None) -> str | None:
    """Map a DrawingML language tag to one theme supplemental-script key."""
    if not lang:
        return None
    normalized = lang.strip().replace("_", "-").lower()
    if not normalized:
        return None
    parts = normalized.split("-")
    primary = parts[0]
    if primary == "ja":
        return "Jpan"
    if primary == "ko":
        return "Hang"
    if primary != "zh":
        return None
    if any(part in {"hant", "cht", "tw", "hk", "mo"} for part in parts[1:]):
        return "Hant"
    return "Hans"


def _theme_script_from_text(text: str) -> str | None:
    """Infer a CJK theme script from glyph ranges, defaulting plain Han to Hans."""
    if any(
        0x3100 <= ord(char) <= 0x312F
        or 0x31A0 <= ord(char) <= 0x31BF
        for char in text
    ):
        return "Hant"
    return {
        "ko-KR": "Hang",
        "ja-JP": "Jpan",
        "zh-CN": "Hans",
    }.get(detect_text_lang(text))


def _run_theme_script(
    text: str,
    lang: str | None,
    alt_lang: str | None,
) -> str | None:
    """Resolve EA script from run language first, then alternate language/text."""
    return (
        _theme_script_from_lang(lang)
        or _theme_script_from_lang(alt_lang)
        or _theme_script_from_text(text)
    )


def _resolve_theme_typeface(
    face: str | None,
    theme_fonts: dict[str, str],
    *,
    text: str = "",
    lang: str | None = None,
    alt_lang: str | None = None,
) -> str | None:
    """Resolve DrawingML major/minor Latin, EA, and complex-script tokens."""
    if not face or not face.startswith("+"):
        return face
    code = face[1:]
    if code == "mj-lt":
        return theme_fonts.get("majorLatin") or face
    if code == "mn-lt":
        return theme_fonts.get("minorLatin") or face
    if code in {"mj-ea", "mn-ea"}:
        prefix = "major" if code.startswith("mj") else "minor"
        script = _run_theme_script(text, lang, alt_lang)
        script_face = (
            theme_fonts.get(f"{prefix}Script{script}")
            if script is not None else None
        )
        # An empty script slot leaves the run's resolved Latin face in effect.
        # Adding the theme Latin face here would override an explicit font stack.
        return theme_fonts.get(f"{prefix}EastAsia") or script_face
    if code in {"mj-cs", "mn-cs"}:
        prefix = "major" if code.startswith("mj") else "minor"
        return theme_fonts.get(f"{prefix}ComplexScript")
    return face


def _build_font_stack(latin: str | None, ea: str | None, cs: str | None) -> str:
    """Build a CSS font-family stack: original PPT names first, then fallbacks."""
    parts: list[str] = []
    seen: set[str] = set()
    for face in (latin, ea, cs):
        if face and face not in seen:
            parts.append(_quote_font(face))
            seen.add(face)
    # Generic fallback so the browser can render even if PPT fonts are absent.
    parts.append("sans-serif")
    return ", ".join(parts)


def _quote_font(name: str) -> str:
    """Quote a font name if it contains spaces or non-ASCII chars.

    Uses XML entity-escaped double quotes (&quot;) so the resulting CSS string
    survives being embedded inside an SVG attribute that itself uses double
    quotes. CSS parsers accept the unescaped form after attribute parsing.
    """
    if any(c.isspace() or ord(c) > 127 for c in name):
        return f"&quot;{name}&quot;"
    return name


def _resolve_bullet_prefix(
    sources: tuple[ET.Element | None, ...],
    level: int,
    autonum_state: dict[int, int],
) -> str:
    """Render bullet glyphs / numbering as a literal text prefix."""
    bullet = _child_chain(sources, "a:buNone", "a:buChar", "a:buAutoNum", "a:buBlip")
    if bullet is None:
        return ""
    if bullet.tag == f"{{{NS['a']}}}buNone":
        autonum_state.pop(level, None)
        return ""
    if bullet.tag == f"{{{NS['a']}}}buChar":
        ch = bullet.attrib.get("char", "•")
        bu_font = _child_chain(sources, "a:buFont", "a:buFontTx")
        typeface = bu_font.attrib.get("typeface", "") if bu_font is not None else ""
        if typeface.casefold() == "wingdings" and ch == "l":
            ch = "●"
        return f"{ch} "
    if bullet.tag == f"{{{NS['a']}}}buAutoNum":
        start_at = bullet.attrib.get("startAt")
        if start_at is not None:
            try:
                autonum_state[level] = int(start_at)
            except ValueError:
                autonum_state[level] = 1
        else:
            autonum_state[level] = autonum_state.get(level, 0) + 1
        return _format_auto_number(
            autonum_state[level],
            bullet.attrib.get("type", "arabicPeriod"),
        )
    return ""


def _resolve_bullet_fill(
    sources: tuple[ET.Element | None, ...],
    palette: ColorPalette | None,
) -> tuple[str | None, float]:
    """Resolve an explicit DrawingML bullet color independently of text."""
    bu_clr = _child_chain(sources, "a:buClr", "a:buClrTx")
    if bu_clr is None:
        return None, 1.0
    color_elem = find_color_elem(bu_clr)
    color, opacity = resolve_color(color_elem, palette)
    return color, opacity


def _format_auto_number(value: int, kind: str) -> str:
    lower = kind.lower()
    if "alphalc" in lower:
        token = _alpha_number(value, uppercase=False)
    elif "alphauc" in lower:
        token = _alpha_number(value, uppercase=True)
    elif "romanlc" in lower:
        token = _roman_number(value).lower()
    elif "romanuc" in lower:
        token = _roman_number(value).upper()
    else:
        token = str(value)

    if "parenboth" in lower:
        return f"({token}) "
    if "parenr" in lower:
        return f"{token}) "
    if "period" in lower:
        return f"{token}. "
    return f"{token} "


def _alpha_number(value: int, *, uppercase: bool) -> str:
    value = max(1, value)
    chars: list[str] = []
    while value:
        value -= 1
        chars.append(chr(ord("A") + (value % 26)))
        value //= 26
    text = "".join(reversed(chars))
    return text if uppercase else text.lower()


def _roman_number(value: int) -> str:
    value = max(1, min(value, 3999))
    parts: list[str] = []
    for n, token in (
        (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"),
        (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
        (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
    ):
        while value >= n:
            parts.append(token)
            value -= n
    return "".join(parts)


# ---------------------------------------------------------------------------
# Layout / emission
# ---------------------------------------------------------------------------

def _has_visible_text(paragraphs: list[TextParagraph]) -> bool:
    for p in paragraphs:
        for r in p.runs:
            # Structured export writes U+200B only to keep a visually blank
            # placeholder carrier alive in DrawingML. Restore that transport
            # sentinel to an empty SVG carrier on re-import.
            if r.text.replace("\u200b", "").strip():
                return True
    return False


def _collect_text_defs(paragraphs: list[TextParagraph]) -> list[str]:
    """Return unique text fill defs referenced by parsed runs."""
    defs: list[str] = []
    seen: set[str] = set()
    for para in paragraphs:
        for run in para.runs:
            for item in run.defs:
                if item not in seen:
                    defs.append(item)
                    seen.add(item)
    return defs


# ---------------------------------------------------------------------------
# Word-wrap / text measurement
# ---------------------------------------------------------------------------

def _is_cjk(ch: str) -> bool:
    """Check if a character is CJK (Chinese/Japanese/Korean) or full-width."""
    return is_cjk_char(ch)


def _char_width(ch: str, font_size: float, bold: bool) -> float:
    """Estimate a single character's rendered width in pixels.

    Mirrors svg_to_pptx/drawingml/utils.py estimate_text_width so wrapping breaks
    align with the same heuristic used to estimate text-box sizes elsewhere.
    """
    if _is_cjk(ch):
        w = font_size  # CJK is approximately 1em per glyph
    elif ch == ' ':
        w = font_size * 0.3
    elif ch in 'mMwWOQ%':
        w = font_size * 0.75
    elif ch in 'iIlj!|':
        w = font_size * 0.3
    elif ch.isdigit():
        # digits are tabular (uniform ~0.55em) in most UI fonts, including
        # '1' — classing it with 'il|' under-sizes the width and makes
        # renderers that ignore wrap="none" (LibreOffice) wrap the line
        w = font_size * 0.55
    else:
        w = font_size * 0.55
    # Bold Latin generally expands a little. CJK glyphs keep their em advance
    # in common PPT fonts; applying the bold multiplier causes short Chinese
    # titles such as "少年强国说" to wrap even though PowerPoint keeps them on
    # one line.
    if bold and not _is_cjk(ch):
        w *= 1.05
    return w


def _estimate_run_width(text: str, run: TextRun) -> float:
    glyph_width = sum(_char_width(c, run.font_size_px, run.bold) for c in text)
    tracking_width = run.letter_spacing_px * max(len(text) - 1, 0)
    return (glyph_width + tracking_width) * 1.05


def _advance_width(ch: str, index_in_segment: int, run: TextRun) -> float:
    """Return the width added by one character inside a measured line segment."""
    tracking = run.letter_spacing_px if index_in_segment > 0 else 0.0
    return _char_width(ch, run.font_size_px, run.bold) + tracking


def _find_break_point(
    text: str, start: int, max_width: float, run: TextRun,
) -> tuple[int, float]:
    """Find the longest prefix of text[start:] that fits in max_width.

    Returns (end_index, used_width). Prefers breaking after whitespace, after
    CJK characters, or after hyphens. If even the first character doesn't fit,
    returns (start, 0.0) — the caller should flush the current line first.
    """
    cur_w = 0.0
    last_break = start
    last_break_w = 0.0

    for i in range(start, len(text)):
        ch = text[i]
        ch_w = _advance_width(ch, i - start, run)
        if cur_w + ch_w > max_width:
            if last_break > start:
                return last_break, last_break_w
            return start, 0.0
        cur_w += ch_w
        # Update last_break point
        if ch.isspace() or _is_cjk(ch) or ch in "-—、，。！？：；":
            last_break = i + 1
            last_break_w = cur_w
    # Whole rest fits
    return len(text), cur_w


def _wrap_paragraph_into_lines(
    para: TextParagraph,
    max_width: float,
) -> list[list[TextRun]]:
    """Split a paragraph's runs into display lines respecting `max_width`.

    Each line is a list of (possibly truncated) TextRuns. Explicit a:br runs
    force a new line. When max_width is +inf the original runs are returned
    unchanged (one logical line per a:br segment).

    Bullet prefix is prepended to the first non-empty run if present.
    """
    lines: list[list[TextRun]] = [[]]
    cur_w = 0.0

    if _should_keep_single_line(para, max_width):
        return [[_copy_run(run, text=run.text) for run in para.runs if not run.is_break and run.text]]

    if para.bullet_prefix and para.runs:
        first_run = next((r for r in para.runs if not r.is_break), None)
        if first_run is not None:
            bullet_run = _copy_run(first_run, text=para.bullet_prefix)
            if para.bullet_fill is not None:
                bullet_run.fill = para.bullet_fill
                bullet_run.fill_opacity = para.bullet_fill_opacity
            hanging_width = max(-para.indent_px, 0.0)
            measured_width = _estimate_run_width(para.bullet_prefix, bullet_run)
            if hanging_width > measured_width:
                space_width = _estimate_run_width(" ", bullet_run)
                extra_spaces = round(
                    (hanging_width - measured_width) / space_width
                )
                bullet_run.text += " " * max(extra_spaces, 0)
            lines[-1].append(bullet_run)
            cur_w = _estimate_run_width(bullet_run.text, bullet_run)

    for run in para.runs:
        if run.is_break:
            # Keep the break on the line it terminates so consecutive breaks
            # form a break-only empty line. Visible text owns a non-empty
            # line's height; the break rPr owns only that empty line.
            lines[-1].append(run)
            lines.append([])
            cur_w = 0.0
            continue
        if not run.text:
            continue
        if run.formula_latex is not None:
            width = _estimate_run_width(run.text, run)
            if lines[-1] and cur_w + width > max_width:
                lines.append([])
                cur_w = 0.0
            lines[-1].append(_copy_run(run, text=run.text))
            cur_w += width
            continue
        text = run.text
        i = 0
        while i < len(text):
            avail = max_width - cur_w
            if avail <= 0 and lines[-1]:
                # Line is full; start a new one
                lines.append([])
                cur_w = 0.0
                avail = max_width

            end, used = _find_break_point(text, i, avail, run)
            if end == i:
                # Nothing fits even from a fresh line — force one char to avoid
                # an infinite loop.
                if lines[-1]:
                    lines.append([])
                    cur_w = 0.0
                    continue
                end = i + 1
                used = _advance_width(text[i], 0, run)

            chunk = text[i:end]
            lines[-1].append(_copy_run(run, text=chunk))
            cur_w += used
            i = end

            if i < len(text):
                # More to render — wrap to next line
                lines.append([])
                cur_w = 0.0

    return lines


def _should_keep_single_line(para: TextParagraph, max_width: float) -> bool:
    if max_width == float("inf") or para.bullet_prefix:
        return False
    if any(run.is_break for run in para.runs):
        return False

    text_runs = [run for run in para.runs if run.text]
    if not text_runs:
        return False
    text = "".join(run.text for run in text_runs)
    non_space_count = sum(1 for ch in text if not ch.isspace())

    # Short labels/titles are usually intentionally single-line in PPT. Let
    # them overflow slightly rather than inventing a line break from imperfect
    # font metrics or alignment spaces.
    if non_space_count <= 18:
        return True

    estimated = sum(_estimate_run_width(run.text, run) for run in text_runs)
    return estimated <= max_width * 1.12


def _copy_run(run: TextRun, *, text: str) -> TextRun:
    return TextRun(
        text=text,
        font_size_px=run.font_size_px,
        font_family=run.font_family,
        fill=run.fill,
        fill_opacity=run.fill_opacity,
        defs=list(run.defs),
        bold=run.bold,
        italic=run.italic,
        underline=run.underline,
        strikethrough=run.strikethrough,
        letter_spacing_px=run.letter_spacing_px,
        hyperlink_href=run.hyperlink_href,
        formula_latex=run.formula_latex,
        font_faces=dict(run.font_faces),
        baseline_shifted=run.baseline_shifted,
    )


def _paragraph_height_from_lines(p: TextParagraph,
                                 lines: list[list[TextRun]]) -> float:
    """Total px height after wrapping. Each line uses its own max font size."""
    if not lines:
        return _line_height(p, [])
    height = 0.0
    for line in lines:
        height += _line_height(p, line)
    return height


def _line_height(p: TextParagraph, line: list[TextRun]) -> float:
    if p.line_spacing_px is not None:
        return p.line_spacing_px
    return _line_font_size(p, line) * p.line_height_ratio


def _line_font_size(p: TextParagraph, line: list[TextRun]) -> float:
    visible_sizes = [
        run.font_size_px
        for run in line
        if not run.is_break and run.text
    ]
    if visible_sizes:
        return max(visible_sizes)
    break_sizes = [run.font_size_px for run in line if run.is_break]
    return max(break_sizes, default=p.empty_line_font_size_px)


def _clip_lines_to_bottom(
    para: TextParagraph,
    lines: list[list[TextRun]],
    top_y: float,
    bottom_y: float,
) -> list[list[TextRun]]:
    """Return the leading display lines whose line boxes fit in the text frame."""
    visible: list[list[TextRun]] = []
    cursor_y = top_y
    for line in lines:
        line_h = _line_height(para, line)
        # Approximate explicit clip/ellipsis at line boundaries. Default
        # overflow bypasses this filter; it must not discard source text.
        if cursor_y >= bottom_y:
            break
        visible.append(line)
        cursor_y += line_h
    return visible


def _paragraph_height(p: TextParagraph) -> float:
    """Legacy helper kept for callers that don't pre-wrap (currently unused)."""
    lines = _wrap_paragraph_into_lines(p, float("inf"))
    return _paragraph_height_from_lines(p, lines)


def _emit_paragraph(
    para: TextParagraph,
    lines: list[list[TextRun]],
    inner_x: float, inner_w: float,
    top_y: float,
    *,
    metrics_baseline: bool,
) -> str:
    """Render a paragraph (already split into lines) as one <text> element.

    Each pre-wrapped display line becomes a sequence of <tspan>s: the first
    tspan on a line carries the explicit x and dy (line-height advance);
    subsequent tspans on the same line inherit x.
    """
    align = para.align
    if align == "ctr":
        anchor_x = inner_x + inner_w / 2.0
        text_anchor = "middle"
    elif align == "r":
        anchor_x = inner_x + inner_w
        text_anchor = "end"
    else:  # 'l' / 'just' / 'dist' / unknown
        anchor_x = inner_x + para.indent_px + para.margin_left_px
        text_anchor = "start"

    if not lines:
        return ""

    visible_lines = [
        [run for run in line if not run.is_break and run.text]
        for line in lines
    ]
    first_line_idx = next(
        (index for index, line in enumerate(visible_lines) if line),
        None,
    )
    if first_line_idx is None:
        return ""

    first_run = visible_lines[first_line_idx][0]
    baseline_offset = 0.85 * first_run.font_size_px
    if metrics_baseline:
        baseline_offset = drawingml_text_baseline_offset(
            [
                {
                    'text': run.text,
                    'font_size': run.font_size_px,
                    'font_family': run.font_family,
                    'font_faces': run.font_faces,
                    'font_weight': '700' if run.bold else '400',
                    'font_style': 'italic' if run.italic else 'normal',
                }
                for run in visible_lines[first_line_idx]
            ],
            {},
            default_size=first_run.font_size_px,
            line_spacing_px=para.line_spacing_px,
            line_spacing_ratio=para.line_height_ratio / DEFAULT_LINE_HEIGHT_RATIO,
        )
    first_baseline = top_y + baseline_offset

    spans: list[str] = []
    for line_idx, line in enumerate(visible_lines):
        line_advance = None
        if line_idx > 0:
            height_line = (
                lines[line_idx - 1]
                if line_idx <= first_line_idx else lines[line_idx]
            )
            line_advance = _line_height(para, height_line)
        if not line:
            if line_advance is not None:
                spans.append(
                    f'<tspan x="{fmt_num(anchor_x)}" '
                    f'dy="{fmt_num(line_advance, 8)}"></tspan>'
                )
            continue
        line_has_hyperlink = any(run.hyperlink_href for run in line)
        if line_has_hyperlink:
            run_spans = ''.join(
                _wrap_run_hyperlink(
                    _run_tspan_markup(run),
                    run,
                )
                for run in line
            )
            position_attrs = (
                f' x="{fmt_num(anchor_x)}" dy="{fmt_num(line_advance, 8)}"'
                if line_advance is not None
                else ''
            )
            spans.append(f'<tspan{position_attrs}>{run_spans}</tspan>')
            continue
        for run_idx, run in enumerate(line):
            attrs = _run_tspan_attrs(run)
            if run_idx == 0 and line_advance is not None:
                if run.formula_latex is not None:
                    spans.append(
                        f'<tspan x="{fmt_num(anchor_x)}" '
                        f'dy="{fmt_num(line_advance, 8)}">'
                        f'{_run_tspan_markup(run)}</tspan>'
                    )
                else:
                    spans.append(
                        f'<tspan x="{fmt_num(anchor_x)}" '
                        f'dy="{fmt_num(line_advance, 8)}"'
                        f'{attrs}>{_xml_escape(run.text)}</tspan>'
                    )
            else:
                spans.append(_run_tspan_markup(run))

    # Formula paragraphs carry alpha per run, so a translucent first run must
    # not make opaque formulas or surrounding text inherit that alpha.
    base_attrs = _text_base_attrs(
        first_run, anchor_x, first_baseline, text_anchor,
        inherit_opacity=not any(run.formula_latex is not None for line in visible_lines for run in line),
    )
    if metrics_baseline:
        base_attrs += ' data-pptx-text-baseline="metrics-v1"'
    return f"<text{base_attrs}>{''.join(spans)}</text>"


def _text_base_attrs(run: TextRun | None, x: float, y: float,
                     text_anchor: str, *, inherit_opacity: bool = True) -> str:
    parts = [
        f'x="{fmt_num(x)}"',
        f'y="{fmt_num(y, 8)}"',
        f'text-anchor="{text_anchor}"',
        'xml:space="preserve"',
    ]
    if run is None:
        return " " + " ".join(parts)
    parts.append(f'font-family="{run.font_family}"')
    parts.append(f'font-size="{fmt_num(run.font_size_px)}"')
    parts.append(f'fill="{run.fill}"')
    if inherit_opacity and run.fill_opacity < 1.0:
        parts.append(
            f'fill-opacity="{format_ooxml_alpha(run.fill_opacity)}"'
        )
    if run.bold:
        parts.append('font-weight="bold"')
    if run.italic:
        parts.append('font-style="italic"')
    if run.underline and run.strikethrough:
        parts.append('text-decoration="underline line-through"')
    elif run.underline:
        parts.append('text-decoration="underline"')
    elif run.strikethrough:
        parts.append('text-decoration="line-through"')
    if run.letter_spacing_px:
        parts.append(f'letter-spacing="{fmt_num(run.letter_spacing_px)}"')
    return " " + " ".join(parts)


def _run_tspan_attrs(run: TextRun) -> str:
    """Emit resolved run styles, including resets of the parent text style."""
    parts = [
        f'fill="{run.fill}"',
        f'font-family="{run.font_family}"',
        f'font-size="{fmt_num(run.font_size_px)}"',
        f'fill-opacity="{format_ooxml_alpha(run.fill_opacity)}"',
        f'font-weight="{"bold" if run.bold else "normal"}"',
        f'font-style="{"italic" if run.italic else "normal"}"',
    ]
    if run.underline and run.strikethrough:
        parts.append('text-decoration="underline line-through"')
    elif run.underline:
        parts.append('text-decoration="underline"')
    elif run.strikethrough:
        parts.append('text-decoration="line-through"')
    else:
        parts.append('text-decoration="none"')
    if run.letter_spacing_px:
        parts.append(f'letter-spacing="{fmt_num(run.letter_spacing_px)}"')
    return " " + " ".join(parts)


def _run_tspan_markup(run: TextRun) -> str:
    formula_attr = ""
    if run.formula_latex is not None:
        formula_attr = (
            ' data-pptx-inline-formula="'
            + _xml_escape(run.formula_latex)
            + '"'
        )
    return (
        f"<tspan{_run_tspan_attrs(run)}{formula_attr}>"
        f"{_xml_escape(run.text)}</tspan>"
    )


def _wrap_run_hyperlink(markup: str, run: TextRun) -> str:
    """Wrap one visible SVG run in the canonical hyperlink carrier."""
    if not run.hyperlink_href:
        return markup
    provenance = (
        f' {SOURCE_HREF_ATTR}="{_xml_escape(run.hyperlink_href)}"'
        if run.hyperlink_href.startswith('#slide-') else ''
    )
    return f'<a href="{_xml_escape(run.hyperlink_href)}"{provenance}>{markup}</a>'


def _xml_escape(text: str) -> str:
    return (text.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace('"', "&quot;"))
