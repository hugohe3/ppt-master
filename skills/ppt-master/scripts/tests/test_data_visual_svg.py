#!/usr/bin/env python3
"""Exercise the data visual CLI, fallback geometry and in-place publication."""

from __future__ import annotations

import io
import json
import math
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from data_visual_svg import main
from pptx_shapes.semantic_hash import svg_native_fallback_fingerprint
from pptx_ooxml.ooxml import NS
from svg_position_calculator import ChartArea, CoordinateSystem, LineChartCalculator, parse_xy_data_string
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes
from svg_to_pptx.drawingml.utils import px_to_emu
from svg_to_pptx.native_objects import validate_native_object_marker_with_warnings
from visualization_layout import render
from visualization_layout.spec import CHARTS, TABLES

FRAME = dict(x=40, y=110, width=680, height=360)
PAPER = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
DIGEST = "data-pptx-fallback-sha256"


def _spec(kind="column_chart"):
    v = dict(key="net-sales", type=kind, frame=FRAME)
    if kind in TABLES:
        return dict(v, headers=["Region", "Net"], rows=[["华东", 20], ["North", -10]])
    if kind == "scatter_chart":
        return dict(v, series=[dict(name="A", x=[-5, 12], y=[5, 20], labels=["East", "West"]),
                               dict(name="B", x=[1, 8], y=[30, 10])], reference_x=4, reference_y=15)
    values = [12, -3, 7, 20] if kind in ("column_chart", "horizontal_bar_chart") else [1, 2, 3, 4]
    series = [dict(name="R&D", values=values)]
    if kind in ("grouped_bar_chart", "stacked_bar_chart", "stacked_area_chart", "dual_axis_line_chart"):
        series.append(dict(name="Services", values=[100, 160, 320, 400]))
    return dict(v, categories=["A", "B", "C", "D"], series=series)


def _cli(*args, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err), patch("sys.stdin", io.StringIO(stdin)):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


def _stub(spec):
    fields = dict(spec)
    key = fields.pop("key")
    text = escape(json.dumps(fields, ensure_ascii=False))
    return (f'<g id="{key}" data-pptx-visual-spec="1">'
            f'<metadata type="application/json">{text}</metadata></g>')


def _payload(group):
    return json.loads(group.findtext("metadata"))


def _native(fragment):
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "01.svg"
        page.write_text(PAPER + fragment + "</svg>", encoding="utf-8")
        slide, _, _, _, parts, _ = convert_svg_to_slide_shapes(page, resource_root=Path(tmp), native_objects=True)
    chart, = (ET.fromstring(data) for name, data in parts.items() if name.startswith("ppt/charts/chart"))
    return ET.fromstring(slide), chart


class DataVisualTests(unittest.TestCase):
    def test_small_axis_has_uniform_native_and_svg_ticks(self):
        spec = dict(key="test", type="column_chart", frame=dict(x=40, y=30, width=1050, height=560),
                    categories=["A", "B"], series=[dict(name="Data", values=[0, 1e-9])])
        fragment = render(spec)
        group = ET.fromstring(fragment)
        _, chart = _native(fragment)
        axis = chart.find(".//c:valAx", NS)
        lo, hi, step = [Decimal(axis.find(tag, NS).get("val"))
                        for tag in ("c:scaling/c:min", "c:scaling/c:max", "c:majorUnit")]
        self.assertEqual((lo, hi, step), (0, Decimal("1.25e-9"), Decimal("2.5e-10")))
        self.assertEqual(axis.find("c:numFmt", NS).get("formatCode"), "0.00000000000")
        ticks = group.findall(".//*[@id='test-value-axis']/text")
        self.assertEqual([Decimal(t.text) for t in ticks], [lo + i * step for i in range(6)])
        lines = sorted(float(t.get("y1")) for t in group.findall(".//line"))
        self.assertEqual(len(lines), 6)
        for a, b in zip(lines, lines[1:]):
            self.assertAlmostEqual(b - a, _payload(group)["plot_area"]["height"] / 5, delta=0.02)

    def test_nonzero_line_endpoint_keeps_its_precision(self):
        spec = dict(_spec("line_chart"), categories=["A", "B"], series=[dict(name="Data", values=[1, 2e-11])])
        fragment = render(spec)
        text = ET.fromstring(fragment).find(".//*[@id='net-sales-lines']/text").text
        self.assertEqual(Decimal(text), Decimal("2e-11"))
        _, chart = _native(fragment)
        self.assertEqual(chart.find(".//c:dLbl/c:numFmt", NS).get("formatCode"), "0.00000000000")

    def test_extreme_scale_returns_a_json_error(self):
        for values in ([0, 1e-310], [1, 1e-100], [-1e308, 1e308], [1e15 + 1.2, 1e15 + 2]):
            with self.subTest(values=values):
                spec = dict(_spec("line_chart"), categories=["A", "B"], series=[dict(name="Data", values=values)])
                code, out, error = _cli("render", "--input", "-", "--check-only", stdin=json.dumps(spec))
                self.assertEqual((code, out), (2, ""))
                self.assertIn("rescale", json.loads(error)["error"].lower())

    def test_mixed_precision_and_sums_do_not_expose_binary_rounding(self):
        spec = dict(_spec("line_chart"), categories=["A", "B"], labels="all",
                    frame=dict(FRAME, width=1050), series=[dict(name="Data", values=[1.2, 2e-20])])
        group = ET.fromstring(render(spec))
        labels = group.findall(".//*[@id='net-sales-lines']/text")
        self.assertEqual([Decimal(t.text) for t in labels], [Decimal("1.2"), Decimal("2e-20")])
        spec = dict(_spec("stacked_bar_chart"), categories=["A", "B"], show_totals=True,
                    series=[dict(name="X", values=[0.1, 0.2]), dict(name="Y", values=[0.2, 0.1])])
        sums = _payload(ET.fromstring(render(spec)))["notes"]
        self.assertEqual([n["text"] for n in sums], ["Σ 0.3", "Σ 0.3"])

    def test_scatter_companions_match_point_anchors_even_when_ticks_repeat(self):
        for labels in (["0", "abc"], ["0", "0"], ["2", "2"]):
            with self.subTest(labels=labels):
                fragment = render(dict(key="test", type="scatter_chart", frame=dict(x=40, y=30, width=1050, height=560),
                                       series=[dict(name="Data", x=[1, 8], y=[2, 9], labels=labels)]))
                points = ET.fromstring(fragment).findall(".//*[@id='test-points']/text")
                slide, _ = _native(fragment)
                notes = slide.findall(".//p:sp", NS)
                self.assertEqual([n.findtext(".//a:t", namespaces=NS) for n in notes], labels)
                self.assertEqual(len(points), len(notes))
                for point, note in zip(points, notes):
                    off = note.find("p:spPr/a:xfrm/a:off", NS)
                    ext = note.find("p:spPr/a:xfrm/a:ext", NS)
                    self.assertEqual(int(off.get("x")), px_to_emu(float(point.get("x"))))
                    self.assertAlmostEqual(int(off.get("y")) + int(ext.get("cy")),
                                           px_to_emu(float(point.get("y")) + 16 * 0.25), delta=1)

    def test_closed_schemas_and_both_projection_modes(self):
        for family, kinds in (("chart", CHARTS), ("table", TABLES)):
            family_schema = json.loads(_cli("describe", family)[1])
            self.assertEqual(len(family_schema["oneOf"]), len(kinds))
            for kind in kinds:
                with self.subTest(kind=kind):
                    schema = json.loads(_cli("describe", kind)[1])
                    self.assertEqual(schema["properties"]["type"]["const"], kind)
                    self.assertFalse(schema["additionalProperties"])
                    spec = _spec(kind)
                    fragment = render(spec)
                    group = ET.fromstring(fragment)
                    self.assertEqual(group.get("data-pptx-replace-with"), family)
                    self.assertEqual(group.get(DIGEST), svg_native_fallback_fingerprint(group))
                    self.assertEqual(_payload(group)["name"], spec["key"])
                    self.assertEqual(validate_native_object_marker_with_warnings(group), [])
                    for key, value in (("text-anchor", "start"), ("font-weight", "normal"),
                                       ("font-style", "normal"), ("letter-spacing", "0"),
                                       ("stroke", "none"), ("stroke-width", "1")):
                        self.assertEqual(group.get(key), value)
                    self.assertNotIn("foreignObject", fragment)
                    if family == "chart":
                        self.assertEqual(fragment.count("chart-plot-area: object=net-sales x="), 1)
                    else:
                        self.assertEqual(_payload(group)["schema"], "ppt-master.semantic-table.v2")
                    shapes = ET.fromstring(render(dict(spec, native=False)))
                    self.assertIsNone(shapes.find("metadata"))
                    self.assertIsNone(shapes.get("data-pptx-replace-with"))
                    self.assertIsNone(shapes.get(DIGEST))
                    self.assertEqual(svg_native_fallback_fingerprint(shapes), group.get(DIGEST))

    def test_signed_bars_keep_the_zero_baseline_and_category_order(self):
        for kind in ("column_chart", "horizontal_bar_chart"):
            with self.subTest(kind=kind):
                group = ET.fromstring(render(_spec(kind)))
                data = _payload(group)
                axis, area = data["axes"]["value"], data["plot_area"]
                ratio = -axis["minimum"] / (axis["maximum"] - axis["minimum"])
                a, b = group.findall(".//rect")[:2]
                if kind == "column_chart":
                    zero = area["y"] + area["height"] * (1 - ratio)
                    self.assertAlmostEqual(float(a.get("y")) + float(a.get("height")), zero, delta=0.02)
                    self.assertAlmostEqual(float(b.get("y")), zero, delta=0.02)
                else:
                    zero = area["x"] + area["width"] * ratio
                    self.assertAlmostEqual(float(a.get("x")), zero, delta=0.02)
                    self.assertAlmostEqual(float(b.get("x")) + float(b.get("width")), zero, delta=0.02)
                    self.assertLess(float(a.get("y")), float(b.get("y")))

    def test_horizontal_group_and_signed_stacks(self):
        for kind in ("grouped_bar_chart", "stacked_bar_chart"):
            spec = dict(_spec(kind), orientation="horizontal")
            spec["series"][1]["values"] = [3, -1, 4, 6]
            if kind == "stacked_bar_chart":
                spec["show_totals"] = True
            group = ET.fromstring(render(spec))
            a, b = group.findall(".//*[@id='net-sales-bars']/rect")[:2]
            self.assertEqual(_payload(group)["type"], "bar")
            if kind == "stacked_bar_chart":
                self.assertAlmostEqual(float(a.get("x")) + float(a.get("width")), float(b.get("x")), delta=0.02)
                self.assertIn("Σ 4", [note["text"] for note in _payload(group)["notes"]])
            else:
                self.assertNotEqual(a.get("y"), b.get("y"))

    def test_secondary_line_uses_its_own_scale_and_ids(self):
        for primary in ("column", "line"):
            spec = dict(_spec("dual_axis_line_chart"), primary_type=primary, value_title="Orders",
                        secondary_title="Price", secondary_unit="元")
            group = ET.fromstring(render(spec))
            ids = [e.get("id") for e in group.iter() if e.get("id")]
            self.assertEqual(len(ids), len(set(ids)))
            data = _payload(group)
            self.assertEqual([p["axis"] for p in data["plots"]], ["primary", "secondary"])
            axes = data["axes"]
            other = axes["secondary_value"]
            self.assertLess(axes["value"]["maximum"], other["maximum"])
            self.assertEqual(other["position"], "right")
            self.assertEqual(data["axis_titles"]["secondary_value"], "Price")
            area = data["plot_area"]
            ratio = (400 - other["minimum"]) / (other["maximum"] - other["minimum"])
            self.assertAlmostEqual(float(group.findall(".//circle")[-1].get("cy")),
                                   area["y"] + (1 - ratio) * area["height"], delta=0.02)

    def test_grouped_labels_must_clear_taller_neighboring_bars(self):
        spec = dict(_spec("grouped_bar_chart"), labels="all", categories=list("ABCDEF"),
                    frame=dict(FRAME, width=460, height=300),
                    series=[dict(name="East", values=list(range(12000, 18000, 1000))),
                            dict(name="West", values=list(range(22000, 28000, 1000)))])
        code, out, err = _cli("render", "--input", "-", stdin=json.dumps(spec))
        self.assertEqual((code, out), (2, ""))
        self.assertGreater(json.loads(err)["min_required"]["width"], 460)
        self.assertTrue(render(dict(spec, frame=dict(FRAME, width=1100))))

    def test_gaps_break_paths_and_leave_original_nulls(self):
        values = [8, 12, None, 16, 20]
        spec = dict(_spec("line_chart"), categories=list("ABCDE"), series=[dict(name="Sales", values=values)],
                    labels="all")
        group = ET.fromstring(render(spec))
        self.assertEqual(len(group.findall(".//path")), 2)
        self.assertEqual(len(group.findall(".//circle")), 4)
        self.assertEqual(_payload(group)["series"][0]["values"], values)

    def test_gap_verification_uses_original_slots_and_preserves_breaks(self):
        spec = dict(_spec("line_chart"), frame=dict(x=0, y=0, width=500, height=300),
                    categories=list("abc"), series=[dict(name="Data", values=[1, None, 3])])
        group = ET.fromstring(render(spec))
        plot = _payload(group)["plot_area"]
        area = ChartArea(plot["x"], plot["y"], plot["x"] + plot["width"], plot["y"] + plot["height"])
        calc = LineChartCalculator(CoordinateSystem(chart_area=area))
        points = calc.calculate(parse_xy_data_string("0.5:1,2.5:3"), x_range=(0, 3), y_range=(0.5, 3.5))
        self.assertFalse(group.findall(".//path"))
        markers = group.findall(".//circle")
        self.assertEqual(len(markers), 2)
        for mark, point in zip(markers, points):
            self.assertAlmostEqual(float(mark.get("cx")), point.svg_x, delta=0.06)
            self.assertAlmostEqual(float(mark.get("cy")), point.svg_y, delta=0.06)

    def test_signed_area_closes_at_zero_then_at_the_previous_cumulative_boundary(self):
        spec = dict(_spec("area_chart"), frame=dict(x=0, y=0, width=500, height=300),
                    categories=list("abc"), series=[dict(name="Data", values=[-1, 2, 3])])
        group = ET.fromstring(render(spec))
        path = group.find(".//path").get("d").split()
        self.assertEqual([float(y) for y in path[11::3]], [180.8] * 3)
        spec["type"] = "stacked_area_chart"
        spec["series"].append(dict(name="Second", values=[2, 1, 3]))
        fills = ET.fromstring(render(spec)).findall(".//path")[:2]
        first, second = [p.get("d").split() for p in fills]
        self.assertEqual(second[11::3], first[2:9:3][::-1])

    def test_area_boundaries_are_cumulative(self):
        group = ET.fromstring(render(_spec("stacked_area_chart")))
        data = _payload(group)
        last = group.findall(".//path")[-1]
        y = float(last.get("d").split()[-1])
        area, axis = data["plot_area"], data["axes"]["value"]
        self.assertAlmostEqual(y, area["y"] + area["height"] * (1 - 404 / axis["maximum"]), delta=0.02)

    def test_area_stroke_shares_workbook_source_but_has_a_distinct_series_id(self):
        for kind, columns in (("area_chart", "B"), ("stacked_area_chart", "BC")):
            with self.subTest(kind=kind):
                # Identical source series must stay independent of one another.
                spec = dict(_spec(kind), categories=["A", "B"],
                            series=[dict(name="Data", values=[1, 2]) for _ in columns])
                _, chart = _native(render(spec))
                ids = [n.get("val") for n in chart.findall(".//c:ser/c:idx", NS)]
                self.assertEqual(len(set(ids)), 2 * len(columns))
                for tag in ("areaChart", "lineChart"):
                    series = chart.findall(f".//c:{tag}/c:ser", NS)
                    self.assertEqual(len(series), len(columns))
                    for col, item in zip(columns, series):
                        self.assertEqual(item.findtext("c:tx//c:f", namespaces=NS), f"Sheet1!${col}$1")
                        self.assertEqual(item.findtext("c:val//c:f", namespaces=NS), f"Sheet1!${col}$2:${col}$3")

    def test_line_labels_avoid_the_stroke_at_a_valley(self):
        spec = dict(_spec("line_chart"), labels="all", categories=list("ABCDEF"),
                    frame=dict(FRAME, width=460, height=300),
                    series=[dict(name="Orders", values=[25000, 12000, 26000, 11000, 24000, 10500])])
        group = ET.fromstring(render(spec))
        points = _payload(group)["series"][0]["data_labels"]["points"]
        self.assertEqual([p["position"] for p in points[1::2]], ["below"] * 3)

    def test_descending_line_labels_clear_bottom_axis_and_category_ticks(self):
        spec = dict(_spec("line_chart"), labels="all", unit="元", value_title="元 / 每百万请求",
                    frame=dict(x=64, y=208, width=908, height=366), font_size=14,
                    theme={"font_family": "Microsoft YaHei"},
                    categories=[f"{year} Q{q}" for year in (2025, 2026) for q in range(1, 5)],
                    series=[dict(name="Cost", values=[18.4, 17.6, 16.9, 16.2, 15.1, 14.3, 13.5, 12.6])])
        fragment = render(spec)
        group = ET.fromstring(fragment)
        area = _payload(group)["plot_area"]
        labels = group.findall(".//*[@id='net-sales-lines']/text")
        self.assertEqual(len(labels), 8)
        for label in labels:
            bottom = float(label.get("y")) + 0.35 * spec["font_size"]
            self.assertLessEqual(bottom, area["y"] + area["height"] - 3)
        last = float(group.findall(".//circle")[-1].get("cy"))
        self.assertLess(float(labels[-1].get("y")), last)
        _, chart = _native(fragment)
        self.assertEqual(chart.findall(".//c:dLblPos", NS)[-1].get("val"), "t")

    def test_sector_and_center_are_measured_and_editable(self):
        spec = dict(_spec("donut_chart"), center="10", center_title="Total")
        group = ET.fromstring(render(spec))
        data = _payload(group)
        self.assertEqual([n["text"] for n in data["notes"]][:2], ["10", "Total"])
        self.assertEqual(len(group.findall(".//path")), 4)
        path = group.find(".//path").get("d")
        end = re.findall(r"A [^A]+? 0 0 1 ([\d.]+) ([\d.]+)", path)[1]
        area = data["plot_area"]
        r = area["width"] / 2
        self.assertAlmostEqual(float(end[0]), area["x"] + r * (1 + math.sin(math.tau / 10)), delta=0.02)
        self.assertAlmostEqual(float(end[1]), area["y"] + r * (1 - math.cos(math.tau / 10)), delta=0.02)

    def test_large_pie_and_donut_use_finite_shares_in_both_modes(self):
        for kind in ("pie_chart", "donut_chart"):
            for value in (1e307, 1e308):
                with self.subTest(kind=kind, value=value):
                    spec = dict(_spec(kind), categories=["A", "B"], series=[dict(name="Data", values=[value] * 2)])
                    fragment = render(spec)
                    group = ET.fromstring(fragment)
                    shapes = ET.fromstring(render(dict(spec, native=False)))
                    self.assertEqual(_payload(group)["series"], spec["series"])
                    self.assertEqual([n.text for n in shapes.findall(".//text")], ["A", "50%", "B", "50%"])
                    arcs = [n.get("d") for n in group.findall(".//path")]
                    self.assertEqual(arcs, [n.get("d") for n in shapes.findall(".//path")])
                    self.assertEqual(len(arcs), 2)
                    # The outer arc of each semicircle ends at the start of the other.
                    for path, other in zip(arcs, reversed(arcs)):
                        self.assertEqual(path.partition(" L ")[0].split()[-2:], other.split()[1:3])
                    slide, chart = _native(fragment)
                    self.assertEqual([n.text for n in slide.findall(".//a:t", NS)].count("50%"), 2)
                    self.assertEqual([float(n.text) for n in chart.findall(".//c:numCache/c:pt/c:v", NS)],
                                     [value, value])

    def test_measured_multiline_categories_retain_text_and_units(self):
        categories = ["华东地区旗舰门店", "West coast team", "线上直营旗舰店", "East coast team"]
        group = ET.fromstring(render(dict(_spec(), categories=categories, unit="万元",
                                           frame=dict(FRAME, width=465))))
        labels = group.findall(".//*[@id='net-sales-categories']/text")
        self.assertEqual(["".join(text.itertext()) for text in labels], categories)
        self.assertTrue(all(len(text) >= 2 for text in labels))
        self.assertIn("万元", _payload(group)["axes"]["value"]["number_format"])

    def test_minimum_width_accounts_for_all_category_slots(self):
        spec = dict(_spec(), frame=dict(FRAME, width=500),
                    categories=["Acquisition", "Support", "Infrastructure", "Platform", "Management", "Retention"],
                    series=[dict(name="Teams", values=[12, 18, 8, 20, 22, 24])])
        code, _, err = _cli("render", "--input", "-", stdin=json.dumps(spec))
        self.assertEqual(code, 2)
        spec["frame"].update(json.loads(err)["min_required"])
        self.assertTrue(render(spec))

    def test_cli_stdout_and_check_only(self):
        spec = json.dumps(_spec())
        code, out, error = _cli("render", "--input", "-", stdin=spec)
        self.assertEqual((code, error, ET.fromstring(out).get("id")), (0, "", "net-sales"))
        code, out, error = _cli("render", "--input", "-", "--check-only", stdin=spec)
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(json.loads(out), dict(ok=True, key="net-sales", native=True))

    def test_invalid_input_and_overflow_never_emit_a_partial_group(self):
        bad = [dict(_spec(), key="A&B"), dict(_spec(), typo=True), dict(_spec(), native=1),
               dict(_spec(), theme={"accent": "#aabbcc"}), dict(_spec(), categories=["A"]),
               dict(_spec(), series=[dict(name="Units", values=[0, 1, None, 4])]),
               dict(_spec(), series=[dict(name="A", values=[1, 2, False, 4])]),
               dict(_spec(), series=[dict(name="A", values=[0, 1, math.inf, 4])]),
               dict(_spec("line_chart"), series=[dict(name="A", values=[None] * 4)]),
               dict(_spec("scatter_chart"), series=[dict(name="A", x=[1], y=[2, 4])])]
        for spec in bad:
            with self.subTest(spec=spec):
                code, out, errors = _cli("render", "--input", "-", stdin=json.dumps(spec))
                self.assertEqual((code, out), (2, ""))
                self.assertIn("error", json.loads(errors))
        for kind in CHARTS + TABLES:
            with self.subTest(kind=kind):
                spec = dict(_spec(kind), frame=dict(FRAME, width=35, height=14))
                code, out, errors = _cli("render", "--input", "-", "--check-only", stdin=json.dumps(spec))
                self.assertEqual((code, out), (2, ""))
                self.assertGreater(json.loads(errors)["min_required"]["height"], 14)


class ExpansionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.output = self.project / "svg_output"
        self.output.mkdir()
        self.first = self.output / "01.svg"

    def test_expansion_is_scoped_and_idempotent(self):
        prefix = (PAPER + '\r\n<!-- Preserve this host exactly -->\r\n'
                  '<defs><linearGradient id="paint"><stop stop-color="#FFAACC"/></linearGradient></defs>')
        suffix = '<rect width="10" height="10" fill="url(#paint)"/></svg>'
        table = dict(_spec("record_table"), key="records")
        self.first.write_bytes((prefix + _stub(_spec()) + _stub(table) + suffix).encode())
        code, out, error = _cli("expand", str(self.project))
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(json.loads(out)["expanded"], 2)
        before = self.first.read_bytes()
        self.assertTrue(before.startswith(prefix.encode()) and before.endswith(suffix.encode()))
        self.assertNotIn(b"data-pptx-visual-spec", before)
        root = ET.fromstring(before)
        markers = root.findall("./{*}g")
        self.assertEqual(len(markers), 2)
        for marker in markers:
            self.assertEqual(marker.get(DIGEST), svg_native_fallback_fingerprint(marker, document_root=root))
            self.assertEqual(validate_native_object_marker_with_warnings(marker, document_root=root), [])
        code, out, error = _cli("expand", str(self.first))
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(json.loads(out)["changed"], 0)
        self.assertEqual(self.first.read_bytes(), before)

    def test_no_blanket_restamp_and_shape_only_expansion(self):
        stale = render(_spec()).replace('fill="#132D42"', 'fill="#122D42"', 1)
        self.first.write_text(PAPER + stale + _stub(dict(_spec(), key="shape", native=False)) + "</svg>")
        code, _, error = _cli("expand", str(self.first))
        self.assertEqual((code, error), (0, ""))
        self.assertIn(stale, self.first.read_text())
        self.assertEqual(self.first.read_text().count(DIGEST), 1)

    def test_invalid_later_page_preserves_entire_roster(self):
        valid = PAPER + _stub(_spec()) + "</svg>"
        self.first.write_text(valid)
        for invalid in (
            valid.replace('"width": 680', '"width": 10'), valid.replace('"type"', '"unknown"'),
            valid.replace('"x": 40', '"x": 970'),
            valid.replace('"type"', '"type":"line_chart","type"'),
            valid.replace("</svg>", '<g id="net-sales-bars"/></svg>'),
            valid.replace("</metadata>", "</metadata><text>Keep</text>"),
            valid.replace("<g ", '<g transform="translate(3,3)"><g ').replace("</svg>", "</g></svg>"),
        ):
            with self.subTest(invalid=invalid):
                second = self.output / "02.svg"
                second.write_text(invalid)
                code, out, error = _cli("expand", str(self.project))
                self.assertEqual((code, out), (2, ""))
                self.assertIn("02.svg", json.loads(error)["error"])
                self.assertEqual(second.read_text(), invalid)
                self.assertEqual(self.first.read_text(), valid)
