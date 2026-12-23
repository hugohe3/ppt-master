#!/usr/bin/env python3
"""Verify OMML prescripts, hidden limits, n-ary spacing, and Unicode delimiters.

Usage: python3 -m unittest tests.test_source_math_prescript_nary_delimiters
Examples: Run the module from the scripts directory.
Dependencies: python-docx, mammoth, python-pptx
"""

import contextlib
import io
import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from xml.etree import ElementTree as ET

from docx import Document
from docx.oxml import parse_xml as parse_docx_xml
from pptx import Presentation
from pptx.oxml import parse_xml as parse_pptx_xml
from pptx.util import Inches

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
SOURCE_TO_MD_DIR = SCRIPTS_DIR / "source_to_md"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
if str(SOURCE_TO_MD_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_TO_MD_DIR))

import doc_to_md  # noqa: E402
import ppt_to_md  # noqa: E402
from _omml_latex import _omml_to_latex  # noqa: E402
from svg_to_pptx.native_objects.formula_omml import emit_omml  # noqa: E402
from svg_to_pptx.native_objects.formula_parser import parse_latex_formula  # noqa: E402

MATH_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
STRICT_MATH_NS = "http://purl.oclc.org/ooxml/officeDocument/math"
M = f"{{{MATH_NS}}}"
A14_NS = "http://schemas.microsoft.com/office/drawing/2010/main"


def _omath(body: str) -> str:
    return f'<m:oMath xmlns:m="{MATH_NS}">{body}</m:oMath>'


def _convert(body: str) -> str:
    return _omml_to_latex(ET.fromstring(_omath(body)))


def _run(text: str) -> str:
    return f"<m:r><m:t>{text}</m:t></m:r>"


def _round_trips(latex: str) -> Iterator[tuple[ET.Element, str]]:
    """Feed the first extraction back to the native compiler for a second pass."""
    for _ in range(2):
        omml = emit_omml(parse_latex_formula(latex, display=False), display=False)
        root = ET.fromstring(omml)
        latex = _omml_to_latex(root)
        yield root, latex


class SourceMathPrescriptNaryDelimiterTests(unittest.TestCase):
    def test_prescript_omits_empty_sub_or_sup_without_corrupting_base(self) -> None:
        cases = (
            (
                f"<m:sPre><m:sub/><m:sup>{_run('14')}</m:sup><m:e>{_run('C')}</m:e></m:sPre>",
                r"{^{14}C}",
            ),
            (
                f"<m:sPre><m:sub>{_run('6')}</m:sub><m:sup/><m:e>{_run('C')}</m:e></m:sPre>",
                r"{_6C}",
            ),
            (
                f"<m:sPre><m:sub>{_run('6')}</m:sub><m:sup>{_run('14')}</m:sup><m:e>{_run('C')}</m:e></m:sPre>",
                r"{_6^{14}C}",
            ),
            (
                f"<m:sPre><m:sub/><m:sup/><m:e>{_run('C')}</m:e></m:sPre>",
                "C",
            ),
        )
        for body, expected in cases:
            with self.subTest(expected=expected):
                latex = _convert(body)
                self.assertEqual(latex, expected)
                parse_latex_formula(latex, display=False)

    def test_prescript_stays_on_its_own_base_across_two_round_trips(self) -> None:
        cases = (
            ("^{14}C", "{^{14}C}", "", "14"),
            ("_{6}C", "{_6C}", "6", ""),
            ("_{6}^{14}C", "{_6^{14}C}", "6", "14"),
            ("a{^{14}C}", "a{^{14}C}", "", "14"),
        )
        for source, expected, sub, sup in cases:
            with self.subTest(source=source):
                for root, latex in _round_trips(source):
                    self.assertEqual(latex, expected)
                    if source.startswith("a"):
                        self.assertEqual(root[0].tag, M + "r")
                        self.assertEqual(root[0].findtext(M + "t"), "a")
                    script = root[-1]
                    self.assertEqual(script.tag, M + "sPre")
                    for name, value in (("sub", sub), ("sup", sup), ("e", "C")):
                        self.assertEqual("".join(script.find(M + name).itertext()), value)

    def test_empty_side_script_base_cannot_bind_to_a_previous_run(self) -> None:
        sub = f"<m:sub>{_run('i')}</m:sub>"
        sup = f"<m:sup>{_run('j')}</m:sup>"
        cases = (
            ("sSup", sup, "{}^j"),
            ("sSub", sub, "{}_i"),
            ("sSubSup", sub + sup, "{}_i^j"),
        )
        for tag, parts, expected in cases:
            for base in ("", _run("  ")):
                with self.subTest(tag=tag, base=base):
                    body = f"<m:{tag}><m:e>{base}</m:e>{parts}</m:{tag}>"
                    self.assertEqual(_convert(body), expected)
                    adjacent = _convert(_run("a") + body)
                    self.assertEqual(adjacent, "a" + expected)
                    for root, latex in _round_trips(adjacent):
                        self.assertEqual(latex, adjacent)
                        self.assertEqual(root[0].findtext(M + "t"), "a")
                        self.assertEqual(root[1].tag, M + tag)
                        self.assertEqual(len(root[1].find(M + "e")), 0)

    def test_empty_function_scripts_and_limits_leave_no_marker_or_modifier(self) -> None:
        cases = (
            ("sSub", "<m:sub/>", "log", r"\log x"),
            ("sSup", f"<m:sup>{_run(' ')}</m:sup>", "lim", r"\lim x"),
            ("sSubSup", f"<m:sub/><m:sup>{_run('2')}</m:sup>", "log", r"\log^2 x"),
            ("limLow", "<m:lim/>", "log", r"\log x"),
            ("limUpp", f"<m:lim>{_run(' ')}</m:lim>", "log", r"\log x"),
        )
        for tag, parts, name, expected in cases:
            with self.subTest(tag=tag):
                head = f"<m:{tag}><m:e>{_run(name)}</m:e>{parts}</m:{tag}>"
                func = f"<m:func><m:fName>{head}</m:fName><m:e>{_run('x')}</m:e></m:func>"
                self.assertEqual(_convert(func), expected)
                self.assertEqual(_convert(f"<m:oMathPara>{func}</m:oMathPara>"), expected)
                if tag in {"limLow", "limUpp"}:
                    self.assertEqual(_convert(head), name)

    def test_visible_limits_and_degree_read_qualified_and_unqualified_values(self) -> None:
        cases = (
            (MATH_NS, "val", "0"),
            (STRICT_MATH_NS, "m:val", "off"),
            (MATH_NS, "m:val", " FALSE "),
            (MATH_NS, "val", ""),
        )
        for namespace, attr, off in cases:
            with self.subTest(namespace=namespace, attr=attr, off=off):
                xml = (
                    f'<m:oMath xmlns:m="{namespace}">'
                    f'<m:nary><m:naryPr><m:chr {attr}="∑"/><m:subHide {attr}="{off}"/>'
                    f'<m:supHide {attr}="{off}"/></m:naryPr>'
                    f"<m:sub>{_run('i')}</m:sub><m:sup>{_run('n')}</m:sup><m:e>{_run('x')}</m:e>"
                    f'</m:nary><m:rad><m:radPr><m:degHide {attr}="{off}"/></m:radPr>'
                    f"<m:deg>{_run('3')}</m:deg><m:e>{_run('y')}</m:e></m:rad></m:oMath>"
                )
                self.assertEqual(_omml_to_latex(ET.fromstring(xml)), r"\sum_i^nx\sqrt[3]{y}")

    def test_math_namespace_precedence_preserves_explicit_false(self) -> None:
        body = (
            f'<m:nary><m:naryPr xmlns:s="{STRICT_MATH_NS}">'
            '<m:chr val="∫" s:val="∑" m:val="∏"/>'
            '<m:subHide val="on" s:val="off"/><m:supHide s:val="on" m:val="0"/>'
            f"</m:naryPr><m:sub>{_run('i')}</m:sub><m:sup>{_run('n')}</m:sup><m:e/></m:nary>"
        )
        self.assertEqual(_convert(body), r"\prod_i^n")

    def test_nary_separates_single_letter_operand_and_honors_hidden_limits(self) -> None:
        cases = (
            (
                f"<m:nary><m:sub>{_run(' ')}</m:sub><m:sup/><m:e>{_run('x')}</m:e></m:nary>",
                r"\int x",
            ),
            (
                f'<m:nary><m:naryPr><m:chr m:val="∫"/></m:naryPr><m:sub/><m:sup/><m:e>{_run("x")}</m:e></m:nary>',
                r"\int x",
            ),
            (
                f'<m:nary><m:naryPr><m:chr m:val="∑"/></m:naryPr><m:sub/><m:sup/><m:e>{_run("a")}</m:e></m:nary>',
                r"\sum a",
            ),
            (
                '<m:nary><m:naryPr><m:chr m:val="∏"/><m:subHide/><m:supHide m:val="1"/></m:naryPr>'
                f'<m:sub>{_run("i=1")}</m:sub><m:sup>{_run("n")}</m:sup><m:e>{_run("k")}</m:e></m:nary>',
                r"\prod k",
            ),
            (
                '<m:nary><m:naryPr><m:chr m:val="∫"/><m:subHide m:val="0"/><m:supHide m:val="on"/></m:naryPr>'
                f'<m:sub>{_run("0")}</m:sub><m:sup>{_run("1")}</m:sup><m:e>{_run("x")}</m:e></m:nary>',
                r"\int_0x",
            ),
        )
        for body, expected in cases:
            with self.subTest(expected=expected):
                latex = _convert(body)
                self.assertEqual(latex, expected)
                parse_latex_formula(latex, display=False)

    def test_radical_honors_deg_hide_property(self) -> None:
        hidden_implicit = (
            f"<m:rad><m:radPr><m:degHide/></m:radPr><m:deg>{_run('2')}</m:deg><m:e>{_run('x')}</m:e></m:rad>"
        )
        hidden_explicit = (
            f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg>{_run("3")}</m:deg><m:e>{_run("x")}</m:e></m:rad>'
        )
        visible_explicit = (
            f'<m:rad><m:radPr><m:degHide m:val="0"/></m:radPr><m:deg>{_run("3")}</m:deg><m:e>{_run("x")}</m:e></m:rad>'
        )
        self.assertEqual(_convert(hidden_implicit), r"\sqrt{x}")
        self.assertEqual(_convert(hidden_explicit), r"\sqrt{x}")
        self.assertEqual(_convert(visible_explicit), r"\sqrt[3]{x}")

    def test_unicode_delimiters_convert_to_latex_commands_and_preserve_boundaries(self) -> None:
        cases = (
            (
                '<m:d><m:dPr><m:begChr m:val="⟨"/><m:endChr m:val="⟩"/><m:sepChr m:val=","/></m:dPr>'
                f'<m:e>{_run("u")}</m:e><m:e>{_run("v")}</m:e></m:d>',
                r"\left\langle u,v\right\rangle",
            ),
            (
                '<m:d><m:dPr><m:begChr m:val="‖"/><m:endChr m:val="‖"/></m:dPr>'
                f'<m:e>{_run("x")}</m:e></m:d>',
                r"\left\Vert x\right\Vert",
            ),
            (
                '<m:d><m:dPr><m:begChr m:val="⌊"/><m:endChr m:val="⌋"/></m:dPr>'
                f'<m:e>{_run("x")}</m:e></m:d>',
                r"\left\lfloor x\right\rfloor",
            ),
            (
                '<m:d><m:dPr><m:begChr m:val="⌈"/><m:endChr m:val="⌉"/></m:dPr>'
                f'<m:e>{_run("x")}</m:e></m:d>',
                r"\left\lceil x\right\rceil",
            ),
            (
                '<m:d><m:dPr><m:begChr m:val="⟨"/><m:endChr m:val="⟩"/><m:sepChr m:val="‖"/></m:dPr>'
                f'<m:e>{_run("u")}</m:e><m:e>{_run("v")}</m:e></m:d>',
                r"\left\langle u\middle\Vert v\right\rangle",
            ),
        )
        for body, expected in cases:
            with self.subTest(expected=expected):
                latex = _convert(body)
                self.assertEqual(latex, expected)
                parse_latex_formula(latex, display=False)

    def test_control_word_boundaries_across_siblings_and_function_parts(self) -> None:
        angle = (
            '<m:d><m:dPr><m:begChr m:val="⟨"/><m:endChr m:val="⟩"/></m:dPr>'
            f"<m:e>{_run('u')}</m:e></m:d>"
        )
        integral = "<m:nary><m:e/></m:nary>"
        x = _run("x")
        arg = integral + x
        cases = (
            (angle + "<m:r/>" + x, r"\left\langle u\right\rangle x"),
            (arg, r"\int x"),
            (integral + _run("2"), r"\int2"),
            (_run("a") + _run("b") + x, "abx"),
            (f"<m:func><m:fName>{arg}</m:fName><m:e/></m:func>", r"\int x"),
            (
                f"<m:func><m:fName>{_run('sin')}</m:fName><m:e>{arg}</m:e></m:func>",
                r"\sin{\int x}",
            ),
            (
                f"<m:func><m:fName>{_run('sin')}</m:fName><m:e><m:r><m:t>'</m:t></m:r>"
                f"{arg}</m:e></m:func>",
                r"\sin'{\int x}",
            ),
            (
                '<m:d><m:dPr><m:sepChr m:val="a"/></m:dPr>'
                f"<m:e>{integral}</m:e><m:e>{x}</m:e></m:d>",
                r"\left(\int ax\right)",
            ),
        )
        for body, expected in cases:
            with self.subTest(expected=expected):
                latex = _convert(body)
                self.assertEqual(latex, expected)
                parse_latex_formula(latex, display=False)

    def test_middle_separators_preserve_segments_across_two_round_trips(self) -> None:
        cases = (
            (r"\left\Vert u\middle\Vert v\right\Vert", "‖", "‖", "‖", ["u", "v"]),
            (r"\left|u\middle|v\right|", "|", "|", "|", ["u", "v"]),
            (r"\left\langle u\middle\Vert v\right\rangle", "⟨", "‖", "⟩", ["u", "v"]),
            (r"\left(x\middle|y\right)", "(", "|", ")", ["x", "y"]),
            (r"\left[u\middle|v\middle|w\right]", "[", "|", "]", ["u", "v", "w"]),
            (r"\left|u\middle|\middle|w\right|", "|", "|", "|", ["u", "", "w"]),
            (r"\left(u\middle.v\right)", "(", "", ")", ["u", "v"]),
        )
        for source, left, separator, right, segments in cases:
            with self.subTest(source=source):
                for root, latex in _round_trips(source):
                    self.assertEqual(latex, source)
                    self.assertEqual(len(root), 1)
                    delimiter = root.find(M + "d")
                    properties = delimiter.find(M + "dPr")
                    for prop, value in (("begChr", left), ("sepChr", separator), ("endChr", right)):
                        self.assertEqual(properties.find(M + prop).get(M + "val"), value)
                    parts = ["".join(e.itertext()) for e in delimiter.findall(M + "e")]
                    self.assertEqual(parts, segments)

    def test_native_compiler_round_trips_nary_and_unicode_delimiters(self) -> None:
        sources = (
            r"\int x",
            r"\sum a",
            r"\left\langle u, v \right\rangle",
            r"\left\Vert x \right\Vert",
            r"\left\lfloor x \right\rfloor",
            r"\left\lceil x \right\rceil",
        )
        for source in sources:
            with self.subTest(source=source):
                omml = emit_omml(parse_latex_formula(source, display=False), display=False)
                converted = _omml_to_latex(ET.fromstring(omml))
                parse_latex_formula(converted, display=False)

    def test_docx_and_pptx_conversion_preserve_valid_latex(self) -> None:
        equations = (
            (
                f"<m:sPre><m:sub/><m:sup>{_run('14')}</m:sup><m:e>{_run('C')}</m:e></m:sPre>",
                r"{^{14}C}",
            ),
            (
                f'<m:nary><m:naryPr><m:chr m:val="∫"/></m:naryPr><m:sub/><m:sup/><m:e>{_run("x")}</m:e></m:nary>',
                r"\int x",
            ),
            (
                '<m:d><m:dPr><m:begChr m:val="⟨"/><m:endChr m:val="⟩"/><m:sepChr m:val=","/></m:dPr>'
                f'<m:e>{_run("u")}</m:e><m:e>{_run("v")}</m:e></m:d>',
                r"\left\langle u,v\right\rangle",
            ),
        )
        with tempfile.TemporaryDirectory() as tmp:
            docx_path = Path(tmp) / "math.docx"
            doc = Document()
            for body, _ in equations:
                doc.add_paragraph()._p.append(parse_docx_xml(_omath(body)))
            doc.save(docx_path)
            with contextlib.redirect_stdout(io.StringIO()):
                docx_md = doc_to_md.convert_to_markdown(str(docx_path))
            for _, expected in equations:
                self.assertIn(f"${expected}$", docx_md)

            pptx_path = Path(tmp) / "math.pptx"
            prs = Presentation()
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(2))
            tf = box.text_frame
            for idx, (body, _) in enumerate(equations):
                para = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
                para._p.append(
                    parse_pptx_xml(f'<a14:m xmlns:a14="{A14_NS}">{_omath(body)}</a14:m>')
                )
            prs.save(pptx_path)
            with contextlib.redirect_stdout(io.StringIO()):
                pptx_md = ppt_to_md.convert_presentation_to_markdown(str(pptx_path))
            for _, expected in equations:
                self.assertIn(f"${expected}$", pptx_md)
