#!/usr/bin/env python3
"""
PPT Master - Native Formula Shape Builder

Build editable PowerPoint formula shapes from explicit LaTeX markers.

See references/native-formula.md for the owning block-formula contract.

Usage:
    Imported by the SVG-to-PPTX native-object converter.

Examples:
    from svg_to_pptx.native_objects.formula import build_native_formula

Dependencies:
    None (only uses standard library and local PPT Master modules)
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any
from xml.etree import ElementTree as ET

from ..drawingml.context import ConvertContext, ShapeResult
from ..drawingml.text_properties import _resolve_font_sizes, iter_visible_text_styles
from ..drawingml.utils import (
    _extract_inheritable_styles,
    _xml_escape,
    font_px_to_hpt,
    parse_hex_color,
    parse_opacity,
    parse_project_geometry_length,
    parse_project_paint,
)
from .formula_compiler import FormulaCompileError, compile_latex_to_omml
from .formula_profile import (
    ACCENT_COMMANDS,
    DELIMITER_COMMANDS,
    LIMIT_FUNCTIONS,
    NARY_COMMANDS,
    STANDARD_FUNCTIONS,
    SYMBOL_COMMANDS,
)
from .formula_run_properties import (
    merge_formula_control_properties,
    merge_formula_run_properties,
    serialize_styled_formula_omml,
)
from .marker_attributes import native_import_source
from .marker_common import _bounds, _element_local_bbox, _fallback_opacity, _hex_or_none, _local_tag, _style_attr


DML_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
MATH_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
A14_NS = "http://schemas.microsoft.com/office/drawing/2010/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_MATH_RUN = f"{{{MATH_NS}}}r"
_DML_RUN_PROPERTIES = f"{{{DML_NS}}}rPr"
_LANGUAGE_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
_PREVIEW_COMMAND_RE = re.compile(r"\\([A-Za-z]+)")
_MATH_COMMANDS = frozenset({
    *SYMBOL_COMMANDS, *NARY_COMMANDS, *LIMIT_FUNCTIONS, *STANDARD_FUNCTIONS,
    *ACCENT_COMMANDS, *DELIMITER_COMMANDS,
    "frac", "dfrac", "tfrac", "cfrac", "ifrac", "genfrac", "binom", "dbinom", "tbinom",
    "sqrt", "root", "begin", "end", "left", "right", "middle", "over", "atop", "choose",
})
_ALIGNMENTS = {
    "center": ("ctr", "center"),
    "left": ("l", "left"),
    "right": ("r", "right"),
}

for _prefix, _uri in (("a", DML_NS), ("m", MATH_NS)):
    try:
        ET.register_namespace(_prefix, _uri)
    except (ValueError, AttributeError):
        pass


@dataclass(frozen=True)
class FormulaSpec:
    """Validated formula source plus the PowerPoint text style to apply."""

    omml: str
    font_size_hpt: int
    color: str
    paragraph_alignment: str
    math_alignment: str
    language: str


def _positive_number(value: Any, field_name: str) -> float:
    if isinstance(value, bool):
        raise RuntimeError(f"Native PPTX formula {field_name} must be numeric")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError(
            f"Native PPTX formula {field_name} must be numeric"
        ) from exc
    if not math.isfinite(result) or result <= 0:
        raise RuntimeError(
            f"Native PPTX formula {field_name} must be a positive finite number"
        )
    return result


def _formula_language(payload: dict[str, Any], ctx: ConvertContext | None) -> str:
    raw = payload.get("language")
    if raw is None and ctx is not None:
        raw = ctx.primary_language
    language = str(raw or "en-US").strip()
    if len(language) > 35 or _LANGUAGE_RE.fullmatch(language) is None:
        raise RuntimeError(
            "Native PPTX formula language must be a compact BCP-47 tag"
        )
    return language


def raw_latex_preview_command(text: str) -> str | None:
    """Match whole math control words or braced commands, not arbitrary backslashes."""
    for match in _PREVIEW_COMMAND_RE.finditer(text):
        if match[1] in _MATH_COMMANDS or text.startswith("{", match.end()):
            return match[0]
    return None


def _has_preview_geometry(node: ET.Element, inherited: dict[str, str]) -> bool:
    """Allow painted vector previews, including gradients and pre-expansion references."""
    if _style_attr(node, "display") == "none" or not _fallback_opacity(node, "opacity", 1):
        return False
    style = {**inherited, **_extract_inheritable_styles(node)}
    style["visibility"] = _style_attr(node, "visibility") or inherited.get("visibility", "")
    tag = _local_tag(node)
    if tag in {"g", "a", "svg"}:
        return any(_has_preview_geometry(child, style) for child in node)
    if style["visibility"] in {"hidden", "collapse"}:
        return False
    if tag == "use":
        return True
    if tag not in {"circle", "ellipse", "line", "path", "polygon", "polyline", "rect"}:
        return False
    bounds = _element_local_bbox(node)
    if not bounds or bounds[:2] == bounds[2:]:
        return False
    try:
        for channel, default in (("fill", "#000000"), ("stroke", "none")):
            kind, _, alpha = parse_project_paint(style.get(channel, default), channel)
            if kind == "none" or not alpha or not parse_opacity(style.get(f"{channel}-opacity")):
                continue
            if channel == "stroke":
                return parse_project_geometry_length(style.get("stroke-width", "1"), "stroke-width") > 0
            if tag != "line" and bounds[0] != bounds[2] and bounds[1] != bounds[3]:
                return True
    except ValueError as exc:
        raise RuntimeError(f"Invalid native formula preview paint: {exc}") from exc
    return False


def _validate_formula_preview(elem: ET.Element, ctx: ConvertContext | None) -> None:
    inherited = ctx.inherited_styles if ctx is not None else None
    frames: dict[ET.Element, set[ET.Element]] = {}
    for frame, owner, _style in iter_visible_text_styles(elem, inherited):
        frames.setdefault(frame, set()).add(owner)
    if not frames and not _has_preview_geometry(elem, inherited or {}):
        raise RuntimeError("Native PPTX formula requires a non-empty visible SVG preview")

    def visible_text(node: ET.Element, owners: set[ET.Element]):
        if node in owners:
            yield node.text or ""
        for child in node:
            yield from visible_text(child, owners)
            if node in owners:
                yield child.tail or ""

    for frame, owners in frames.items():
        command = raw_latex_preview_command("".join(visible_text(frame, owners)))
        if command:
            raise RuntimeError(f"Native PPTX formula preview contains raw LaTeX {command}; use readable text")


def _preview_text_style(elem: ET.Element, ctx: ConvertContext | None) -> dict[str, Any]:
    """Use the first visible preview run, keeping absent properties unspecified."""
    inherited = ctx.inherited_styles if ctx is not None else None
    run = next(iter_visible_text_styles(elem, inherited), None)
    if run is None:
        return {}
    _, node, style = run
    defaults: dict[str, Any] = {}
    if color := parse_hex_color(style.get("fill", "")):
        defaults["color"] = f"#{color}"
    if "font-size" in style:
        sizes = ctx.text_font_sizes if ctx is not None else {}
        if id(node) not in sizes:
            sizes, _ = _resolve_font_sizes(elem)
        if sizes[id(node)] <= 400:
            defaults["font_size"] = sizes[id(node)]
    return defaults


def formula_font_size_hpt(size: float) -> int:
    """Apply the block formula cap and DrawingML's rounded point-size limits."""
    if size > 400:
        raise ValueError("Native PPTX formula font_size must not exceed 400 px")
    try:
        return font_px_to_hpt(size)
    except ValueError as exc:
        raise ValueError("Native PPTX formula font_size is outside the PowerPoint range") from exc


def validate_formula_payload(
    payload: dict[str, Any],
    *,
    ctx: ConvertContext | None = None,
    preview: ET.Element | None = None,
) -> FormulaSpec:
    """Validate and compile one block-formula payload."""
    latex = payload.get("latex")
    if not isinstance(latex, str) or not latex.strip():
        raise RuntimeError("Native PPTX formula metadata requires non-empty `latex`")

    display = str(payload.get("display") or "block").strip().lower()
    if display != "block":
        raise RuntimeError(
            "Native PPTX formula currently supports independent block formulas only"
        )

    if preview is not None:
        _validate_formula_preview(preview, ctx)
    if (
        preview is not None and ("color" not in payload or "font_size" not in payload)
        and native_import_source(preview) != "pptx" and not payload.get("preserve_source_style")
    ):
        payload = {**_preview_text_style(preview, ctx), **payload}
    raw_font_size = payload.get("font_size", 28)
    font_size_px = _positive_number(raw_font_size, "font_size")
    try:
        font_size_hpt = formula_font_size_hpt(font_size_px)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc

    raw_color = payload.get("color", "#000000")
    color = _hex_or_none(raw_color)
    if color is None:
        raise RuntimeError(
            "Native PPTX formula color must be a visible CSS color or HEX value"
        )

    alignment = str(payload.get("align") or "center").strip().lower()
    if alignment not in _ALIGNMENTS:
        choices = ", ".join(sorted(_ALIGNMENTS))
        raise RuntimeError(
            f"Native PPTX formula align must be one of: {choices}"
        )
    paragraph_alignment, math_alignment = _ALIGNMENTS[alignment]

    try:
        omml = compile_latex_to_omml(latex)
    except FormulaCompileError as exc:
        raise RuntimeError(f"Native PPTX formula LaTeX is unsupported: {exc}") from exc

    return FormulaSpec(
        omml=omml,
        font_size_hpt=font_size_hpt,
        color=color,
        paragraph_alignment=paragraph_alignment,
        math_alignment=math_alignment,
        language=_formula_language(payload, ctx),
    )


def _styled_omml(spec: FormulaSpec) -> str:
    """Apply DrawingML run styling and alignment to validated OMML."""
    root = ET.fromstring(spec.omml)
    if root.tag == f"{{{MATH_NS}}}oMathPara":
        para_properties = root.find(f"{{{MATH_NS}}}oMathParaPr")
        if para_properties is None:
            para_properties = ET.Element(f"{{{MATH_NS}}}oMathParaPr")
            root.insert(0, para_properties)
        justification = para_properties.find(f"{{{MATH_NS}}}jc")
        if justification is None:
            justification = ET.SubElement(
                para_properties,
                f"{{{MATH_NS}}}jc",
            )
        justification.set(f"{{{MATH_NS}}}val", spec.math_alignment)

    run_properties = ET.Element(
        _DML_RUN_PROPERTIES,
        {
            "lang": spec.language,
            "sz": str(spec.font_size_hpt),
            "dirty": "0",
        },
    )
    solid_fill = ET.SubElement(run_properties, f"{{{DML_NS}}}solidFill")
    ET.SubElement(
        solid_fill,
        f"{{{DML_NS}}}srgbClr",
        {"val": spec.color},
    )
    for tag in ("latin", "ea", "cs"):
        ET.SubElement(
            run_properties,
            f"{{{DML_NS}}}{tag}",
            {"typeface": "Cambria Math"},
        )

    for run in root.iter(_MATH_RUN):
        merge_formula_run_properties(run, run_properties)
    merge_formula_control_properties(root, run_properties)

    return serialize_styled_formula_omml(root)


def formula_fallback_xml(
    results: list[ShapeResult],
    ctx: ConvertContext,
    name: str,
) -> str:
    """Join converted preview shapes into one MCE Fallback shape (or none)."""
    if not results:
        return ""
    if len(results) == 1:
        return results[0].xml
    bounds = [result.bounds_emu for result in results if result.bounds_emu]
    if not bounds:
        return "\n".join(result.xml for result in results)
    min_x = min(box[0] for box in bounds)
    min_y = min(box[1] for box in bounds)
    ext_cx = max(max(box[2] for box in bounds) - min_x, 1)
    ext_cy = max(max(box[3] for box in bounds) - min_y, 1)
    shapes_xml = "\n".join(result.xml for result in results)
    return f'''<p:grpSp>
<p:nvGrpSpPr>
<p:cNvPr id="{ctx.next_id()}" name="{name}"/>
<p:cNvGrpSpPr/>
<p:nvPr/>
</p:nvGrpSpPr>
<p:grpSpPr>
<a:xfrm><a:off x="{min_x}" y="{min_y}"/><a:ext cx="{ext_cx}" cy="{ext_cy}"/>
<a:chOff x="{min_x}" y="{min_y}"/><a:chExt cx="{ext_cx}" cy="{ext_cy}"/></a:xfrm>
</p:grpSpPr>
{shapes_xml}
</p:grpSp>'''


def _preview_fallback_xml(elem: ET.Element, ctx: ConvertContext, name: str) -> str:
    """Convert the marker's SVG preview into native shapes for the MCE Fallback."""
    # Deferred import: the drawingml converter imports this package.
    from ..drawingml.converter import convert_element

    results = [
        result
        for child in elem
        if child.tag.rsplit("}", 1)[-1] != "metadata"
        and (result := convert_element(child, ctx)) is not None
    ]
    return formula_fallback_xml(results, ctx, name)


def build_native_formula(
    elem: ET.Element,
    ctx: ConvertContext,
    payload: dict[str, Any],
    spec: FormulaSpec | None = None,
) -> ShapeResult:
    """Build one editable formula whose MCE Fallback is its SVG preview."""
    formula_spec = spec or validate_formula_payload(payload, ctx=ctx, preview=elem)
    off_x, off_y, ext_cx, ext_cy = _bounds(elem, payload, ctx)
    shape_id = ctx.claim_shape_id(
        elem.get("data-pptx-shape-id"),
        elem.get("data-pptx-shape-scope"),
    )
    name = _xml_escape(
        str(payload.get("name") or elem.get("id") or f"Formula {shape_id}")
    )
    omml = _styled_omml(formula_spec)
    fallback_xml = _preview_fallback_xml(elem, ctx, name)
    if not fallback_xml:
        raise RuntimeError("Native PPTX formula requires a convertible visible SVG preview")

    xml = f'''<mc:AlternateContent xmlns:mc="{MC_NS}">
<mc:Choice xmlns:a14="{A14_NS}" Requires="a14">
<p:sp>
<p:nvSpPr>
<p:cNvPr id="{shape_id}" name="{name}"/>
<p:cNvSpPr txBox="1"><a:spLocks noGrp="1"/></p:cNvSpPr>
<p:nvPr/>
</p:nvSpPr>
<p:spPr>
<a:xfrm><a:off x="{off_x}" y="{off_y}"/><a:ext cx="{ext_cx}" cy="{ext_cy}"/></a:xfrm>
<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
<a:noFill/>
<a:ln><a:noFill/></a:ln>
</p:spPr>
<p:txBody>
<a:bodyPr lIns="0" tIns="0" rIns="0" bIns="0" wrap="none" anchor="ctr">
<a:normAutofit/>
</a:bodyPr>
<a:lstStyle/>
<a:p><a:pPr algn="{formula_spec.paragraph_alignment}"/>
<a14:m>{omml}</a14:m>
</a:p>
</p:txBody>
</p:sp>
</mc:Choice>
<mc:Fallback>
{fallback_xml}
</mc:Fallback>
</mc:AlternateContent>'''
    return ShapeResult(
        xml=xml,
        bounds_emu=(off_x, off_y, off_x + ext_cx, off_y + ext_cy),
    )
