#!/usr/bin/env python3
"""
PPT Master - Chart Unit Tests

Check measured captions, native companion text and ChartEx workbook headers.

Usage:
    python3 -m unittest tests.test_chart_units

Examples:
    python3 -m unittest tests.test_chart_units.ChartUnitTests

Dependencies:
    Standard library and local PPT Master scripts.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from visualization_layout import render  # noqa: E402


def _fragment(kind, name, **options):
    return render(dict(key="net", type=kind, frame=dict(x=50, y=50, width=720, height=380),
                       series=[dict(name=name, values=[20, 10])], categories=["Start", "Sales"], **options))


class ChartUnitTests(unittest.TestCase):
    def test_parenthetical_units_in_series_and_value_titles(self) -> None:
        for label, unit, expected in (
            ("净增（万辆）", "万", "净增（万辆）"),
            ("净增（万辆）", "万辆", "净增（万辆）"),
            ("净增(万辆)", "万辆", "净增(万辆)"),
            ("净增（万辆／年）", "辆", "净增（万辆／年）"),
            ("Revenue ($M)", "$M", "Revenue ($M)"),
            ("Revenue ($M)", "$m", "Revenue ($M)"),
            ("Revenue ($M)", "USD", "Revenue ($M)"),
            ("Revenue（usd million）", "USD", "Revenue（usd million）"),
            ("Margin (YoY)（Bps） net", "bps", "Margin (YoY)（Bps） net"),
            ("Revenue (USDC)", "USD", "Revenue (USDC) (USD)"),
            ("Revenue (C$M)", "USD", "Revenue (C$M) (USD)"),
            ("Revenue (estimate)", "m", "Revenue (estimate) (m)"),
            ("净增", "万辆", "净增 (万辆)"),
            ("净增（万）", "万辆", "净增（万） (万辆)"),
            ("净增（万辆", "万", "净增（万辆 (万)"),
            ("Revenue in USD", "USD", "Revenue in USD"),
        ):
            for name, options in ((label, {}), ("Series", {"value_title": label})):
                with self.subTest(name=name, unit=unit, **options):
                    fragment = _fragment("waterfall_chart", name, unit=unit, **options)
                    group = ET.fromstring(fragment)
                    self.assertEqual(group.findtext(".//text"), expected)
                    self.assertEqual(json.loads(group.findtext("metadata"))["notes"][0]["text"], expected)

    def test_native_captions_and_workbook_keep_one_unit(self) -> None:
        for kind in ("waterfall_chart", "funnel_chart", "pareto_chart", "treemap_chart"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                name = "净增（万辆）"
                fragment = _fragment(kind, name, unit="万")
                self.assertEqual(ET.fromstring(fragment).findtext(".//text"), name)
                page = Path(tmp) / "01.svg"
                page.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{fragment}</svg>',
                                encoding="utf-8")
                slide, _, _, _, parts, _ = convert_svg_to_slide_shapes(
                    page, resource_root=Path(tmp), native_objects=True,
                )
                self.assertEqual(ET.fromstring(slide).findtext(".//{*}t"), name)
                chart, = (ET.fromstring(data) for path, data in parts.items() if path.startswith("ppt/charts/chartEx"))
                self.assertEqual(chart.findtext(".//{*}txData/{*}v"), name)
                workbook, = (data for path, data in parts.items() if path.endswith(".xlsx"))
                with ZipFile(io.BytesIO(workbook)) as book:
                    sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
                    cell = sheet.find(".//{*}c[@r='B1']")
                    if cell.get("t") == "s":
                        strings = ET.fromstring(book.read("xl/sharedStrings.xml"))
                        cell = strings[int(cell.findtext("{*}v"))]
                    self.assertEqual(cell.findtext(".//{*}t"), name)
