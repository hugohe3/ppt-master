#!/usr/bin/env python3
"""
PPT Master - Native Source Reconciliation Tests

Exercise the real exporter and audit original and deliberately altered packages.

Usage:
    python3 -m unittest tests.test_pptx_source_reconcile

Examples:
    python3 -m unittest tests.test_pptx_source_reconcile.SourceReconciliationTests

Dependencies:
    Standard library and the bundled export, import and verification tools.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from xml.etree import ElementTree as ET

_SCRIPTS = Path(__file__).resolve().parents[1]
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import pptx_delivery_check  # noqa: E402
import project_manager  # noqa: E402
from pptx_ooxml.ooxml import NS  # noqa: E402
from pptx_to_svg.converter import ConvertOptions, convert_pptx_to_svg  # noqa: E402
from svg_to_pptx.pptx_package import cli  # noqa: E402
from svg_to_pptx.pptx_package.export_artifacts import DRAFT, REPORT  # noqa: E402


_CLASSIC = {
    "type": "column", "categories": ["East", "West"],
    "series": [{"name": "Sales", "values": [18.6, 20]}],
}
_WATERFALL = {
    "type": "waterfall", "categories": ["Open", "Net", "Close"], "values": [18.6, -2, 16.6],
    "subtotals": [2], "title": "Cash flow",
}
_TABLE = {
    "schema": "ppt-master.semantic-table.v2", "header_rows": 0,
    "rows": [
        [{"text": "East", "row_span": 2, "col_span": 2}, "", {"text": 0}],
        ["", "", {"paragraphs": [{"runs": [{"text": "Net "}, {"text": "sales"}]}, "Q1"]}],
        ["Total", "18.6", "First\n  quarter"],
    ],
}
_SLIDE = "ppt/slides/slide1.xml"


def _parts(package: Path | bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(package) if isinstance(package, bytes) else package) as archive:
        return {part: archive.read(part) for part in archive.namelist()}


def _package(parts: dict[str, bytes]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, data in parts.items():
            archive.writestr(path, data)
    return stream.getvalue()


def _svg(payload: dict) -> str:
    kind = "table" if "rows" in payload else "chart"
    data = {"x": 100, "y": 120, "width": 760, "height": 400, **payload}
    root = ET.Element("svg", {
        "xmlns": "http://www.w3.org/2000/svg", "viewBox": "0 0 1280 720", "font-family": "Arial, sans-serif",
    })
    marker = ET.SubElement(root, "g", {
        "id": "sales", "data-pptx-replace-with": kind, "data-pptx-native-authority": "json",
    })
    ET.SubElement(marker, "metadata", {"type": "application/json"}).text = json.dumps(data)
    ET.SubElement(marker, "rect", {"x": "100", "y": "120", "width": "760", "height": "400", "fill": "#294860"})
    return ET.tostring(root, encoding="unicode")


class SourceReconciliationTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name) / "sales_ppt169_20261226"
        self.draft = self.project / DRAFT
        self.report = self.project / REPORT
        self.source = self.project / "input"
        self.source.mkdir(parents=True)

    def _export(self, *flags: str, expected: int = 0) -> str:
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            result = cli.main([str(self.project), *flags])
        self.assertEqual(result, expected, log.getvalue())
        return log.getvalue()

    def _draft(self, *slides: dict, native: bool = True) -> list[dict]:
        for index, payload in enumerate(slides, 1):
            (self.source / f"{index:02d}_sales.svg").write_text(_svg(payload), encoding="utf-8")
        flags = ["--native-charts-and-tables"] if native else []
        self._export("--draft", "--source", "input", "--no-notes", "--no-animations",
                     "--primary-language", "en-US", *flags)
        return json.loads(self.report.read_text(encoding="utf-8"))["native_expectations"]

    def _audit(self, *, passed: bool = True, source: bool = True, compact: bool = True) -> dict:
        args = [str(self.draft)]
        if source:
            args.extend(["--source-report", str(self.report)])
        if compact:
            args.append("--json")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = pptx_delivery_check.main(args)
        self.assertEqual(status, 0 if passed else 1, out.getvalue() + err.getvalue())
        if not compact and source:
            self.assertIn("Source reconciliation:", err.getvalue())
        return json.loads(out.getvalue())

    def _problem(self, code: str) -> dict:
        result = self._audit(passed=False)
        self.assertEqual(result["source_reconciliation"]["status"], "failed")
        issues = [item for item in result["issues"] if item["code"] == code]
        self.assertTrue(issues, result)
        return issues[0]

    def _change_value(self, chart: str, *, cache: bool, workbook: bool) -> None:
        parts = _parts(self.draft)
        old, new = b">18.6<", b">16.8<"
        if cache:
            self.assertIn(old, parts[chart])
            parts[chart] = parts[chart].replace(old, new, 1)
        if workbook:
            book, = [name for name in parts if name.endswith(".xlsx")]
            sheets = _parts(parts[book])
            path = "xl/worksheets/sheet1.xml"
            self.assertIn(old, sheets[path])
            sheets[path] = sheets[path].replace(old, new, 1)
            parts[book] = _package(sheets)
        self.draft.write_bytes(_package(parts))

    def test_classic_series_formula_ranges_and_sparse_values(self) -> None:
        entries = self._draft(
            _CLASSIC, dict(_CLASSIC, type="bar"), dict(_CLASSIC, type="pie"),
            dict(_CLASSIC, type="line", series=[{"name": "Sales", "values": [None, 20]}]),
            {"type": "scatter", "series": [{"name": "Distance", "x": [1, 2], "y": [3, 4]}]},
            {"type": "bubble", "series": [{"name": "Share", "points": [[1, 2, 5], [3, 4, 6]]}]},
            {"type": "combo", "categories": ["East", "West"], "plots": [
                {"type": "line", "series": [{"name": "Margin", "values": [1, 4]}]},
                {"type": "column", "series": _CLASSIC["series"]},
            ]},
        )
        self.assertEqual([entry["slide_index"] for entry in entries], list(range(1, 8)))
        self.assertEqual(entries[0]["slide_name"], "01_sales.svg")
        self.assertEqual(entries[0]["series"], _CLASSIC["series"])
        self.assertEqual(entries[4]["series"][0]["x_values"], [1, 2])
        self.assertEqual(entries[5]["series"][0]["sizes"], [5, 6])
        result = self._audit()
        self.assertEqual(result["source_reconciliation"], {
            "status": "passed", "charts_expected": 7, "charts_matched": 7,
            "data_points_checked": 16, "data_points_matched": 16,
            "tables_expected": 0, "tables_matched": 0, "table_cells_checked": 0, "table_cells_matched": 0,
            "mismatches": 0,
        })
        self.assertEqual(result["source_reconciliation"], self._audit(compact=False)["source_reconciliation"])

    def test_equal_but_wrong_classic_cache_and_workbook(self) -> None:
        entry, = self._draft(_CLASSIC)
        self._change_value(entry["chart_part"], cache=True, workbook=True)
        old = self._audit(source=False)
        self.assertEqual(old["status"], "passed")
        self.assertNotIn("source_reconciliation", old)
        self.assertNotIn("source_reconciliation", old["checks"])
        result = self._audit(passed=False)
        mismatch, = result["issues"]
        self.assertEqual(mismatch["code"], "source_chart_value_mismatch")
        self.assertEqual((mismatch["slide"], mismatch["element_id"], mismatch["series"], mismatch["index"]),
                         (1, "sales", "Sales", 0))
        self.assertEqual((mismatch["source"], mismatch["chart_cache"], mismatch["workbook"]), (18.6, 16.8, 16.8))
        summary = result["source_reconciliation"]
        self.assertEqual((summary["charts_matched"], summary["data_points_matched"], summary["mismatches"]), (0, 1, 1))

    def test_additional_classic_types_and_combo_series_inventory(self) -> None:
        entries = self._draft(
            *[dict(_CLASSIC, type=kind) for kind in ("area", "doughnut", "radar", "of_pie")],
            {"type": "stock", "dates": [44197, 44198], "open": [5, 6], "high": [7, 9],
             "low": [2, 3], "close": [4, 5]},
            {"type": "combo", "categories": ["East", "West"], "plots": [
                {"type": "column", "series_indices": [1], "series": _CLASSIC["series"]},
                {"type": "line", "series_indices": [0], "categories": ["Q1", "Q2", "Q3"],
                 "series": [{"name": "Growth", "values": [3, 5, 6]}]},
            ]},
        )
        self.assertEqual(self._audit()["source_reconciliation"]["data_points_matched"], 21)
        parts = _parts(self.draft)
        name = entries[-1]["chart_part"]
        root = ET.fromstring(parts[name])
        plot = root.find(".//c:lineChart", NS)
        extra = ET.fromstring(ET.tostring(plot.find("c:ser", NS)))
        extra.find("c:idx", NS).set("val", "2")
        extra.find("c:order", NS).set("val", "2")
        plot.append(extra)
        self.draft.write_bytes(_package({**parts, name: ET.tostring(root)}))
        mismatch = self._problem("source_chart_series_mismatch")
        self.assertEqual((mismatch["source"], mismatch["chart_cache"]), (2, 3))

    def test_classic_name_category_and_bubble_dimensions(self) -> None:
        entries = self._draft(_CLASSIC, {"type": "bubble", "series": [{"name": "Size", "points": [[7, 8, 9]]}]})
        original = _parts(self.draft)
        for index, value, field, code in (
            (0, b"Sales", "name", "series"), (0, b"East", "categories", "category"),
            (1, b"7", "x_values", "value"), (1, b"8", "y_values", "value"), (1, b"9", "sizes", "value"),
        ):
            with self.subTest(field=field):
                part = entries[index]["chart_part"]
                changed = original[part].replace(b">" + value + b"<", b">31<", 1)
                self.draft.write_bytes(_package({**original, part: changed}))
                problem = self._problem(f"source_chart_{code}_mismatch")
                self.assertEqual(problem["field"], field)
                self.assertEqual(problem["source"], problem["workbook"])
                self.assertNotEqual(problem["source"], problem["chart_cache"])

    def test_chart_relationship_must_reach_its_own_part_even_with_identical_data(self) -> None:
        first, second = self._draft(_CLASSIC, _CLASSIC)
        parts = _parts(self.draft)
        rels = "ppt/slides/_rels/slide1.xml.rels"
        parts[rels] = parts[rels].replace(
            Path(first["chart_part"]).name.encode(), Path(second["chart_part"]).name.encode(),
        )
        self.draft.write_bytes(_package(parts))
        missing = self._problem("source_native_object_missing")
        self.assertEqual((missing["slide"], missing["chart_part"]), (1, first["chart_part"]))

    def test_numeric_tolerance_and_blank_are_distinct_from_zero(self) -> None:
        entry, = self._draft({
            "type": "line", "categories": ["A", "B", "C", "D"],
            "series": [{"name": "Trend", "values": [18, None, 0, 1000000]}],
        })
        values = entry["series"][0]["values"]
        values[:] = ["18.0", None, 0.0000002, 1000000.5]
        self.report.write_text(json.dumps({"native_expectations": [entry]}), encoding="utf-8")
        self.assertEqual(self._audit()["source_reconciliation"]["data_points_matched"], 4)
        values[1] = 0
        self.report.write_text(json.dumps({"native_expectations": [entry]}), encoding="utf-8")
        problem = self._problem("source_chart_value_mismatch")
        self.assertEqual((problem["index"], problem["source"], problem["chart_cache"], problem["workbook"]),
                         (1, 0, None, None))

    def test_chartex_all_layouts_and_multilevel_category(self) -> None:
        levels = [["Home", "Away"], ["East", "West"]]
        entries = self._draft(
            _WATERFALL, dict(_CLASSIC, type="funnel"), dict(_CLASSIC, type="pareto"),
            {"type": "histogram", "values": [1, 3]},
            {"type": "treemap", "levels": levels, "values": [5, 6]},
            {"type": "sunburst", "levels": levels, "values": [7, 8]},
            {"type": "boxWhisker", "series": [{"name": "A", "values": [1, 2]}, {"name": "B", "values": [3]}]},
        )
        self.assertTrue(all(entry["chart_family"] == "chartex" for entry in entries))
        self.assertEqual(entries[0]["series"][0]["subtotals"], [2])
        self.assertEqual(entries[0]["series"][0]["name"], "Cash flow")
        summary = self._audit()["source_reconciliation"]
        self.assertEqual((summary["charts_matched"], summary["data_points_matched"]), (7, 16))
        parts = _parts(self.draft)
        chart = entries[4]["chart_part"]
        parts[chart] = parts[chart].replace(b">Home<", b">Other<")
        self.draft.write_bytes(_package(parts))
        issue = self._problem("source_chart_category_mismatch")
        self.assertEqual((issue["slide"], issue["source"], issue["workbook"]), (5, "Home", "Home"))

    def test_chartex_independent_copies_and_subtotals(self) -> None:
        entry, = self._draft(_WATERFALL)
        original = self.draft.read_bytes()
        for cache, book in ((True, False), (False, True), (True, True)):
            with self.subTest(cache=cache, book=book):
                self.draft.write_bytes(original)
                self._change_value(entry["chart_part"], cache=cache, workbook=book)
                issue = self._problem("source_chart_value_mismatch")
                self.assertEqual(issue["source"], 18.6)
                self.assertEqual(issue["chart_cache"], 16.8 if cache else 18.6)
                self.assertEqual(issue["workbook"], 16.8 if book else 18.6)
        parts = _parts(original)
        chart = entry["chart_part"]
        parts[chart] = parts[chart].replace(b'<cx:idx val="2"', b'<cx:idx val="1"')
        self.draft.write_bytes(_package(parts))
        self.assertEqual(self._problem("source_chart_series_mismatch")["field"], "subtotals")

    def test_chartex_missing_point_keeps_indices_and_other_series(self) -> None:
        entry, = self._draft({"type": "boxWhisker", "series": [
            {"name": "East", "values": [5, 8, 13]}, {"name": "West", "values": [10, 15]},
        ]})
        parts = _parts(self.draft)
        name = entry["chart_part"]
        parts[name] = parts[name].replace(b'<cx:pt idx="1">8</cx:pt>', b"").replace(b">15<", b">19<")
        self.draft.write_bytes(_package(parts))
        result = self._audit(passed=False)
        self.assertEqual(result["source_reconciliation"]["data_points_matched"], 3)
        self.assertEqual([
            (item["series"], item["index"], item["source"], item["chart_cache"], item["workbook"])
            for item in result["issues"] if item["code"] == "source_chart_value_mismatch"
        ], [("East", 1, 8, None, 8), ("West", 1, 15, 19, 15)])

    def test_table_text_dimensions_and_covered_cell_flags(self) -> None:
        entry, = self._draft(_TABLE)
        self.assertEqual(entry["merges"], [{"row": 1, "col": 1, "row_span": 2, "col_span": 2}])
        self.assertEqual(entry["rows"][0][2], "0")
        self.assertEqual(entry["rows"][1][2], "Net sales Q1")
        self.assertEqual(entry["rows"][2][2], "First quarter")
        summary = self._audit()["source_reconciliation"]
        self.assertEqual((summary["tables_matched"], summary["table_cells_matched"]), (1, 6))
        parts = _parts(self.draft)
        for old, new, code in (
            (b">Total<", b">Subtotal<", "cell"),
            (b'gridSpan="2"', b'gridSpan="3"', "merge"),
            (b'rowSpan="2"', b'rowSpan="3"', "merge"),
            (b'hMerge="1"', b'hMerge="0"', "merge"),
            (b'vMerge="1"', b'vMerge="0"', "merge"),
        ):
            with self.subTest(attribute=old):
                slide = parts[_SLIDE].replace(old, new, 1)
                self.draft.write_bytes(_package({**parts, _SLIDE: slide}))
                problem = self._problem(f"source_table_{code}_mismatch")
                if code == "cell":
                    self.assertEqual((problem["row"], problem["col"]), (3, 1))
                    self.assertEqual((problem["expected"], problem["actual"]), ("Total", "Subtotal"))
        slide = ET.fromstring(parts[_SLIDE])
        table = slide.find(".//a:tbl", NS)
        table.remove(table.findall("a:tr", NS)[-1])
        self.draft.write_bytes(_package({**parts, _SLIDE: ET.tostring(slide)}))
        self._problem("source_table_dimensions_mismatch")

    def test_orphaned_chart_part_and_missing_table_frame(self) -> None:
        entries = self._draft(_CLASSIC, _TABLE)
        parts = _parts(self.draft)
        for entry in entries:
            path = f"ppt/slides/slide{entry['slide_index']}.xml"
            slide = ET.fromstring(parts[path])
            tree = slide.find("p:cSld/p:spTree", NS)
            tree.remove(tree.find("p:graphicFrame", NS))
            self.draft.write_bytes(_package({**parts, path: ET.tostring(slide)}))
            issue = self._problem("source_native_object_missing")
            self.assertEqual((issue["kind"], issue["slide"], issue["element_id"]),
                             (entry["kind"], entry["slide_index"], "sales"))
        del parts[entries[0]["chart_part"]]
        self.draft.write_bytes(_package(parts))
        self._problem("source_native_object_missing")

    def test_shape_fallback_has_no_source_claims(self) -> None:
        self.assertEqual(self._draft(_CLASSIC, _TABLE, native=False), [])
        self.assertIn(b"<p:sp>", _parts(self.draft)[_SLIDE])
        self.assertEqual(self._audit()["source_reconciliation"]["status"], "skipped")
        self.assertNotIn("source_reconciliation", pptx_delivery_check.audit_pptx_delivery(self.draft))

    def test_missing_or_invalid_source_report(self) -> None:
        self._draft(_CLASSIC)
        self.report = self.project / "missing.json"
        self._problem("source_report_invalid")
        for invalid in ("{", "[]", "{}", '{"native_expectations":{}}', '{"native_expectations":[{}]}'):
            with self.subTest(invalid=invalid):
                self.report.write_text(invalid, encoding="utf-8")
                self._problem("source_report_invalid")

    def test_roundtrip_only_checks_the_edited_chart(self) -> None:
        self._draft(_CLASSIC, _CLASSIC)
        source = self.draft
        self.project = self.project / "workspace"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            convert_pptx_to_svg(source, self.project, ConvertOptions(inheritance_mode="both", roundtrip=True))
        first = self.project / "authoring-svg-flat/slide_01.svg"
        svg = ET.parse(first)
        marker = svg.find(".//*[@data-pptx-replace-with='chart']")
        metadata = marker.find("{*}metadata")
        data = json.loads(metadata.text)
        data["series"][0]["values"][0] = 14
        metadata.text = json.dumps(data)
        svg.write(first, encoding="utf-8")
        self.draft = self.project / "result.pptx"
        self.report = self.project / "validation/result.report.json"
        self._export("--roundtrip", "--native-charts-and-tables", "-o", str(self.draft))
        entry, = json.loads(self.report.read_text(encoding="utf-8"))["native_expectations"]
        self.assertEqual(entry["slide_index"], 1)
        self.assertEqual(entry["series"][0]["values"][0], 14)
        self.assertEqual(self._audit()["source_reconciliation"]["charts_matched"], 1)
        parts = _parts(self.draft)
        chart = entry["chart_part"]
        root = ET.fromstring(parts[chart])
        ref = root.find(".//c:val/c:numRef", NS)
        ref.remove(ref.find("c:f", NS))
        self.draft.write_bytes(_package({**parts, chart: ET.tostring(root)}))
        mismatch = self._problem("source_chart_value_mismatch")
        self.assertEqual((mismatch["source"], mismatch["chart_cache"], mismatch["workbook"]), (14, 14, None))

    def test_quick_verify_binds_the_source_report_before_publication(self) -> None:
        project = self.project
        slide = project / "svg_output/01_sales.svg"
        slide.parent.mkdir()
        spec = dict(_CLASSIC, type="column_chart", frame={"x": 100, "y": 160, "width": 800, "height": 400})
        slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
            'data-pptx-page-role="cover" font-family="Arial, sans-serif">'
            '<g id="title" data-pptx-bounds="80 40 600 80">'
            '<text x="80" y="90" font-size="36" fill="#173254">Revenue</text></g>'
            '<g id="sales" data-pptx-visual-spec="1"><metadata type="application/json">'
            f'{json.dumps(spec)}</metadata></g></svg>', encoding="utf-8",
        )
        output = io.StringIO()
        with redirect_stdout(output):
            code = project_manager.main([
                "quick-verify", str(project), "--skip-preview", "--no-notes", "--no-animations",
                "--native-charts-and-tables", "--json",
            ])
        self.assertEqual(code, 0, output.getvalue())
        result = json.loads(output.getvalue())
        self.assertEqual(result["delivery"]["source_reconciliation"]["data_points_matched"], 2)
        receipt_path = self.draft.with_name("delivery_receipt.json")
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual(receipt["source_report_sha256"], hashlib.sha256(self.report.read_bytes()).hexdigest())
        verified = self.draft.read_bytes()
        receipt_path.write_text(json.dumps(dict(receipt, source_report_sha256="stale")), encoding="utf-8")
        self.assertIn("stale source report", self._export("--publish-draft", expected=1))
        receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
        self._export("--publish-draft")
        published, = (project / "exports").glob("*.pptx")
        self.assertEqual(published.read_bytes(), verified)
        final_report = project / "validation" / f"{published.stem}.report.json"
        audit = pptx_delivery_check.audit_pptx_delivery(published, source_report=final_report)
        self.assertEqual(audit["source_reconciliation"], result["delivery"]["source_reconciliation"])
