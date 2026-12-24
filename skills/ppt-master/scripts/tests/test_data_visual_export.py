#!/usr/bin/env python3
"""
PPT Master - Measured Data Visual Export Tests

Exercise editable SVG shapes and native workbook projections in real packages.

Usage:
    python3 -m unittest tests.test_data_visual_export

Examples:
    python3 -m unittest tests.test_data_visual_export.DataVisualExportTests

Dependencies:
    Standard library and local PPT Master scripts.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pptx_delivery_check import audit_pptx_delivery  # noqa: E402
from pptx_ooxml.ooxml import (  # noqa: E402
    CHART_REL_TYPE,
    NS,
    PACKAGE_REL_TYPE,
    REL_NS,
    _normalize_part,
    _parse_slide_refs,
    _rels_name_for_part,
)
from svg_slide import Slide  # noqa: E402
from svg_to_pptx.drawingml.utils import px_to_emu  # noqa: E402
from svg_to_pptx.native_objects import validate_native_object_marker_with_warnings  # noqa: E402
from svg_to_pptx.native_objects.marker_common import CHARTEX_REL_TYPE  # noqa: E402
from svg_to_pptx.pptx_package.cli import main as export_main  # noqa: E402
from tests.test_svg_slide import _run_cli  # noqa: E402
from visualization_layout import render  # noqa: E402

FRAME = {"x": 75, "y": 95, "width": 940, "height": 440}


def _cases() -> dict:
    def chart(values, other=None, **options):
        series = [{"name": "Orders", "values": values}]
        if other is not None:
            series.append({"name": "Returns", "values": other})
        return {"categories": ["Q1", "Q2", "Q3", "Q4"], "series": series, **options}

    orders, returns = [10, 24, 32, 15], [3, 5, 4, 6]
    return {
        "column_chart": chart([6, -4, 0, 12]),
        "horizontal_bar_chart": chart(orders, value_title="Order volume", unit="万", font_size=16),
        "grouped_bar_chart": chart(orders, returns),
        "stacked_bar_chart": chart(orders, returns, show_totals=True),
        "line_chart": chart([12, None, 24, 32]),
        "area_chart": chart(orders),
        "stacked_area_chart": chart(orders, returns),
        "dual_axis_line_chart": chart(
            [1200, 2300, 2800, 1850], [5, 7, 4, 8], primary_type="column",
            value_title="Sales", secondary_title="Return rate", secondary_unit="%",
        ),
        "pie_chart": chart(orders),
        "donut_chart": chart(orders, center="81", center_title="Orders"),
        "scatter_chart": {
            "series": [{"name": "Stores", "x": [2, 13, 21, 18], "y": [6, 20, 13, 9]}],
            "reference_x": 12, "reference_y": 15,
        },
        "record_table": {"headers": ["Region", "Orders"], "rows": [["华北", 91], ["West", 76]]},
        "comparison_matrix": {
            "headers": ["Feature", "Basic", "Pro"], "rows": [["Sync", "Daily", "Live"]],
            "highlight_column": 2,
        },
        "hierarchical_table": {
            "headers": ["Region", "Orders", ""], "header_rows": 2,
            "rows": [["", "Q1", "Q2"], ["APAC", 1200, 2300], ["East", 980, 1900]],
            "merges": [{"row": 0, "col": 0, "row_span": 2}, {"row": 0, "col": 1, "col_span": 2}],
            "indents": [0, 1],
        },
    }


def _advanced_cases() -> dict:
    def categories(names, values, **options):
        return dict(categories=names, series=[dict(name="Orders", values=values)], **options)

    return {
        "waterfall_chart": categories(["Opening", "Gains", "Costs", "Closing"], [42, 12, -6, 48],
                                      subtotals=[0, 3], unit="k"),
        "funnel_chart": categories(["Visits", "Trials", "Orders"], [120, 60, 15]),
        "radar_chart": dict(categories=["Speed", "Capacity", "Quality", "Range"], style="markers",
                            series=[dict(name="A", values=[4, 9, 8, 5]), dict(name="B", values=[8, 4, 5, 7])]),
        "treemap_chart": categories(["East", "West", "South", "North"], [15, 32, 21, 13],
                                    groups=["Retail", "Retail", "Wholesale", "Wholesale"], unit="k"),
        "bubble_chart": dict(series=[dict(name="Stores", x=[2, 8, 13], y=[6, 17, 9], size=[15, 60, 32],
                                          labels=["East", "South", "West"])],
                             reference_x=7, reference_y=11, x_title="Cost", value_title="Revenue"),
        "pareto_chart": categories(["Quality", "Price", "Delay"], [20, 30, 50], show_80=True),
        "bullet_chart": dict(items=[dict(label="East", actual=55, target=60, ranges=[30, 50, 75]),
                                    dict(label="West", actual=72, target=65, ranges=[30, 50, 75])]),
        "dumbbell_chart": dict(categories=["East", "North", "West"],
                               series=[dict(name="Before", values=[4, 7, 5]), dict(name="After", values=[8, 2, 6])]),
        "heatmap_chart": dict(rows=["East", "West"], columns=["Q1", "Q2", "Q3"], values=[[1, 6, 4], [4, 9, 5]]),
        "gantt_chart": dict(tasks=[dict(name="Build", start=0, end=4, progress=0.65),
                                   dict(name="Test", start=3, end=6),
                                   dict(name="Ship", start=6, end=6, milestone=True)],
                            today=3),
        "sankey_chart": dict(links=[dict(source="Web", target="Orders", value=70),
                                    dict(source="Store", target="Orders", value=30),
                                    dict(source="Orders", target="Direct", value=65),
                                    dict(source="Orders", target="Partner", value=35)]),
    }


class DataVisualExportTests(unittest.TestCase):
    def _target(self, deck, part, node, rel_type):
        rid = node.attrib[f"{{{NS['r']}}}id"]
        rels = ET.fromstring(deck.read(_rels_name_for_part(part)))
        rel, = rels.findall(f"{{{REL_NS}}}Relationship[@Id='{rid}']")
        self.assertEqual(rel.get("Type"), rel_type)
        self.assertEqual(rel.get("TargetMode", "Internal"), "Internal")
        return _normalize_part(rel.attrib["Target"], part)

    def _check_dual_axis(self, chart):
        axes = {ax.find("c:axPos", NS).get("val"): ax for ax in chart.findall(".//c:valAx", NS)}
        self.assertEqual(set(axes), {"l", "r"})
        self.assertNotEqual(axes["l"].find("c:axId", NS).get("val"), axes["r"].find("c:axId", NS).get("val"))
        for side, plot, title in (("l", "barChart", "Sales"), ("r", "lineChart", "Return rate")):
            ids = {node.get("val") for node in chart.findall(f".//c:{plot}/c:axId", NS)}
            self.assertIn(axes[side].find("c:axId", NS).get("val"), ids)
            self.assertEqual(axes[side].findtext("c:title//a:t", namespaces=NS), title)
        left, right = (float(axes[side].find("c:scaling/c:max", NS).get("val")) for side in ("l", "r"))
        self.assertGreaterEqual(left, 2800)
        self.assertTrue(8 <= right < 100)
        self.assertIn("%", axes["r"].find("c:numFmt", NS).get("formatCode"))

    def test_hidden_round_legends_expand_verify_and_export_centered(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "share_ppt169_20261223"
            (project / "images").mkdir(parents=True)
            for i, kind in enumerate(("pie_chart", "donut_chart"), 1):
                slide = Slide(project_path=project)
                slide.chart("share", dict(type=kind, frame=FRAME, show_legend=False, **_cases()[kind]))
                slide.save(project / "svg_output" / f"{i:02}.svg")
            receipt = json.loads(_run_cli("data_visual_svg.py", "expand", project))
            self.assertEqual(receipt["expanded"], 2)
            report = json.loads(_run_cli("data_visual_svg.py", "verify", project, "--json"))
            self.assertEqual((report["checked"], report["failed"]), (2, 0))
            quality = json.loads(_run_cli("svg_quality_checker.py", project, "--quick-generate",
                                          "--canonical-authoring", "--stage", "final", "--receipt", "json"))
            self.assertEqual((quality["blocking_count"], quality["warning_count"]), (0, 0), quality)
            _run_cli("svg_to_pptx.py", project, "--quick-generate", "--draft", "--native-charts-and-tables")
            with ZipFile(project / "validation" / "preview" / "draft.pptx") as deck:
                refs = _parse_slide_refs(deck)
                self.assertEqual(len(refs), 2)
                for i, ref in enumerate(refs, 1):
                    center = [] if i == 1 else ["81", "Orders"]
                    svg = ET.parse(project / "svg_output" / f"{i:02}.svg")
                    self.assertIsNone(svg.find(".//*[@id='share-legend']"))
                    self.assertEqual([n.text for n in svg.findall(".//{*}text")], center)
                    slide = ET.fromstring(deck.read(ref.part_name))
                    self.assertEqual([n.text for n in slide.findall(".//a:t", NS)], center)
                    node, = slide.findall(".//c:chart", NS)
                    chart = ET.fromstring(deck.read(self._target(deck, ref.part_name, node, CHART_REL_TYPE)))
                    self.assertIsNone(chart.find(".//c:legend", NS))
                    layout = chart.find(".//c:plotArea/c:layout/c:manualLayout", NS)
                    x, y, w, h = (float(layout.find(f"c:{key}", NS).get("val")) for key in "xywh")
                    self.assertAlmostEqual(x + w / 2, .5)
                    self.assertEqual((y, h), (0, 1))
                    self.assertAlmostEqual(w * FRAME["width"], FRAME["height"])

    def test_advanced_slides_expand_check_and_export(self):
        cases = _advanced_cases()
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "advanced_ppt169_20261222"
            (project / "images").mkdir(parents=True)
            for i, (kind, fields) in enumerate(cases.items(), 1):
                slide = Slide(project_path=project)
                slide.chart("results", dict(type=kind, frame=FRAME, **fields))
                slide.save(project / "svg_output" / f"{i:02}.svg")
            receipt = json.loads(_run_cli("data_visual_svg.py", "expand", project))
            self.assertEqual(receipt, dict(expanded=11, changed=11, checked=11))
            verification = json.loads(_run_cli("data_visual_svg.py", "verify", project, "--json"))
            self.assertEqual((verification["checked"], verification["failed"]), (6, 0))
            quality = json.loads(_run_cli("svg_quality_checker.py", project, "--quick-generate",
                                          "--canonical-authoring", "--stage", "final", "--receipt", "json"))
            self.assertEqual((quality["files_checked"], quality["blocking_count"], quality["warning_count"]),
                             (11, 0, 0), quality)
            log = _run_cli("svg_to_pptx.py", project, "--quick-generate", "--draft", "--native-charts-and-tables")
            self.assertIn("warning_categories=0", log)
            draft = project / "validation" / "preview" / "draft.pptx"
            report = audit_pptx_delivery(draft)
            self.assertEqual((report["errors"], report["advisories"]), ([], []))
            with ZipFile(draft) as deck:
                self._check_advanced_package(deck, cases)

    def _check_advanced_package(self, deck, cases):
        layouts = {"waterfall_chart": ["waterfall"], "funnel_chart": ["funnel"],
                   "treemap_chart": ["treemap"], "pareto_chart": ["clusteredColumn", "paretoLine"]}
        classic = {"bubble_chart": "bubbleChart", "radar_chart": "radarChart"}
        books = set()
        refs = _parse_slide_refs(deck)
        self.assertEqual(len(refs), 11)
        for ref, (kind, spec) in zip(refs, cases.items()):
            with self.subTest(kind=kind):
                slide = ET.fromstring(deck.read(ref.part_name))
                self.assertIsNone(slide.find(".//p:pic", NS))
                charts = slide.findall(".//{*}chart")
                if kind not in layouts and kind not in classic:
                    self.assertFalse(charts)
                    self.assertTrue(slide.findall(".//p:sp//a:t", NS))
                    shapes = [s for s in slide.findall(".//p:sp", NS) if s.find(".//a:t", NS) is None]
                    self.assertGreater(len(shapes), 3)
                    if kind in ("sankey_chart", "gantt_chart"):
                        self.assertIsNotNone(slide.find(".//a:custGeom", NS))
                    with self.assertRaisesRegex(ValueError, "editable DrawingML vector SVG only"):
                        Slide().chart("results", dict(type=kind, frame=FRAME, native=True, **spec))
                    continue
                node, = charts
                relation = CHARTEX_REL_TYPE if kind in layouts else CHART_REL_TYPE
                part = self._target(deck, ref.part_name, node, relation)
                chart = ET.fromstring(deck.read(part))
                if kind in layouts:
                    self.assertRegex(part, r"^ppt/charts/chartEx\d+\.xml$")
                    self.assertEqual([s.get("layoutId") for s in chart.findall(".//{*}series")], layouts[kind])
                    if kind == "waterfall_chart":
                        self.assertEqual([s.get("val") for s in chart.findall(".//{*}subtotals/{*}idx")], ["0", "3"])
                    if kind == "pareto_chart":
                        self.assertIn("80%", [s.text for s in slide.findall(".//a:t", NS)])
                else:
                    self.assertRegex(part, r"^ppt/charts/chart\d+\.xml$")
                    self.assertIsNotNone(chart.find(f".//c:{classic[kind]}", NS))
                external = chart.find(".//{*}externalData")
                book = self._target(deck, part, external, PACKAGE_REL_TYPE)
                books.add(book)
                with ZipFile(io.BytesIO(deck.read(book))) as workbook:
                    self.assertIsNone(workbook.testzip())
                    cells = ET.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
                    col = "C" if kind in ("bubble_chart", "treemap_chart") else "B"
                    row = spec["series"][0]
                    values = row["size"] if kind == "bubble_chart" else row["values"]
                    if kind == "pareto_chart":
                        values = sorted(values, reverse=True)
                    for i, value in enumerate(values, 2):
                        self.assertEqual(float(cells.findtext(f".//{{*}}c[@r='{col}{i}']/{{*}}v")), value)
        self.assertEqual(len(books), 6)
        self.assertEqual(books, {name for name in deck.namelist() if name.endswith(".xlsx")})

    def _check_horizontal_axis(self, chart, spec):
        axis, = chart.findall(".//c:valAx", NS)
        self.assertEqual(axis.find("c:axPos", NS).get("val"), "b")
        self.assertEqual(axis.findtext("c:title//a:t", namespaces=NS), spec["value_title"])
        layout, = chart.findall(".//c:plotArea/c:layout/c:manualLayout", NS)
        self.assertEqual(layout.find("c:layoutTarget", NS).get("val"), "inner")
        x, y, w, h = (float(layout.find(f"c:{key}", NS).get("val")) for key in "xywh")
        self.assertTrue(0 <= x < x + w <= 1)
        self.assertTrue(0 <= y < y + h <= 1)
        bottom = (1 - y - h) * FRAME["height"]
        self.assertAlmostEqual(bottom, 4.05 * spec["font_size"], delta=0.01)

    def _check_chart(self, deck, part, node, kind, spec):
        series = spec["series"]
        path = self._target(deck, part, node, CHART_REL_TYPE)
        chart = ET.fromstring(deck.read(path))
        if kind == "dual_axis_line_chart":
            self._check_dual_axis(chart)
        elif kind in {"column_chart", "horizontal_bar_chart", "grouped_bar_chart", "stacked_bar_chart"}:
            bars = chart.find(".//c:barChart", NS)
            direction = "bar" if kind == "horizontal_bar_chart" else "col"
            grouping = "stacked" if kind == "stacked_bar_chart" else "clustered"
            self.assertEqual(bars.find("c:barDir", NS).get("val"), direction)
            self.assertEqual(bars.find("c:grouping", NS).get("val"), grouping)
            if kind == "horizontal_bar_chart":
                self._check_horizontal_axis(chart, spec)
        elif kind in {"area_chart", "stacked_area_chart"}:
            grouping = "stacked" if kind == "stacked_area_chart" else "standard"
            self.assertEqual(chart.find(".//c:areaChart/c:grouping", NS).get("val"), grouping)
            self.assertIsNotNone(chart.find(".//c:lineChart", NS))
        else:
            tags = {"line_chart": "lineChart", "scatter_chart": "scatterChart",
                    "pie_chart": "pieChart", "donut_chart": "doughnutChart"}
            self.assertIsNotNone(chart.find(f".//c:{tags[kind]}", NS))
            if kind == "scatter_chart":
                marker = chart.find(".//c:scatterChart/c:ser/c:marker/c:spPr/a:solidFill/a:srgbClr", NS)
                self.assertEqual(marker.get("val"), "006F75")
        external, = chart.findall("c:externalData", NS)
        book = self._target(deck, path, external, PACKAGE_REL_TYPE)
        with ZipFile(io.BytesIO(deck.read(book))) as workbook:
            self.assertIsNone(workbook.testzip())
            root = ET.fromstring(workbook.read("xl/workbook.xml"))
            self.assertIsNotNone(root.find(".//{*}sheet"))
            cells = ET.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
            if kind in {"area_chart", "stacked_area_chart"}:
                self.assertEqual(len(cells.findall(".//{*}row[@r='2']/{*}c")), len(series) + 1)
            # XY charts start at column A. Category charts reserve A for the category.
            if kind == "scatter_chart":
                columns = {"A": series[0]["x"], "B": series[0]["y"]}
            else:
                columns = {col: item["values"] for col, item in zip("BC", series)}
            for col, values in columns.items():
                for row, expected in enumerate(values, start=2):
                    value = cells.findtext(f".//{{*}}c[@r='{col}{row}']/{{*}}v")
                    self.assertEqual(float(value) if value is not None else None, expected)
        return book

    def _check_hierarchy(self, table):
        rows = [row.findall("a:tc", NS) for row in table.findall("a:tr", NS)]
        self.assertEqual(rows[0][0].get("rowSpan"), "2")
        self.assertEqual(rows[1][0].get("vMerge"), "1")
        self.assertEqual(rows[0][1].get("gridSpan"), "2")
        self.assertEqual(rows[0][2].get("hMerge"), "1")
        parent, child = (int(row[0].find("a:tcPr", NS).get("marL")) for row in rows[2:])
        self.assertGreater(child, parent)

    def _check_export(self, project, cases, native):
        output = project / ("native.pptx" if native else "shapes.pptx")
        args = [str(project), "--source", "input", "--quiet", "--primary-language", "en-US", "-o", str(output)]
        if native:
            args.append("--native-charts-and-tables")
        errors = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(errors):
            status = export_main(args)
        self.assertEqual(status, 0, errors.getvalue())
        if native:
            report = audit_pptx_delivery(output)
            self.assertEqual(report["errors"], [])
            self.assertEqual(report["advisories"], [])
        books = set()
        with ZipFile(output) as deck:
            refs = _parse_slide_refs(deck)
            self.assertEqual(len(refs), 14)
            for ref, (kind, spec) in zip(refs, cases.items()):
                with self.subTest(native=native, kind=kind):
                    slide = ET.fromstring(deck.read(ref.part_name))
                    self.assertIsNone(slide.find(".//p:pic", NS))
                    self.assertIsNone(slide.find(".//{*}foreignObject"))
                    charts = slide.findall(".//c:chart", NS)
                    tables = slide.findall(".//a:tbl", NS)
                    self.assertEqual(len(charts), int(native and "series" in spec))
                    self.assertEqual(len(tables), int(native and "rows" in spec))
                    if not native:
                        self.assertTrue(slide.findall(".//p:sp//a:t", NS))
                    elif charts:
                        books.add(self._check_chart(deck, ref.part_name, charts[0], kind, spec))
                    else:
                        cells = tables[0].findall("a:tr/a:tc", NS)
                        actual = ["".join(t.text or "" for t in cell.findall(".//a:t", NS)) for cell in cells]
                        expected = [str(value) for row in [spec["headers"], *spec["rows"]] for value in row]
                        self.assertEqual(actual, expected)
                        if kind == "hierarchical_table":
                            self._check_hierarchy(tables[0])
            self.assertEqual(len(books), 11 if native else 0)
            self.assertEqual(books, {name for name in deck.namelist() if name.endswith(".xlsx")})

    def test_stack_totals_and_equal_segments_keep_distinct_positions(self) -> None:
        cross = [(2, 3), (5, 4)]
        cases = [
            (orientation, labels, rows)
            for orientation in ("vertical", "horizontal")
            for labels, rows in ((False, cross), (True, cross), (True, [(5, 0)]), (True, [(5, 0), (2, 3)]))
        ]
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            source = project / "input"
            source.mkdir()
            groups = []
            for page, (orientation, labels, rows) in enumerate(cases, 1):
                series = [dict(name=name, values=list(values))
                          for name, values in zip(("X", "Y"), zip(*rows))]
                svg = render(dict(key="stack", type="stacked_bar_chart", orientation=orientation,
                                  frame=FRAME, segment_labels=labels, show_totals=True,
                                  categories=["A", "B"][:len(rows)], series=series))
                group = ET.fromstring(svg)
                self.assertEqual(validate_native_object_marker_with_warnings(group), [])
                groups.append(group)
                (source / f"{page:02}_stack.svg").write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{svg}</svg>', encoding="utf-8")
            output = project / "stack.pptx"
            _run_cli("svg_to_pptx.py", project, "--source", "input", "--quiet", "--primary-language", "en-US",
                     "--native-charts-and-tables", "-o", output)
            with ZipFile(output) as deck:
                refs = _parse_slide_refs(deck)
                self.assertEqual(len(refs), len(cases))
                for ref, group, (orientation, labels, rows) in zip(refs, groups, cases):
                    with self.subTest(orientation=orientation, labels=labels, rows=rows):
                        slide = ET.fromstring(deck.read(ref.part_name))
                        node, = slide.findall(".//c:chart", NS)
                        chart = ET.fromstring(deck.read(self._target(deck, ref.part_name, node, CHART_REL_TYPE)))
                        self._check_stack_labels(group, slide, chart, orientation, labels, rows)

    def _check_stack_labels(self, group, slide, chart, orientation, labels, rows):
        bars = group.find(".//*[@id='stack-bars']")
        outside = bars.findall("text")
        rects = bars.findall("rect")
        totals = [str(sum(row)) for row in rows]
        segments = [str(value) for row in rows for value in row if value]
        self.assertEqual(len(rects), len(segments))
        for value, rect in zip(segments, rects):
            x, y, w, h = (float(rect.get(k)) for k in ("x", "y", "width", "height"))
            inside = [t for t in outside if x < float(t.get("x")) < x + w and y < float(t.get("y")) < y + h]
            self.assertEqual([t.text for t in inside], [value] if labels else [])
            if inside:
                outside.remove(inside[0])
        self.assertEqual([t.text for t in outside], totals)
        self.assertEqual([n["text"] for n in json.loads(group.findtext("metadata"))["notes"]], totals)

        series = chart.findall(".//c:barChart/c:ser", NS)
        self.assertEqual(len(series), 2)
        for item, values in zip(series, zip(*rows)):
            cached = item.findall("c:val/c:numRef/c:numCache/c:pt/c:v", NS)
            self.assertEqual(tuple(float(v.text) for v in cached), values)
            points = item.findall("c:dLbls/c:dLbl[c:showVal]", NS)
            self.assertEqual([p.find("c:idx", NS).get("val") for p in points],
                             [str(i) for i, v in enumerate(values) if labels and v])
            for point in points:
                self.assertEqual(point.find("c:showVal", NS).get("val"), "1")
                self.assertEqual(point.find("c:dLblPos", NS).get("val"), "ctr")

        notes = slide.findall(".//p:sp", NS)
        self.assertEqual([n.findtext(".//a:t", namespaces=NS) for n in notes], totals)
        for label, note in zip(outside, notes):
            off = note.find("p:spPr/a:xfrm/a:off", NS)
            ext = note.find("p:spPr/a:xfrm/a:ext", NS)
            align = note.find("p:txBody/a:p/a:pPr", NS).get("algn")
            self.assertEqual(align, "ctr" if orientation == "vertical" else "l")
            x = int(off.get("x")) + (int(ext.get("cx")) / 2 if orientation == "vertical" else 0)
            self.assertAlmostEqual(x, px_to_emu(float(label.get("x"))), delta=1)
            bottom = float(label.get("y")) + float(group.get("font-size")) * 0.25
            self.assertAlmostEqual(int(off.get("y")) + int(ext.get("cy")), px_to_emu(bottom), delta=1)

    def test_native_segment_labels_follow_visible_svg_points(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            source = project / "input"
            source.mkdir()
            for page, orientation in enumerate(("vertical", "horizontal"), 1):
                svg = render(dict(key="stack", type="stacked_bar_chart", orientation=orientation,
                                  frame=FRAME, unit="%", segment_labels=True, show_totals=True,
                                  categories=["Q1", "Q2"], series=[dict(name="A", values=[0.1, 20]),
                                                                 dict(name="B", values=[5, 8])]))
                (source / f"{page:02}_stack.svg").write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{svg}</svg>', encoding="utf-8")
            output = project / "stack.pptx"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
                status = export_main([str(project), "--source", "input", "--quiet", "--primary-language", "en-US",
                                      "--native-charts-and-tables", "-o", str(output)])
            self.assertEqual(status, 0, errors.getvalue())
            self.assertEqual(audit_pptx_delivery(output)["errors"], [])
            with ZipFile(output) as deck:
                charts = [name for name in deck.namelist() if name.startswith("ppt/charts/chart")
                          and name.endswith(".xml")]
                self.assertEqual(len(charts), 2)
                for part in charts:
                    chart = ET.fromstring(deck.read(part))
                    dark, light = chart.findall(".//c:ser/c:dLbls", NS)
                    self.assertIsNotNone(dark.find("c:dLbl/c:delete[@val='1']", NS))
                    for labels, expected, color in [(dark, ["1"], "FFFFFF"), (light, ["0", "1"], "080D12")]:
                        visible = labels.findall("c:dLbl[c:showVal]", NS)
                        self.assertEqual([p.find("c:idx", NS).get("val") for p in visible], expected)
                        for point in visible:
                            self.assertEqual(point.find("c:showVal", NS).get("val"), "1")
                            self.assertEqual(point.find("c:dLblPos", NS).get("val"), "ctr")
                            self.assertEqual(point.find("c:numFmt", NS).get("formatCode"), '0.0"%"')
                            self.assertEqual(point.find(".//a:srgbClr", NS).get("val"), color)

    def test_replacement_is_opt_in_and_preserves_the_source_data(self) -> None:
        cases = _cases()
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            source = project / "input"
            source.mkdir()
            for page, (kind, fields) in enumerate(cases.items(), start=1):
                fragment = render({
                    "key": kind.replace("_", "-"), "type": kind,
                    "frame": FRAME, **deepcopy(fields),
                })
                self.assertNotIn("foreignObject", fragment)
                (source / f"{page:02}_{kind}.svg").write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{fragment}</svg>',
                    encoding="utf-8",
                )
            self._check_export(project, cases, native=True)
            self._check_export(project, cases, native=False)
