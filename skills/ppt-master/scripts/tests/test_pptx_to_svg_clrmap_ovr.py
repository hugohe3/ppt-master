#!/usr/bin/env python3
"""Verify slide and layout p:clrMapOvr overrides in PPTX-to-SVG conversion.

Usage: python3 -m unittest tests.test_pptx_to_svg_clrmap_ovr
Examples: Run the module from the scripts directory.
Dependencies: python-pptx
"""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Inches

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pptx_to_svg.color_resolver import ColorPalette  # noqa: E402
from pptx_to_svg.converter import ConvertOptions, ConvertResult, convert_pptx_to_svg  # noqa: E402
from pptx_to_svg.emu_units import NS  # noqa: E402
from pptx_to_svg.ooxml_loader import PartRef  # noqa: E402

_CT = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/ppt/presentation.xml"
    ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
  <Override PartName="/ppt/slides/slide1.xml"
    ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>
  <Override PartName="/ppt/slideLayouts/slideLayout1.xml"
    ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>
  <Override PartName="/ppt/slideMasters/slideMaster1.xml"
    ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>
  <Override PartName="/ppt/theme/theme1.xml"
    ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>
</Types>"""

_ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
    Target="ppt/presentation.xml"/>
</Relationships>"""

_PRES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
  xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>
  <p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>
  <p:sldSz cx="12192000" cy="6858000"/>
  <p:notesSz cx="6858000" cy="9144000"/>
</p:presentation>"""

_PRES_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
    Target="slideMasters/slideMaster1.xml"/>
  <Relationship Id="rId2"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
    Target="slides/slide1.xml"/>
</Relationships>"""

_THEME = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="TestTheme">
  <a:themeElements>
    <a:clrScheme name="TestColors">
      <a:dk1><a:srgbClr val="111111"/></a:dk1>
      <a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>
      <a:dk2><a:srgbClr val="222222"/></a:dk2>
      <a:lt2><a:srgbClr val="EEEEEE"/></a:lt2>
      <a:accent1><a:srgbClr val="1F5E7A"/></a:accent1>
      <a:accent2><a:srgbClr val="B4492C"/></a:accent2>
      <a:accent3><a:srgbClr val="2E7D32"/></a:accent3>
      <a:accent4><a:srgbClr val="6A1B9A"/></a:accent4>
      <a:accent5><a:srgbClr val="00838F"/></a:accent5>
      <a:accent6><a:srgbClr val="EF6C00"/></a:accent6>
      <a:hlink><a:srgbClr val="0055AA"/></a:hlink>
      <a:folHlink><a:srgbClr val="551A8B"/></a:folHlink>
    </a:clrScheme>
    <a:fontScheme name="TestFonts">
      <a:majorFont><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>
      <a:minorFont><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont>
    </a:fontScheme>
    <a:fmtScheme name="TestFmt">
      <a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>
      <a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>
      <a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>
      <a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>
    </a:fmtScheme>
  </a:themeElements>
</a:theme>"""

_MASTER = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
  xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr/>
    </p:spTree>
  </p:cSld>
  <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2"
    accent1="accent1" accent2="accent2" accent3="accent3"
    accent4="accent4" accent5="accent5" accent6="accent6"
    hlink="hlink" folHlink="folHlink"/>
  <p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>
</p:sldMaster>"""

_MASTER_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
    Target="../slideLayouts/slideLayout1.xml"/>
  <Relationship Id="rId2"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
    Target="../theme/theme1.xml"/>
</Relationships>"""

_LAYOUT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
    Target="../slideMasters/slideMaster1.xml"/>
</Relationships>"""

_SLIDE_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1"
    Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
    Target="../slideLayouts/slideLayout1.xml"/>
</Relationships>"""

_DARK_OVERRIDE = (
    '<p:clrMapOvr><a:overrideClrMapping bg1="dk1" tx1="lt1" bg2="dk2" tx2="lt2" '
    'accent1="accent2" accent2="accent1" accent3="accent3" accent4="accent4" '
    'accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink">'
    "<a:extLst/></a:overrideClrMapping>"
    "</p:clrMapOvr>"
)

_SLIDE_OVERRIDE = (
    '<p:clrMapOvr><a:overrideClrMapping bg1="dk2" tx1="lt2" bg2="dk1" tx2="lt1" '
    'accent1="accent3" accent2="accent2" accent3="accent1" accent4="accent4" '
    'accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
    "</p:clrMapOvr>"
)

_MASTER_RESET = "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>"


def _set_override(part, override: str) -> None:
    """Replace python-pptx's built-in reset, or remove it to inherit the layout."""
    root = part.element
    existing = root.find(qn("p:clrMapOvr"))
    if existing is not None:
        root.remove(existing)
    if override:
        wrapper = parse_xml(f'<root {nsdecls("p", "a")}>{override}</root>')
        root.insert(root.index(root.find(qn("p:cSld"))) + 1, wrapper[0])


def _add_textbox(slide, label: str, y: int = 1):
    box = slide.shapes.add_textbox(Inches(1), Inches(y), Inches(6), Inches(1))
    box.name = label
    box.text = label
    return box


def _run_fills(svg: str) -> dict[str, str]:
    return {
        span.text: span.attrib["fill"]
        for span in ET.fromstring(svg).iterfind(".//{*}tspan") if span.text
    }


def _write_deck(
    path: Path,
    *,
    layout_ovr: str = "",
    slide_ovr: str = "",
) -> Path:
    layout = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
  xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank">
  <p:cSld name="DarkSection">
    <p:bg><p:bgPr><a:solidFill><a:schemeClr val="bg1"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr/>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="LayoutBanner"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="0" y="0"/><a:ext cx="1219200" cy="685800"/></a:xfrm>
          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
          <a:solidFill><a:schemeClr val="accent1"/></a:solidFill>
        </p:spPr>
      </p:sp>
    </p:spTree>
  </p:cSld>
  {layout_ovr}
</p:sldLayout>"""

    slide = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
  xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:bg><p:bgPr><a:solidFill><a:schemeClr val="bg1"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr/>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="AccentCard"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="914400" y="914400"/><a:ext cx="2743200" cy="1371600"/></a:xfrm>
          <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
          <a:solidFill><a:schemeClr val="accent1"/></a:solidFill>
        </p:spPr>
        <p:txBody>
          <a:bodyPr/>
          <a:lstStyle/>
          <a:p>
            <a:r>
              <a:rPr lang="en-US" sz="2400">
                <a:solidFill><a:schemeClr val="tx1"/></a:solidFill>
              </a:rPr>
              <a:t>Section</a:t>
            </a:r>
          </a:p>
        </p:txBody>
      </p:sp>
    </p:spTree>
  </p:cSld>
  {slide_ovr}
</p:sld>"""

    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", _CT)
        zf.writestr("_rels/.rels", _ROOT_RELS)
        zf.writestr("ppt/presentation.xml", _PRES)
        zf.writestr("ppt/_rels/presentation.xml.rels", _PRES_RELS)
        zf.writestr("ppt/theme/theme1.xml", _THEME)
        zf.writestr("ppt/slideMasters/slideMaster1.xml", _MASTER)
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", _MASTER_RELS)
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", layout)
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", _LAYOUT_RELS)
        zf.writestr("ppt/slides/slide1.xml", slide)
        zf.writestr("ppt/slides/_rels/slide1.xml.rels", _SLIDE_RELS)
    return path


def _svg_fills(svg_text: str) -> tuple[set[str], set[str]]:
    root = ET.fromstring(svg_text)
    rect_fills: set[str] = set()
    text_fills: set[str] = set()
    for elem in root.iter():
        tag = elem.tag.rsplit("}", 1)[-1]
        fill = elem.attrib.get("fill")
        if not fill:
            continue
        if tag in {"rect", "path"}:
            rect_fills.add(fill.upper())
        elif tag in {"text", "tspan"}:
            text_fills.add(fill.upper())
    return rect_fills, text_fills


class PptxToSvgClrMapOvrTests(unittest.TestCase):
    def _convert_template(self, prs) -> ConvertResult:
        with tempfile.TemporaryDirectory() as tmp:
            deck = Path(tmp) / "template.pptx"
            prs.save(deck)
            options = ConvertOptions(inheritance_mode="both", strict=True)
            result = convert_pptx_to_svg(deck, options=options)
        self.assertEqual(result.diagnostics, [])
        return result

    def test_default_template_textbox_inherits_light_text_on_dark_background(self) -> None:
        for scope in ("slide", "layout"):
            with self.subTest(scope=scope):
                prs = Presentation()
                layout = prs.slide_layouts[6]
                slide = prs.slides.add_slide(layout)
                _add_textbox(slide, "Ordinary")
                if scope == "layout":
                    _set_override(slide, "")
                    _set_override(layout, _DARK_OVERRIDE)
                else:
                    _set_override(slide, _DARK_OVERRIDE)
                result = self._convert_template(prs)
                for view in (result.slides, result.flat_slides):
                    self.assertEqual(_run_fills(view[0].svg), {"Ordinary": "#FFFFFF"})
                flat = ET.fromstring(result.flat_slides[0].svg)
                self.assertEqual(flat.find("{*}rect").get("fill"), "#000000")

    def test_text_defaults_follow_paragraph_level_and_local_precedence(self) -> None:
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        _set_override(slide, _DARK_OVERRIDE)
        other = prs.slide_master.element.find("p:txStyles/p:otherStyle", NS)
        other.find("a:lvl1pPr/a:defRPr/a:latin", NS).set("typeface", "Arial")
        other.find("a:lvl2pPr/a:defRPr/a:solidFill/a:schemeClr", NS).set("val", "accent1")
        # Leave the master size intact so only color falls through to defaultTextStyle.
        level3 = other.find("a:lvl3pPr/a:defRPr", NS)
        level3.remove(level3.find("a:solidFill", NS))
        default = prs.element.find("p:defaultTextStyle", NS)
        default.find("a:lvl3pPr/a:defRPr/a:solidFill/a:schemeClr", NS).set("val", "accent3")
        levels = _add_textbox(slide, "Master")
        levels.text = "Master\nPresentation"
        for level, paragraph in enumerate(levels.text_frame.paragraphs, start=1):
            paragraph.level = level
        levels.element.find("p:txBody/a:lstStyle", NS).append(parse_xml(
            f'<a:lvl2pPr {nsdecls("a")}><a:defRPr b="1"/></a:lvl2pPr>'
        ))

        styled = _add_textbox(slide, "FontRef", 3)
        styled.text = "FontRef\nLocal"
        styled.text_frame.paragraphs[1].level = 1
        styled.element.insert(2, parse_xml(
            f'<p:style {nsdecls("p", "a")}><a:lnRef idx="0"/><a:fillRef idx="0"/>'
            '<a:effectRef idx="0"/><a:fontRef idx="minor">'
            '<a:schemeClr val="accent2"/></a:fontRef></p:style>'
        ))
        styled.element.find("p:txBody/a:lstStyle", NS).append(parse_xml(
            f'<a:lvl2pPr {nsdecls("a")}><a:defRPr><a:solidFill><a:schemeClr val="tx1"/>'
            '</a:solidFill></a:defRPr></a:lvl2pPr>'
        ))
        black = _add_textbox(slide, "Explicit", 5)
        black.text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor(0, 0, 0)
        result = self._convert_template(prs)
        for view in (result.slides, result.flat_slides):
            self.assertEqual(_run_fills(view[0].svg), {
                "Master": "#C0504D",
                "Presentation": "#9BBB59",
                "FontRef": "#4F81BD",
                "Local": "#FFFFFF",
                "Explicit": "#000000",
            })
            spans = ET.fromstring(view[0].svg).iterfind(".//{*}tspan")
            fonts = {span.text: span.get("font-family") for span in spans}
            self.assertTrue(fonts["FontRef"].startswith("Calibri"))
            self.assertTrue(fonts["Explicit"].startswith("Arial"))

    def test_without_master_text_style_uses_presentation_then_black(self) -> None:
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        _set_override(slide, _DARK_OVERRIDE)
        _add_textbox(slide, "Ordinary")
        styles = prs.slide_master.element.find("p:txStyles", NS)
        styles.remove(styles.find("p:otherStyle", NS))
        result = self._convert_template(prs)
        self.assertEqual(_run_fills(result.slides[0].svg), {"Ordinary": "#FFFFFF"})
        prs.element.remove(prs.element.find("p:defaultTextStyle", NS))
        result = self._convert_template(prs)
        self.assertEqual(_run_fills(result.slides[0].svg), {"Ordinary": "#000000"})

    def test_local_bullets_and_existing_runs_keep_their_effective_color(self) -> None:
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        _set_override(slide, _DARK_OVERRIDE)
        box = _add_textbox(slide, "Existing")
        level = prs.slide_master.element.find("p:txStyles/p:otherStyle/a:lvl1pPr", NS)
        level.insert(0, parse_xml(
            f'<a:buClr {nsdecls("a")}><a:srgbClr val="000000"/></a:buClr>'
        ))
        level.insert(1, parse_xml(f'<a:buNone {nsdecls("a")}/>'))
        paragraph = box.element.find("p:txBody/a:p", NS)
        paragraph.insert(0, parse_xml(
            f'<a:pPr {nsdecls("a")}><a:buClrTx/><a:buChar char="•"/></a:pPr>'
        ))
        paragraph.append(parse_xml(
            f'<a:endParaRPr {nsdecls("a")}><a:solidFill><a:srgbClr val="000000"/>'
            '</a:solidFill></a:endParaRPr>'
        ))
        result = self._convert_template(prs)
        for view in (result.slides, result.flat_slides):
            fills = _run_fills(view[0].svg)
            self.assertEqual("".join(fills), "• Existing")
            self.assertEqual(set(fills.values()), {"#FFFFFF"})

    def test_mixed_layers_apply_the_palette_of_each_view(self) -> None:
        prs = Presentation()
        layout = prs.slide_layouts[6]
        slide = prs.slides.add_slide(layout)
        _set_override(layout, _DARK_OVERRIDE)
        _set_override(slide, _SLIDE_OVERRIDE)
        # Move ordinary text shapes into the two decoration trees. Only the
        # master supplies a background, via the template's p:bgRef to bg1.
        parts = ((prs.slide_master, "Master"), (layout, "Layout"), (slide, "Slide"))
        for y, (part, label) in enumerate(parts, 1):
            box = _add_textbox(slide, label, y)
            box.fill.solid()
            box.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
            if part is not slide:
                box.element.find("p:nvSpPr/p:cNvPr", NS).set("id", str(20 + y))
                part.element.spTree.append(box.element)

        result = self._convert_template(prs)
        standalone = next(
            item for item in result.layouts if item.part_path == result.slides[0].layout_part_path
        )
        for view, labels, bg, accent, text in (
            (result.slides[0], ("Slide",), None, "#9BBB59", "#EEECE1"),
            (result.flat_slides[0], ("Master", "Layout", "Slide"), "#1F497D", "#9BBB59", "#EEECE1"),
            (standalone, ("Layout",), None, "#C0504D", "#FFFFFF"),
            (result.masters[0], ("Master",), "#FFFFFF", "#4F81BD", "#000000"),
        ):
            with self.subTest(labels=labels):
                root = ET.fromstring(view.svg)
                background = root.find("{*}rect")
                self.assertEqual(background.get("fill") if background is not None else None, bg)
                groups = {
                    group.get("data-name"): group for group in root.findall("{*}g")
                    if group.get("data-name") in {"Master", "Layout", "Slide"}
                }
                self.assertEqual(tuple(groups), labels)
                for label, group in groups.items():
                    detail = group.find(".//{*}path[@data-pptx-part='geometry-detail']")
                    self.assertEqual(detail.get("fill"), accent)
                    span = group.find(".//{*}tspan")
                    self.assertEqual((span.text, span.get("fill")), (label, text))

    def test_slide_overrides_are_isolated_on_one_layout(self) -> None:
        prs = Presentation()
        layout = prs.slide_layouts[6]
        _set_override(layout, _DARK_OVERRIDE)
        cases = (
            (_SLIDE_OVERRIDE, "#1F497D", "#EEECE1"),
            (_MASTER_RESET, "#FFFFFF", "#000000"),
            ("", "#000000", "#FFFFFF"),
        )
        for override, _, _ in cases:
            slide = prs.slides.add_slide(layout)
            _set_override(slide, override)
            _add_textbox(slide, "Ordinary")
        result = self._convert_template(prs)
        for index, (_, background, text) in enumerate(cases):
            with self.subTest(slide=index + 1):
                for view in (result.slides, result.flat_slides):
                    self.assertEqual(_run_fills(view[index].svg), {"Ordinary": text})
                flat = ET.fromstring(result.flat_slides[index].svg)
                self.assertEqual(flat.find("{*}rect").get("fill"), background)

    def test_only_override_mapping_allows_one_extension_list_in_strict_mode(self) -> None:
        master = PartRef("master.xml", ET.fromstring(_MASTER))
        palette = ColorPalette(master, None)
        duplicate = _DARK_OVERRIDE.replace("<a:extLst/>", "<a:extLst/><a:extLst/>")
        root = ET.fromstring(f'<p:sld {nsdecls("p", "a")}>{duplicate}</p:sld>')
        slide = PartRef("slide.xml", root)
        with self.assertRaisesRegex(ValueError, "invalid DrawingML overrideClrMapping structure"):
            palette.with_clr_map_override(slide)
        ET.SubElement(master.xml.find("p:clrMap", NS), qn("a:extLst"))
        with self.assertRaisesRegex(ValueError, "invalid DrawingML color map structure"):
            ColorPalette(master, None)

    def test_compatible_aliases_preserve_the_three_argument_diagnostic_sink(self) -> None:
        master = PartRef("master.xml", ET.fromstring(_MASTER))
        messages = []
        palette = ColorPalette(
            master, None, strict=False,
            diagnostic_sink=lambda code, message, fallback: messages.append(code),
        )
        for alias, slot in (("bg1", "lt1"), ("bg2", "lt2"), ("tx1", "dk1"), ("tx2", "dk2")):
            with self.subTest(alias=alias):
                xml = _DARK_OVERRIDE.replace('accent1="accent2"', f'accent1="{alias}"')
                root = ET.fromstring(f'<p:sldLayout {nsdecls("p", "a")}>{xml}</p:sldLayout>')
                layout = PartRef("layout.xml", root)
                with self.assertRaisesRegex(ValueError, "color-map override target"):
                    ColorPalette(master, None).with_clr_map_override(layout)
                messages.clear()
                derived = palette.with_clr_map_override(None, fallback_part=layout)
                self.assertEqual(messages, ["theme-color-map-normalized"])
                self.assertEqual(derived.clr_map["accent1"], slot)
                self.assertEqual(palette.clr_map["accent1"], "accent1")

    def test_malformed_layout_diagnostic_belongs_to_layout_once(self) -> None:
        malformed = _DARK_OVERRIDE.replace('accent1="accent2"', 'accent1="tx1"')
        with tempfile.TemporaryDirectory() as tmp:
            deck = _write_deck(Path(tmp) / "fallback.pptx", layout_ovr=malformed)
            with self.assertRaisesRegex(ValueError, "invalid DrawingML color-map override target"):
                convert_pptx_to_svg(deck, options=ConvertOptions(strict=True))
            for mode in ("flat", "both"):
                with self.subTest(mode=mode):
                    options = ConvertOptions(inheritance_mode=mode)
                    result = convert_pptx_to_svg(deck, options=options)
                    self.assertEqual(len(result.diagnostics), 1, result.diagnostics)
                    diagnostic = result.diagnostics[0]
                    self.assertEqual(diagnostic.code, "theme-color-map-normalized")
                    self.assertEqual(diagnostic.part_path, "ppt/slideLayouts/slideLayout1.xml")
                    self.assertIsNone(diagnostic.slide_index)
                    self.assertIn(diagnostic.part_path, diagnostic.message)
                    # The recovered tx1 alias means dk1, even though this override maps tx1 to lt1.
                    self.assertEqual(_svg_fills(result.slides[0].svg)[0], {"#111111"})

    def test_layout_override_applies_to_slide_and_layered_layout_svg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            deck = _write_deck(Path(tmp) / "dark_layout.pptx", layout_ovr=_DARK_OVERRIDE)
            result = convert_pptx_to_svg(
                deck,
                options=ConvertOptions(inheritance_mode="both", strict=True),
            )
            # Layered slide, flat slide, and layout SVG must all use the dark override:
            # bg1 -> dk1 (#111111), accent1 -> accent2 (#B4492C), tx1 -> lt1 (#FFFFFF).
            for svg in (result.slides[0].svg, result.flat_slides[0].svg):
                rect_fills, text_fills = _svg_fills(svg)
                self.assertIn("#111111", rect_fills)
                self.assertIn("#B4492C", rect_fills)
                self.assertIn("#FFFFFF", text_fills)
                self.assertNotIn("#1F5E7A", rect_fills)

            layout_rects, _ = _svg_fills(result.layouts[0].svg)
            self.assertIn("#111111", layout_rects)
            self.assertIn("#B4492C", layout_rects)
            self.assertNotIn("#1F5E7A", layout_rects)

    def test_slide_override_takes_precedence_over_layout_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            deck = _write_deck(
                Path(tmp) / "slide_ovr.pptx",
                layout_ovr=_DARK_OVERRIDE,
                slide_ovr=_SLIDE_OVERRIDE,
            )
            result = convert_pptx_to_svg(
                deck,
                options=ConvertOptions(inheritance_mode="flat", strict=True),
            )
            # Slide override: bg1 -> dk2 (#222222), accent1 -> accent3 (#2E7D32), tx1 -> lt2 (#EEEEEE).
            rect_fills, text_fills = _svg_fills(result.slides[0].svg)
            self.assertIn("#222222", rect_fills)
            self.assertIn("#2E7D32", rect_fills)
            self.assertIn("#EEEEEE", text_fills)
            self.assertNotIn("#B4492C", rect_fills)

    def test_slide_master_clr_mapping_resets_layout_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            deck = _write_deck(
                Path(tmp) / "master_reset.pptx",
                layout_ovr=_DARK_OVERRIDE,
                slide_ovr=_MASTER_RESET,
            )
            result = convert_pptx_to_svg(
                deck,
                options=ConvertOptions(inheritance_mode="both", strict=True),
            )
            # Slide explicitly resets to master clrMap: bg1 -> lt1 (#FFFFFF),
            # accent1 -> accent1 (#1F5E7A), tx1 -> dk1 (#111111),
            # while the layout SVG itself keeps the layout's dark override.
            rect_fills, text_fills = _svg_fills(result.slides[0].svg)
            self.assertIn("#FFFFFF", rect_fills)
            self.assertIn("#1F5E7A", rect_fills)
            self.assertIn("#111111", text_fills)
            self.assertNotIn("#B4492C", rect_fills)

            layout_rects, _ = _svg_fills(result.layouts[0].svg)
            self.assertIn("#B4492C", layout_rects)

    def test_strict_rejects_malformed_override_while_tolerant_normalizes(self) -> None:
        malformed = '<p:clrMapOvr><a:overrideClrMapping bg1="dk1" accent1="bogus"/></p:clrMapOvr>'
        with tempfile.TemporaryDirectory() as tmp:
            deck = _write_deck(Path(tmp) / "malformed.pptx", slide_ovr=malformed)
            with self.assertRaises(ValueError):
                convert_pptx_to_svg(
                    deck,
                    options=ConvertOptions(inheritance_mode="flat", strict=True),
                )
            tolerant = convert_pptx_to_svg(
                deck,
                options=ConvertOptions(inheritance_mode="flat", strict=False),
            )
            rect_fills, _ = _svg_fills(tolerant.slides[0].svg)
            # Valid bg1="dk1" entry is applied; invalid accent1="bogus" falls back to master accent1.
            self.assertIn("#111111", rect_fills)
            self.assertIn("#1F5E7A", rect_fills)
            self.assertEqual(len(tolerant.diagnostics), 1, tolerant.diagnostics)
            diagnostic = tolerant.diagnostics[0]
            self.assertEqual(diagnostic.code, "theme-color-map-normalized")
            self.assertEqual(diagnostic.part_path, "ppt/slides/slide1.xml")
            self.assertEqual(diagnostic.slide_index, 1)
