#!/usr/bin/env python3
"""Read the OMML bar position and fraction type that change an equation's meaning.

Usage: python3 -m unittest tests.test_source_math_bar_fraction
Examples: Run the module from the scripts directory.
Dependencies: None
"""

import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source_to_md"))
from _omml_latex import _omml_to_latex  # noqa: E402

MATH_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def convert(body: str) -> str:
    return _omml_to_latex(ET.fromstring(f'<m:oMath xmlns:m="{MATH_NS}">{body}</m:oMath>'))


def run(text: str) -> str:
    return f"<m:r><m:t>{text}</m:t></m:r>"


class SourceMathBarFractionTests(unittest.TestCase):
    def test_bar_position_defaults_to_bottom(self) -> None:
        # Word writes its underbar with no m:pos (ECMA-376 default "bot").
        cases = (
            ("", r"\underline{x}"),
            ("<m:barPr/>", r"\underline{x}"),
            ("<m:barPr><m:pos/></m:barPr>", r"\underline{x}"),
            ('<m:barPr><m:pos m:val="bot"/></m:barPr>', r"\underline{x}"),
            ('<m:barPr><m:pos m:val="top"/></m:barPr>', r"\overline{x}"),
        )
        for bar_pr, expected in cases:
            with self.subTest(bar_pr=bar_pr):
                self.assertEqual(convert(f"<m:bar>{bar_pr}<m:e>{run('x')}</m:e></m:bar>"), expected)

    def test_fraction_without_a_bar_has_no_line(self) -> None:
        # Word's binomial is a no-bar fraction inside parentheses.
        def fraction(f_pr: str) -> str:
            return f"<m:f>{f_pr}<m:num>{run('n')}</m:num><m:den>{run('k')}</m:den></m:f>"

        self.assertEqual(convert(fraction("")), r"\frac{n}{k}")
        self.assertEqual(convert(fraction('<m:fPr><m:type m:val="bar"/></m:fPr>')), r"\frac{n}{k}")
        binomial = f"<m:d><m:e>{fraction('<m:fPr><m:type m:val=\"noBar\"/></m:fPr>')}</m:e></m:d>"
        self.assertEqual(convert(binomial), r"\left(\genfrac{}{}{0pt}{}{n}{k}\right)")


if __name__ == "__main__":
    unittest.main()
