#!/usr/bin/env python3
"""
PPT Master - Delivery Check Regression Tests

Exercise the public audit and both CLI report formats with synthetic packages.

Usage:
    python3 -m unittest tests.test_pptx_delivery_check

Examples:
    python3 -m unittest tests.test_pptx_delivery_check.DeliveryTests

Dependencies:
    Standard library, repository scripts and optional PyMuPDF for PDF fixtures.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from pptx_animations import create_sequence_timing_xml  # noqa: E402
from pptx_delivery_check import audit_pptx_delivery, main  # noqa: E402
from pptx_ooxml.ooxml import (  # noqa: E402
    CHART_CONTENT_TYPE,
    CT_NS,
    MC_NS,
    NS,
    P14_NS,
    REL_NS,
    SLIDE_CONTENT_TYPE,
    XLSX_CONTENT_TYPE,
)


_SLIDE = "ppt/slides/slide1.xml"
_SLIDE_RELS = "ppt/slides/_rels/slide1.xml.rels"
_CHART = "ppt/charts/chart1.xml"
_CHART_RELS = "ppt/charts/_rels/chart1.xml.rels"
_BOOK = "ppt/embeddings/data.xlsx"
_PRES = "ppt/presentation.xml"
_TYPES = "[Content_Types].xml"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_XMLNS = " ".join(f'xmlns:{prefix}="{uri}"' for prefix, uri in NS.items())
_START = '<a:stCxn id="6" idx="3"/>'
_END = '<a:endCxn id="7" idx="6"/>'
_PRESET = (
    '<anim:par presentation:preset-id="ooo-entrance-fade-in" presentation:preset-class="entrance">'
    '<anim:set smil:targetElement="id2"/><anim:transitionFilter smil:targetElement="id2" smil:type="fade"/>'
    '</anim:par>'
)
_PAGE_FILTER = '<anim:par smil:begin="id1.begin"><anim:transitionFilter smil:type="fade"/></anim:par>'


def _archive(parts: dict[str, str | bytes]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as package:
        for name, payload in parts.items():
            package.writestr(name, payload)
    return data.getvalue()


def _odp(*pages: str) -> bytes:
    # Impress writes page transitions as a shared page style and/or a targetless filter.
    xml = f'''<office:document-content
      xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
      xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
      xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
      xmlns:presentation="urn:oasis:names:tc:opendocument:xmlns:presentation:1.0"
      xmlns:smil="urn:oasis:names:tc:opendocument:xmlns:smil-compatible:1.0"
      xmlns:anim="urn:oasis:names:tc:opendocument:xmlns:animation:1.0">
      <office:automatic-styles><style:style style:name="dp1" style:family="drawing-page">
        <style:drawing-page-properties smil:type="fade" smil:subtype="crossfade"/>
      </style:style></office:automatic-styles>
      <office:body><office:presentation>{"".join(pages)}</office:presentation></office:body>
    </office:document-content>'''
    return _archive({"content.xml": xml})


def _rels(*items: tuple[str, str, str]) -> str:
    entries = "".join(
        f'<Relationship Id="{rid}" Type="{NS["r"]}/{kind}" Target="{target}"/>'
        for rid, kind, target in items
    )
    return f'<Relationships xmlns="{REL_NS}">{entries}</Relationships>'


def _types(overrides: dict[str, str]) -> str:
    entries = "".join(
        f'<Override PartName="/{name}" ContentType="{kind}"/>' for name, kind in overrides.items()
    )
    return (
        f'<Types xmlns="{CT_NS}"><Default Extension="xml" ContentType="application/xml"/>'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'{entries}</Types>'
    )


def _workbook() -> bytes:
    return _archive({
        _TYPES: _types({
            "xl/workbook.xml": XLSX_CONTENT_TYPE + ".main+xml",
            "xl/worksheets/data.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
            "xl/sharedStrings.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml",
        }),
        "_rels/.rels": _rels(("root", "officeDocument", "xl/workbook.xml")),
        "xl/workbook.xml": (
            f'<workbook xmlns="{_S}" xmlns:r="{NS["r"]}"><sheets>'
            '<sheet name="Data set" sheetId="1" r:id="ws"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": _rels(
            ("ws", "worksheet", "/xl/worksheets/data.xml"), ("str", "sharedStrings", "sharedStrings.xml"),
        ),
        "xl/sharedStrings.xml": f'<sst xmlns="{_S}"><si><r><t>Fir</t></r><r><t>st</t></r></si></sst>',
        "xl/worksheets/data.xml": f'''<worksheet xmlns="{_S}"><sheetData>
          <row r="2"><c r="A2" t="s"><v>0</v></c><c r="B2"><v>3.5</v></c></row>
          <row r="3"><c r="A3" t="inlineStr"><is><t>Last</t></is></c><c r="B3"><v>7</v></c></row>
        </sheetData></worksheet>''',
    })


def _deck() -> dict[str, str | bytes]:
    return {
        _TYPES: _types({
            _PRES: "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
            _SLIDE: SLIDE_CONTENT_TYPE, _CHART: CHART_CONTENT_TYPE, _BOOK: XLSX_CONTENT_TYPE,
        }),
        "_rels/.rels": _rels(("root", "officeDocument", _PRES)),
        _PRES: f'''<p:presentation {_XMLNS}>
          <p:sldIdLst><p:sldId id="256" r:id="page"/></p:sldIdLst>
          <p:sldSz cx="12192000" cy="6858000" type="screen16x9"/>
        </p:presentation>''',
        "ppt/_rels/presentation.xml.rels": _rels(("page", "slide", "slides/slide1.xml")),
        _SLIDE: f'''<p:sld {_XMLNS}><p:cSld><p:spTree>
          <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
          <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>
            <a:chOff x="-1" y="0"/><a:chExt cx="200" cy="150"/></a:xfrm></p:grpSpPr>
          <p:sp><p:nvSpPr><p:cNvPr id="2" name="Label"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
          <p:spPr><a:xfrm><a:off x="1" y="2"/><a:ext cx="300" cy="400"/></a:xfrm>
            <a:custGeom><a:gdLst><a:gd name="start" fmla="val 1"/></a:gdLst>
              <a:pathLst><a:path w="8" h="9"><a:moveTo><a:pt x="start" y="t"/></a:moveTo>
              <a:lnTo><a:pt x="-2" y="9"/></a:lnTo></a:path></a:pathLst></a:custGeom>
            <a:solidFill><a:srgbClr val="12aBcD"/></a:solidFill>
            <a:extLst><a:ext uri="example"/></a:extLst></p:spPr>
          <p:txBody><a:bodyPr/><a:p><a:r><a:t>Revenue</a:t></a:r></a:p></p:txBody></p:sp>
          <p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="3" name="Graph"/>
          <p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>
          <p:xfrm><a:off x="0" y="0"/><a:ext cx="3000" cy="4000"/></p:xfrm>
          <a:graphic><a:graphicData uri="{NS['c']}"><c:chart r:id="graph"/></a:graphicData></a:graphic>
          </p:graphicFrame></p:spTree></p:cSld>
          <p:timing><p:tnLst><p:par><p:cTn id="1" nodeType="tmRoot">
          <p:childTnLst><p:seq><p:cTn id="2" nodeType="mainSeq"><p:childTnLst>
          <p:animEffect transition="in" filter="fade"><p:cBhvr><p:cTn id="3" dur="500"/>
          <p:tgtEl><p:spTgt spid="2"/></p:tgtEl></p:cBhvr></p:animEffect>
          </p:childTnLst></p:cTn></p:seq></p:childTnLst></p:cTn></p:par></p:tnLst>
          <p:bldLst><p:bldP spid="2" grpId="0"/></p:bldLst></p:timing><p:extLst/></p:sld>''',
        _SLIDE_RELS: _rels(("graph", "chart", "../charts/chart1.xml")),
        _CHART: f'''<c:chartSpace {_XMLNS}><c:chart><c:plotArea><c:barChart><c:barDir val="col"/>
          <c:ser><c:idx val="0"/><c:order val="0"/>
          <c:cat><c:strRef><c:f>'Data set'!$A$2:$A$3</c:f><c:strCache><c:ptCount val="2"/>
          <c:pt idx="0"><c:v>First</c:v></c:pt><c:pt idx="1"><c:v>Last</c:v></c:pt>
          </c:strCache></c:strRef></c:cat>
          <c:val><c:numRef><c:f>'Data set'!$B$2:$B$3</c:f><c:numCache><c:ptCount val="2"/>
          <c:pt idx="1"><c:v>7</c:v></c:pt><c:pt idx="0"><c:v>3.5000001</c:v></c:pt>
          </c:numCache></c:numRef></c:val></c:ser><c:axId val="5"/><c:axId val="6"/></c:barChart>
          <c:catAx><c:axId val="5"/><c:scaling/><c:axPos val="b"/><c:crossAx val="6"/></c:catAx>
          <c:valAx><c:axId val="6"/><c:scaling/><c:axPos val="l"/>
          <c:majorGridlines><c:spPr/></c:majorGridlines><c:crossAx val="5"/></c:valAx>
          </c:plotArea></c:chart><c:spPr/><c:externalData r:id="book"/></c:chartSpace>''',
        _CHART_RELS: _rels(("book", "package", "../embeddings/./data.xlsx")),
        _BOOK: _workbook(),
    }


class DeliveryTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.deck = Path(folder.name) / "fixture.pptx"
        self.pdf = self.deck.with_suffix(".pdf")
        self.odp = self.deck.with_suffix(".odp")
        self.receipt = self.deck.parent / "preview" / "delivery_receipt.json"
        self.parts = _deck()
        self.deck.write_bytes(_archive(self.parts))

    def _change(self, part: str, old: str, new: str) -> dict:
        original = self.parts[part]
        self.assertIn(old, original)
        self.deck.write_bytes(_archive({**self.parts, part: original.replace(old, new, 1)}))
        return audit_pptx_delivery(self.deck)

    def _blocked(self, report: dict, code: str, detail: str = "") -> None:
        self.assertEqual(report["status"], "failed", report["errors"])
        matches = [entry for entry in report["errors"] if entry["code"] == code]
        self.assertTrue(matches, report["errors"])
        self.assertIn(detail, str(matches))

    def _cli(self, *args: str, status: int = 0) -> dict:
        output = io.StringIO()
        telemetry = io.StringIO()
        with redirect_stdout(output), redirect_stderr(telemetry):
            result = main([str(self.deck), *args])
        self.assertEqual(result, status, output.getvalue())
        if "--json" in args:
            self.assertEqual(len(output.getvalue().splitlines()), 1)
            self.assertNotIn("Typography (pt):", telemetry.getvalue())
        else:
            self.assertIn('\n  "schema": ', output.getvalue())
            self.assertEqual(telemetry.getvalue().count("Typography (pt):"), 1)
        return json.loads(output.getvalue())

    def test_valid_package_and_report_formats(self) -> None:
        original = self.deck.read_bytes()
        report = self._cli()
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["schema"], "ppt-master.pptx-delivery-check.v1")
        self.assertEqual(report["package"]["zip_integrity"], "passed")
        self.assertEqual(report["slides"]["count"], 1)
        self.assertEqual(report["motion"]["object_animations"]["timing_slides"], [1])
        self.assertNotIn("checks", report)
        compact = self._cli("--json")
        self.assertEqual(compact["typography"], report["typography"])
        self.assertEqual(report["typography"], {
            "total_visible_chars": 7, "unresolved_chars": 7,
            "p10_pt": None, "p50_pt": None, "p90_pt": None,
            "pct_below_11pt": 0.0, "pct_below_12pt": 0.0, "smallest_slides": [],
            "densest_slides": [{"slide": 1, "visible_chars": 7, "p50_pt": None}],
        })
        self.assertEqual(compact["issues"], [])
        self.assertEqual((compact["blocking_count"], compact["warning_count"]), (0, 0))
        self.assertEqual(compact["checks"]["pdf"]["status"], "skipped")
        self.assertEqual(compact["checks"]["charts"]["status"], "passed")
        self.assertEqual(self.deck.read_bytes(), original)

    def test_font_parts_require_valid_eot_relationships_and_order(self) -> None:
        from fontTools.fontBuilder import FontBuilder
        from fontTools.pens.ttGlyphPen import TTGlyphPen

        from font_subsetting import build_embedded_eot_font

        source = self.deck.parent / "tiny.ttf"
        builder = FontBuilder(1000, isTTF=True)
        glyphs = [".notdef", "R"]
        builder.setupGlyphOrder(glyphs)
        builder.setupCharacterMap({82: "R"})
        builder.setupGlyf({name: TTGlyphPen(None).glyph() for name in glyphs})
        builder.setupHorizontalMetrics(dict.fromkeys(glyphs, (500, 0)))
        builder.setupHorizontalHeader(ascent=800, descent=-200)
        builder.setupNameTable({"familyName": "Tiny", "styleName": "Regular"})
        builder.setupOS2(fsType=0)
        builder.setupPost()
        builder.save(source)
        eot = build_embedded_eot_font(source, "Tiny", 400, False, {82})
        font = "ppt/fonts/font1.fntdata"
        rels = "ppt/_rels/presentation.xml.rels"
        self.parts[_SLIDE] = self.parts[_SLIDE].replace(
            "<a:r>", '<a:r><a:rPr><a:latin typeface="Tiny"/></a:rPr>',
        )
        self.deck.write_bytes(_archive(self.parts))
        self.assertIn("Tiny", audit_pptx_delivery(self.deck)["fonts"]["portability_advisory_faces"])
        self.parts[font] = eot
        self.parts[_TYPES] = self.parts[_TYPES].replace(
            "</Types>", '<Default Extension="fntdata" ContentType="application/x-fontdata"/></Types>',
        )
        self.parts[rels] = _rels(("page", "slide", "slides/slide1.xml"), ("face", "font", "fonts/font1.fntdata"))
        listing = (
            '<p:embeddedFontLst><p:embeddedFont><p:font typeface="Tiny"/>'
            '<p:regular r:id="face"/></p:embeddedFont></p:embeddedFontLst>'
        )
        self.parts[_PRES] = self.parts[_PRES].replace(
            "<p:presentation ", '<p:presentation embedTrueTypeFonts="1" saveSubsetFonts="1" ',
        ).replace("</p:presentation>", f"<p:notesSz/>{listing}<p:defaultTextStyle/></p:presentation>")
        self.deck.write_bytes(_archive(self.parts))
        report = self._cli()
        self.assertEqual(report["errors"], [])
        self.assertNotIn("Tiny", report["fonts"]["portability_advisory_faces"])
        summary = report["fonts"]["embedded"]
        self.assertEqual((summary["families"], summary["part_count"], summary["bytes"]), (["Tiny"], 1, len(eot)))
        self._cli("--receipt-out", str(self.receipt))
        self.assertEqual(json.loads(self.receipt.read_bytes())["embedded_fonts"], summary)
        for payload in (b"", eot[:40], eot[:8] + struct.pack("<I", 1) + eot[12:],
                        eot[:34] + b"!!" + eot[36:], eot[:-1]):
            self.deck.write_bytes(_archive({**self.parts, font: payload}))
            failed = audit_pptx_delivery(self.deck)
            self._blocked(failed, "font_invalid_eot")
            self.assertIn("Tiny", failed["fonts"]["portability_advisory_faces"])
        for part, old, new, code in (
            (_PRES, listing + "<p:defaultTextStyle/>", "<p:defaultTextStyle/>" + listing, "font_list_order"),
            (_PRES, "<p:notesSz/>" + listing, listing + "<p:notesSz/>", "font_list_order"),
            (_PRES, listing, "", "font_list"),
            (_PRES, "</p:embeddedFontLst>", '<p:embeddedFont><p:font typeface="Empty"/>'
             '</p:embeddedFont></p:embeddedFontLst>', "font_list"),
            (_PRES, "</p:embeddedFont>", '<p:regular r:id="face"/></p:embeddedFont>', "font_list"),
            (_PRES, 'r:id="face"', 'r:id="unknown"', "font_relationship"),
            (rels, 'Type="' + NS["r"] + '/font"', 'Type="' + NS["r"] + '/image"', "font_relationship"),
            (rels, 'Id="face"', 'Id="face" TargetMode="External"', "font_relationship"),
            (rels, "fonts/font1.fntdata", "fonts/missing.fntdata", "font_relationship"),
            (_TYPES, "application/x-fontdata", "application/xml", "font_content_type"),
        ):
            with self.subTest(code=code, part=part):
                self._blocked(self._change(part, old, new), code)

    def test_receipt_matches_both_cli_formats_and_replaces_a_previous_pass(self) -> None:
        flag = ("--receipt-out", str(self.receipt))
        summary = self._cli("--json")
        self.assertEqual(self._cli("--json", *flag), summary)
        raw = self.receipt.read_text(encoding="utf-8")
        self.assertEqual(len(raw.splitlines()), 1)
        data = json.loads(raw)
        self.assertRegex(data.pop("checked_at"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z$")
        self.assertEqual(data, {
            "schema_version": 1,
            "pptx_path": str(self.deck.resolve()),
            "pptx_sha256": hashlib.sha256(self.deck.read_bytes()).hexdigest(),
            "pdf_sha256": None,
            "odp_sha256": None,
            "status": "passed",
            "blocking_count": 0,
            "warning_count": 0,
            "pdf_checked": False,
            "odp_checked": False,
            "typography": summary["typography"],
        })

        self.deck.write_bytes(b"broken PPTX")
        report = self._cli(status=1)
        self.assertEqual(self._cli(*flag, status=1), report)
        failed = json.loads(self.receipt.read_text(encoding="utf-8"))
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["blocking_count"], len(report["errors"]))
        self.assertGreater(failed["blocking_count"], 0)
        self.assertEqual(failed["pptx_sha256"], hashlib.sha256(b"broken PPTX").hexdigest())

    def test_receipt_includes_checked_pdf_and_odp(self) -> None:
        self._render("Revenue")
        self.odp.write_bytes(_odp(f"<draw:page>{_PRESET}</draw:page>"))
        self._cli("--pdf", str(self.pdf), "--odp", str(self.odp), "--receipt-out", str(self.receipt))
        data = json.loads(self.receipt.read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "passed")
        self.assertTrue(data["pdf_checked"])
        self.assertTrue(data["odp_checked"])
        self.assertEqual(data["pdf_sha256"], hashlib.sha256(self.pdf.read_bytes()).hexdigest())
        self.assertEqual(data["odp_sha256"], hashlib.sha256(self.odp.read_bytes()).hexdigest())

    def test_receipt_preserves_advisories_and_skipped_checks(self) -> None:
        with patch.dict(sys.modules, {"pymupdf": None, "fitz": None}):
            summary = self._cli("--json", "--pdf", str(self.pdf), "--receipt-out", str(self.receipt))
        data = json.loads(self.receipt.read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "passed-with-advisories")
        self.assertEqual(data["warning_count"], summary["warning_count"])
        self.assertFalse(data["pdf_checked"])
        self.assertIsNone(data["pdf_sha256"])

    def test_receipt_cannot_overwrite_the_input_or_follow_a_symlink(self) -> None:
        original = self.deck.read_bytes()
        self._cli("--json", "--receipt-out", str(self.deck), status=1)
        self.assertEqual(self.deck.read_bytes(), original)
        target = self.deck.with_suffix(".json")
        target.write_bytes(b"previous receipt")
        self.receipt.parent.mkdir()
        try:
            self.receipt.symlink_to(target)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self._cli("--json", "--receipt-out", str(self.receipt), status=1)
        self.assertTrue(self.receipt.is_symlink())
        self.assertEqual(target.read_bytes(), b"previous receipt")

    def test_receipt_rejects_a_file_replaced_during_the_check(self) -> None:
        def replace_after_check(*args, **kwargs):
            report = audit_pptx_delivery(*args, **kwargs)
            self.deck.write_bytes(b"unchecked replacement")
            return report

        with patch("pptx_delivery_check.audit_pptx_delivery", side_effect=replace_after_check):
            self._cli("--json", "--receipt-out", str(self.receipt), status=1)
        self.assertFalse(self.receipt.exists())

    def test_typography_counts_visible_runs_and_table_cells_without_findings(self) -> None:
        runs = '''<a:pPr><a:defRPr sz="1100"/></a:pPr>
          <a:r><a:rPr sz="1099"/><a:t>A&#x301; B</a:t></a:r>
          <a:r><a:rPr b="1"/><a:t>CD</a:t></a:r>
          <a:r><a:rPr><a:noFill/></a:rPr><a:t>Hidden</a:t></a:r>
          <a:r><a:rPr><a:solidFill><a:srgbClr val="FFFFFF"><a:alpha val="0"/></a:srgbClr>
          </a:solidFill></a:rPr><a:t>Transparent</a:t></a:r>
          <a:fld id="number"><a:t>123</a:t></a:fld>'''
        shapes = '''<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="4" name="Table"/></p:nvGraphicFramePr>
          <a:graphic><a:graphicData><a:tbl><a:tr>
          <a:tc><a:txBody><a:lstStyle><a:defPPr><a:defRPr sz="1200"/></a:defPPr></a:lstStyle>
          <a:p><a:r><a:t>XYZ</a:t></a:r></a:p></a:txBody></a:tc>
          <a:tc><a:txBody><a:p><a:r><a:rPr sz="bad"/><a:t>?</a:t></a:r>
          <a:endParaRPr sz="2000"/></a:p></a:txBody></a:tc>
          </a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>
          <p:grpSp><p:nvGrpSpPr><p:cNvPr id="5" name="Hidden" hidden="true"/></p:nvGrpSpPr>
          <p:sp><p:nvSpPr><p:cNvPr id="6" name="Child"/></p:nvSpPr><p:txBody>
          <a:p><a:r><a:t>Group</a:t></a:r></a:p></p:txBody></p:sp></p:grpSp>'''
        self.parts[_SLIDE] = self.parts[_SLIDE].replace("<a:r><a:t>Revenue</a:t></a:r>", runs)
        report = self._change(_SLIDE, "</p:spTree>", shapes + "</p:spTree>")
        self.assertEqual(report["status"], "passed", report["errors"])
        self.assertEqual(report["typography"], {
            "total_visible_chars": 8, "unresolved_chars": 1,
            "p10_pt": 11.0, "p50_pt": 11.0, "p90_pt": 12.0,
            "pct_below_11pt": 28.6, "pct_below_12pt": 57.1,
            "smallest_slides": [{"slide": 1, "p50_pt": 11.0, "pct_below_11pt": 28.6, "visible_chars": 8}],
            "densest_slides": [{"slide": 1, "visible_chars": 8, "p50_pt": 11.0}],
        })

    def test_typography_follows_placeholder_chain_and_paragraph_level(self) -> None:
        self.parts[_SLIDE_RELS] = _rels(
            ("graph", "chart", "../charts/chart1.xml"), ("layout", "slideLayout", "../slideLayouts/layout.xml"),
        )
        self.parts["ppt/slideLayouts/_rels/layout.xml.rels"] = _rels(
            ("master", "slideMaster", "../slideMasters/master.xml"),
        )
        self.parts["ppt/slideLayouts/layout.xml"] = f'''<p:sldLayout {_XMLNS}><p:cSld><p:spTree>
          <p:sp><p:nvSpPr><p:nvPr><p:ph type="body" idx="7"/></p:nvPr></p:nvSpPr>
          <p:txBody><a:lstStyle><a:lvl1pPr><a:defRPr sz="1000"/></a:lvl1pPr></a:lstStyle>
          <a:p><a:r><a:t>Prompt</a:t></a:r></a:p></p:txBody></p:sp>
          </p:spTree></p:cSld></p:sldLayout>'''
        self.parts["ppt/slideMasters/master.xml"] = f'''<p:sldMaster {_XMLNS}><p:cSld><p:spTree>
          <p:sp><p:nvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>
          <p:txBody><a:p><a:pPr lvl="1"><a:defRPr sz="1100"/></a:pPr></a:p></p:txBody></p:sp>
          </p:spTree></p:cSld><p:txStyles>
          <p:titleStyle><a:lvl1pPr><a:defRPr sz="3200"/></a:lvl1pPr></p:titleStyle>
          <p:bodyStyle><a:lvl1pPr><a:defRPr sz="1800"/></a:lvl1pPr>
          <a:lvl3pPr><a:defRPr sz="1200"/></a:lvl3pPr></p:bodyStyle>
          <p:otherStyle><a:defPPr><a:defRPr sz="1400"/></a:defPPr></p:otherStyle>
          </p:txStyles></p:sldMaster>'''
        self.parts[_PRES] = self.parts[_PRES].replace(
            "</p:presentation>", '<p:defaultTextStyle><a:defPPr><a:defRPr sz="1600"/></a:defPPr>'
            '</p:defaultTextStyle></p:presentation>',
        )
        for placeholder, expected in (("", 14), ('<p:ph type="ctrTitle"/>', 32)):
            with self.subTest(placeholder=placeholder):
                report = self._change(_SLIDE, '<p:cNvSpPr/><p:nvPr/>', f'<p:cNvSpPr/><p:nvPr>{placeholder}</p:nvPr>')
                self.assertEqual(report["typography"]["p50_pt"], expected)
        self.parts[_SLIDE] = self.parts[_SLIDE].replace(
            '<p:cNvSpPr/><p:nvPr/>', '<p:cNvSpPr/><p:nvPr><p:ph idx="7"/></p:nvPr>',
        )
        for level, expected in enumerate((10, 11, 12, 16, 20)):
            with self.subTest(level=level):
                body = (
                    '<a:lstStyle><a:lvl5pPr><a:defRPr sz="2000"/></a:lvl5pPr></a:lstStyle>'
                    f'<a:p><a:pPr lvl="{level}"/><a:r><a:t>Revenue</a:t></a:r></a:p>'
                )
                report = self._change(_SLIDE, '<a:p><a:r><a:t>Revenue</a:t></a:r></a:p>', body)
                self.assertEqual(report["status"], "passed", report["errors"])
                self.assertEqual(report["typography"]["total_visible_chars"], 7)
                self.assertEqual(report["typography"]["p50_pt"], expected)

    def test_hidden_slide_only_affects_existing_visibility_advisory(self) -> None:
        report = self._change(_SLIDE, "<p:sld ", '<p:sld show="0" ')
        self.assertEqual([item["code"] for item in report["advisories"]], ["hidden_slides"])
        self.assertEqual(report["typography"]["total_visible_chars"], 0)
        self.assertIsNone(report["typography"]["p50_pt"])

    def test_unavailable_typography_does_not_interrupt_slide_inventory(self) -> None:
        self._motion_deck(pages=2)
        with patch("pptx_delivery_check.slide_typography", side_effect=ValueError("unreadable style")):
            report = self._cli("--json")
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["typography"]["total_visible_chars"], 0)
        self.assertEqual(report["status"], "passed")

    def test_read_only_deck_directory_uses_system_temp(self) -> None:
        # Deny extraction beside the deck even when tests run as root.
        mkdir = os.mkdir
        folder = self.deck.parent.resolve()

        def read_only_parent(path, *args, **kwargs):
            if Path(path).resolve().is_relative_to(folder):
                raise PermissionError("Read-only delivery directory")
            return mkdir(path, *args, **kwargs)

        with tempfile.TemporaryDirectory() as scratch, patch.object(tempfile, "tempdir", scratch):
            with patch("os.mkdir", side_effect=read_only_parent):
                result = self._cli("--json")
            self.assertEqual(result["status"], "passed")
            self.assertEqual(list(Path(scratch).iterdir()), [])
        self.assertEqual(list(self.deck.parent.iterdir()), [self.deck])

    def test_crc_and_invalid_zip(self) -> None:
        self.deck.write_bytes(self.deck.read_bytes().replace(b"Revenue", b"RevenUe", 1))
        self._blocked(audit_pptx_delivery(self.deck), "zip_integrity_failed", _SLIDE)
        self.deck.write_bytes(b"unreadable")
        summary = self._cli("--json", status=1)
        self.assertEqual(summary["checks"]["opc"]["status"], "failed")
        self.assertEqual(summary["checks"]["slides"]["status"], "skipped")

    def test_relationships_and_content_types(self) -> None:
        report = self._change(_SLIDE_RELS, "../charts/chart1.xml", "../missing.xml")
        self._blocked(report, "dangling_internal_relationship", "ppt/missing.xml")
        report = self._change(_SLIDE_RELS, "</Relationships>", '<Relationship Id="graph" '
                              'Type="image" TargetMode="External" Target="https://example.org"/></Relationships>')
        self._blocked(report, "invalid_internal_relationship", "duplicate relationship Id")
        for attr in ("id", "link", "embed", "dm", "lo", "qs", "cs"):
            with self.subTest(attribute=attr):
                report = self._change(_SLIDE, 'r:id="graph"', f'r:{attr}="page"')
                self._blocked(report, "invalid_internal_relationship", f"r:{attr}=")
        self.deck.write_bytes(_archive({**self.parts, "extra.xyz": b"unknown"}))
        self._blocked(audit_pptx_delivery(self.deck), "missing_part_content_type", "extra.xyz")

    def test_external_link_requires_no_local_target(self) -> None:
        self.parts[_SLIDE_RELS] = self.parts[_SLIDE_RELS].replace(
            "</Relationships>", f'<Relationship Id="link" Type="{NS["r"]}/hyperlink" '
            'TargetMode="External" Target="https://example.org"/></Relationships>',
        )
        report = self._change(_SLIDE, "<a:r>", '<a:r><a:rPr><a:hlinkClick r:id="link"/></a:rPr>')
        self.assertEqual(report["errors"], [])

    def test_chart_markup(self) -> None:
        for old, new, code in (
            ('axId val="5"', 'axId val="-1"', "chart_invalid_axis_id"),
            ('crossAx val="6"', 'crossAx val="4294967296"', "chart_invalid_axis_id"),
            ('crossAx val="5"', 'crossAx val="7.2"', "chart_invalid_axis_id"),
            ("</c:chart><c:spPr/>", "</c:chart><c:extLst/>", "chart_space_order"),
            ("<c:majorGridlines><c:spPr/>", "<c:majorGridlines><a:spPr/>", "chart_invalid_sppr_namespace"),
            ('r:id="book"', 'r:id="bad"', "chart_invalid_external_data"),
            ('<c:externalData r:id="book"/>', "", "chart_invalid_external_data"),
        ):
            with self.subTest(value=new):
                self._blocked(self._change(_CHART, old, new), code, _CHART)

    def test_malformed_chart_still_returns_json(self) -> None:
        self.deck.write_bytes(_archive({**self.parts, _CHART: "<wrong/>"}))
        self._blocked(self._cli(status=1), "chart_invalid_root")
        invalid = '<?xml version="1.0" encoding="unknown-codec"?><wrong/>'
        self.deck.write_bytes(_archive({**self.parts, _CHART: invalid}))
        summary = self._cli("--json", status=1)
        self.assertEqual(summary["issues"][0]["code"], "invalid_xml_encoding")

    def test_workbook_target(self) -> None:
        for old, new in (("/package", "/image"), ("Target=", 'TargetMode="External" Target=')):
            with self.subTest(value=new):
                self._blocked(self._change(_CHART_RELS, old, new), "chart_invalid_external_data")
        self.deck.write_bytes(_archive({**self.parts, _BOOK: b"bad zip"}))
        self._blocked(audit_pptx_delivery(self.deck), "chart_invalid_workbook")

    def test_workbook_cache(self) -> None:
        for old, new, code, location in (
            ("3.5000001", "3.51", "chart_cache_mismatch", "B2"),
            ("Last", "Lost", "chart_cache_mismatch", "A3"),
            ('idx="1"', 'idx="0"', "chart_cache_index", "A$3"),
            ('ptCount val="2"', 'ptCount val="1"', "chart_cache_length", "A$2"),
            ('<c:pt idx="1"><c:v>7</c:v></c:pt>', "", "chart_cache_mismatch", "B3"),
            ("$A$3", "$B$3", "chart_invalid_range", "A$2"),
            ("Data set", "Missing", "chart_invalid_range", "Missing"),
        ):
            with self.subTest(value=old):
                self._blocked(self._change(_CHART, old, new), code, location)

    def test_slide_ids_and_time_tree(self) -> None:
        for old, new, detail in (
            ('id="3" name', 'id="2" name', "duplicate p:cNvPr"),
            ('id="3" dur', 'id="2" dur', "duplicate p:cTn"),
            ('spTgt spid="2"', 'spTgt spid="9"', "p:spTgt references missing"),
            ('bldP spid="2"', 'bldP spid="9"', "p:bldP references missing"),
        ):
            with self.subTest(detail=detail):
                self._blocked(self._change(_SLIDE, old, new), "invalid_animation_structure", detail)

    def _connections(self, endpoints: str, *, preset: str = "straightConnector1", status: int = 0) -> dict:
        markup = f'''<p:grpSp>
          <p:nvGrpSpPr><p:cNvPr id="4" name="Nodes"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
          <p:grpSpPr/>
          <p:sp><p:nvSpPr><p:cNvPr id="6" name="Box"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
            <p:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:sp>
          <p:cxnSp><p:nvCxnSpPr><p:cNvPr id="5" name="Arrow"/>
            <p:cNvCxnSpPr>{endpoints}</p:cNvCxnSpPr><p:nvPr/></p:nvCxnSpPr>
            <p:spPr><a:prstGeom prst="{preset}"><a:avLst/></a:prstGeom></p:spPr></p:cxnSp>
          <p:sp><p:nvSpPr><p:cNvPr id="7" name="Oval"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
            <p:spPr><a:prstGeom prst="ellipse"><a:avLst/></a:prstGeom></p:spPr></p:sp>
        </p:grpSp>'''
        slide = self.parts[_SLIDE].replace("</p:spTree>", markup + "</p:spTree>")
        self.deck.write_bytes(_archive({**self.parts, _SLIDE: slide}))
        return self._cli("--json", status=status)

    def test_connector_endpoints(self) -> None:
        for ends in ("", _START, _END, _START + _END):
            with self.subTest(ends=ends):
                report = self._connections(ends)
                self.assertEqual((report["blocking_count"], report["warning_count"]), (0, 0))

        for ends, code in (
            (_END + _START, "slide_connector_order"),
            (_START + _START, "slide_connector_order"),
            (_END + _END, "slide_connector_order"),
            (f"<a:extLst>{_END}</a:extLst>", "slide_connector_parent"),
            (_START.replace(' id="6"', ""), "slide_connector_target"),
            (_END.replace(' idx="6"', ""), "slide_connector_site"),
            (_START.replace('idx="3"', 'idx="4"'), "slide_connector_site"),
            (_END.replace('idx="6"', 'idx="-1"'), "slide_connector_site"),
            (_END.replace('idx="6"', 'idx="1.5"'), "slide_connector_site"),
            ('<a:endCxn id="2" idx="4294967296"/>', "slide_connector_site"),
        ):
            with self.subTest(ends=ends):
                report = self._connections(ends, status=1)
                self.assertEqual(report["checks"]["slides"]["blocking_count"], 1)
                self.assertEqual(report["issues"][0]["code"], code)

    def test_connector_preset_compatibility(self) -> None:
        for preset in (
            "line", "straightConnector1", "bentConnector2", "bentConnector3",
            "bentConnector4", "bentConnector5", "curvedConnector2",
            "curvedConnector3", "curvedConnector4", "curvedConnector5",
        ):
            with self.subTest(valid_preset=preset):
                report = self._connections(_START + _END, preset=preset)
                self.assertEqual((report["blocking_count"], report["warning_count"]), (0, 0))
        for ends in ("", _START + _END):
            for bad_preset in ("lineInv", "rect", ""):
                with self.subTest(ends=ends, bad_preset=bad_preset):
                    report = self._connections(ends, preset=bad_preset, status=1)
                    self.assertEqual(report["checks"]["slides"]["blocking_count"], 1)
                    item = report["issues"][0]
                    self.assertEqual((item["code"], item["connector_id"], item["preset"]),
                                     ("slide_connector_preset", "5", bad_preset))

    def test_connector_target_must_be_a_shape_on_this_slide(self) -> None:
        other = "ppt/slides/slide2.xml"
        self.parts[_TYPES] = self.parts[_TYPES].replace(
            "</Types>", f'<Override PartName="/{other}" ContentType="{SLIDE_CONTENT_TYPE}"/></Types>',
        )
        self.parts[_PRES] = self.parts[_PRES].replace(
            "</p:sldIdLst>", '<p:sldId id="257" r:id="other"/></p:sldIdLst>',
        )
        self.parts["ppt/_rels/presentation.xml.rels"] = _rels(
            ("page", "slide", "slides/slide1.xml"), ("other", "slide", "slides/slide2.xml"),
        )
        self.parts[other] = f'''<p:sld {_XMLNS}><p:cSld><p:spTree>
          <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>
          <p:sp><p:nvSpPr><p:cNvPr id="8" name="Other"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
            <p:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:sp>
        </p:spTree></p:cSld></p:sld>'''
        self.assertEqual(self._connections(_START + _END)["issues"], [])
        # Chart, group, connector, shape on another slide, absent ID.
        for target in ("3", "4", "5", "8", "999"):
            with self.subTest(target=target):
                ends = (_START + _END).replace('id="6"', f'id="{target}"').replace('id="7"', f'id="{target}"')
                report = self._connections(ends, status=1)
                self.assertEqual(report["blocking_count"], 2)
                self.assertEqual([i["endpoint"] for i in report["issues"]], ["stCxn", "endCxn"])
                for item in report["issues"]:
                    self.assertEqual(item["code"], "slide_connector_target")
                    self.assertEqual((item["part"], item["connector_id"], item["target_id"]), (_SLIDE, "5", target))

    def test_child_order(self) -> None:
        report = self._change(_SLIDE, "<p:cSld>", "<p:clrMapOvr/><p:cSld>")
        self._blocked(report, "slide_child_order")
        for old, new, element in (
            ("</p:childTnLst>", "</p:childTnLst><p:stCondLst/>", "cTn"),
            ("<p:seq>", "<p:seq><p:nextCondLst/>", "seq"),
            ("<p:cBhvr>", "<p:progress/><p:cBhvr>", "animEffect"),
        ):
            with self.subTest(element=element):
                self._blocked(self._change(_SLIDE, old, new), "timing_child_order", element)

    def test_renamed_slide_still_checks_shape_ids(self) -> None:
        parts = {
            name.replace("slide1.xml", "page.xml"): (
                data.replace("slide1.xml", "page.xml") if isinstance(data, str) else data
            ) for name, data in self.parts.items()
        }
        self.parts = parts
        report = self._change("ppt/slides/page.xml", 'id="3" name', 'id="2" name')
        self._blocked(report, "invalid_animation_structure", "duplicate p:cNvPr")

    def test_geometry_and_color(self) -> None:
        for old, new in (
            ('x="1"', 'x="1.25"'), ('cx="300"', 'cx="-2"'), ('x="-1"', 'x="1e2"'),
            ('cy="150"', 'cy="-1"'), ('x="-2"', 'x="1.2"'), ('w="8"', 'w="0.3"'),
        ):
            with self.subTest(value=new):
                self._blocked(self._change(_SLIDE, old, new), "drawing_invalid_emu", _SLIDE)
        self._blocked(self._change(_SLIDE, "12aBcD", "A00GG1"), "drawing_invalid_color")

    def test_size_advisory_and_blocking_summary(self) -> None:
        self._change(_PRES, "screen16x9", "screen4x3")
        summary = self._cli("--json")
        self.assertEqual(summary["status"], "passed-with-advisories")
        self.assertEqual(summary["warning_count"], 1)
        self.assertEqual(summary["issues"][0]["code"], "slide_size_type_mismatch")
        self._change(_CHART, "3.5000001", "8")
        summary = self._cli("--json", status=1)
        self.assertEqual(summary["blocking_count"], 1)
        self.assertEqual(summary["checks"]["charts"]["blocking_count"], 1)
        self.assertEqual(summary["issues"][0]["severity"], "error")

    def _motion_deck(self, *, targets: int = 1, effects: int = 1, clicks: bool = False, pages: int = 1) -> None:
        parts = self.parts.copy()
        ids = [2, *range(4, targets + 3)]
        shapes = "".join(
            f'<p:sp><p:nvSpPr><p:cNvPr id="{i}" name="Box"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            '<p:spPr/></p:sp>' for i in ids[1:]
        )
        timing = create_sequence_timing_xml(
            [(ids[i % targets], 0, "fade") for i in range(effects)],
            trigger="on-click" if clicks else "with-previous",
        )
        slide = parts[_SLIDE].replace("</p:spTree>", shapes + "</p:spTree>")
        parts[_SLIDE] = (
            slide.partition("<p:timing>")[0] + "<p:transition><p:fade/></p:transition>"
            + timing + slide.partition("</p:timing>")[2]
        )
        links = [("page", "slide", "slides/slide1.xml")]
        for i in range(2, pages + 1):
            name = f"ppt/slides/slide{i}.xml"
            parts[name] = f'<p:sld {_XMLNS}><p:cSld><p:spTree/></p:cSld></p:sld>'
            parts[_TYPES] = parts[_TYPES].replace(
                "</Types>", f'<Override PartName="/{name}" ContentType="{SLIDE_CONTENT_TYPE}"/></Types>',
            )
            parts[_PRES] = parts[_PRES].replace(
                "</p:sldIdLst>", f'<p:sldId id="{255 + i}" r:id="page{i}"/></p:sldIdLst>',
            )
            links.append((f"page{i}", "slide", f"slides/slide{i}.xml"))
        parts["ppt/_rels/presentation.xml.rels"] = _rels(*links)
        self.deck.write_bytes(_archive(parts))

    def test_odp_match_and_optional_compact_status(self) -> None:
        self._motion_deck()
        self.assertNotIn("odp", self._cli("--json")["checks"])
        self.assertNotIn("odp", self._cli())
        xml = (
            '<draw:page draw:style-name="dp1" draw:id="id1"><anim:par presentation:node-type="timing-root">'
            f'{_PAGE_FILTER}<anim:seq>{_PRESET}</anim:seq></anim:par></draw:page>'
        )
        for page in (xml, xml.replace(_PAGE_FILTER, ""), xml.replace('draw:style-name="dp1"', "")):
            with self.subTest(page=page):
                data = _odp(page)
                self.odp.write_bytes(data)
                report = self._cli("--odp", str(self.odp))
                self.assertEqual(report["status"], "passed")
                odp = report["odp"]
                self.assertEqual((odp["page_count"], odp["transition_count"], odp["animation_count"]), (1, 1, 1))
                summary = self._cli("--odp", str(self.odp), "--json")
                self.assertEqual(summary["checks"]["odp"]["status"], "passed")
                self.assertEqual(self.odp.read_bytes(), data)

    def test_odp_page_count_mismatch(self) -> None:
        self.odp.write_bytes(_odp("<draw:page/>", "<draw:page/>"))
        result = audit_pptx_delivery(self.deck, odp=self.odp)
        self._blocked(result, "odp_page_count_mismatch")
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["odp"]["page_count"], 2)

    def test_odp_timing_without_visual_effects(self) -> None:
        original = self.parts[_SLIDE]
        slide = (
            original.partition("<p:timing>")[0] + '<p:transition advTm="2000"/>'
            '<p:timing><p:tnLst><p:par><p:cTn id="1" nodeType="tmRoot"/></p:par></p:tnLst></p:timing>'
            + original.partition("</p:timing>")[2]
        )
        self.deck.write_bytes(_archive({**self.parts, _SLIDE: slide}))
        self.odp.write_bytes(_odp('<draw:page presentation:transition-type="automatic"/>'))
        report = self._cli("--odp", str(self.odp))
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["motion"]["transitions"]["timed_advance_slides"], [1])
        self.assertEqual(report["motion"]["object_animations"]["timing_slides"], [1])
        self.assertEqual(report["odp"]["transition_count"], 0)
        self.assertEqual(report["odp"]["animation_count"], 0)

    def test_odp_dropped_motion_is_compared_per_page(self) -> None:
        self._motion_deck(pages=2)
        self.odp.write_bytes(_odp(
            '<draw:page presentation:transition-type="automatic"><anim:par/></draw:page>',
            f'<draw:page draw:style-name="dp1">{_PRESET}</draw:page>',
        ))
        summary = self._cli("--odp", str(self.odp), "--json", status=1)
        self.assertEqual(summary["checks"]["odp"]["blocking_count"], 2)
        self.assertEqual({item["code"] for item in summary["issues"]},
                         {"odp_transition_dropped", "odp_animation_dropped"})
        for item in summary["issues"]:
            self.assertEqual(item["slides"], [1])

    def test_odp_extension_transition_dropped_is_advisory_not_blocking(self) -> None:
        from pptx_transitions import create_transition_xml

        original = self.parts[_SLIDE]
        reveal_xml = create_transition_xml("reveal")
        slide = (
            original.partition("<p:timing>")[0]
            + reveal_xml
            + "<p:timing>"
            + original.partition("<p:timing>")[2]
        )
        self.deck.write_bytes(_archive({**self.parts, _SLIDE: slide}))
        # LibreOffice claims Requires="p14" and may drop p14:reveal in ODP while keeping animations.
        self.odp.write_bytes(_odp(f"<draw:page>{_PRESET}</draw:page>"))
        report = self._cli("--odp", str(self.odp))
        self.assertEqual(report["status"], "passed-with-advisories")
        self.assertEqual(report["errors"], [])
        self.assertEqual([item["code"] for item in report["advisories"]], ["odp_extension_transition_unpreviewed"])
        self.assertEqual(report["advisories"][0]["slides"], [1])
        self.assertEqual(report["motion"]["transitions"]["extension_effect_slides"], [1])

        start = reveal_xml.index("<mc:Choice")
        end = reveal_xml.index("</mc:Choice>") + len("</mc:Choice>")
        choice = reveal_xml[start:end]
        fallback_start = reveal_xml.index("<mc:Fallback>")
        fallback_end = reveal_xml.index("</mc:Fallback>") + len("</mc:Fallback>")
        fallback = reveal_xml[fallback_start:fallback_end]
        # A malformed branch must not gain an advisory from another valid one.
        for label, bad_xml in (
            ("bogus-fallback", reveal_xml.replace("<p:fade/>", "<p:bogus/>")),
            ("double-fallback", reveal_xml.replace("<p:fade/>", "<p:fade/><p:wipe/>")),
            ("bogus-primary", reveal_xml.replace("<p14:reveal", "<p14:bogus")),
            ("invalid-direction", reveal_xml.replace('dir="r"', 'dir="bogus"')),
            ("invalid-speed", reveal_xml.replace("<p:transition ", '<p:transition spd="bogus" ')),
            ("invalid-fallback", reveal_xml.replace("<p:fade/>", '<p:fade thruBlk="bogus"/>')),
            ("conditional-fallback", reveal_xml.replace("<mc:Fallback>", '<mc:Fallback Requires="p">')),
            ("invalid-second-choice", reveal_xml.replace(choice, choice + choice.replace("reveal", "bogus"))),
            ("duplicate-choice", reveal_xml.replace(choice, choice * 2)),
            ("fallback-first", reveal_xml.replace(choice, "").replace(fallback, fallback + choice)),
            ("wrong-requires", reveal_xml.replace('Requires="p14"', 'Requires="p"')),
            ("empty-primary", reveal_xml.replace('<p14:reveal dir="r"/>', "")),
            ("extlst-only-fallback", reveal_xml.replace("<p:fade/>", "<p:extLst/>")),
            ("empty-fallback", reveal_xml.replace("<p:fade/>", "")),
        ):
            with self.subTest(label=label):
                bad_slide = (
                    original.partition("<p:timing>")[0]
                    + bad_xml
                    + "<p:timing>"
                    + original.partition("<p:timing>")[2]
                )
                self.deck.write_bytes(_archive({**self.parts, _SLIDE: bad_slide}))
                bad_report = audit_pptx_delivery(self.deck, odp=str(self.odp))
                self.assertEqual(bad_report["status"], "failed")
                self.assertIn("odp_transition_dropped", {item["code"] for item in bad_report["errors"]})
                self.assertEqual(bad_report["motion"]["transitions"]["extension_effect_slides"], [])

    def test_odp_transition_exemptions_cover_the_entire_gallery(self) -> None:
        from xml.etree import ElementTree as ET
        from pptx_transitions import (
            NATIVE_TRANSITION_KEYS,
            _transition_option_combinations,
            create_transition_xml,
            is_instant_cut_transition,
            is_valid_extension_transition_xml,
        )

        count = 0
        for effect in NATIVE_TRANSITION_KEYS:
            for options in _transition_option_combinations(effect):
                with self.subTest(effect=effect, options=options):
                    fragment = create_transition_xml(effect, effect_options=options)
                    slide = f'<p:sld {_XMLNS}><p:cSld/>{fragment}</p:sld>'
                    self.assertEqual(is_valid_extension_transition_xml(slide), "<mc:Choice" in fragment)
                    self.assertEqual(
                        is_instant_cut_transition(ET.fromstring(slide)),
                        effect == "cut" and not options["through_black"],
                    )
                    count += 1
        self.assertEqual((len(NATIVE_TRANSITION_KEYS), count), (48, 136))

    def test_odp_page_and_shape_filters_are_distinct(self) -> None:
        self._motion_deck()
        for child, code in (
            (_PAGE_FILTER, "odp_animation_dropped"),
            ('<anim:transitionFilter smil:type="fade" smil:targetElement="box"/>', "odp_transition_dropped"),
            (_PRESET, "odp_transition_dropped"),
        ):
            with self.subTest(child=child):
                self.odp.write_bytes(_odp(f"<draw:page>{child}</draw:page>"))
                report = audit_pptx_delivery(self.deck, odp=str(self.odp))
                self.assertEqual([item["code"] for item in report["errors"]], [code])

    def test_odp_compound_animation_count_changes(self) -> None:
        self._motion_deck(effects=3)
        for count in (1, 2, 4):
            with self.subTest(count=count):
                page = f'<draw:page smil:transitionType="fade">{"<anim:animateMotion/>" * count}</draw:page>'
                self.odp.write_bytes(_odp(page))
                result = self._cli("--odp", str(self.odp))
                self.assertEqual(result["odp"]["pptx_animation_count"], 3)
                self.assertEqual(result["odp"]["animation_count"], count)
                self.assertEqual([i["code"] for i in result["advisories"]],
                                 ["odp_animation_count_reduced"] if count == 1 else [])

    def test_odp_read_failure(self) -> None:
        for data in (b"not a ZIP", _archive({}), _archive({"content.xml": "<bad"}),
                     _archive({"content.xml": "<wrong/>"})):
            with self.subTest(data=data):
                self.odp.write_bytes(data)
                self._blocked(audit_pptx_delivery(self.deck, odp=self.odp), "odp_read_failed")
                summary = self._cli("--odp", str(self.odp), "--json", status=1)
                self.assertEqual(summary["checks"]["odp"]["status"], "failed")

    def test_click_overload_slide_and_deck_thresholds(self) -> None:
        for pages, clicks, flagged in ((4, 8, False), (4, 9, True), (2, 5, False), (2, 6, True)):
            with self.subTest(pages=pages, clicks=clicks):
                self._motion_deck(effects=clicks, clicks=True, pages=pages)
                report = self._cli()
                metrics = report["motion"]["object_animations"]
                self.assertEqual(metrics["total_clicks"], clicks)
                self.assertEqual(metrics["total_targets"], 1)
                if flagged:
                    self.assertEqual(report["status"], "passed-with-advisories")
                    finding, = report["advisories"]
                    self.assertEqual(finding["code"], "animation_click_overload")
                    self.assertEqual((finding["slides"], finding["total_clicks"]), ([1], clicks))
                else:
                    self.assertEqual(report["status"], "passed")

    def test_animation_metrics_use_one_timing_branch(self) -> None:
        timing = create_sequence_timing_xml([(2, 0, "fade")] * 2, trigger="on-click")
        alternate = (
            f'<mc:AlternateContent xmlns:mc="{MC_NS}" xmlns:p14="{P14_NS}">'
            f'<mc:Choice Requires="p14">{timing}</mc:Choice><mc:Fallback>{timing}</mc:Fallback>'
            '</mc:AlternateContent>'
        )
        original = self.parts[_SLIDE]
        slide = original.partition("<p:timing>")[0] + alternate + original.partition("</p:timing>")[2]
        self.deck.write_bytes(_archive({**self.parts, _SLIDE: slide}))
        report = self._cli()
        self.assertEqual(report["status"], "passed")
        metrics = report["motion"]["object_animations"]
        self.assertEqual((metrics["effect_count"], metrics["total_clicks"], metrics["total_targets"]), (2, 2, 1))

    def test_target_fragmentation_uses_distinct_targets(self) -> None:
        for count in (30, 31):
            with self.subTest(count=count):
                self._motion_deck(targets=count, effects=2 * count)
                report = self._cli()
                metrics = report["motion"]["object_animations"]
                self.assertEqual(metrics["total_targets"], count)
                self.assertEqual(metrics["total_clicks"], 0)
                self.assertEqual(metrics["per_slide"][0]["targets"], count)
                if count == 30:
                    self.assertEqual(report["status"], "passed")
                else:
                    summary = self._cli("--json")
                    self.assertEqual(summary["checks"]["timing"]["warning_count"], 1)
                    finding, = summary["issues"]
                    self.assertEqual(finding["code"], "animation_target_fragmentation")
                    self.assertEqual((finding["slides"], finding["total_targets"]), ([1], 31))

    def test_optional_pdf_dependency(self) -> None:
        self.pdf.write_bytes(b"rendered bytes")
        with patch.dict(sys.modules, {"pymupdf": None, "fitz": None}):
            report = self._cli("--pdf", str(self.pdf), "--json", "--receipt-out", str(self.receipt))
        self.assertEqual(report["checks"]["pdf"]["status"], "skipped")
        self.assertEqual(report["issues"][0]["code"], "pdf_unavailable")
        receipt = json.loads(self.receipt.read_bytes())
        self.assertEqual(receipt["pdf_sha256"], hashlib.sha256(self.pdf.read_bytes()).hexdigest())
        for result in (report, receipt):
            self.assertFalse(result["pdf_checked"])
            self.assertFalse(result["odp_checked"])
            self.assertNotIn("pdf_slide_indices", result)

    def _render(
        self, text: str, *fragments: tuple[int, int, str, str],
        x: int = 10, pages: int = 1, replace: bool = False,
    ) -> list[tuple]:
        try:
            import pymupdf
        except ImportError:
            try:
                import fitz as pymupdf
            except ImportError:
                self.skipTest("PyMuPDF is optional")
        with pymupdf.open() as doc:
            page = doc.new_page(width=200, height=120)
            page.insert_text((x, 35), text)
            for left, baseline, fragment, font in fragments:
                page.insert_text((left, baseline), fragment, fontname=font)
            if replace:
                # Map X to U+FFFD independently of fonts installed on the host.
                font = page.get_fonts()[0][0]
                cmap = doc.get_new_xref()
                doc.update_object(cmap, "<<>>")
                doc.update_stream(cmap, b"begincmap\n1 begincodespacerange\n<00> <ff>\nendcodespacerange\n"
                                        b"1 beginbfchar\n<58> <fffd>\nendbfchar\nendcmap")
                doc.xref_set_key(font, "ToUnicode", f"{cmap} 0 R")
            for _ in range(pages - 1):
                doc.new_page()
            doc.save(str(self.pdf))
            return doc[0].get_text("words")

    def test_pdf_normalization_and_tolerance(self) -> None:
        self._change(_SLIDE, "Revenue", "\uff32e ve nue \u2192")
        self._render("Revenue", x=-2)
        report = self._cli("--pdf", str(self.pdf), "--json")
        self.assertEqual(report["checks"]["pdf"]["status"], "passed")

    def test_pdf_fallback_glyph_written_after_both_neighbors(self) -> None:
        for glyph in ("④", "Σ"):
            with self.subTest(glyph=glyph):
                self._change(_SLIDE, "Revenue", f"A {glyph} 58 mm")
                self._render("A", (37, 35, "58 mm", "helv"), (22, 35, glyph, "china-s"))
                report = self._cli("--pdf", str(self.pdf), "--json")
                self.assertEqual(report["checks"]["pdf"]["status"], "passed")

    def test_pdf_missing_fallback_glyph(self) -> None:
        for glyph in ("④", "Σ"):
            with self.subTest(glyph=glyph):
                label = f"A {glyph} 58 mm"
                self._change(_SLIDE, "Revenue", label)
                self._render("A", (37, 35, "58 mm", "helv"))
                self._blocked(self._cli("--pdf", str(self.pdf), status=1), "pdf_missing_text", label)

    def test_pdf_fallback_glyph_with_missing_character(self) -> None:
        label = "A Σ 58 mm"
        self._change(_SLIDE, "Revenue", label)
        # Neither draw order spells "mm". Only a cross-line or cross-column join could.
        glyph, value = (82, 35, "Σ", "china-s"), (97, 35, "58 m", "helv")
        for x, y in ((70, 85), (10, 35), (180, 35)):
            stray = (x, y, "m", "helv")
            for fragments in ((value, glyph, stray), (glyph, stray, value)):
                with self.subTest(fragments=fragments):
                    self._render("A", *fragments, x=70)
                    report = self._cli("--pdf", str(self.pdf), status=1)
                    self._blocked(report, "pdf_missing_text", label)

    def test_pdf_late_glyph_cannot_supply_the_next_label(self) -> None:
        self._change(_SLIDE, "Revenue", "Σ 3.5min</a:t></a:r><a:r><a:t>Σ 14.6min")
        # Write the glyph last so it cannot prefix the second value in output order.
        self._render("3.5min", (25, 85, "14.6min", "helv"), (10, 35, "Σ", "china-s"), x=25)
        report = self._cli("--pdf", str(self.pdf), "--json", status=1)
        self.assertEqual(report["issues"][0]["code"], "pdf_missing_text")
        self.assertEqual(report["issues"][0]["missing"], ["Σ 14.6min"])

    def test_rendered_orphan_only_warns_for_adjacent_lines_of_one_native_run(self) -> None:
        phrase = "我带您去3排12座。"
        self._change(_SLIDE, "Revenue", phrase)
        self._render("", (10, 35, "我带您去3排12", "china-s"), (45, 50, "座。", "china-s"))
        report = self._cli("--pdf", str(self.pdf), "--json")
        self.assertEqual(report["checks"]["pdf"]["status"], "passed-with-advisories")
        warning, = [row for row in report["issues"] if row["code"] == "pdf_cjk_orphan_wrap"]
        self.assertEqual(warning["samples"], [phrase])

        # Deliberate separate labels and other columns can read identically in PDF order.
        self._change(_SLIDE, "Revenue", "我带您去3排12</a:t></a:r><a:r><a:t>座。")
        report = self._cli("--pdf", str(self.pdf), "--json")
        self.assertEqual(report["checks"]["pdf"]["status"], "passed")
        self._change(_SLIDE, "Revenue", phrase)
        self._render("", (10, 35, "我带您去3排12", "china-s"), (160, 50, "座。", "china-s"))
        report = self._cli("--pdf", str(self.pdf), "--json")
        self.assertEqual(report["checks"]["pdf"]["status"], "passed")

    def test_pdf_split_figure_preserves_percent_digits_and_runs(self) -> None:
        before = '<a:bodyPr/><a:p><a:r><a:t>Revenue'
        at = '<a:bodyPr wrap="none"/><a:p><a:r><a:t>'
        for label, head, tail, sample in (
            ("95%", "95", "%", "95%"),
            ("24", "2", "4", "24"),
            ("42</a:t></a:r><a:r><a:t> 人次", "42人", "次", "42 人次"),
        ):
            with self.subTest(sample=sample):
                self._change(_SLIDE, before, at + label)
                font = "china-s" if "人" in sample else "helv"
                self._render("", (10, 35, head, font), (10, 49, tail, font))
                report = self._cli("--pdf", str(self.pdf), "--json")
                self.assertEqual(report["checks"]["pdf"]["status"], "passed-with-advisories")
                warning, = [row for row in report["issues"] if row["code"] == "pdf_figure_wrap"]
                self.assertEqual(warning["samples"], [sample])

    def test_pdf_split_figure_ignores_breaks_columns_and_wrappable_text(self) -> None:
        before = '<a:bodyPr/><a:p><a:r><a:t>Revenue'
        at = '<a:bodyPr wrap="none"/><a:p><a:r><a:t>'
        for label, rendered in (
            (at + '95</a:t></a:r><a:br/><a:r><a:t>%', '95\n%'),
            (at + '95</a:t></a:r></a:p><a:p><a:r><a:t>%', '95\n%'),
            (at.replace('wrap="none"', 'wrap="square"') + "95%", '95\n%'),
            (at + "95%", "95%"),
        ):
            with self.subTest(label=label):
                self._change(_SLIDE, before, label)
                self._render(rendered)
                report = self._cli("--pdf", str(self.pdf), "--json")
                self.assertEqual(report["checks"]["pdf"]["status"], "passed")
        self._change(_SLIDE, before, at + "24")
        self._render("2", (120, 49, "4", "helv"))
        report = self._cli("--pdf", str(self.pdf), "--json")
        self.assertEqual(report["checks"]["pdf"]["status"], "passed")

    def test_pdf_wrapped_run(self) -> None:
        self._render("Reve\nnue")
        report = self._cli("--pdf", str(self.pdf), "--json")
        self.assertEqual(report["checks"]["pdf"]["status"], "passed")

    def test_pdf_page_number_wrapped_across_blocks(self) -> None:
        self._change(_SLIDE, "Revenue", "02\u3000/\u300011")
        words = self._render("02 /", (10, 85, "11", "helv"))
        self.assertNotEqual(words[0][5], words[-1][5])  # Distinct PDF text blocks.
        report = self._cli("--pdf", str(self.pdf), "--json")
        self.assertEqual(report["checks"]["pdf"]["status"], "passed")

    def test_pdf_output_and_visual_order_on_one_page(self) -> None:
        # Only output order joins the title. Only visual order restores the late glyph.
        self._change(_SLIDE, "Revenue", "Annual report</a:t></a:r><a:r><a:t>Σ 3.5min")
        self._render("Annual", (10, 85, "report", "helv"), (110, 35, "3.5min", "helv"),
                     (95, 35, "Σ", "china-s"))
        report = self._cli("--pdf", str(self.pdf), "--json")
        self.assertEqual(report["checks"]["pdf"]["status"], "passed")

    def test_pdf_reordered_text_does_not_count_a_run_twice(self) -> None:
        run = "<a:r><a:t>Revenue</a:t></a:r>"
        self._change(_SLIDE, run, run * 2)
        self._render("Revenue")
        self._blocked(self._cli("--pdf", str(self.pdf), status=1), "pdf_missing_text", "Revenue")

    def test_missing_translucent_tracked_run_still_blocks_and_names_clip_risk(self) -> None:
        self._render("Reven")
        for spc, alpha, value, hint in ((165, "alpha", 92000, True), (165, "alphaMod", 92000, True),
                                        (0, "alpha", 92000, False), (165, "alpha", 100000, False)):
            with self.subTest(spc=spc, alpha=alpha, value=value):
                self._change(_SLIDE, '<a:r><a:t>Revenue', f'<a:r><a:rPr spc="{spc}"><a:solidFill>'
                             f'<a:srgbClr val="FFFFEE"><a:{alpha} val="{value}"/></a:srgbClr>'
                             '</a:solidFill></a:rPr><a:t>Revenue')
                report = self._cli("--pdf", str(self.pdf), "--json", status=1)
                error, = report["issues"]
                self.assertEqual(error["code"], "pdf_missing_text")
                self.assertEqual(error["missing"], ["Revenue"])
                self.assertEqual("letter spacing" in error["message"], hint)

    def test_pdf_missing_and_overflowing_text(self) -> None:
        self._render("Different", x=196)
        report = self._cli("--pdf", str(self.pdf), "--json", status=1)
        self.assertEqual({item["code"] for item in report["issues"]},
                         {"pdf_missing_text", "pdf_text_out_of_bounds"})

    def test_pdf_page_count_and_replacement(self) -> None:
        self._render("X", pages=2, replace=True)
        report = self._cli("--pdf", str(self.pdf), status=1)
        self._blocked(report, "pdf_page_count_mismatch")
        self._blocked(report, "pdf_replacement_character")

    def test_pdf_skips_hidden_first_middle_and_last_in_presentation_order(self) -> None:
        self._motion_deck(pages=5)
        with zipfile.ZipFile(self.deck) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()}
        # Swap the first two physical slide parts. Only slide1.xml has required text.
        parts["ppt/_rels/presentation.xml.rels"] = _rels(
            ("page", "slide", "slides/slide2.xml"), ("page2", "slide", "slides/slide1.xml"),
            *((f"page{i}", "slide", f"slides/slide{i}.xml") for i in (3, 4, 5)),
        )
        for i in (2, 3, 5):
            part = f"ppt/slides/slide{i}.xml"
            parts[part] = parts[part].replace(b"<p:sld ", b'<p:sld show="false" ')
        self.deck.write_bytes(_archive(parts))
        self._render("Revenue", pages=2)
        args = ("--pdf", str(self.pdf))
        full = self._cli(*args)
        compact = self._cli(*args, "--pdf-page-scope", "visible", "--json", "--receipt-out", str(self.receipt))
        for result in (full, compact, json.loads(self.receipt.read_bytes())):
            self.assertEqual(result["page_scope"], "visible")
            self.assertEqual(result["pdf_page_count"], 2)
            self.assertEqual(result["pdf_slide_indices"], [2, 4])
            self.assertTrue(result["pdf_checked"])
            self.assertFalse(result["odp_checked"])
        self.assertEqual(full["motion"]["object_animations"]["timing_slides"], [2])
        self._blocked(self._cli(*args, "--pdf-page-scope", "all", status=1), "pdf_page_count_mismatch")
        self._render("Wrong text", pages=2)
        missing, = self._cli(*args, status=1)["errors"]
        self.assertEqual(missing["code"], "pdf_missing_text")
        self.assertEqual((missing["page"], missing["slide_index"]), (1, 2))
        self._render("Revenue", pages=3)
        mismatch = self._cli(*args, status=1)
        self._blocked(mismatch, "pdf_page_count_mismatch")
        self.assertNotIn("pdf_slide_indices", mismatch)

    def test_visible_scope_rejects_pdf_including_hidden_slides(self) -> None:
        self._change(_SLIDE, "<p:sld ", '<p:sld show="0" ')
        self._render("Revenue")
        args = ("--pdf", str(self.pdf), "--pdf-page-scope")
        self._blocked(self._cli(*args, "visible", status=1), "pdf_page_count_mismatch")
        for scope in ("auto", "all"):
            report = self._cli(*args, scope)
            self.assertEqual(report["page_scope"], "all")
            self.assertEqual(report["pdf_slide_indices"], [1])

    def _themed_arch_deck(
        self, color_xml: str, *, clr_map_ovr: str = "", layout_override: str = "",
    ) -> None:
        theme = "ppt/theme/theme1.xml"
        master = "ppt/slideMasters/slideMaster1.xml"
        layout = "ppt/slideLayouts/slideLayout1.xml"
        parts = {
            _TYPES: _types({
                _PRES: "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
                _SLIDE: SLIDE_CONTENT_TYPE,
                layout: "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml",
                master: "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml",
                theme: "application/vnd.openxmlformats-officedocument.theme+xml",
            }),
            "_rels/.rels": _rels(("root", "officeDocument", _PRES)),
            _PRES: f'''<p:presentation {_XMLNS}>
              <p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="master1"/></p:sldMasterIdLst>
              <p:sldIdLst><p:sldId id="256" r:id="page"/></p:sldIdLst>
              <p:sldSz cx="12192000" cy="6858000" type="screen16x9"/>
            </p:presentation>''',
            "ppt/_rels/presentation.xml.rels": _rels(
                ("master1", "slideMaster", "slideMasters/slideMaster1.xml"),
                ("page", "slide", "slides/slide1.xml"),
            ),
            theme: f'''<a:theme {_XMLNS} name="TestTheme"><a:themeElements>
              <a:clrScheme name="Test">
                <a:dk1><a:srgbClr val="1A1A1A"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>
                <a:dk2><a:srgbClr val="333333"/></a:dk2><a:lt2><a:srgbClr val="F2F2F2"/></a:lt2>
                <a:accent1><a:srgbClr val="B4492C"/></a:accent1><a:accent2><a:srgbClr val="1F5E7A"/></a:accent2>
                <a:accent3><a:srgbClr val="4A7C59"/></a:accent3><a:accent4><a:srgbClr val="D9822B"/></a:accent4>
                <a:accent5><a:srgbClr val="6C4F77"/></a:accent5><a:accent6><a:srgbClr val="2E86AB"/></a:accent6>
                <a:hlink><a:srgbClr val="0563C1"/></a:hlink><a:folHlink><a:srgbClr val="954F72"/></a:folHlink>
              </a:clrScheme>
              <a:fontScheme name="Test">
                <a:majorFont><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>
                <a:minorFont><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont>
              </a:fontScheme>
              <a:fmtScheme name="Test">
                <a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>
                <a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>
                <a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>
                <a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>
              </a:fmtScheme>
            </a:themeElements></a:theme>''',
            master: f'''<p:sldMaster {_XMLNS}>
              <p:cSld><p:spTree>
                <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>
              </p:spTree></p:cSld>
              <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2"
                accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6"
                hlink="hlink" folHlink="folHlink"/>
              <p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="layout1"/></p:sldLayoutIdLst>
            </p:sldMaster>''',
            "ppt/slideMasters/_rels/slideMaster1.xml.rels": _rels(
                ("layout1", "slideLayout", "../slideLayouts/slideLayout1.xml"),
                ("theme1", "theme", "../theme/theme1.xml"),
            ),
            layout: f'''<p:sldLayout {_XMLNS} type="blank">
              <p:cSld><p:spTree>
                <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>
              </p:spTree></p:cSld>
              {layout_override}
            </p:sldLayout>''',
            "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _rels(
                ("master1", "slideMaster", "../slideMasters/slideMaster1.xml"),
            ),
            _SLIDE: f'''<p:sld {_XMLNS}><p:cSld><p:spTree>
              <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>
              <p:sp>
                <p:nvSpPr><p:cNvPr id="2" name="ArchedTitle"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
                <p:spPr>
                  <a:xfrm><a:off x="1524000" y="381000"/><a:ext cx="4064000" cy="1270000"/></a:xfrm>
                  <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
                </p:spPr>
                <p:txBody>
                  <a:bodyPr><a:prstTxWarp prst="textArchUp"><a:avLst/></a:prstTxWarp></a:bodyPr>
                  <a:p><a:r>
                    <a:rPr lang="en-US" sz="3200"><a:solidFill>{color_xml}</a:solidFill></a:rPr>
                    <a:t>ARC</a:t>
                  </a:r></a:p>
                </p:txBody>
              </p:sp>
            </p:spTree></p:cSld>{clr_map_ovr}</p:sld>''',
            _SLIDE_RELS: _rels(("layout1", "slideLayout", "../slideLayouts/slideLayout1.xml")),
        }
        self.deck.write_bytes(_archive(parts))

    def _render_arch_outline(self, color: tuple[float, float, float]) -> None:
        try:
            import pymupdf
        except ImportError:
            try:
                import fitz as pymupdf
            except ImportError:
                self.skipTest("PyMuPDF is optional")
        with pymupdf.open() as doc:
            page = doc.new_page(width=960, height=540)
            drawing = page.new_shape()
            for index in range(3):
                drawing.draw_polyline([(140 + index * 60 + step * 3, 55 + (step % 2) * 10) for step in range(15)])
            drawing.finish(fill=color)
            drawing.commit()
            doc.save(str(self.pdf))

    def test_pdf_outlined_arch_resolves_scheme_color_modifiers_and_overrides(self) -> None:
        accent1 = (0xB4 / 255, 0x49 / 255, 0x2C / 255)
        accent2 = (0x1F / 255, 0x5E / 255, 0x7A / 255)
        accent3 = (0x4A / 255, 0x7C / 255, 0x59 / 255)
        dk1 = (0x1A / 255,) * 3
        # DrawingML linear-RGB 50% tint of #B4492C -> #E39F8C; 75% lumMod -> #873721.
        accent1_tint50 = (0xE3 / 255, 0x9F / 255, 0x8C / 255)
        accent1_lum75 = (0x87 / 255, 0x37 / 255, 0x21 / 255)

        def override(target: str) -> str:
            return (
                '<p:clrMapOvr><a:overrideClrMapping bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" '
                f'accent1="{target}" accent2="accent1" accent3="accent3" accent4="accent4" '
                'accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
                '</p:clrMapOvr>'
            )

        scheme = '<a:schemeClr val="accent1"/>'
        ovr = override("accent2")
        reset = '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
        partial = '<p:clrMapOvr><a:overrideClrMapping accent1="accent3"/></p:clrMapOvr>'
        for label, color_xml, slide_override, layout_override, good_rgb, bad_rgb in (
            ("scheme", scheme, "", "", accent1, accent2),
            (
                "scheme-tint",
                '<a:schemeClr val="accent1"><a:tint val="50000"/></a:schemeClr>',
                "",
                "",
                accent1_tint50,
                accent1,
            ),
            (
                "scheme-lummod",
                '<a:schemeClr val="accent1"><a:lumMod val="75000"/></a:schemeClr>',
                "",
                "",
                accent1_lum75,
                accent1,
            ),
            ("clr-map-override", scheme, ovr, "", accent2, accent1),
            ("layout-fallback", scheme, "", ovr, accent2, accent1),
            ("slide-over-layout", scheme, override("accent3"), ovr, accent3, accent2),
            ("slide-master-reset", scheme, reset, ovr, accent1, accent2),
            ("partial-slide-override", scheme, partial, ovr, accent3, accent2),
            ("invalid-target-use-master", scheme, override("bogus"), ovr, accent1, accent2),
            ("recoverable-alias", scheme, override("tx1"), ovr, dk1, accent1),
        ):
            with self.subTest(case=label):
                self._themed_arch_deck(
                    color_xml, clr_map_ovr=slide_override, layout_override=layout_override,
                )
                self._render_arch_outline(good_rgb)
                report = self._cli("--pdf", str(self.pdf), "--json")
                self.assertEqual(report["checks"]["pdf"]["status"], "passed-with-advisories")
                self.assertEqual([i["code"] for i in report["issues"]], ["pdf_outlined_arch"])
                self.assertEqual(report["issues"][0]["outlined"], ["ARC"])

                self._render_arch_outline(bad_rgb)
                failed = self._cli("--pdf", str(self.pdf), "--json", status=1)
                self.assertEqual([i["code"] for i in failed["issues"]], ["pdf_missing_text"])
                self.assertEqual(failed["issues"][0]["missing"], ["ARC"])

    def test_arabic_rtl_pdf_extraction_quirks_pass_and_missing_box_still_fails(self) -> None:
        from xml.etree import ElementTree as ET
        from pptx_delivery.pdf import _missing_text

        slide_xml = (
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
            ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="s1"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="914400" y="914400"/><a:ext cx="3657600" cy="457200"/></a:xfrm></p:spPr>'
            '<p:txBody><a:bodyPr/><a:p><a:r><a:t>عرض ثقافي موثّق والدلال الثلاث</a:t></a:r></a:p></p:txBody></p:sp>'
            '<p:sp><p:nvSpPr><p:cNvPr id="3" name="s2"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="914400" y="1828800"/><a:ext cx="1828800" cy="457200"/></a:xfrm></p:spPr>'
            '<p:txBody><a:bodyPr/><a:p><a:r><a:t>870 طناً سنوياً</a:t></a:r></a:p></p:txBody></p:sp>'
            '</p:spTree></p:cSld></p:sld>'
        )
        slide = ET.fromstring(slide_xml)
        # Simulated LibreOffice Cairo PDF words: duplicated consonant around shadda,
        # reversed lam-alef (الدالل الثالث), and tanwin-reordered alef inside s2's bbox.
        words_ok = [
            (80, 75, 110, 95, "عرض", 0, 0, 0),
            (115, 75, 155, 95, "ثقافي", 0, 0, 1),
            (160, 75, 200, 95, "موّثّثق", 0, 0, 2),
            (205, 75, 250, 95, "والدالل", 0, 0, 3),
            (255, 75, 300, 95, "الثالث", 0, 0, 4),
            (80, 150, 110, 170, "870", 1, 0, 0),
            (115, 150, 145, 170, "اطنً", 1, 0, 1),
            (150, 150, 190, 170, "اسنويً", 1, 0, 2),
        ]
        self.assertEqual(_missing_text(slide, words_ok), [])
        self.assertEqual(_missing_text(slide, words_ok[:5] + words_ok[:4:-1]), [])
        # An inline style may divide a single PDF word between source runs.
        split = slide_xml.replace("عرض", "ع</a:t></a:r><a:r><a:t>رض")
        joined = [(80, 75, 300, 95, "عرض ثقافي موثّق والدلال الثلاث", 0, 0, 0)]
        self.assertEqual(_missing_text(ET.fromstring(split), joined + words_ok[5:]), [])

        # Dropping s2's rendered words must still fail pdf_missing_text.
        words_dropped = words_ok[:5]
        self.assertEqual(_missing_text(slide, words_dropped), ["870 طناً سنوياً"])

    def test_rtl_pdf_requires_complete_ordered_numbers_and_doubled_letters(self) -> None:
        from xml.etree import ElementTree as ET
        from pptx_delivery.pdf import _missing_text

        for expected, observed in (
            ("100 طن", "10 طن"),
            ("10 طن", "110 طن"),
            ("سعر الوحدة 870 دولاراً", "سعر الوحدة 871 دولاراً"),
            ("سعر الوحدة 870 دولاراً", "سعر الوحدة 780 دولاراً"),
            ("سعر الوحدة ٨٧٠ دولاراً", "سعر الوحدة ٧٨٠ دولاراً"),
            ("١٠٠ طن", "١٠ طن"),
            ("١٠٠ إلى ٢٠٠ طن", "٢٠٠ إلى ١٠٠ طن"),
            ("١٢ ٣ طن", "١ ٢٣ طن"),
            ("١٢ ٣ طن", "١٢٣ طن"),
            ("التقرير BOOK", "التقرير BOK"),
            ("السعر للطن", "السعر لطن"),
        ):
            with self.subTest(expected=expected, observed=observed):
                slide = ET.fromstring(
                    f'<p:sld {_XMLNS}><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r>'
                    f'<a:t>{expected}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
                )
                for rendered, missing in ((expected, []), (observed, [expected])):
                    words = [(10, 10, 40, 22, word, 0, 0, i) for i, word in enumerate(rendered.split())]
                    self.assertEqual(_missing_text(slide, words), missing)

    def test_rtl_pdf_consumes_each_adjacent_label_at_its_own_position(self) -> None:
        from xml.etree import ElementTree as ET
        from pptx_delivery.pdf import _missing_text

        # Consecutive 72 x 18 pt boxes with only a small baseline gap.
        shapes = "".join(
            f'<p:sp><p:spPr><a:xfrm><a:off x="0" y="{y}"/><a:ext cx="914400" cy="228600"/>'
            '</a:xfrm></p:spPr><p:txBody><a:p><a:r><a:t>المجموع</a:t></a:r></a:p></p:txBody></p:sp>'
            for y in (0, 228600)
        )
        slide = ET.fromstring(f'<p:sld {_XMLNS}><p:cSld><p:spTree>{shapes}</p:spTree></p:cSld></p:sld>')
        first = (8, 2, 60, 16, "المجموع", 0, 0, 0)
        second = (8, 20, 60, 34, "المجموع", 1, 0, 0)
        boundary = (8, 12, 60, 24, "المجموع", 1, 0, 0)
        self.assertEqual(_missing_text(slide, [second, first]), [])
        self.assertEqual(_missing_text(slide, [boundary, first]), [])
        for words in ([first], [second], [boundary], [first, first]):
            with self.subTest(words=words):
                self.assertEqual(_missing_text(slide, words), ["المجموع"])

    def test_rtl_pdf_number_checks_span_styled_runs(self) -> None:
        from xml.etree import ElementTree as ET
        from pptx_delivery.pdf import _missing_text

        for fragments, incorrect in (
            (["10", " طن"], "110 طن"),
            (["١٠٠", " إلى ", "٢٠٠", " طن"], "٢٠٠ إلى ١٠٠ طن"),
            (["سعر ", "8", "70", " دولاراً"], "سعر 780 دولاراً"),
        ):
            with self.subTest(fragments=fragments):
                runs = "".join(f"<a:r><a:t>{value}</a:t></a:r>" for value in fragments)
                slide = ET.fromstring(
                    f'<p:sld {_XMLNS}><p:cSld><p:spTree><p:sp><p:txBody><a:p>{runs}'
                    '</a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
                )
                expected = "".join(fragments)
                for rendered, missing in ((expected, []), (incorrect, [expected])):
                    words = [(10, 10, 40, 22, word, 0, 0, i) for i, word in enumerate(rendered.split())]
                    self.assertEqual(_missing_text(slide, words), missing)

    def test_arabic_pdf_corrects_only_position_confirmed_glyph_order(self) -> None:
        from xml.etree import ElementTree as ET
        from pptx_delivery.pdf import _missing_text

        label = "٨٧٠ طناً"
        slide = ET.fromstring(
            f'<p:sld {_XMLNS}><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r>'
            f'<a:t>{label}</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
        )
        # Cairo placed the alef on the tanwin at x=30, before the space in extraction order.
        for digits, xs, alef_x, valid in (
            ("٠٧٨", (90, 80, 70), 30, True),
            ("٨٧٠", (70, 80, 90), 30, True),
            ("٠٧٨", (70, 80, 90), 30, False),
            ("٨٧٠", (90, 80, 70), 30, False),
            ("٠٧٨", (90, 80, 70), 45, False),
        ):
            with self.subTest(digits=digits, xs=xs, alef_x=alef_x):
                words = [(70, 10, 100, 20, digits + "ا", 0, 0, 0), (30, 10, 60, 20, "طن", 0, 0, 1)]
                chars = [{"c": c, "origin": (x, 15)}
                         for c, x in zip(digits + "ا طنً", (*xs, alef_x, 60, 50, 40, 30))]
                line = {"dir": (1, 0), "spans": [{"chars": chars}]}
                page = Mock()
                page.get_text.return_value = {"blocks": [{"number": 0, "lines": [line]}]}
                self.assertEqual(_missing_text(slide, words, pdf_page=page), [] if valid else [label])

    def test_load_pymupdf_disables_stderr_noise_without_swallowing_errors(self) -> None:
        from pptx_delivery.pdf import load_pymupdf

        engine = load_pymupdf()
        if engine is None:
            self.skipTest("PyMuPDF not installed")
        tools = getattr(engine, "TOOLS", None)
        if tools is not None and hasattr(tools, "mupdf_display_errors"):
            self.assertFalse(tools.mupdf_display_errors())
        with tempfile.TemporaryDirectory() as tmp:
            bad_pdf = Path(tmp) / "corrupt.pdf"
            bad_pdf.write_bytes(b"not a pdf")
            with self.assertRaises(Exception):
                engine.open(str(bad_pdf))

    def test_odp_allows_instant_cut_transition_while_blocking_cut_through_black(self) -> None:
        self._motion_deck(effects=1)
        with zipfile.ZipFile(self.deck) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()}
        original = parts[_SLIDE].decode("utf-8")
        self.odp.write_bytes(_odp(f"<draw:page>{_PRESET}</draw:page>"))
        for effect, instant in (
            ("<p:cut/>", True),
            ('<p:cut thruBlk="0"/>', True),
            ('<p:cut thruBlk="false"/>', True),
            ('<p:cut thruBlk="1"/>', False),
            ('<p:cut thruBlk="true"/>', False),
            ('<p:cut thruBlk="garbage"/>', False),
            ("<p:cut/><p:fade/>", False),
            ("<p:cut/><p:cut/>", False),
            ("<a:cut/>", False),
        ):
            with self.subTest(effect=effect):
                transition = f'<p:transition spd="fast">{effect}</p:transition>'
                slide = original.replace("<p:transition><p:fade/></p:transition>", transition)
                self.assertIn(transition, slide)
                self.deck.write_bytes(_archive({**parts, _SLIDE: slide}))
                report = audit_pptx_delivery(self.deck, odp=str(self.odp))
                self.assertEqual(report["status"], "passed" if instant else "failed")
                self.assertEqual([i["code"] for i in report["errors"]], [] if instant else ["odp_transition_dropped"])
                self.assertEqual(report["motion"]["transitions"]["instant_cut_slides"], [1] if instant else [])
