#!/usr/bin/env python3
"""Preserve LaTeX command boundaries in native Office function expressions.

Usage: python3 -m unittest tests.test_source_math_functions
Examples: Run the module from the scripts directory.
Dependencies: python-docx, mammoth, python-pptx
"""

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from docx import Document
from docx.oxml import parse_xml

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
CASES = (
    ("sin", "x", r"\sin x"),
    ("cos", "y", r"\cos y"),
    ("sin", "(x)", r"\sin{(x)}"),
    ("sin", "2", r"\sin2"),
    # Names LaTeX has no command for: \f and \sgn are undefined.
    ("f", "(x)", r"\operatorname{f}{(x)}"),
    ("sgn", "x", r"\operatorname{sgn}x"),
    ("Γ", "(x)", r"Γ{(x)}"),
    # amsmath limit operators and \bmod's emitted `mod` name stay commands.
    ("varlimsup", "x", r"\varlimsup x"),
    ("mod", "y", r"\mod y"),
    # A trailing prime stays outside \operatorname.
    ("f'", "(x)", r"\operatorname{f}'{(x)}"),
    # Multi-word, mixed-Unicode, alphanumeric, and TeX-special names stay intact.
    ("arg max", "x", r"\operatorname{arg\,max}x"),
    ("lim sup", "x", r"\operatorname{lim\,sup}x"),
    ("fβ", "(x)", r"\operatorname{fβ}{(x)}"),
    ("atan2", "(y,x)", r"\operatorname{atan2}{(y,x)}"),
    ("foo_bar", "x", r"\operatorname{foo\_bar}x"),
    ("%", "x", r"\%x"),
    ("$", "x", r"\$x"),
)
# Names Word stores as a script structure inside m:fName.
SCRIPTED_CASES = (
    (
        '<m:sSub><m:e><m:r><m:t>log</m:t></m:r></m:e>'
        '<m:sub><m:r><m:t>2</m:t></m:r></m:sub></m:sSub>',
        "N",
        r"\log_2 N",
    ),
    (
        '<m:limLow><m:e><m:r><m:t>lim</m:t></m:r></m:e>'
        '<m:lim><m:r><m:t>n→∞</m:t></m:r></m:lim></m:limLow>',
        "a",
        r"\lim_{n→∞}a",
    ),
    (
        '<m:sSup><m:e><m:r><m:t>f</m:t></m:r></m:e>'
        '<m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup>',
        "(x)",
        r"\operatorname{f}^2{(x)}",
    ),
    (
        '<m:sSup><m:e><m:r><m:t>f</m:t></m:r></m:e>'
        "<m:sup><m:r><m:t>'</m:t></m:r></m:sup></m:sSup>",
        "(x)",
        r"\operatorname{f}'{(x)}",
    ),
    (
        '<m:acc><m:accPr><m:chr m:val="̂"/></m:accPr>'
        '<m:e><m:r><m:t>f</m:t></m:r></m:e></m:acc>',
        "(x)",
        r"\hat{f}{(x)}",
    ),
)
PRODUCER_CASES = (
    (r"a \bmod b", False, r"a\mod b"),
    (r"N\log_2 N", False, r"N\log_2 N"),
    (r"\varlimsup_{n\to\infty} a_n", True, r"\varlimsup_{n→∞}{a_n}"),
    (r"\operatorname{f}'(x)", False, r"\operatorname{f}'{\left(x\right)}"),
    (r"\operatorname{f}''(x)", False, r"\operatorname{f}''\left(x\right)"),
    (r"\sin'(x)", False, r"\sin'{\left(x\right)}"),
    (r"f(x')", False, r"f\left(x'\right)"),
    (r"\operatorname{arg\,max}_x f(x)", False, r"\operatorname{arg\,max}_x{f\left(x\right)}"),
    (
        r"\operatorname{arg\,max}\limits_x f(x)",
        True,
        r"\operatorname{arg\,max}\limits_x{f\left(x\right)}",
    ),
    (r"\lim_a^b x", True, r"\lim_a^b x"),
    (r"\lim\nolimits_i x", True, r"\lim\nolimits_i x"),
    (r"\operatorname{f\beta}(x)", False, r"\operatorname{fβ}{\left(x\right)}"),
)


def function_xml(name: str, argument: str) -> str:
    """Build a native function, rather than a plain-text math run."""
    return (
        f'<m:oMath xmlns:m="{MATH_NS}"><m:func>'
        f'<m:fName><m:r><m:t>{xml_escape(name)}</m:t></m:r></m:fName>'
        f'<m:e><m:r><m:t>{xml_escape(argument)}</m:t></m:r></m:e>'
        '</m:func></m:oMath>'
    )


def scripted_function_xml(name_xml: str, argument: str) -> str:
    """Build a native function whose m:fName holds a script structure."""
    return (
        f'<m:oMath xmlns:m="{MATH_NS}"><m:func>'
        f'<m:fName>{name_xml}</m:fName>'
        f'<m:e><m:r><m:t>{xml_escape(argument)}</m:t></m:r></m:e>'
        '</m:func></m:oMath>'
    )


def write_fixture(path: Path) -> None:
    """Build a DOCX containing failing functions and ordinary controls."""
    document = Document()
    for name, argument, _ in CASES:
        document.add_paragraph()._p.append(parse_xml(function_xml(name, argument)))
    for name_xml, argument, _ in SCRIPTED_CASES:
        document.add_paragraph()._p.append(parse_xml(scripted_function_xml(name_xml, argument)))
    document.save(path)


class SourceMathFunctionTests(unittest.TestCase):
    def test_shared_math_converter_separates_single_letter_arguments(self) -> None:
        for name, argument, expected in CASES:
            with self.subTest(name=name, argument=argument):
                equation = ET.fromstring(function_xml(name, argument))
                self.assertEqual(_omml_to_latex(equation), expected)
                wrapper = ET.fromstring(
                    '<a14:m xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main">'
                    + function_xml(name, argument) + '</a14:m>'
                )
                self.assertEqual(ppt_to_md._office_math_markdown(wrapper), f"${expected}$")

    def test_scripted_function_names_keep_their_command(self) -> None:
        for name_xml, argument, expected in SCRIPTED_CASES:
            with self.subTest(expected=expected):
                equation = ET.fromstring(scripted_function_xml(name_xml, argument))
                self.assertEqual(_omml_to_latex(equation), expected)

    def test_native_formula_compiler_outputs_round_trip_cleanly(self) -> None:
        for source_latex, display, expected in PRODUCER_CASES:
            with self.subTest(source=source_latex, display=display):
                omml_xml = emit_omml(
                    parse_latex_formula(source_latex, display=display),
                    display=display,
                )
                converted = _omml_to_latex(ET.fromstring(omml_xml))
                self.assertEqual(converted, expected)
                parse_latex_formula(converted, display=display)

    def test_omml_latex_imports_without_svg_to_pptx_or_sys_path_mutation(self) -> None:
        script = (
            "import sys; "
            f"sys.path.insert(0, {str(SOURCE_TO_MD_DIR)!r}); "
            "before = list(sys.path); "
            "import _omml_latex; "
            "assert sys.path == before, 'sys.path mutated'; "
            "leaked = [m for m in sys.modules if m == 'svg_to_pptx' or m.startswith('svg_to_pptx.')]; "
            "assert not leaked, f'leaked svg_to_pptx modules: {leaked}'; "
            "assert 'varlimsup' in _omml_latex.LATEX_FUNCTIONS; "
            "assert 'mod' in _omml_latex.LATEX_FUNCTIONS"
        )
        proc = subprocess.run(
            [sys.executable, "-I", "-c", script],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

    def test_docx_native_functions_survive_conversion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "functions.docx"
            write_fixture(source)
            with contextlib.redirect_stdout(io.StringIO()):
                markdown = doc_to_md.convert_to_markdown(str(source))
            for _, _, expected in CASES + SCRIPTED_CASES:
                self.assertIn(f"${expected}$", markdown)
            self.assertNotIn(r"\sinx", markdown)
