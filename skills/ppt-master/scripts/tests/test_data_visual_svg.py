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
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from data_visual_svg import main
from pptx_shapes.semantic_hash import svg_native_fallback_fingerprint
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


class DataVisualTests(unittest.TestCase):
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

    def test_area_boundaries_are_cumulative(self):
        group = ET.fromstring(render(_spec("stacked_area_chart")))
        data = _payload(group)
        last = group.findall(".//path")[-1]
        y = float(last.get("d").split()[-1])
        area, axis = data["plot_area"], data["axes"]["value"]
        self.assertAlmostEqual(y, area["y"] + area["height"] * (1 - 404 / axis["maximum"]), delta=0.02)

    def test_line_labels_avoid_the_stroke_at_a_valley(self):
        spec = dict(_spec("line_chart"), labels="all", categories=list("ABCDEF"),
                    frame=dict(FRAME, width=460, height=300),
                    series=[dict(name="Orders", values=[25000, 12000, 26000, 11000, 24000, 10500])])
        group = ET.fromstring(render(spec))
        points = _payload(group)["series"][0]["data_labels"]["points"]
        self.assertEqual([p["position"] for p in points[1::2]], ["below"] * 3)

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
