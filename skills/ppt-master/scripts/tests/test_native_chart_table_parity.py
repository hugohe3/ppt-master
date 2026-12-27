#!/usr/bin/env python3
"""Regression tests for native ChartEx and table projection behavior."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.drawingml.theme_fonts import ThemeFontFace, ThemeFontSpec  # noqa: E402
from svg_to_pptx.native_objects.chartex import (  # noqa: E402
    _chart_ex_series_xml,
    _chart_ex_xml,
)
from svg_to_pptx.native_objects import (  # noqa: E402
    native_object_projection_warnings,
)
from svg_to_pptx.native_objects.table import (  # noqa: E402
    _table_border_specs,
    _table_border_xml,
    _validate_table_payload,
)
from semantic_table import compact_semantic_table_payload, expand_semantic_table_payload  # noqa: E402
from svg_to_pptx.pptx_package.cli import (  # noqa: E402
    _native_object_preflight_findings,
)
from svg_quality.checker import SVGQualityChecker  # noqa: E402


FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "native_projection"


def _fixture_root(filename: str) -> ET.Element:
    return ET.parse(FIXTURES_DIR / filename).getroot()


def _fixture_marker(filename: str) -> ET.Element:
    return next(
        elem
        for elem in _fixture_root(filename).iter()
        if elem.get("data-pptx-replace-with") in {"chart", "table"}
    )


class NativeThemeFontTests(unittest.TestCase):
    NS = {
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    }
    THEME = ThemeFontSpec(
        major=ThemeFontFace("Cambria", "SimSun", "Cambria"),
        minor=ThemeFontFace("Arial", "Microsoft YaHei", "Arial"),
        major_family="Cambria, SimSun",
        minor_family="Arial, Microsoft YaHei",
    )
    MAJOR = ("+mj-lt", "+mj-ea", "+mj-cs")
    MINOR = ("+mn-lt", "+mn-ea", "+mn-cs")
    CHART = {"type": "column", "categories": ["A"], "series": [{"name": "S", "values": [1]}]}

    def _export(self, kind: str, payload: dict, *, imported: bool = False) -> tuple:
        svg = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "viewBox": "0 0 1280 720"})
        marker = ET.SubElement(svg, "g", {
            "id": kind, "data-pptx-replace-with": kind, "data-pptx-native-authority": "json",
        })
        if imported:
            marker.set("data-pptx-import-source", "pptx")
        ET.SubElement(marker, "metadata", {"type": "application/json"}).text = json.dumps({
            "x": 0, "y": 0, "width": 400, "height": 200,
            "style": {"font_family": self.THEME.minor_family}, **payload,
        })
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "slide.svg"
            path.write_bytes(ET.tostring(svg))
            slide, _, _, _, parts, _ = convert_svg_to_slide_shapes(
                path, resource_root=path.parent, native_objects=True, theme_font_spec=self.THEME,
            )
        chart = next((data for name, data in parts.items() if name.startswith("ppt/charts/chart")), None)
        return ET.fromstring(slide), ET.fromstring(chart) if chart else None

    def _slots(self, props: ET.Element) -> tuple:
        return tuple(props.find(f"a:{slot}", self.NS).get("typeface") for slot in ("latin", "ea", "cs"))

    def test_table_theme_and_literal_run_faces(self) -> None:
        payload = {
            "schema": "ppt-master.semantic-table.v2",
            "rows": [["A", {"paragraphs": ["B", {"runs": [
                {"text": "C"}, {"text": "D", "font_family": "Arial"},
            ]}]}]],
        }
        for family, expected in (
            (self.THEME.major_family, self.MAJOR),
            (self.THEME.minor_family, self.MINOR),
            ("Arial, SimSun", ("Arial", "SimSun", "Arial")),
        ):
            with self.subTest(family=family):
                slide, _ = self._export("table", {**payload, "style": {"font_family": family}})
                runs = slide.findall(".//a:tbl//a:rPr", self.NS)
                self.assertEqual([self._slots(r) for r in runs], [expected] * 3 + [("Arial",) * 3])

    def test_table_run_font_stack_and_defaults_run_stack(self) -> None:
        payload = {
            "schema": "ppt-master.semantic-table.v2",
            "defaults": {"run": {"font_family": "Calibri, Microsoft YaHei"}},
            "rows": [[
                {"paragraphs": [{"runs": [
                    {"text": "默认栈"},
                    {"text": "等宽栈", "font_family": "Consolas, Microsoft YaHei"},
                    {"text": "单字体", "font_family": "Georgia"},
                ]}]},
            ]],
        }
        slide, _ = self._export("table", payload)
        runs = slide.findall(".//a:tbl//a:rPr", self.NS)
        self.assertEqual(
            [self._slots(r) for r in runs],
            [
                ("Calibri", "Microsoft YaHei", "Calibri"),
                ("Consolas", "Microsoft YaHei", "Consolas"),
                ("Georgia", "Georgia", "Georgia"),
            ],
        )
        for bad in ("", "   ", "Arial, ", ", SimSun", "Arial,,SimSun"):
            with self.subTest(bad=bad), self.assertRaisesRegex(RuntimeError, "font_family"):
                self._export("table", {
                    "schema": "ppt-master.semantic-table.v2",
                    "rows": [[{"paragraphs": [{"runs": [{"text": "X", "font_family": bad}]}]}]],
                })

    def test_classic_chart_defaults_and_local_overrides(self) -> None:
        slide, chart = self._export("chart", {
            **self.CHART, "show_legend": True, "note": "Companion",
            "title": {"text": "Trend", "font_family": self.THEME.major_family},
            "axes": {"value": {"font_family": "Georgia, SimSun"}},
            "axis_titles": {"value": {"text": "Value", "font_family": "Arial, Microsoft YaHei, +mj-cs"}},
            "data_labels": {"points": [{"idx": 0, "text": "Top", "font_family": self.THEME.major_family}]},
        })
        self.assertEqual(self._slots(slide.find(".//a:rPr", self.NS)), self.MINOR)
        for path, expected in (
            ("c:txPr//a:defRPr", self.MINOR),
            (".//c:legend//a:defRPr", self.MINOR),
            (".//c:catAx/c:txPr//a:defRPr", self.MINOR),
            ("c:chart/c:title//a:rPr", self.MAJOR),
            (".//c:dLbl//a:rPr", self.MAJOR),
            (".//c:dLbl//a:defRPr", self.MAJOR),
            (".//c:valAx/c:txPr//a:defRPr", ("Georgia", "SimSun", "Georgia")),
            (".//c:valAx/c:title//a:rPr", ("Arial", "Microsoft YaHei", "+mj-cs")),
        ):
            with self.subTest(path=path):
                self.assertEqual(self._slots(chart.find(path, self.NS)), expected)

    def test_imported_objects_and_chartex_keep_concrete_faces(self) -> None:
        expected = ("Arial", "Microsoft YaHei", "Arial")
        table, _ = self._export("table", {
            "schema": "ppt-master.semantic-table.v2", "rows": [["A"]],
        }, imported=True)
        self.assertEqual(self._slots(table.find(".//a:tbl//a:rPr", self.NS)), expected)
        _, chart = self._export("chart", self.CHART, imported=True)
        self.assertEqual(self._slots(chart.find("c:txPr//a:defRPr", self.NS)), expected)
        slide, _ = self._export("chart", {
            "type": "treemap", "values": [1], "levels": [["A"]], "title": "Title",
        })
        self.assertEqual(self._slots(slide.find(".//a:rPr", self.NS)), expected)


class GeneratedTableDefaultsTests(unittest.TestCase):
    @staticmethod
    def _table(payload: dict, fallback: str = "", *, imported: bool = False) -> tuple:
        from svg_to_pptx.drawingml.context import ConvertContext
        from svg_to_pptx.native_objects.table import _build_native_table

        data = {
            "schema": "ppt-master.semantic-table.v2",
            "x": 0, "y": 0, "width": 200, "height": 120, **payload,
        }
        marker = ET.fromstring(
            '<g data-pptx-replace-with="table"><metadata type="application/json"/>'
            f'{fallback}</g>'
        )
        marker[0].text = json.dumps(data)
        if imported:
            marker.set("data-pptx-import-source", "pptx")
            marker.set("data-pptx-native-authority", "json")
        warnings = native_object_projection_warnings(marker)
        result = _build_native_table(marker, ConvertContext(), data)
        return ET.fromstring(f'<root xmlns:p="p" xmlns:a="a">{result.xml}</root>'), warnings

    def test_light_header_uses_fallback_ink_without_row_spanning_rects(self) -> None:
        fallback = (
            '<rect width="100" height="60" fill="#FFFFFF"/>'
            '<rect x="100" width="100" height="60" fill="#FFFFFF"/>'
            '<g text-anchor="middle" fill="#101820">'
            '<text x="50" y="30">A</text><text x="150" y="30">B</text></g>'
        )
        payload = {"columns": ["A", "B"], "rows": [["1", "2"]], "style": {"header_fill": "#FFFFFF"}}
        root, warnings = self._table(payload, fallback)
        self.assertEqual(warnings, [])
        header = root.find(".//{a}tr")
        self.assertEqual([node.get("val") for node in header.findall(".//{a}rPr//{a}srgbClr")], ["101820"] * 2)
        root, _ = self._table(payload)
        self.assertNotEqual(root.find(".//{a}rPr//{a}srgbClr").get("val"), "FFFFFF")
        payload["style"]["header_text"] = "#FFFFFF"
        _, warnings = self._table(payload, fallback)
        self.assertIn("text matches opaque fill", " ".join(warnings))
        self.assertIn("style.header_text", " ".join(warnings))

    def test_translucent_band_needs_matching_cell_alpha(self) -> None:
        payload = {"rows": [["A"]], "style": {"body_fill": "#000000", "body_text": "#000000"}}
        for band in (
            '<rect width="200" height="120" fill="#000000" fill-opacity="0.05"/>',
            '<rect width="200" height="120" fill="#FFFFFF" style="fill:rgba(0,0,0,0.05)"/>',
            '<g opacity="0.5" fill-opacity="10%"><rect width="200" height="120" fill="#000000"/></g>',
        ):
            fallback = band + '<text x="8" y="60" fill="#000000">A</text>'
            with self.subTest(band=band):
                _, warnings = self._table(payload, fallback)
                self.assertIn("opacity 0.05", " ".join(warnings))
                cell = {"text": "A", "fill": "#000000", "fill_opacity": 0.05}
                root, warnings = self._table({**payload, "rows": [[cell]]}, fallback)
                self.assertEqual(warnings, [])
                self.assertEqual(root.find(".//{a}tcPr//{a}alpha").get("val"), "5000")

    def test_generated_margins_and_borders_override_table_style_only_when_needed(self) -> None:
        cell = {"text": "A", "borders": {"left": {"style": "solid", "width": 1, "color": "#123456"}}}
        payload = {"height": 30, "rows": [[cell]], "style": {"font_size": 20}}
        root, _ = self._table(payload)
        self.assertIsNotNone(root.find(".//{a}tableStyleId"))
        props = root.find(".//{a}tcPr")
        for side, margin in (("L", 91440), ("R", 91440), ("T", 9525), ("B", 9525)):
            self.assertEqual(props.get(f"mar{side}"), str(margin))
            self.assertIsNotNone(props.find(f'{{a}}ln{side}/{{a}}{"solidFill" if side == "L" else "noFill"}'))
        root, _ = self._table({**payload, "height": 20})
        self.assertEqual(root.find(".//{a}tcPr").get("marB"), "0")
        source, _ = self._table(payload, imported=True)
        props = source.find(".//{a}tcPr")
        self.assertIsNone(props.get("marT"))
        self.assertIsNone(props.find("{a}lnR"))

    def test_zero_height_text_requires_a_positive_span_only_for_generated_tables(self) -> None:
        payload = {"rows": [["A"], ["B"]], "row_heights": [0, 1]}
        with self.assertRaisesRegex(RuntimeError, "R1C1.*zero height"):
            self._table(payload)
        source, _ = self._table(payload, imported=True)
        self.assertEqual(source.find(".//{a}tr").get("h"), "1")
        payload["rows"] = [[{"text": "A", "row_span": 2}], [""]]
        root, _ = self._table(payload)
        self.assertEqual(root.find(".//{a}tc").get("rowSpan"), "2")
        self.assertEqual(root.find(".//{a}tcPr").get("marT"), "45720")


class NativeTableBorderTests(unittest.TestCase):
    def test_legacy_uniform_border_is_cardinal_only(self) -> None:
        for cell, style in (
            ({}, {"border_color": "#DDE3E9", "border_width": 1}),
            ({"border_color": "#DDE3E9", "border_width": 1}, {}),
        ):
            with self.subTest(cell=cell, style=style):
                specs = _table_border_specs(cell, style)
                border_xml = _table_border_xml(cell, style, None)

                self.assertTrue(all(specs[side] is not None for side in (
                    "left", "right", "top", "bottom",
                )))
                self.assertIsNone(specs["diagonal_down"])
                self.assertIsNone(specs["diagonal_up"])
                self.assertNotIn("lnTlToBr", border_xml)
                self.assertNotIn("lnBlToTr", border_xml)

    def test_diagonal_borders_require_explicit_cell_overrides(self) -> None:
        cell = {
            "borders": {
                "diagonal_down": {
                    "style": "solid",
                    "color": "#C90A4F",
                    "width": 2,
                },
                "diagonal_up": {"style": "none"},
            },
        }

        specs = _table_border_specs(cell, {})
        border_xml = _table_border_xml(cell, {}, None)

        self.assertEqual(specs["diagonal_down"].style, "solid")
        self.assertEqual(specs["diagonal_up"].style, "none")
        self.assertIn("lnTlToBr", border_xml)
        self.assertIn("lnBlToTr", border_xml)


class NativeTableMergeTests(unittest.TestCase):
    @staticmethod
    def _payload(covered_cell: dict) -> dict:
        return {
            "schema": "ppt-master.semantic-table.v2",
            "defaults": {
                "cell": {
                    "color": "#1F2937",
                    "fill": "#FFFFFF",
                    "padding": {"left": 8, "right": 8},
                    "valign": "middle",
                },
            },
            "rows": [[
                {"text": "Owner", "col_span": 2},
                covered_cell,
            ]],
        }

    def test_merge_blankness_uses_authored_cells_before_defaults(self) -> None:
        for covered_cell in (
            {},
            {"text": ""},
            {"merge_continuation": True},
            {"fill": "#F1F4F8"},
        ):
            with self.subTest(covered_cell=covered_cell):
                _payload, rows, col_count, merge_layout = (
                    _validate_table_payload(self._payload(covered_cell))
                )
                self.assertEqual((len(rows), col_count), (1, 2))
                self.assertIn((0, 1), merge_layout)

        for covered_cell in (
            {"text": "authored"},
            {"paragraphs": [{"text": ""}]},
        ):
            with self.subTest(covered_cell=covered_cell):
                with self.assertRaisesRegex(RuntimeError, "must be blank"):
                    _validate_table_payload(self._payload(covered_cell))


class NativeChartExTests(unittest.TestCase):
    @staticmethod
    def _chart_data(chart_type: str) -> dict:
        if chart_type in {"sunburst", "treemap"}:
            return {
                "type": chart_type,
                "levels": [["A", "B"]],
                "values": [1, 2],
            }
        if chart_type == "histogram":
            return {"type": chart_type, "values": [1, 2]}
        return {
            "type": chart_type,
            "categories": ["A", "B"],
            "values": [1, 2],
            "subtotals": [],
        }

    def test_chart_without_title_omits_title_element_and_uses_payload_name(self) -> None:
        chart_data = self._chart_data("treemap")
        for payload in (
            {"name": "Market & <Space>"},
            {"name": "Market & <Space>", "title": ""},
            {"name": "Market & <Space>", "title": {"text": " "}},
        ):
            with self.subTest(payload=payload):
                chart_xml = _chart_ex_xml(
                    payload,
                    chart_data,
                    chart_rels_id="rId1",
                ).decode("utf-8")

                self.assertNotIn("<cx:title", chart_xml)
                self.assertIn("<cx:v>Market &amp; &lt;Space&gt;</cx:v>", chart_xml)
                self.assertNotIn("Series 1", chart_xml)

    def test_chart_title_contains_text_and_supplies_series_name(self) -> None:
        chart_data = self._chart_data("treemap")
        title_xml = (
            '<cx:title pos="t" align="ctr" overlay="0">'
            '<cx:tx><cx:txData><cx:v>Visible &amp; &lt;Title&gt;</cx:v>'
            '</cx:txData></cx:tx></cx:title>'
        )
        for title in ("Visible & <Title>", {"text": "Visible & <Title>"}):
            with self.subTest(title=title):
                chart_xml = _chart_ex_xml(
                    {"name": "internal-name", "title": title},
                    chart_data,
                    chart_rels_id="rId1",
                ).decode("utf-8")

                self.assertIn(title_xml, chart_xml)
                self.assertGreaterEqual(
                    chart_xml.count("<cx:v>Visible &amp; &lt;Title&gt;</cx:v>"),
                    2,
                )

    def test_chart_ex_series_families_do_not_hardcode_series_one(self) -> None:
        for chart_type in (
            "treemap",
            "sunburst",
            "histogram",
            "pareto",
            "waterfall",
            "funnel",
        ):
            with self.subTest(chart_type=chart_type):
                series_xml = _chart_ex_series_xml(
                    {"name": "Native & Series"},
                    self._chart_data(chart_type),
                )
                self.assertNotIn("Series 1", series_xml)
                self.assertIn("Native &amp; Series", series_xml)


class NativeProjectionCheckerTests(unittest.TestCase):
    EXPECTED_FINDINGS = {
        "06_1145_completion.svg": (
            "style.text_color",
            "data mark fill #C90A4F",
        ),
        "07_segment_mix.svg": (
            "legend label is not visible",
            "'其他业务'",
            "style.text_color",
        ),
        "10_competitiveness.svg": (
            "style.text_color",
            "plot area is visible",
            "5 countable radial gridlines",
        ),
        "11_market_space.svg": (
            "tile color sequence not projected",
            "visible text not projected",
            "'61.57%'",
        ),
        "15_signing_target.svg": (
            "style.text_color",
        ),
        "27_business_models.svg": (
            "fallback row heights are non-uniform",
            "header style not projected",
            "whole column 5 fill #F4F6F8",
            "first-column text style not projected",
            "border topology not projected",
        ),
        "30_risk_matrix.svg": (
            "fallback row heights are non-uniform",
            "header style not projected",
            "first-column text style not projected",
            "border topology not projected",
            "inset graphical cell with text",
            "Native-ready=no",
        ),
        "31_power_market.svg": (
            "fallback row heights are non-uniform",
            "header style not projected",
            "whole column 4 fill #F4F6F8",
            "first-column text style not projected",
            "border topology not projected",
        ),
    }

    def test_projection_helpers_report_each_diagnosed_page(self) -> None:
        for filename, expected in self.EXPECTED_FINDINGS.items():
            with self.subTest(filename=filename):
                warnings = native_object_projection_warnings(
                    _fixture_marker(filename)
                )
                joined = "\n".join(warnings)
                for text in expected:
                    self.assertIn(text, joined)

    def test_formatted_chart_labels_warning_names_data_label_number_format(self) -> None:
        for value, number_format, label in (
            (1000, "#,##0", "1,000"),
            (0.5, "0%", "50%"),
        ):
            with self.subTest(label=label):
                marker = ET.fromstring(f"""
                    <g data-pptx-replace-with="chart">
                      <metadata type="application/json">
                        {{
                          "x": 0, "y": 0, "width": 400, "height": 240,
                          "type": "column", "categories": ["A"],
                          "series": [{{"name": "Series", "values": [{value}]}}],
                          "data_labels": {{"show_value": true}}
                        }}
                      </metadata>
                      <text x="100" y="100">{label}</text>
                    </g>
                """)
                warnings = native_object_projection_warnings(marker)
                joined = "\n".join(warnings)
                self.assertIn(f"visible text not projected: {label!r}", joined)
                self.assertIn("data_labels.number_format", joined)

                metadata = marker.find("metadata")
                payload = json.loads(metadata.text)
                payload["data_labels"]["number_format"] = number_format
                metadata.text = json.dumps(payload)
                self.assertNotIn(
                    "visible text not projected",
                    "\n".join(native_object_projection_warnings(marker)),
                )

                # Misplaced root-level number_format is rejected directly.
                payload["number_format"] = payload["data_labels"].pop("number_format")
                metadata.text = json.dumps(payload)
                with self.assertRaisesRegex(RuntimeError, "data_labels.number_format"):
                    native_object_projection_warnings(marker)

    def test_explicit_chart_text_axis_and_grid_colors_use_role_inference(self) -> None:
        marker = ET.fromstring("""
            <g data-pptx-replace-with="chart" data-pptx-bounds="0 0 400 240">
              <metadata type="application/json">
                {
                  "x": 0, "y": 0, "width": 400, "height": 240,
                  "type": "column",
                  "categories": ["A"],
                  "series": [{"name": "Series", "values": [1]}],
                  "style": {
                    "text_color": "#111111",
                    "axis_color": "#222222",
                    "grid_color": "#333333"
                  }
                }
              </metadata>
              <text x="20" y="220" fill="#AAAAAA">A</text>
              <line id="x-axis" x1="20" y1="200" x2="380" y2="200"
                    stroke="#BBBBBB" />
              <line id="gridline-1" x1="20" y1="100" x2="380" y2="100"
                    stroke="#CCCCCC" />
              <rect id="bar-0" x="100" y="80" width="80" height="120"
                    fill="#4472C4" />
            </g>
        """)

        joined = "\n".join(native_object_projection_warnings(marker))

        self.assertIn(
            "style.text_color #111111 differs from fallback dominant text_color #AAAAAA",
            joined,
        )
        self.assertIn(
            "style.axis_color #222222 differs from fallback dominant axis_color #BBBBBB",
            joined,
        )
        self.assertIn(
            "style.grid_color #333333 differs from fallback dominant grid_color #CCCCCC",
            joined,
        )

    def test_checker_surfaces_projection_findings_as_warnings(self) -> None:
        checker = SVGQualityChecker()
        for filename, expected in self.EXPECTED_FINDINGS.items():
            with self.subTest(filename=filename):
                result = {"errors": [], "warnings": []}
                checker._check_native_object_markers(
                    _fixture_root(filename),
                    result,
                )
                joined = "\n".join(result["warnings"])
                for text in expected:
                    self.assertIn(text, joined)
                self.assertFalse(result["errors"])

    def test_native_export_preflight_collects_the_same_findings(self) -> None:
        fixture_paths = [
            FIXTURES_DIR / filename
            for filename in self.EXPECTED_FINDINGS
        ]

        payload_findings, findings = _native_object_preflight_findings(fixture_paths)
        self.assertFalse(payload_findings)
        findings_by_page: dict[str, str] = {}
        for filename, _marker_id, warning in findings:
            findings_by_page.setdefault(filename, "")
            findings_by_page[filename] += warning + "\n"

        self.assertEqual(set(findings_by_page), set(self.EXPECTED_FINDINGS))
        for filename, expected in self.EXPECTED_FINDINGS.items():
            with self.subTest(filename=filename):
                for text in expected:
                    self.assertIn(text, findings_by_page[filename])

    def test_table_parity_accepts_uniform_run_level_bold_and_color(self) -> None:
        marker = ET.fromstring("""
            <g data-pptx-replace-with="table" data-pptx-bounds="0 0 200 80">
              <metadata type="application/json">
                {
                  "schema": "ppt-master.semantic-table.v2",
                  "x": 0, "y": 0, "width": 200, "height": 80,
                  "header_rows": 1,
                  "column_widths": [100, 100],
                  "row_heights": [40, 40],
                  "columns": [
                    {
                      "align": "l",
                      "paragraphs": [{"runs": [{
                        "text": "Level", "bold": true, "color": "#1E1A16"
                      }]}]
                    },
                    {
                      "align": "l",
                      "paragraphs": [{"runs": [{
                        "text": "Meaning", "bold": true, "color": "#1E1A16"
                      }]}]
                    }
                  ],
                  "rows": [[
                    {"paragraphs": [{"runs": [{
                      "text": "Altar", "bold": true, "color": "#1E1A16"
                    }]}]},
                    {"text": "Cosmos", "color": "#2F2A25"}
                  ]]
                }
              </metadata>
              <line x1="0" y1="0" x2="200" y2="0" stroke="#999999"/>
              <line x1="0" y1="40" x2="200" y2="40" stroke="#999999"/>
              <line x1="0" y1="80" x2="200" y2="80" stroke="#999999"/>
              <g font-weight="bold" fill="#1E1A16">
                <text x="10" y="25">Level</text>
                <text x="110" y="25">Meaning</text>
                <text x="10" y="65">Altar</text>
              </g>
              <text x="110" y="65" fill="#2F2A25">Cosmos</text>
            </g>
        """)

        joined = "\n".join(native_object_projection_warnings(marker))

        self.assertNotIn("header style not projected", joined)
        self.assertNotIn("first-column text style not projected", joined)

    def test_table_parity_accepts_positioned_tspan_lines_for_paragraphs(self) -> None:
        marker = ET.fromstring("""
            <g data-pptx-replace-with="table" data-pptx-bounds="0 0 200 80">
              <metadata type="application/json">
                {
                  "schema": "ppt-master.semantic-table.v2",
                  "x": 0, "y": 0, "width": 200, "height": 80,
                  "header_rows": 0,
                  "rows": [[{"paragraphs": ["First line", "Second line"]}]]
                }
              </metadata>
              <text x="10" y="25">
                <tspan x="10" y="25">First line</tspan><tspan x="10" dy="24">Second line</tspan>
              </text>
            </g>
        """)

        joined = "\n".join(native_object_projection_warnings(marker))

        self.assertNotIn("fallback text is missing", joined)


class NativeTablePayloadRoundTripTest(unittest.TestCase):
    def test_compaction_keeps_partial_run_styles_off_plain_cells(self) -> None:
        detail = {"color": "#66625B", "font_size": 11, "bold": False, "italic": True}
        payload = {
            "schema": "ppt-master.semantic-table.v2",
            "style": {"header_text": "#F3EFE8", "body_text": "#262A2E", "font_size": 13},
            "columns": [{"text": "Work", "bold": True}, {"text": "Details", "bold": True}],
            "rows": [
                ["Museum", {"paragraphs": ["Architect", {"runs": [{"text": "1995", **detail}]}]}],
                [{"text": "Library", "color": "#181C20"},
                 {"paragraphs": ["Location", {"runs": [{"text": "2026", **detail}]}]}],
            ],
        }
        expected = expand_semantic_table_payload(payload)
        compact = compact_semantic_table_payload(payload)
        self.assertEqual(expand_semantic_table_payload(compact), expected)
        self.assertEqual(compact["defaults"]["run"], {"italic": True})

    def test_compaction_falls_back_when_padding_inherits_an_extra_side(self) -> None:
        # Padding objects merge by side. A shared left inset must not reach the last cell.
        rows = [[
            {"text": "A", "padding": {"left": 10, "right": 8}},
            {"text": "B", "padding": {"left": 10, "right": 8}},
            {"text": "C", "padding": {"right": 4}},
        ]]
        expected = {"schema": "ppt-master.semantic-table.v2", "rows": rows}
        for payload in (expected, {"rows": rows}):
            with self.subTest(imported="schema" not in payload):
                self.assertEqual(compact_semantic_table_payload(payload), expected)

    def test_marker_validation_keeps_original_table_payload(self):
        """The converter re-expands the payload; validation must not hand back an expanded copy."""
        import xml.etree.ElementTree as ET
        from svg_to_pptx.native_objects import _validate_native_object_marker_payload
        from svg_to_pptx.native_objects.table import _build_native_table  # noqa: F401
        from semantic_table import expand_semantic_table_payload
        fixture = FIXTURES_DIR / "27_business_models.svg"
        root = ET.parse(fixture).getroot()
        marker = next(
            el for el in root.iter()
            if el.get("data-pptx-replace-with") == "table"
        )
        kind, payload, rows = _validate_native_object_marker_payload(marker)
        self.assertEqual(kind, "table")
        self.assertEqual(payload.get("schema"), "ppt-master.semantic-table.v2")
        expand_semantic_table_payload(payload)  # must still expand cleanly


class NativeTableFillAndTextDefaultsTests(unittest.TestCase):
    def test_plain_text_cell_inherits_run_defaults(self) -> None:
        expanded = expand_semantic_table_payload({
            "schema": "ppt-master.semantic-table.v2",
            "x": 0, "y": 0, "width": 200, "height": 80,
            "column_widths": [100, 100],
            "row_heights": [40, 40],
            "defaults": {
                "cell": {"font_size": 20},
                "run": {"color": "#DAD5CA", "bold": True, "font_size": 16},
            },
            "columns": ["A", {"text": "B", "color": "#FFFFFF"}],
            "rows": [["a", {"text": "b", "bold": False}]],
        })
        header_a, header_b = expanded["columns"]
        body_a, body_b = expanded["rows"][0]
        self.assertEqual(header_a["color"], "#DAD5CA")
        self.assertEqual(header_b["color"], "#FFFFFF")
        self.assertEqual(body_a["color"], "#DAD5CA")
        self.assertTrue(body_a["bold"])
        self.assertFalse(body_b["bold"])
        # defaults.cell wins over defaults.run for a shared field
        self.assertEqual(body_a["font_size"], 20)

    def test_paragraph_cells_inherit_run_defaults_like_plain_text(self) -> None:
        expanded = expand_semantic_table_payload({
            "schema": "ppt-master.semantic-table.v2",
            "x": 0, "y": 0, "width": 200, "height": 80,
            "column_widths": [100, 100],
            "row_heights": [40, 40],
            "defaults": {"run": {"color": "#1F2933", "bold": False}},
            "columns": ["A", "B"],
            "rows": [[
                {"paragraphs": ["line one", "line two"]},
                {"paragraphs": [{"runs": [{"text": "run"}]}], "color": "#B4342C"},
            ]],
        })
        strings, runs = expanded["rows"][0]
        self.assertEqual(strings["color"], "#1F2933")
        self.assertFalse(strings["bold"])
        self.assertEqual(runs["color"], "#B4342C")
        self.assertEqual(runs["paragraphs"][0]["runs"][0]["color"], "#1F2933")

    def test_body_text_color_parity_warns_when_no_layer_carries_it(self) -> None:
        def marker(rows_json: str, style_json: str = "") -> ET.Element:
            return ET.fromstring(f"""
                <g data-pptx-replace-with="table" data-pptx-bounds="0 0 200 80">
                  <metadata type="application/json">
                    {{
                      "schema": "ppt-master.semantic-table.v2",
                      "x": 0, "y": 0, "width": 200, "height": 80,
                      "header_rows": 1,
                      "column_widths": [100, 100],
                      "row_heights": [40, 40],
                      {style_json}
                      "columns": [
                        {{"text": "Level", "color": "#98A0A9"}},
                        {{"text": "Meaning", "color": "#98A0A9"}}
                      ],
                      "rows": [{rows_json}]
                    }}
                  </metadata>
                  <line x1="0" y1="0" x2="200" y2="0" stroke="#999999"/>
                  <line x1="0" y1="40" x2="200" y2="40" stroke="#999999"/>
                  <line x1="0" y1="80" x2="200" y2="80" stroke="#999999"/>
                  <g fill="#98A0A9">
                    <text x="10" y="25">Level</text>
                    <text x="110" y="25">Meaning</text>
                  </g>
                  <g fill="#DAD5CA">
                    <text x="10" y="65">Altar</text>
                    <text x="110" y="65">Cosmos</text>
                  </g>
                </g>
            """)

        bare = "\n".join(native_object_projection_warnings(
            marker('["Altar", "Cosmos"]')
        ))
        self.assertIn("body text color #DAD5CA is not projected", bare)

        via_style = "\n".join(native_object_projection_warnings(
            marker('["Altar", "Cosmos"]', '"style": {"body_text": "#DAD5CA"},')
        ))
        self.assertNotIn("body text color", via_style)

        via_run_defaults = "\n".join(native_object_projection_warnings(
            marker('["Altar", "Cosmos"]', '"defaults": {"run": {"color": "#DAD5CA"}},')
        ))
        self.assertNotIn("body text color", via_run_defaults)

        paragraph_strings = "\n".join(native_object_projection_warnings(
            marker(
                '[{"paragraphs": ["Altar"]}, {"paragraphs": ["Cosmos"]}]',
                '"defaults": {"run": {"color": "#DAD5CA"}},',
            )
        ))
        self.assertNotIn("body text color", paragraph_strings)

    def test_first_column_in_body_text_colour_is_carried_by_style(self) -> None:
        def marker(style_json: str) -> ET.Element:
            return ET.fromstring(f"""
                <g data-pptx-replace-with="table" data-pptx-bounds="0 0 300 80">
                  <metadata type="application/json">
                    {{
                      "schema": "ppt-master.semantic-table.v2",
                      "x": 0, "y": 0, "width": 300, "height": 80,
                      "header_rows": 1,
                      "column_widths": [100, 100, 100],
                      "row_heights": [40, 40],
                      {style_json}
                      "columns": [
                        {{"text": "Task", "color": "#F5F7F2", "align": "l"}},
                        {{"text": "Old", "color": "#F5F7F2", "align": "l"}},
                        {{"text": "uv", "color": "#F5F7F2", "align": "l"}}
                      ],
                      "rows": [[
                        "Create env",
                        {{"text": "venv", "color": "#9EACB8"}},
                        {{"text": "uv venv", "color": "#D7FF64"}}
                      ]]
                    }}
                  </metadata>
                  <line x1="0" y1="0" x2="300" y2="0" stroke="#3A4651"/>
                  <line x1="0" y1="40" x2="300" y2="40" stroke="#3A4651"/>
                  <line x1="0" y1="80" x2="300" y2="80" stroke="#3A4651"/>
                  <g fill="#F5F7F2">
                    <text x="10" y="25">Task</text>
                    <text x="110" y="25">Old</text>
                    <text x="210" y="25">uv</text>
                  </g>
                  <text x="10" y="65" fill="#E7ECEF">Create env</text>
                  <text x="110" y="65" fill="#9EACB8">venv</text>
                  <text x="210" y="65" fill="#D7FF64">uv venv</text>
                </g>
            """)

        carried = "\n".join(native_object_projection_warnings(
            marker('"style": {"body_text": "#E7ECEF"},')
        ))
        self.assertNotIn("first-column", carried)

        uncarried = "\n".join(native_object_projection_warnings(marker("")))
        self.assertIn("first-column text style not projected", uncarried)
        self.assertIn("#E7ECEF", uncarried)

    def test_header_align_parity_reads_the_centred_export_default(self) -> None:
        def marker(header_anchor: str, columns_json: str) -> ET.Element:
            x = {"start": 10, "middle": 50, "end": 90}[header_anchor]
            return ET.fromstring(f"""
                <g data-pptx-replace-with="table" data-pptx-bounds="0 0 200 80">
                  <metadata type="application/json">
                    {{
                      "schema": "ppt-master.semantic-table.v2",
                      "x": 0, "y": 0, "width": 200, "height": 80,
                      "header_rows": 1,
                      "column_widths": [100, 100],
                      "row_heights": [40, 40],
                      "defaults": {{"run": {{"color": "#DAD5CA"}}}},
                      "columns": [{columns_json}],
                      "rows": [["Altar", "Cosmos"]]
                    }}
                  </metadata>
                  <line x1="0" y1="0" x2="200" y2="0" stroke="#999999"/>
                  <line x1="0" y1="40" x2="200" y2="40" stroke="#999999"/>
                  <line x1="0" y1="80" x2="200" y2="80" stroke="#999999"/>
                  <g fill="#DAD5CA" text-anchor="{header_anchor}">
                    <text x="{x}" y="25">Level</text>
                    <text x="{x + 100}" y="25">Meaning</text>
                  </g>
                  <g fill="#DAD5CA">
                    <text x="10" y="65">Altar</text>
                    <text x="110" y="65">Cosmos</text>
                  </g>
                </g>
            """)

        left_without_align = "\n".join(native_object_projection_warnings(
            marker("start", '"Level", "Meaning"')
        ))
        self.assertIn('columns[].align "l"', left_without_align)
        self.assertIn("export centred unless align is set", left_without_align)

        left_with_align = "\n".join(native_object_projection_warnings(
            marker("start", '{"text": "Level", "align": "l"}, {"text": "Meaning", "align": "l"}')
        ))
        self.assertNotIn("columns[].align", left_with_align)

        centred_without_align = "\n".join(native_object_projection_warnings(
            marker("middle", '"Level", "Meaning"')
        ))
        self.assertNotIn("columns[].align", centred_without_align)

    def test_table_fill_parity_recognizes_style_body_and_band_fills(self) -> None:
        def body_rect_marker(style_json: str) -> ET.Element:
            return ET.fromstring(f"""
                <g data-pptx-replace-with="table" data-pptx-bounds="0 0 300 160">
                  <metadata type="application/json">
                    {{
                      "schema": "ppt-master.semantic-table.v2",
                      "x": 0, "y": 0, "width": 300, "height": 160,
                      "header_rows": 1,
                      "column_widths": [150, 150],
                      "row_heights": [40, 40, 40, 40],
                      {style_json}
                      "columns": [
                        {{"text": "Metric", "align": "l", "color": "#FFFFFF"}},
                        {{"text": "Note", "align": "l", "color": "#FFFFFF"}}
                      ],
                      "rows": [
                        ["A", "One"],
                        ["B", "Two"],
                        ["C", "Three"]
                      ]
                    }}
                  </metadata>
                  <rect x="0" y="0" width="300" height="40" fill="#152632"/>
                  <rect x="0" y="40" width="300" height="120" fill="#F5F2E8"/>
                  <line x1="0" y1="0" x2="300" y2="0" stroke="#D1D5DB"/>
                  <line x1="0" y1="40" x2="300" y2="40" stroke="#D1D5DB"/>
                  <line x1="0" y1="80" x2="300" y2="80" stroke="#D1D5DB"/>
                  <line x1="0" y1="120" x2="300" y2="120" stroke="#D1D5DB"/>
                  <line x1="0" y1="160" x2="300" y2="160" stroke="#D1D5DB"/>
                  <text x="10" y="25" fill="#FFFFFF">Metric</text>
                  <text x="160" y="25" fill="#FFFFFF">Note</text>
                  <text x="10" y="65" fill="#1F2937">A</text>
                  <text x="160" y="65" fill="#1F2937">One</text>
                  <text x="10" y="105" fill="#1F2937">B</text>
                  <text x="160" y="105" fill="#1F2937">Two</text>
                  <text x="10" y="145" fill="#1F2937">C</text>
                  <text x="160" y="145" fill="#1F2937">Three</text>
                </g>
            """)

        carried = "\n".join(native_object_projection_warnings(
            body_rect_marker('"style": {"header_fill": "#152632", "body_fill": "#F5F2E8"},')
        ))
        self.assertNotIn("is not projected to cell fill", carried)

        uncarried = "\n".join(native_object_projection_warnings(
            body_rect_marker('"style": {"header_fill": "#152632"},')
        ))
        self.assertIn("whole row 2-4 fill #F5F2E8 is not projected to cell fill", uncarried)

        def banded_marker(band_row_json: str) -> ET.Element:
            return ET.fromstring(f"""
                <g data-pptx-replace-with="table" data-pptx-bounds="0 0 300 160">
                  <metadata type="application/json">
                    {{
                      "schema": "ppt-master.semantic-table.v2",
                      "x": 0, "y": 0, "width": 300, "height": 160,
                      "header_rows": 1,
                      "column_widths": [150, 150],
                      "row_heights": [40, 40, 40, 40],
                      "style": {{
                        "header_fill": "#152632",
                        "body_fill": "#F5F2E8",
                        "band_fill": "#EAE4D7",
                        {band_row_json}
                        "body_text": "#1F2937"
                      }},
                      "columns": [
                        {{"text": "Metric", "align": "l", "color": "#FFFFFF"}},
                        {{"text": "Note", "align": "l", "color": "#FFFFFF"}}
                      ],
                      "rows": [
                        ["A", "One"],
                        ["B", "Two"],
                        ["C", "Three"]
                      ]
                    }}
                  </metadata>
                  <rect x="0" y="0" width="300" height="40" fill="#152632"/>
                  <rect x="0" y="40" width="300" height="40" fill="#F5F2E8"/>
                  <rect x="0" y="80" width="300" height="40" fill="#EAE4D7"/>
                  <rect x="0" y="120" width="300" height="40" fill="#F5F2E8"/>
                  <text x="10" y="25" fill="#FFFFFF">Metric</text>
                  <text x="160" y="25" fill="#FFFFFF">Note</text>
                  <text x="10" y="65" fill="#1F2937">A</text>
                  <text x="160" y="65" fill="#1F2937">One</text>
                  <text x="10" y="105" fill="#1F2937">B</text>
                  <text x="160" y="105" fill="#1F2937">Two</text>
                  <text x="10" y="145" fill="#1F2937">C</text>
                  <text x="160" y="145" fill="#1F2937">Three</text>
                </g>
            """)

        band_on = "\n".join(native_object_projection_warnings(banded_marker('"band_row": true,')))
        self.assertNotIn("is not projected to cell fill", band_on)

        band_off = "\n".join(native_object_projection_warnings(banded_marker('"band_row": false,')))
        self.assertIn("whole row 3 fill #EAE4D7 is not projected to cell fill", band_off)


if __name__ == "__main__":
    unittest.main()


class TableRowHeightTests(unittest.TestCase):
    def test_vertical_padding_shrinks_to_the_authored_row_height(self) -> None:
        from svg_to_pptx.native_objects.table import _table_padding_attrs

        cell = {"padding": 16}
        paragraphs = '<a:p><a:r><a:rPr lang="en-US" sz="1500"/><a:t>x</a:t></a:r></a:p>'
        loose = _table_padding_attrs(cell, {}, row_height=914400, paragraphs_xml=paragraphs)
        self.assertIn('marT="152400" marB="152400"', loose)
        tight = _table_padding_attrs(cell, {}, row_height=457200, paragraphs_xml=paragraphs)
        top = int(tight.split('marT="')[1].split('"')[0])
        self.assertLess(top, 152400)
        self.assertGreater(top, 0)
        self.assertIn('marL="152400" marR="152400"', tight)

    def test_wrapped_tspan_join_space_preserves_table_fallback_attribution(self) -> None:
        from svg_to_pptx.native_objects.marker_common import _visible_fallback_texts

        marker = ET.fromstring(
            '<g xmlns="http://www.w3.org/2000/svg">'
            '<text x="100" y="60" fill="#1F2937">الوسطى والشرقية'
            '<tspan x="100" dy="22" data-paragraph-join-space="1">والغربية</tspan>'
            '</text>'
            '<text x="100" y="110" fill="#1F2937">Hello'
            '<tspan x="100" dy="22" data-paragraph-join-space="0">World</tspan>'
            '</text>'
            '<text x="100" y="160" fill="#1F2937" xml:space="preserve">Dark'
            '<tspan x="100" dy="22" data-paragraph-join-space="4">blue</tspan>'
            '</text>'
            '</g>'
        )
        self.assertEqual(_visible_fallback_texts(marker), ["الوسطى والشرقية والغربية", "HelloWorld", "Dark blue"])

    def test_nested_wrapped_line_preserves_table_cell_text(self) -> None:
        from svg_to_pptx.native_objects.marker_common import _visible_fallback_texts

        for content in (
            '<tspan fill="#1F2937">Wor</tspan><tspan>ld</tspan>',
            '<a href="https://example.com"><tspan>Wor</tspan>ld</a>',
            '<tspan opacity="0">Hidden</tspan><tspan><tspan>World</tspan></tspan>',
        ):
            with self.subTest(content=content):
                marker = ET.fromstring(
                    '<g data-pptx-replace-with="table" data-pptx-bounds="0 0 180 100">'
                    '<metadata type="application/json">'
                    '{"schema":"ppt-master.semantic-table.v2","x":0,"y":0,"width":180,"height":100,'
                    '"columns":[{"text":"Region","align":"l","color":"#000000"}],'
                    '"column_widths":[180],"row_heights":[40,60],"rows":[["Hello World"]]}'
                    '</metadata><text x="12" y="22">Region</text>'
                    '<text x="12" y="60" fill="#1F2937">Hello'
                    f'<tspan x="12" dy="22" data-paragraph-join-space="1">{content}</tspan>'
                    '</text></g>'
                )
                self.assertEqual(_visible_fallback_texts(marker), ["Region", "Hello World"])
                self.assertEqual(native_object_projection_warnings(marker), [])

    def test_multiline_cell_text_and_runs_match_compact_cjk_tspans_without_fake_spaces(self) -> None:
        marker = ET.fromstring(
            '<g xmlns="http://www.w3.org/2000/svg" data-pptx-replace-with="table" data-pptx-bounds="0 0 420 120">'
            '<metadata type="application/json">'
            '{"schema":"ppt-master.semantic-table.v2","x":0,"y":0,"width":420,"height":120,'
            '"column_widths":[210,210],"row_heights":[40,80],'
            '"style":{"header_fill":"#182430","header_text":"#F5F0E6","body_fill":"#F3EDE0","body_text":"#233240"},'
            '"columns":[{"text":"演进阶段","bold":true,"align":"l"},{"text":"核心原理","bold":true,"align":"l"}],'
            '"rows":[['
            '{"paragraphs":[{"runs":[{"text":"明火与蜡烛\\n","bold":true,"color":"#182430"},'
            '{"text":"古代—18世纪","color":"#5C6D7D"}]}]},'
            '{"text":"同心阶梯环折射 +\\n全内反射","bold":true,"color":"#182430"}'
            ']]}'
            '</metadata>'
            '<rect x="0" y="0" width="420" height="40" fill="#182430"/>'
            '<text x="12" y="25" font-weight="bold" fill="#F5F0E6">演进阶段</text>'
            '<text x="222" y="25" font-weight="bold" fill="#F5F0E6">核心原理</text>'
            '<rect x="0" y="40" width="420" height="80" fill="#F3EDE0"/>'
            '<text x="12" y="72" font-weight="bold" fill="#182430">明火与蜡烛'
            '<tspan x="12" dy="22" font-weight="normal" fill="#5C6D7D">古代—18世纪</tspan></text>'
            '<text x="222" y="72" font-weight="bold" fill="#182430">同心阶梯环折射 +'
            '<tspan x="222" dy="22">全内反射</tspan></text>'
            '</g>'
        )
        self.assertEqual(native_object_projection_warnings(marker), [])

    def test_multiline_cell_split_into_separate_fallback_texts_checks_line_styles(self) -> None:
        marker = ET.fromstring(
            '<g xmlns="http://www.w3.org/2000/svg" data-pptx-replace-with="table" data-pptx-bounds="0 0 240 120">'
            '<metadata type="application/json">'
            '{"schema":"ppt-master.semantic-table.v2","x":0,"y":0,"width":240,"height":120,'
            '"column_widths":[240],"row_heights":[40,80],'
            '"style":{"header_fill":"#182430","header_text":"#F5F0E6","body_fill":"#F3EDE0","body_text":"#233240"},'
            '"columns":[{"text":"阶段","bold":true,"align":"l"}],'
            '"rows":[[{"paragraphs":[{"runs":[{"text":"菲涅耳透镜\\n","bold":true,"color":"#182430"},'
            '{"text":"1823年","color":"#7A5212"}]}]}]]}'
            '</metadata>'
            '<rect x="0" y="0" width="240" height="40" fill="#182430"/>'
            '<text x="12" y="25" font-weight="bold" fill="#F5F0E6">阶段</text>'
            '<rect x="0" y="40" width="240" height="80" fill="#F3EDE0"/>'
            '<text x="12" y="70" font-weight="bold" fill="#182430">菲涅耳透镜</text>'
            '<text x="12" y="94" fill="#7A5212">1823年</text>'
            '</g>'
        )
        self.assertEqual(native_object_projection_warnings(marker), [])
