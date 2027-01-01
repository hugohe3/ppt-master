#!/usr/bin/env python3
"""PPT Master - PPTX XML recovery regressions

Exercise recoverable part encodings through the SVG and Markdown converters.

Usage:
    python3 -m unittest tests.test_pptx_xml_recovery

Examples:
    python3 -m unittest tests.test_pptx_xml_recovery.PptxXmlRecoveryTests

Dependencies:
    Pillow, lxml and python-pptx.
"""

import io
import json
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.opc.constants import CONTENT_TYPE, RELATIONSHIP_TYPE
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.oxml.ns import nsdecls
from pptx.util import Inches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source_to_md"))

from ppt_to_md import convert_presentation_to_markdown  # noqa: E402
from pptx_ooxml.diagram_read import DIAGRAM_NS  # noqa: E402
from pptx_to_svg.converter import convert_pptx_to_svg  # noqa: E402
from pptx_to_svg.emu_units import NS  # noqa: E402


_SVG = "ppt/media/vector.svg"
_NOTES = "ppt/notesSlides/notesSlide1.xml"
_TABLE_STYLES = "ppt/tableStyles.xml"
_SLIDE = "ppt/slides/slide1.xml"
_PRESENTATION = "ppt/presentation.xml"


class PptxXmlRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / "deck.pptx"
        deck = Presentation()
        first = deck.slides.add_slide(deck.slide_layouts[6])
        second = deck.slides.add_slide(deck.slide_layouts[6])
        for index, slide in enumerate((first, second), 1):
            slide.shapes.add_textbox(0, 0, Inches(4), Inches(1)).text = f"Body {index}"
            slide.notes_slide.notes_text_frame.text = f"Note {index}"
        table = first.shapes.add_table(1, 1, 0, Inches(2), Inches(4), Inches(1)).table
        table.cell(0, 0).text = "Table body"
        stream = io.BytesIO()
        Image.new("RGB", (8, 8), "red").save(stream, "PNG")
        self.png = stream.getvalue()
        picture = first.shapes.add_picture(stream, Inches(5), 0, Inches(1))
        vector = Part(
            PackURI(f"/{_SVG}"), "image/svg+xml", first.part.package,
            b'<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg"/>',
        )
        rid = first.part.relate_to(vector, RELATIONSHIP_TYPE.IMAGE)
        picture.element.xpath(".//a:blip")[0].append(etree.fromstring(
            f'<a:extLst {nsdecls("a", "r")} xmlns:asvg="{NS["asvg"]}">'
            '<a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">'
            f'<asvg:svgBlip r:embed="{rid}"/></a:ext></a:extLst>'
        ))
        deck.save(self.source)
        with zipfile.ZipFile(self.source) as archive:
            self.parts = {name: archive.read(name) for name in archive.namelist()}

    def _rewrite(self, part: str, encoding: bytes) -> None:
        payload = self.parts[part].replace(b"UTF-8", encoding, 1) if encoding else b"<bad"
        self.assertNotEqual(payload, self.parts[part])
        with zipfile.ZipFile(self.source, "w") as archive:
            for name, data in self.parts.items():
                archive.writestr(name, payload if name == part else data)

    def test_optional_xml_failure_preserves_visible_content_and_other_notes(self) -> None:
        cases = {
            _SVG: "picture-source-fallback",
            _TABLE_STYLES: "table-styles-omitted",
            _NOTES: "notes-omitted",
        }
        for part, code in cases.items():
            for encoding in (b"x-foo", b"GBK", b""):
                with self.subTest(part=part, encoding=encoding):
                    self._rewrite(part, encoding)
                    result = convert_pptx_to_svg(self.source)
                    warnings = [item for item in result.diagnostics if item.code == code]
                    self.assertEqual(len(warnings), 1, result.diagnostics)
                    self.assertNotIn("object-replaced", [item.code for item in result.diagnostics])
                    self.assertIn("Body 1", result.slides[0].svg)
                    self.assertIn("Body 2", result.slides[1].svg)
                    self.assertIn("Table body", result.slides[0].svg)
                    notes = [note.markdown for note in result.speaker_notes]
                    self.assertEqual(notes, ["Note 2"] if part == _NOTES else ["Note 1", "Note 2"])
                    if part == _SVG:
                        self.assertIn(part, warnings[0].message)
                        self.assertIn(self.png, result.slides[0].media_files.values())
                        self.assertIn(".png", result.slides[0].svg)
                    else:
                        self.assertEqual(warnings[0].part_path, part)
                        self.assertIn("vector.svg", result.slides[0].svg)

    def test_required_xml_failure_still_stops_import(self) -> None:
        for part in (_PRESENTATION, _SLIDE, "ppt/_rels/presentation.xml.rels"):
            for encoding in (b"x-foo", b"GBK"):
                with self.subTest(part=part, encoding=encoding):
                    self._rewrite(part, encoding)
                    with self.assertRaises(RuntimeError) as error:
                        convert_pptx_to_svg(self.source)
                    self.assertIn(part, str(error.exception))

    def test_smartart_scan_failure_keeps_readable_markdown(self) -> None:
        cases = {
            _SLIDE: "Slide 1: SmartArt scan failed",
            _PRESENTATION: "SmartArt package scan failed",
        }
        for part, warning in cases.items():
            with self.subTest(part=part), redirect_stdout(io.StringIO()):
                self._rewrite(part, b"GBK")
                markdown = convert_presentation_to_markdown(str(self.source))
                self.assertIn("Body 1", markdown)
                self.assertIn("Body 2", markdown)
                self.assertIn("Table body", markdown)
                count = markdown.count("SmartArt scan unavailable")
                self.assertEqual(count, 1 if part == _SLIDE else 2)
                profile = self.source.with_suffix(".conversion_profile.json")
                warnings = json.loads(profile.read_text(encoding="utf-8"))["warnings"]
                found = any(warning in item and part in item for item in warnings)
                self.assertTrue(found, warnings)

    def test_unknown_diagram_encoding_only_degrades_that_diagram(self) -> None:
        deck = Presentation(self.source)
        slide = deck.slides[1]
        data = Part(
            PackURI("/ppt/diagrams/data1.xml"), CONTENT_TYPE.DML_DIAGRAM_DATA,
            slide.part.package, b'<?xml version="1.0" encoding="x-foo"?><data/>',
        )
        rid = slide.part.relate_to(data, RELATIONSHIP_TYPE.DIAGRAM_DATA)
        slide.shapes._spTree.append(etree.fromstring(
            f'<p:graphicFrame {nsdecls("p", "a", "r")} xmlns:dgm="{DIAGRAM_NS}">'
            '<p:nvGraphicFramePr><p:cNvPr id="3" name="Flow"/>'
            '<p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>'
            '<p:xfrm><a:off x="0" y="914400"/><a:ext cx="1000000" cy="914400"/></p:xfrm>'
            f'<a:graphic><a:graphicData uri="{DIAGRAM_NS}"><dgm:relIds r:dm="{rid}"/>'
            '</a:graphicData></a:graphic></p:graphicFrame>'
        ))
        deck.save(self.source)
        with redirect_stdout(io.StringIO()):
            markdown = convert_presentation_to_markdown(str(self.source))
        self.assertIn("Body 2", markdown)
        self.assertIn("SmartArt content unavailable: invalid-xml", markdown)
        self.assertNotIn("SmartArt scan unavailable", markdown)
