#!/usr/bin/env python3
"""
PPT Master - Measured Data Visual Tests

Exercise the data visual CLI, fallback geometry and in-place publication.

Usage:
    python3 -m unittest tests.test_data_visual_svg

Examples:
    python3 -m unittest tests.test_data_visual_svg.AdvancedChartTests

Dependencies:
    Standard library and local PPT Master scripts.
"""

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

from data_visual_svg import main  # noqa: E402
from pptx_ooxml.ooxml import NS  # noqa: E402
from pptx_shapes.semantic_hash import svg_native_fallback_fingerprint  # noqa: E402
from svg_position_calculator import (  # noqa: E402
    ChartArea,
    CoordinateSystem,
    LineChartCalculator,
    parse_xy_data_string,
)
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.drawingml.theme_colors import _contrast_ratio  # noqa: E402
from svg_to_pptx.drawingml.utils import px_to_emu  # noqa: E402
from svg_to_pptx.native_objects import (  # noqa: E402
    native_object_projection_warnings,
    validate_native_object_marker_with_warnings,
)
from text_measure import measure_text  # noqa: E402
from visualization_layout import render  # noqa: E402
from visualization_layout.spec import (  # noqa: E402
    CHARTEX,
    CHARTS,
    SVG_ONLY_CHARTS,
    TABLES,
    LayoutError,
    describe,
)

FRAME = dict(x=40, y=110, width=680, height=360)
PAPER = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
DIGEST = "data-pptx-fallback-sha256"
ADVANCED = {
    "waterfall_chart": dict(categories=["Start", "Sales", "Net", "Fees", "End"],
                            series=[dict(name="Net", values=[10, 3, 13, -5, 8])], subtotals=[0, 2, 4]),
    "funnel_chart": dict(categories=["Visits", "Trials", "Paid"],
                         series=[dict(name="People", values=[100, 50, 12])]),
    "radar_chart": dict(categories=["Cost", "Speed", "Size", "Range"], style="markers",
                        series=[dict(name="A", values=[1, 3, 5, 4]), dict(name="B", values=[3, 4, 2, 1])]),
    "treemap_chart": dict(categories=["A", "B", "C", "D"], groups=["East", "West", "West", "East"],
                          series=[dict(name="Orders", values=[10, 9, 25, 22])]),
    "bubble_chart": dict(series=[dict(name="Stores", x=[0, 2], y=[3, -1], size=[4, 16], labels=["A", "B"])],
                         reference_x=1, reference_y=0, x_title="Cost", value_title="Margin", unit="%"),
    "pareto_chart": dict(categories=["B", "C", "A"], series=[dict(name="Count", values=[30, 20, 50])],
                         show_80=True),
    "bullet_chart": dict(items=[dict(label="Share", actual=22, target=30, ranges=[15, 25, 40])], unit="%"),
    "dumbbell_chart": dict(categories=["East", "West", "South"], series=[
        dict(name="Before", values=[10, -5, 7]), dict(name="After", values=[7, 3, 7])]),
    "heatmap_chart": dict(rows=["A", "B"], columns=["Q1", "Q2"], values=[[-1, 0], [2, 3]],
                          low_color="#FFFFFF", high_color="#000000"),
    "gantt_chart": dict(tasks=[dict(name="Build", start="2024-02-27", end="2024-03-02", group="A", progress=0.5),
                               dict(name="Ship", start="2024-03-02", end="2024-03-02", milestone=True)],
                        today="2024-02-29"),
    "sankey_chart": dict(links=[dict(source="A", target="B", value=9), dict(source="B", target="C", value=9),
                                dict(source="A", target="C", value=3)]),
}


def _spec(kind="column_chart"):
    v = dict(key="net-sales", type=kind, frame=FRAME)
    if kind in ADVANCED:
        return dict(v, **ADVANCED[kind])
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


class ChartColorTests(unittest.TestCase):
    def _projections(self, spec):
        fragment = render(spec)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chart.svg"
            path.write_text(PAPER + fragment + "</svg>", encoding="utf-8")
            code, out, err = _cli("verify", str(path))
            self.assertEqual(code, 0, out + err)
        return ET.fromstring(fragment), _native(fragment)[1]

    def _check_label_inks(self, labels, series, grounds):
        inks = [t.get("fill") for t in labels]
        native = series.findall("c:dLbls/c:dLbl/c:txPr//a:defRPr/a:solidFill/a:srgbClr", NS)
        self.assertEqual(inks, ["#" + c.get("val") for c in native])
        self.assertEqual(len(inks), len(grounds))
        for ink, bg in zip(inks, grounds):
            self.assertGreaterEqual(_contrast_ratio(ink, bg), 4.5)

    def test_point_colors_require_hex_or_null(self):
        for bad in (123, 1.5, False, {}, [], "red", "#ABC"):
            with self.subTest(value=bad), self.assertRaisesRegex(ValueError, r"point_colors\[1\]"):
                spec = _spec()
                spec["series"][0]["point_colors"] = [None, bad, None, None]
                render(spec)

    def test_null_bar_fills_inherit_each_series_in_both_projections(self):
        palette = ["#432252", "#D7D5D9"]
        for kind in ("column_chart", "horizontal_bar_chart", "grouped_bar_chart", "stacked_bar_chart"):
            with self.subTest(kind=kind):
                spec = dict(_spec(kind), theme=dict(palette=palette))
                stacked = kind == "stacked_bar_chart"
                if stacked:
                    spec["segment_labels"] = True
                rows = spec["series"]
                for row in rows:
                    row.update(values=[10, 20, 18, 26], point_colors=[None, "#FFFFDD", "#770011", None])
                group, chart = self._projections(spec)
                bars = group.find(".//*[@id='net-sales-bars']")
                native = chart.findall(".//c:barChart/c:ser", NS)
                self.assertEqual(len(native), len(rows))
                for j, series in enumerate(native):
                    expected = [palette[j], "#FFFFDD", "#770011", palette[j]]
                    self.assertIsNone(rows[j]["point_colors"][0])
                    self.assertEqual(_payload(group)["series"][j]["point_colors"], expected)
                    rects = bars.findall("rect")[j::len(rows)]
                    self.assertEqual([r.get("fill") for r in rects], expected)
                    fills = series.findall("c:dPt/c:spPr/a:solidFill/a:srgbClr", NS)
                    self.assertEqual(["#" + c.get("val") for c in fills], expected)
                    if stacked:
                        self._check_label_inks(bars.findall("text")[j::len(rows)], series, expected)

    def test_bare_line_points_keep_the_stroke_and_independent_label_inks(self):
        for colors in ([None, "#FFFFDD", "#770011", None], [None] * 4):
            with self.subTest(colors=colors):
                spec = dict(_spec("line_chart"), labels="all", theme=dict(bg="#14141A", text="#FFFFFF"))
                spec["series"][0].update(values=[10, 20, 18, 26], point_colors=colors)
                group, chart = self._projections(spec)
                lines = group.find(".//*[@id='net-sales-lines']")
                self.assertEqual(len(lines.findall("path")), 1)
                self.assertEqual([c.get("fill") for c in lines.findall("circle")], [c for c in colors if c])
                series = chart.find(".//c:lineChart/c:ser", NS)
                symbols = series.findall("c:dPt/c:marker/c:symbol", NS)
                self.assertEqual([s.get("val") for s in symbols], ["circle" if c else "none" for c in colors])
                fills = series.findall("c:dPt/c:marker/c:spPr/a:solidFill/a:srgbClr", NS)
                self.assertEqual(["#" + c.get("val") for c in fills], [c for c in colors if c])
                self._check_label_inks(lines.findall("text"), series, [spec["theme"]["bg"]] * 4)

    def test_accent_ramps_project_to_sectors_and_paired_area_strokes(self):
        accent = "#772288"
        for bg in ("#FFFFFF", "#13131A"):
            with self.subTest(bg=bg):
                theme = dict(accent=accent, bg=bg)
                group, chart = self._projections(dict(_spec("pie_chart"), theme=theme))
                colors = _payload(group)["style"]["colors"]
                self.assertEqual(colors[0], accent)
                self.assertEqual(len(set(colors)), 4)
                self.assertTrue(set(colors).isdisjoint({"#DD683B", "#35669B", "#E6AC46", "#7559A5", "#69AEA0"}))
                self.assertEqual([p.get("fill") for p in group.findall(".//path")], colors)
                fills = chart.findall(".//c:dPt/c:spPr/a:solidFill/a:srgbClr", NS)
                self.assertEqual(["#" + c.get("val") for c in fills], colors)
                group, chart = self._projections(dict(_spec("stacked_area_chart"), theme=theme))
                data = _payload(group)
                self.assertEqual(data["style"]["colors"], colors[:2] * 2)
                for tag in ("areaChart", "lineChart"):
                    series = chart.findall(f".//c:{tag}/c:ser", NS)
                    self.assertEqual(["#" + s.find("c:spPr//a:srgbClr", NS).get("val") for s in series], colors[:2])
                for label in data["notes"]:
                    self.assertGreaterEqual(_contrast_ratio(label["color"], bg), 4.5)

    def test_waterfall_slots_and_explicit_palette_cycles(self):
        theme = dict(accent="#772288", text="#23192A")
        group = ET.fromstring(render(dict(_spec("waterfall_chart"), theme=theme)))
        gain, loss, total = _payload(group)["style"]["colors"]
        self.assertEqual((gain, total), (theme["accent"], theme["text"]))
        self.assertNotIn(loss, (gain, total))
        self.assertEqual([r.get("fill", group.get("fill")) for r in group.findall(".//rect")],
                         [total, gain, total, loss, total])
        for kind, count in (("waterfall_chart", 3), ("funnel_chart", 3), ("treemap_chart", 4), ("donut_chart", 4)):
            for palette in (["#842497"], ["#341028", "#FF8431"]):
                with self.subTest(kind=kind, palette=palette):
                    spec = dict(_spec(kind), theme=dict(theme, palette=palette))
                    group = ET.fromstring(render(spec))
                    self.assertEqual(_payload(group)["style"]["colors"], (palette * count)[:count])

    def test_annotations_prefer_local_color_then_accent_then_palette(self):
        palette = ["#341028", "#DDABF1"]
        for theme in (dict(palette=palette), dict(palette=palette, accent="#772288")):
            with self.subTest(theme=theme):
                spec = dict(_spec(), theme=theme, highlight_bands=[dict(start=2, end=4)],
                            reference_lines=[dict(value=6), dict(value=8, color="#FF8431")],
                            callouts=[dict(category="A", value=12, label="Peak")])
                group, _ = self._projections(spec)
                ann = group.find(".//*[@id='net-sales-annotations']")
                expected = theme.get("accent", palette[0])
                self.assertEqual(ann.find("rect").get("fill"), expected)
                self.assertEqual(ann.find("circle").get("fill"), expected)
                self.assertEqual([line.get("stroke") for line in ann.findall("line")], [expected, "#FF8431", expected])

    def test_neutral_accents_do_not_repeat_the_comparison_or_total(self):
        for kind, bg, accent in (("donut_chart", "#111111", "#8D8D8D"),
                                 ("waterfall_chart", "#1F1F1F", "#FFFFFF")):
            with self.subTest(kind=kind):
                spec = dict(_spec(kind), theme=dict(accent=accent, bg=bg))
                colors = _payload(ET.fromstring(render(spec)))["style"]["colors"]
                self.assertEqual(colors[0], accent)
                self.assertNotIn(accent, colors[1:])

    def test_band_label_contrasts_with_the_composited_fill(self):
        spec = dict(_spec(), theme=dict(palette=["#777777"]),
                    highlight_bands=[dict(start=12.5, end=19, opacity=0.5, label="Guide")])
        group = ET.fromstring(render(spec))
        ann = group.find(".//*[@id='net-sales-annotations']")
        band, label = ann.find("rect"), ann.find("text")
        self.assertTrue(0 < float(label.get("y")) - float(band.get("y")) < float(band.get("height")))
        self.assertGreaterEqual(_contrast_ratio(label.get("fill"), "#BBBBBB"), 4.5)


class HorizontalBarTests(unittest.TestCase):
    def _spec(self, *rows, kind="horizontal_bar_chart", width=560, **options):
        if kind != "horizontal_bar_chart":
            options["orientation"] = "horizontal"
        series = [dict(name=name, values=row) for name, row in zip("AB", rows)]
        return dict(key="sales", type=kind, frame=dict(x=30, y=140, width=width, height=260),
                    categories=["Alpha", "Beta", "Gamma"][:len(rows[0])], series=series, **options)

    def _width(self, group, text, weight="normal"):
        return measure_text(text, size=float(group.get("font-size")),
                            family=group.get("font-family"), weight=weight)

    def test_category_gap_and_native_plot_match_the_svg_baseline(self) -> None:
        spec = self._spec([24, 58, 86])
        fragment = render(spec)
        self.assertEqual(fragment, render(dict(spec, labels="all")))
        group = ET.fromstring(fragment)
        self.assertEqual(validate_native_object_marker_with_warnings(group), [])
        area = _payload(group)["plot_area"]
        self.assertAlmostEqual(area["x"], 107, delta=0.01)
        self.assertEqual(float(group.find(".//*[@id='sales-bars']/rect").get("x")), area["x"])
        size = float(group.get("font-size"))
        categories = group.findall(".//*[@id='sales-categories']/text")
        edge = max(float(t.get("x")) + self._width(group, t.text) for t in categories)
        self.assertAlmostEqual(area["x"] - edge, size, delta=0.01)

        slide, chart = _native(fragment)
        frame = slide.find(".//p:graphicFrame/p:xfrm", NS)
        layout = chart.find(".//c:plotArea/c:layout/c:manualLayout", NS)
        for axis, extent, key in (("x", "width", "w"), ("y", "height", "h")):
            origin = int(frame.find("a:off", NS).get(axis))
            length = int(frame.find("a:ext", NS).get("c" + axis))
            offset = float(layout.find("c:" + axis, NS).get("val"))
            factor = float(layout.find("c:" + key, NS).get("val"))
            self.assertAlmostEqual(origin + offset * length, px_to_emu(area[axis]), delta=1)
            self.assertAlmostEqual(factor * length, px_to_emu(area[extent]), delta=1)

    def test_narrow_groups_default_to_no_labels(self) -> None:
        spec = self._spec([24, 58, 86], [22, 38, 17], kind="grouped_bar_chart", width=260)
        fragment = render(spec)
        self.assertEqual(fragment, render(dict(spec, labels="none")))
        group = ET.fromstring(fragment)
        self.assertNotIn("data_labels", _payload(group))
        self.assertIsNone(group.find(".//*[@id='sales-bars']/text"))

    def test_wrapped_categories_keep_the_width_cap_and_row_height_check(self) -> None:
        spec = self._spec([24, 58, 86], width=340)
        spec["categories"] = ["东部地区旗舰门店", "West coast team", "Gamma"]
        group = ET.fromstring(render(spec))
        self.assertIsNotNone(group.find(".//*[@id='sales-categories']/text/tspan"))
        self.assertAlmostEqual(_payload(group)["plot_area"]["x"], 30 + 340 * 0.32 + 16)
        spec["frame"]["height"] = 180
        with self.assertRaisesRegex(LayoutError, "row spacing"):
            render(spec)

    def test_segments_use_no_outside_margin(self) -> None:
        stack = self._spec([66.6], [33.3], kind="stacked_bar_chart", unit="%")
        plain = _payload(ET.fromstring(render(stack)))
        inner = _payload(ET.fromstring(render(dict(stack, segment_labels=True))))
        self.assertEqual(plain["plot_area"], inner["plot_area"])
        self.assertNotIn("data_labels", inner)
        self.assertNotIn("notes", inner)

    def test_signed_and_decimal_labels_fit_tightly_on_each_side(self) -> None:
        for values in ([0, 0, 0], [-24, -58, -86], [-24, 58, -86], [24, 58, 94.123456],
                       [-24, -58, -94.123456], [-89.123456, 89.123456]):
            with self.subTest(values=values):
                group = ET.fromstring(render(self._spec(values)))
                data = _payload(group)
                size = float(group.get("font-size"))
                area = data["plot_area"]
                tick = group.findall(".//*[@id='sales-value-axis']/text")[-1]
                left = area["x"]
                right = left + area["width"] + size + self._width(group, tick.text) / 2
                labels = group.findall(".//*[@id='sales-bars']/text")
                self.assertEqual(len(labels), len(values))
                for label, value in zip(labels, values):
                    self.assertEqual(float(label.text), value)
                    x = float(label.get("x"))
                    width = self._width(group, label.text, "bold")
                    if value < 0:
                        self.assertEqual(label.get("text-anchor"), "end")
                        left = min(left, x - width)
                    else:
                        self.assertEqual(label.get("text-anchor", "start"), "start")
                        right = max(right, x + width)
                category = max(self._width(group, t) for t in data["categories"])
                self.assertAlmostEqual(left, data["x"] + category + size, delta=0.02)
                self.assertAlmostEqual(right, data["x"] + data["width"], delta=0.02)

    def test_totals_follow_the_signed_stack_extremes_including_zero(self) -> None:
        spec = self._spec([50, 5, -2], [-50, -4, -10], kind="stacked_bar_chart", show_totals=True)
        group = ET.fromstring(render(spec))
        data = _payload(group)
        notes = data["notes"]
        self.assertEqual([n["text"] for n in notes], ["0", "1", "-12"])
        rects = group.findall(".//*[@id='sales-bars']/rect")
        for note, rect, sign in zip(notes, (rects[0], rects[2], rects[5]), (1, 1, -1)):
            end = float(rect.get("x")) + (float(rect.get("width")) if sign > 0 else 0)
            anchor = note["x"] + (note["width"] if sign < 0 else 0)
            self.assertAlmostEqual(anchor - end, sign * note["font_size"] / 2, delta=0.02)
            self.assertGreaterEqual(note["x"], data["x"])
            self.assertLessEqual(note["x"] + note["width"], data["x"] + data["width"] + 0.01)

    def test_mixed_stacks_reserve_both_edges_for_formatted_totals(self) -> None:
        # A narrow frame makes both totals determine the plot margins.
        spec = self._spec([89.123456, 5, -2], [-89.123456, -4, -87.123456],
                          kind="stacked_bar_chart", show_totals=True, width=500)
        group = ET.fromstring(render(spec))
        zero, positive, negative = _payload(group)["notes"]
        self.assertEqual([zero["text"], positive["text"], negative["text"]],
                         ["0.000000", "1.000000", "-89.123456"])
        self.assertAlmostEqual(zero["x"] + zero["width"], spec["frame"]["x"] + spec["frame"]["width"], delta=0.01)
        self.assertAlmostEqual(negative["x"], 30 + self._width(group, "Gamma") + 16, delta=0.01)

    def test_percentage_stack_width_uses_displayed_decimal_precision(self) -> None:
        plots = []
        for a, b in ((66.6, 33.3), (55.6, 44.3)):
            spec = self._spec([a], [b], kind="stacked_bar_chart", show_totals=True, unit="%")
            data = _payload(ET.fromstring(render(spec)))
            note, = data["notes"]
            self.assertEqual(note["text"], "99.9%")
            self.assertAlmostEqual(note["x"] + note["width"], data["x"] + data["width"], delta=0.01)
            plots.append(data["plot_area"])
        self.assertEqual(plots[0], plots[1])


class DataVisualTests(unittest.TestCase):
    def test_describe_short_names_return_canonical_schemas_and_examples(self) -> None:
        short = ("line", "area", "pie", "donut", "radar", "scatter", "bubble", "waterfall",
                 "funnel", "sankey", "treemap", "heatmap", "gantt", "dumbbell", "bullet", "pareto")
        kinds = [f"{name}_chart" for name in short] + ["dual_axis_line_chart"]
        for flags in ([], ["--compact"], ["--example"]):
            code, out, err = _cli("describe", *short, "combo", *flags)
            self.assertEqual((code, err), (0, ""))
            self.assertEqual((code, out, err), _cli("describe", *kinds, *flags))
        self.assertEqual(_cli("describe", "combo_chart"), _cli("describe", "dual_axis_line_chart"))

    def test_describe_examples_feed_render_and_batch_directly(self) -> None:
        kinds = CHARTS + TABLES
        examples = []
        for kind in kinds:
            with self.subTest(kind=kind):
                code, out, err = _cli("describe", kind, "--example")
                self.assertEqual((code, err), (0, ""))
                example = json.loads(out)
                self.assertEqual(example["type"], kind)
                examples.append(example)
                code, svg, err = _cli("render", "--input", "-", stdin=out)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(ET.fromstring(svg).get("id"), example["key"])
        code, out, err = _cli("describe", "--example", *kinds)
        self.assertEqual((code, err, json.loads(out)), (0, "", examples))
        code, out, err = _cli("batch", "--input", "-", "--check-only", stdin=out)
        self.assertEqual((code, err, json.loads(out)["ok"]), (0, "", len(kinds)))

    def test_describe_example_requires_concrete_types_without_compact(self) -> None:
        for args in ([], ["chart"], ["table"], ["box"], ["line", "unknown"], ["line", "--compact"]):
            with self.subTest(args=args):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as caught:
                    main(["describe", "--example", *args])
                self.assertEqual((caught.exception.code, out.getvalue()), (2, ""))
                self.assertIn("--example", err.getvalue())

    def test_box_plot_aliases_resolve_the_template_without_advertising_a_generator(self) -> None:
        for flags in ([], ["--compact"]):
            expected = _cli("describe", "box_plot", *flags)
            self.assertEqual((expected[0], expected[2]), (0, ""))
            for name in ("box", "boxplot", "box_plot_chart"):
                with self.subTest(name=name, flags=flags):
                    self.assertEqual(_cli("describe", name, *flags), expected)
            template = json.loads(expected[1])["templates"]["box_plot"]
            self.assertEqual(template["kind"], "visualization-svg")
            self.assertEqual(template["reference"], "chart/box_plot_chart")
            self.assertEqual(template["path"], "templates/charts/box_plot_chart.svg")
            mixed = json.loads(_cli("describe", "box", "line", *flags)[1])
            self.assertEqual(mixed.pop("templates"), {"box_plot": template})
            if flags:
                self.assertEqual(mixed, json.loads(_cli("describe", "line_chart", *flags)[1]))
            else:
                self.assertEqual(mixed, {"items": {"line_chart": describe("line_chart")}})

    def test_describe_ambiguous_names_list_concrete_bar_charts(self) -> None:
        bars = ("column_chart", "horizontal_bar_chart", "grouped_bar_chart", "stacked_bar_chart")
        for name in ("column", "bar"):
            with self.subTest(name=name):
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as caught:
                    main(["describe", "line", name, "--compact"])
                self.assertEqual((caught.exception.code, out.getvalue()), (2, ""))
                for hint in bars:
                    self.assertIn(hint, err.getvalue())

    def test_annotation_schemas_match_rendered_axes_and_callout_positions(self) -> None:
        kinds = ("column_chart", "horizontal_bar_chart", "grouped_bar_chart", "stacked_bar_chart",
                 "line_chart", "area_chart", "stacked_area_chart", "dual_axis_line_chart",
                 "scatter_chart", "bubble_chart")
        for kind in kinds:
            with self.subTest(kind=kind):
                xy = kind in ("scatter_chart", "bubble_chart")
                dual = kind == "dual_axis_line_chart"
                axes = ["y", "x"] if xy else ["y", "secondary_y"] if dual else ["y"]
                fields = json.loads(_cli("describe", kind)[1])["properties"]
                for name in ("reference_lines", "highlight_bands"):
                    self.assertEqual(fields[name]["items"]["properties"]["axis"]["enum"], axes)
                callout = fields["callouts"]["items"]
                position = "x" if xy else "category"
                self.assertEqual(callout["required"], ["label", "value", position])
                roles = ["primary", "secondary"] if dual else ["primary"]
                self.assertEqual(callout["properties"]["axis"]["enum"], roles)
                point = dict(label="A", value=2, axis=roles[-1])
                spec = dict(_spec(kind), reference_lines=[dict(axis=axes[-1], value=2)],
                            highlight_bands=[dict(axis=axes[-1], start=1, end=2)])
                placed = {**point, position: 1}
                render(dict(spec, callouts=[placed]))
                if not dual:
                    with self.assertRaisesRegex(ValueError, "callouts.*axis"):
                        render(dict(spec, callouts=[dict(placed, axis="secondary")]))
                with self.assertRaisesRegex(ValueError, f"callouts.*{position}"):
                    render(dict(spec, callouts=[point]))
                with self.assertRaisesRegex(ValueError, f"callouts.*{position}"):
                    render(dict(spec, callouts=[{**point, position: "invalid"}]))
                for axis in {"x", "secondary_y"} - set(axes):
                    with self.assertRaisesRegex(ValueError, "highlight_bands.*axis"):
                        render(dict(spec, highlight_bands=[dict(axis=axis, start=1, end=2)]))
                    with self.assertRaisesRegex(ValueError, "reference_lines.*axis"):
                        render(dict(spec, reference_lines=[dict(axis=axis, value=1)]))

    def test_describe_multiple_preserves_single_schemas(self) -> None:
        kinds = ("column_chart", "record_table")
        expected = {kind: describe(kind) for kind in kinds}
        for kind, schema in expected.items():
            single = json.dumps(schema, ensure_ascii=False, separators=(",", ":")) + "\n"
            self.assertEqual(_cli("describe", kind), (0, single, ""))
        code, out, err = _cli("describe", *kinds)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {"items": expected})

    def test_describe_unknown_type_never_prints_partial_schemas(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            main(["describe", "column_chart", "unknown_chart"])
        self.assertEqual((caught.exception.code, out.getvalue()), (2, ""))
        self.assertIn("unknown_chart", err.getvalue())

    def test_array_and_object_frames_keep_the_same_native_geometry(self) -> None:
        for kind in ("column_chart", "record_table"):
            with self.subTest(kind=kind):
                obj = _spec(kind)
                array = dict(obj, frame=[40, 110, 680, 360])
                expected = _cli("render", "--input", "-", stdin=json.dumps(obj))
                self.assertEqual(expected[0], 0, expected[2])
                self.assertEqual(_cli("render", "--input", "-", stdin=json.dumps(array)), expected)
                self.assertEqual(render(array), expected[1].rstrip("\n"))
                self.assertIsInstance(array["frame"], list)

    def test_invalid_object_and_array_frames_are_rejected(self) -> None:
        for frame in (
            dict(FRAME, extra=3), dict(x=40, width=680, height=360), dict(FRAME, x=False),
            dict(FRAME, y="110"), dict(FRAME, width=0), dict(FRAME, height=-1), dict(FRAME, x=math.nan),
            [0, 0, 680], [0, 0, 680, 360, 0], [True, 0, 680, 360], [0, 0, 680, math.inf],
        ):
            with self.subTest(frame=frame):
                code, out, err = _cli("render", "--input", "-", stdin=json.dumps(dict(_spec(), frame=frame)))
                self.assertEqual((code, out), (2, ""))
                self.assertIn("frame", json.loads(err)["error"])

    def test_compact_describe_factors_shared_fields_and_renders_examples(self):
        for kinds in [("stacked_bar_chart",), ("stacked_bar_chart", "grouped_bar_chart"), CHARTS + TABLES]:
            code, out, err = _cli("describe", *kinds, "--compact")
            self.assertEqual(code, 0, err)
            self.assertEqual(len(out.splitlines()), 1)
            result = json.loads(out)
            self.assertEqual(list(result["types"]), list(kinds))
            common = result["shared"]["fields"]
            self.assertIn("frame", common)
            for kind, info in result["types"].items():
                self.assertFalse(common.keys() & info["fields"].keys())
                schema = json.loads(_cli("describe", kind)[1])
                self.assertEqual({**common, **info["fields"], "type": {"const": kind}}, schema["properties"])
                self.assertEqual(info["example"]["type"], kind)
                render(info["example"])

    def test_unit_error_explains_literal_suffix(self):
        for unit in (" km", "t ", " % "):
            with self.assertRaisesRegex(ValueError, 'unit.*leading/trailing spaces.*"km".*"t".*"%"'):
                render(dict(_spec(), unit=unit))
        with self.assertRaisesRegex(ValueError, "categories"):
            render(dict(_spec(), categories=[" A", "B", "C", "D"]))

    def test_segment_labels_share_precision_visibility_and_contrast(self):
        for orientation in ("vertical", "horizontal"):
            spec = dict(_spec("stacked_bar_chart"), unit="km", orientation=orientation, show_totals=True,
                        categories=["Q1", "Q2"], series=[dict(name="A", values=[0.1, 20]),
                                                       dict(name="B", values=[5, 8])])
            self.assertEqual(render(spec), render(dict(spec, segment_labels=False)))
            spec["segment_labels"] = True
            svg = render(spec)
            self.assertEqual(render(spec), svg)
            bars = ET.fromstring(svg).find(".//g[@id='net-sales-bars']")
            labels = {t.text: t.get("fill") for t in bars.findall("text")}
            self.assertNotIn("0.1km", labels)
            self.assertIn("5.1km", labels)
            self.assertEqual(labels["20.0km"], "#FFFFFF")
            self.assertEqual(labels["5.0km"], "#080D12")
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "chart.svg"
                path.write_text(PAPER + svg + "</svg>", encoding="utf-8")
                self.assertEqual(_cli("verify", str(path))[0], 0)
                extra = '<rect x="0" y="0" width="10" height="10"/>'
                group = ET.fromstring(svg)
                group.find(".//g[@id='net-sales-bars']").append(ET.fromstring(extra))
                path.write_text(PAPER + ET.tostring(group, encoding="unicode") + "</svg>", encoding="utf-8")
                code, out, err = _cli("verify", str(path), "--json")
                self.assertEqual(code, 1, err)
                self.assertRegex(out, "extra rect.*-legend.*-grid")

    def test_equal_total_cannot_hide_a_wrong_or_missing_label(self) -> None:
        for orientation in ("vertical", "horizontal"):
            with self.subTest(orientation=orientation):
                spec = dict(_spec("stacked_bar_chart"), categories=["A", "B"], orientation=orientation,
                            show_totals=True, segment_labels=True,
                            series=[dict(name="X", values=[2, 5]), dict(name="Y", values=[3, 4])])
                group = ET.fromstring(render(spec))
                bars = group.find(".//*[@id='net-sales-bars']")
                self.assertEqual(native_object_projection_warnings(group), [])
                segment = bars.find("text[.='2']")
                segment.text = "5"
                warnings = " ".join(native_object_projection_warnings(group))
                self.assertIn("data attribution mismatch: fallback label '5' aligns with category 'A'", warnings)
                self.assertEqual(warnings.count("fallback label '5'"), 1)

                segment.text = "2"
                # Only the outside total in A disappears. B's segment still reads 5.
                note = _payload(group)["notes"][0]
                total, = [t for t in bars.findall("text[.='5']")
                          if note["y"] <= float(t.get("y")) <= note["y"] + note["height"]]
                bars.remove(total)
                self.assertIsNotNone(bars.find("text[.='5']"))
                warnings = " ".join(native_object_projection_warnings(group))
                self.assertRegex(warnings, "companion text is not visible.*'5'")
                self.assertNotIn("data attribution mismatch", warnings)

    def test_one_total_cannot_satisfy_two_companion_boxes(self) -> None:
        spec = dict(_spec("stacked_bar_chart"), categories=["A"], show_totals=True, segment_labels=True,
                    series=[dict(name="X", values=[5]), dict(name="Y", values=[0])])
        group = ET.fromstring(render(spec))
        data = _payload(group)
        # Handwritten boxes may leave alignment to the SVG text anchor.
        data["notes"][0].pop("align")
        group.find("metadata").text = json.dumps(data)
        self.assertEqual(native_object_projection_warnings(group), [])
        data["notes"].append(dict(data["notes"][0]))
        group.find("metadata").text = json.dumps(data)
        self.assertRegex(" ".join(native_object_projection_warnings(group)), "companion text is not visible.*'5'")

    def test_verify_project_reprojects_every_measured_chart_and_ignores_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages = Path(tmp) / "svg_output"
            pages.mkdir()
            specs = [_spec(kind) for kind in CHARTS if kind not in SVG_ONLY_CHARTS]
            specs += [dict(_spec("dual_axis_line_chart"), primary_type="line"),
                      dict(_spec("line_chart"), series=[dict(name="Gaps", values=[1, None, 4, 5])]),
                      dict(_spec("donut_chart"), categories=["Total"], series=[dict(name="All", values=[1])])]
            for kind in ("grouped_bar_chart", "stacked_bar_chart"):
                spec = dict(_spec(kind), orientation="horizontal")
                spec["series"][1]["values"] = [3, -1, 4, 6]
                specs.append(spec)
            for i, spec in enumerate(specs):
                (pages / f"{i}.svg").write_text(PAPER + render(spec) + "</svg>", encoding="utf-8")
            other = render(_spec("record_table")) + render(dict(_spec(), key="shape", native=False))
            (pages / "others.svg").write_text(PAPER + other + "</svg>", encoding="utf-8")
            (Path(tmp) / "ignored.svg").write_text("not a page", encoding="utf-8")
            code, out, err = _cli("verify", tmp, "--json", "--tolerance", "0.05")
            self.assertEqual((code, err), (0, ""), out)
            report = json.loads(out)
            self.assertEqual((report["checked"], report["failed"]), (len(specs), 0))
            self.assertEqual([r["page"] for r in report["results"]], [f"{i}.svg" for i in range(len(specs))])

    def test_verify_measures_drift_independently_of_digest_and_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "03_sales.svg"
            groups = []
            cases = [
                ("column_chart", "bars", "rect", "height", "R&D"),
                ("line_chart", "lines", "circle", "cy", "R&D"),
                ("dual_axis_line_chart", "secondary-lines", "circle", "cx", "Services"),
                ("scatter_chart", "points", "circle", "cy", "A"),
            ]
            for i, (kind, suffix, tag, attr, _) in enumerate(cases):
                key = f"chart-{i}"
                group = ET.fromstring(render(dict(_spec(kind), key=key)))
                del group.attrib[DIGEST]
                mark = group.find(f".//*[@id='{key}-{suffix}']/{tag}")
                mark.set(attr, str(float(mark.get(attr)) + 9))
                groups.append(ET.tostring(group, encoding="unicode"))
            groups.append(render(dict(_spec(), key="control")))
            svg.write_text(PAPER + "".join(groups) + "</svg>", encoding="utf-8")
            before = svg.read_bytes()
            with patch("visualization_layout.charts.chart", side_effect=AssertionError("must not render")):
                code, out, err = _cli("verify", str(svg), "--json")
            self.assertEqual((code, err), (1, ""))
            report = json.loads(out)
            self.assertEqual((report["checked"], report["failed"]), (5, 4))
            for row, case in zip(report["results"], cases):
                self.assertEqual(row["page"], svg.name)
                issue, = row["deviations"]
                self.assertEqual((issue["series"], issue["point"]), (case[-1], 0))
                self.assertAlmostEqual(issue["drift_px"], 9, delta=0.02)
            self.assertEqual(report["results"][-1]["status"], "ok")
            code, out, err = _cli("verify", str(svg))
            self.assertEqual((code, err), (1, ""))
            self.assertIn("03_sales.svg", out)
            self.assertIn("Services[0]", out)
            self.assertIn(" px", out)
            self.assertEqual(_cli("verify", str(svg), "--tolerance", "10")[0], 0)
            self.assertEqual(svg.read_bytes(), before)

    def test_verify_checks_path_vertices_area_closure_and_sector_arcs(self):
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "02_mix.svg"
            for kind, index in (("line_chart", 2), ("area_chart", -2), ("pie_chart", 9), ("donut_chart", -2)):
                with self.subTest(kind=kind):
                    group = ET.fromstring(render(_spec(kind)))
                    mark = group.find(".//path")
                    tokens = mark.get("d").split()
                    tokens[index] = str(float(tokens[index]) - 6)
                    mark.set("d", " ".join(tokens))
                    svg.write_text(ET.tostring(group, encoding="unicode"), encoding="utf-8")
                    code, out, err = _cli("verify", str(svg), "--json")
                    self.assertEqual((code, err), (1, ""), out)
                    issue, = json.loads(out)["results"][0]["deviations"]
                    self.assertAlmostEqual(issue["drift_px"], 6, delta=0.02)

    def test_verify_uses_scoped_marker_nested_transforms_and_original_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "translated.svg"
            payload = dict(type="line", categories=["A", "B"], series=[dict(name="Units", values=[0, 20])],
                           axes=dict(value=dict(minimum=0, maximum=20, cross_between="mid_category")))
            text = ('<g id="trend" data-pptx-replace-with="chart">'
                    '<!-- chart-plot-area: object=trend | 10,20,110,120 -->'
                    f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
                    '<g transform="translate(10,20)"><polyline points="0,100 100,0"/></g></g>')
            svg.write_text(text, encoding="utf-8")
            self.assertEqual(_cli("verify", str(svg), "--tolerance", "0")[0], 0)
            svg.write_text(text.replace("[0, 20]", "[0, 19]"), encoding="utf-8")
            code, out, err = _cli("verify", str(svg))
            self.assertEqual((code, err), (1, ""))
            self.assertIn("Units[1]: 5 px", out)
            for tolerance in ("-1", "nan", "inf"):
                self.assertEqual(_cli("verify", str(svg), "--tolerance", tolerance)[0], 2)

    def test_verify_infers_only_missing_slot_settings_for_svg_first_bars(self):
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "bars.svg"
            group = ET.fromstring(render(_spec()))
            data = _payload(group)
            del data["gap_width"]
            group.find("metadata").text = json.dumps(data)
            svg.write_text(ET.tostring(group, encoding="unicode"), encoding="utf-8")
            self.assertEqual(_cli("verify", str(svg))[0], 0)
            bar = group.find(".//rect")
            bar.set("height", str(float(bar.get("height")) - 7))
            svg.write_text(ET.tostring(group, encoding="unicode"), encoding="utf-8")
            code, out, err = _cli("verify", str(svg), "--json")
            self.assertEqual((code, err), (1, ""))
            drift = json.loads(out)["results"][0]["max_drift_px"]
            self.assertAlmostEqual(drift, 7, delta=0.02)

    def test_verify_rejects_non_drawing_scatter_points(self):
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "points.svg"
            for attr, value in (("r", "0"), ("visibility", "hidden"), ("transform", "scale(0)")):
                with self.subTest(attr=attr):
                    group = ET.fromstring(render(_spec("scatter_chart")))
                    group.find(".//circle").set(attr, value)
                    svg.write_text(ET.tostring(group, encoding="unicode"), encoding="utf-8")
                    code, out, err = _cli("verify", str(svg), "--json")
                    self.assertEqual((code, err), (1, ""), out)
                    self.assertEqual(json.loads(out)["failed"], 1)

    def test_verify_percent_stack_with_zero_slot_and_scoped_plot(self):
        data = dict(type="column", categories=["A", "B"], grouping="percentStacked",
                    series=[dict(name="Used", values=[3, 0]), dict(name="Free", values=[9, 0])],
                    axes=dict(value=dict(minimum=0, maximum=1)), gap_width=0,
                    plot_area=dict(x=0, y=0, width=200, height=100))
        chart = ('<g id="ratio" data-pptx-native="chart">'
                 f'<metadata type="application/json">{json.dumps(data)}</metadata>'
                 '<rect width="240" height="150"/><g id="ratio-chartArea">'
                 '<rect x="0" y="75" width="100" height="25"/>'
                 '<rect x="0" y="0" width="100" height="75"/></g></g>')
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "ratio.svg"
            svg.write_text(chart, encoding="utf-8")
            self.assertEqual(_cli("verify", str(svg), "--tolerance", "0")[0], 0)
            svg.write_text(chart.replace('height="75"', 'height="80"'), encoding="utf-8")
            code, out, err = _cli("verify", str(svg))
            self.assertEqual((code, err), (1, ""))
            self.assertIn("Free[0]: 5 px", out)

    def test_verify_rejects_wrong_arc_direction_conflicting_plot_and_unknown_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "review.svg"
            pie = render(_spec("pie_chart"))
            radar = dict(type="radar", categories=["A", "B", "C"], series=[dict(name="Fit", values=[1, 2, 3])])
            svg.write_text(PAPER + pie.replace(" 0 0 1 ", " 0 0 0 ", 1)
                           + render(dict(_spec(), key="sales")).replace("object=sales x=", "object=wrong x=")
                           + '<g id="fit" data-pptx-replace-with="chart">'
                           + f'<metadata type="application/json">{json.dumps(radar)}</metadata></g></svg>',
                           encoding="utf-8")
            code, out, err = _cli("verify", str(svg), "--json")
            self.assertEqual((code, err), (1, ""))
            first, second, third = json.loads(out)["results"]
            self.assertIn("sweep", first["error"])
            self.assertIn("does not match", second["error"])
            self.assertIn("manually", third["error"])

    def test_verify_reports_unverifiable_geometry_and_continues_to_later_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "1.svg").write_text("<svg>", encoding="utf-8")
            group = ET.fromstring(render(_spec("line_chart")))
            marks = group.find(".//*[@id='net-sales-lines']")
            marks.remove(marks.find("path"))
            (Path(tmp) / "2.svg").write_text(ET.tostring(group, encoding="unicode"), encoding="utf-8")
            data = dict(type="line", categories=list("ABCD"), series=[dict(name="Trend", values=[0, 5, None, 7])],
                        axes=dict(value=dict(minimum=0, maximum=10, cross_between="between")),
                        plot_area=dict(x=0, y=0, width=400, height=100))
            (Path(tmp) / "2a.svg").write_text(
                '<g id="trend" data-pptx-replace-with="chart">'
                f'<metadata type="application/json">{json.dumps(data)}</metadata>'
                '<polyline points="50,100 150,50"/></g>', encoding="utf-8")
            (Path(tmp) / "2b.svg").write_bytes(b'<?xml version="1.0" encoding="gbk"?><svg/>')
            (Path(tmp) / "3.svg").write_text(render(_spec()), encoding="utf-8")
            code, out, err = _cli("verify", tmp, "--json")
            self.assertEqual((code, err), (1, ""))
            rows = json.loads(out)["results"]
            self.assertEqual([row["status"] for row in rows], ["error"] * 4 + ["ok"])
            self.assertIn("missing path", rows[1]["error"])
            self.assertIn("isolated point 3", rows[2]["error"])

    def test_percentage_columns_default_to_labels_with_one_em_above_the_plot(self) -> None:
        spec = dict(_spec(), unit="%", series=[dict(name="Volume", values=[24, 58, 86, 100])])
        fragment = render(spec)
        self.assertEqual(fragment, render(dict(spec, labels="all")))
        group = ET.fromstring(fragment)
        labeled = _payload(group)["plot_area"]
        hidden = _payload(ET.fromstring(render(dict(spec, labels="none"))))["plot_area"]
        self.assertAlmostEqual(labeled["y"] - hidden["y"], float(group.get("font-size")))

    def test_bounded_percentage_bars_keep_labels_and_a_natural_top_tick(self):
        for direction in ("horizontal", "vertical"):
            for maximum in (95, 100):
                with self.subTest(direction=direction, maximum=maximum):
                    spec = dict(_spec("grouped_bar_chart"), categories=["A", "B", "C"], labels="all",
                                frame=[64, 90, 613, 358], font_size=19, orientation=direction, unit="%",
                                series=[dict(name="Arrival", values=[maximum, 90, 80]),
                                        dict(name="Finish", values=[82.5, 78, 70])])
                    fragment = render(spec)
                    group = ET.fromstring(fragment)
                    _, chart = _native(fragment)
                    axis = chart.find(".//c:valAx", NS)
                    self.assertEqual(axis.find("c:scaling/c:max", NS).get("val"), "100")
                    self.assertEqual(axis.find("c:majorUnit", NS).get("val"), "20")
                    self.assertEqual(_payload(group)["axes"]["value"]["maximum"], 100)
                    self.assertIn("100%", [t.text for t in group.findall(".//text")])
                    self.assertIn("82.5%", [t.text for t in group.findall(".//text")])

    def test_growth_and_absolute_values_keep_their_full_domain(self):
        for unit, values in (("%", [103, 120]), ("%", [-20, 100]), ("k", [95, 100])):
            with self.subTest(unit=unit, values=values):
                spec = dict(_spec(), unit=unit, categories=["A", "B"],
                            series=[dict(name="Index", values=values)])
                axis = _payload(ET.fromstring(render(spec)))["axes"]["value"]
                self.assertGreater(axis["maximum"], 100)
                self.assertLessEqual(axis["minimum"], min(values))

    def test_narrow_groups_make_room_for_adjacent_labels_in_both_projections(self):
        spec = dict(_spec("grouped_bar_chart"), frame=[64, 48, 580, 307], unit="%", font_size=18,
                    categories=["North", "East", "West"], labels="all", orientation="vertical",
                    series=[dict(name="One", values=[123.4, 113.5, 87.6]),
                            dict(name="Two", values=[37, 98.7, 61.7])])
        fragment = render(spec)
        group = ET.fromstring(fragment)
        gap = _payload(group)["gap_width"]
        self.assertLess(gap, 100)
        _, chart = _native(fragment)
        self.assertEqual(int(chart.find(".//c:gapWidth", NS).get("val")), gap)
        self.assertEqual(len(group.findall(".//*[@id='net-sales-bars']/text")), 6)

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
        self.assertEqual([n["text"] for n in sums], ["0.3", "0.3"])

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
                    if kind not in SVG_ONLY_CHARTS:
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
                        suffix = "| radar | center:" if kind == "radar_chart" else "x="
                        self.assertEqual(fragment.count(f"chart-plot-area: object=net-sales {suffix}"), 1)
                    else:
                        self.assertEqual(_payload(group)["schema"], "ppt-master.semantic-table.v2")
                    shapes = ET.fromstring(render(dict(spec, native=False)))
                    self.assertIsNone(shapes.find("metadata"))
                    self.assertIsNone(shapes.get("data-pptx-replace-with"))
                    self.assertIsNone(shapes.get(DIGEST))
                    if kind in SVG_ONLY_CHARTS:
                        self.assertEqual(fragment, render(dict(spec, native=False)))
                    else:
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

    def test_horizontal_value_title_clears_ticks_with_and_without_legend(self):
        size = 18
        for kind in ("horizontal_bar_chart", "grouped_bar_chart", "stacked_bar_chart"):
            with self.subTest(kind=kind):
                spec = dict(_spec(kind), font_size=size, unit="万")
                if kind == "horizontal_bar_chart":
                    spec["series"][0]["values"] = [18, 45, 68, 100]
                else:
                    spec["orientation"] = "horizontal"
                untitled = _payload(ET.fromstring(render(spec)))["plot_area"]
                group = ET.fromstring(render(dict(spec, value_title="Sales")))
                data = _payload(group)
                self.assertEqual(data["axis_titles"], {"value": "Sales"})
                labels = group.findall(".//*[@id='net-sales-value-axis']/text")
                title, = (t for t in labels if t.text == "Sales")
                lowest_tick = max(float(t.get("y")) for t in labels if t.text.endswith("万"))
                self.assertGreater(float(title.get("y")) - 0.85 * size, lowest_tick + 0.35 * size)
                self.assertEqual(float(title.get("x")), FRAME["x"] + FRAME["width"] / 2)
                self.assertEqual(title.get("text-anchor"), "middle")
                self.assertEqual(title.get("font-weight"), "bold")
                self.assertEqual(title.get("fill"), data["style"]["colors"][0])
                area = data["plot_area"]
                self.assertEqual(area["y"], untitled["y"])
                bottom = FRAME["y"] + FRAME["height"] - area["y"] - area["height"]
                self.assertAlmostEqual(bottom, 4.05 * size, delta=0.01)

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
                self.assertIn("4", [note["text"] for note in _payload(group)["notes"]])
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

    def test_round_chart_legend_text_keeps_contrast_in_svg_and_native_notes(self):
        for kind, bg, palette in (
            ("donut_chart", "#FAF7EE", ["#E3DCC8", "#FFFF00", "#212B33", "#874927"]),
            ("pie_chart", "#101820", ["#151922", "#333632", "#FFFFFF", "#FFC044"]),
        ):
            with self.subTest(kind=kind):
                spec = dict(_spec(kind), theme=dict(bg=bg, palette=palette, text=bg))
                fragment = render(spec)
                self.assertEqual(fragment, render(dict(spec, show_legend=True)))
                group = ET.fromstring(fragment)
                self.assertEqual([p.get("fill") for p in group.findall(".//path")], palette)
                labels = group.findall(".//g[@id='net-sales-legend']/text")
                self.assertEqual(len(labels), 8)
                self.assertEqual(labels[4].get("fill"), palette[2])
                for label in labels:
                    self.assertGreaterEqual(_contrast_ratio(label.get("fill"), bg), 4.5)
                slide, chart = _native(fragment)
                self.assertIsNone(chart.find(".//c:legend", NS))
                runs = slide.findall(".//a:r", NS)
                self.assertEqual([(r.findtext("a:t", namespaces=NS), r.find(".//a:srgbClr", NS).get("val"))
                                  for r in runs], [(label.text, label.get("fill")[1:]) for label in labels])

    def test_hidden_legend_ignores_long_categories_and_row_count(self):
        spec = dict(_spec("pie_chart"), frame=[10, 20, 120, 180], show_legend=False,
                    categories=["Long category " + str(i) for i in range(10)],
                    series=[dict(name="Share", values=[1] * 10)])
        group = ET.fromstring(render(spec))
        self.assertEqual(_payload(group)["plot_area"], dict(x=10, y=50, width=120, height=120))
        self.assertFalse(ET.fromstring(render(dict(spec, native=False))).findall(".//text"))
        with self.assertRaisesRegex(ValueError, "show_legend must be boolean"):
            render(dict(spec, show_legend="false"))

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

    def test_reflow_preserves_mixed_spacing_in_wrapped_chart_categories(self) -> None:
        categories = ["系统集成方案页面主标题 Wi-Fi", "系统集成方案页面主标题Wi-Fi", "C", "D"]
        fragment = render(dict(_spec(), categories=categories, frame=dict(FRAME, width=855)))
        labels = ET.fromstring(fragment).findall(".//*[@id='net-sales-categories']/text")
        self.assertEqual(["".join(text.itertext()) for text in labels], categories)
        self.assertEqual([text[1].get("data-paragraph-join-space") for text in labels[:2]], ["1", "0"])
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "01.svg"
            page.write_text(PAPER + fragment + "</svg>", encoding="utf-8")
            xml, *_ = convert_svg_to_slide_shapes(page, resource_root=Path(tmp), text_flow="reflow")
        bodies = ET.fromstring(xml).findall(".//p:txBody", NS)
        texts = ["".join(t.text for t in b.findall(".//a:t", NS)) for b in bodies]
        self.assertEqual([text for text in texts if "Wi-Fi" in text], categories[:2])

    def test_minimum_width_accounts_for_all_category_slots(self):
        spec = dict(_spec(), frame=dict(FRAME, width=500),
                    categories=["Acquisition", "Support", "Infrastructure", "Platform", "Management", "Retention"],
                    series=[dict(name="Teams", values=[12, 18, 8, 20, 22, 24])])
        code, _, err = _cli("render", "--input", "-", stdin=json.dumps(spec))
        self.assertEqual(code, 2)
        spec["frame"].update(json.loads(err)["min_required"])
        self.assertTrue(render(spec))

    def test_batch_writes_verified_chart_and_table_groups(self):
        objects = [_spec(), dict(_spec("record_table"), key="regions"),
                   dict(_spec("line_chart"), key="trend", native=False)]
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "visuals.json"
            source.write_text(json.dumps({"objects": objects}), encoding="utf-8")
            folder = Path(tmp) / "fragments"
            code, out, err = _cli("batch", "--input", str(source), "--output-dir", str(folder))
            self.assertEqual((code, err), (0, ""))
            report = json.loads(out)
            self.assertEqual((report["ok"], report["failed"]), (3, 0))
            for data, result, kind in zip(objects, report["results"], ["chart", "table", "chart"]):
                path = folder / (data["key"] + ".svg")
                self.assertEqual(result, dict(key=data["key"], status="ok", type=data["type"], kind=kind,
                                              bounds=[40, 110, 680, 360], native_ready=data.get("native", True),
                                              output_path=str(path)))
                self.assertEqual(path.read_text(encoding="utf-8").strip(), render(data))

    def test_batch_accepts_id_in_place_of_missing_key(self) -> None:
        item = _spec()
        item["id"] = item.pop("key")
        code, out, err = _cli("batch", "--input", "-", "--check-only", stdin=json.dumps([item]))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["results"][0]["key"], item["id"])

    def test_batch_preflight_isolates_layout_and_schema_errors(self):
        tiny = dict(_spec(), key="tiny", frame=dict(FRAME, width=35, height=14))
        broken = dict(_spec(), key="mismatch", categories=["Only one"])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "fragments"
            code, out, err = _cli("batch", "--input", "-", "--check-only", "--output-dir", str(folder),
                                  stdin=json.dumps([tiny, broken, _spec()]))
            self.assertFalse(folder.exists())
        self.assertEqual((code, err), (1, ""))
        first, second, last = json.loads(out)["results"]
        self.assertEqual([r["status"] for r in (first, second, last)], ["error", "error", "ok"])
        self.assertGreater(first["min_required"]["width"], 35)
        self.assertGreater(first["min_required"]["height"], 14)
        self.assertIn("categories", second["error"])
        self.assertTrue(first["fix_hint"] and second["fix_hint"])
        self.assertIsNone(last["output_path"])

    def test_batch_publishes_after_layout_and_output_failures(self):
        objects = [dict(_spec(), key="tiny", frame=dict(FRAME, width=35, height=14)),
                   dict(_spec(), key="blocked"), _spec("record_table")]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "blocked.svg").mkdir()
            code, out, err = _cli("batch", "--input", "-", "--output-dir", tmp, stdin=json.dumps(objects))
            self.assertEqual((code, err), (1, ""))
            tiny, blocked, table = json.loads(out)["results"]
            self.assertEqual([r["status"] for r in (tiny, blocked, table)], ["error", "error", "ok"])
            self.assertIsNone(blocked["output_path"])
            self.assertEqual({p.name for p in Path(tmp).iterdir()}, {"net-sales.svg", "blocked.svg"})
            self.assertEqual(ET.parse(table["output_path"]).getroot().get("data-pptx-replace-with"), "table")

    def test_batch_rejects_duplicate_fields_and_isolates_invalid_json_values(self):
        source = '[{"key":"a","frame":{"x":1,"x":2}},{"key":"b","n":1e999},null,' + json.dumps(_spec()) + ']'
        code, out, err = _cli("batch", "--input", "-", stdin=source)
        self.assertEqual((code, err), (1, ""))
        a, b, c, d = json.loads(out)["results"]
        self.assertIn("Duplicate JSON field", a["error"])
        self.assertIn("finite", b["error"])
        self.assertEqual((c["status"], d["status"]), ("error", "ok"))
        for invalid in ("[", "{}", '{"objects":42}'):
            with self.subTest(invalid=invalid):
                code, out, err = _cli("batch", "--input", "-", stdin=invalid)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(json.loads(err)["error"])

    def test_cli_stdout_and_check_only(self):
        spec = json.dumps(_spec())
        code, out, error = _cli("render", "--input", "-", stdin=spec)
        self.assertEqual((code, error, ET.fromstring(out).get("id")), (0, "", "net-sales"))
        code, out, error = _cli("render", "--input", "-", "--check-only", stdin=spec)
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(json.loads(out), dict(ok=True, key="net-sales", native=True))

    def test_render_output_matches_stdout_and_preflight_skips_writes(self) -> None:
        source = json.dumps(_spec("record_table"))
        expected = _cli("render", "--input", "-", stdin=source)[1]
        receipt = _cli("render", "--input", "-", "--check-only", stdin=source)
        with tempfile.TemporaryDirectory() as tmp:
            for flag in ("-o", "--output"):
                path = Path(tmp) / f"{flag}.svg"
                args = ("render", "--input", "-", flag, str(path))
                self.assertEqual(_cli(*args, "--check-only", stdin=source), receipt)
                self.assertFalse(path.exists())
                self.assertEqual(_cli(*args, stdin=source), (0, "", ""))
                self.assertEqual(path.read_text(encoding="utf-8"), expected)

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


class AdvancedChartTests(unittest.TestCase):
    def test_examples_receipts_and_frame_errors(self):
        self.assertEqual(len(ADVANCED), 11)
        for kind in ADVANCED:
            with self.subTest(kind=kind):
                expected = kind not in SVG_ONLY_CHARTS
                spec = _spec(kind)
                self.assertEqual(describe(kind)["properties"]["native"]["default"], expected)
                code, output, error = _cli("describe", kind, "--compact")
                self.assertEqual((code, error), (0, ""))
                example = json.loads(output)["types"][kind]["example"]
                self.assertEqual(DIGEST in render(example), expected)
                code, output, error = _cli("render", "--input", "-", "--check-only", stdin=json.dumps(spec))
                self.assertEqual((code, error), (0, ""))
                self.assertEqual(json.loads(output)["native"], expected)
                with self.assertRaises(LayoutError) as caught:
                    render(dict(spec, frame=[0, 0, 32, 24]))
                self.assertGreater(caught.exception.min_required["width"], 32)
                if not expected:
                    render(dict(spec, frame=dict(x=0, y=0, **caught.exception.min_required)))
                with self.assertRaisesRegex(ValueError, "unknown"):
                    render(dict(spec, unknown=True))
                if not expected:
                    with self.assertRaisesRegex(ValueError, "editable DrawingML vector SVG only"):
                        render(dict(spec, native=True))
                else:
                    self.assertEqual(render(spec), render(dict(spec, native=True)))

    def test_semantic_input_errors(self):
        cases = {
            "waterfall_chart": [dict(subtotals=t) for t in ([0, 0], [-1], [5], [1], [0.5])],
            "funnel_chart": [dict(series=[dict(name="N", values=[4, 0, 2])])],
            "radar_chart": [dict(style="line"), dict(categories=["A", "B"]),
                            dict(series=[dict(name="N", values=[1, 1, -1, 2])]),
                            dict(series=ADVANCED["radar_chart"]["series"] * 2)],
            "treemap_chart": [dict(groups=["X"]), dict(series=[dict(name="N", values=[3, 0, 1, 1])])],
            "bubble_chart": [dict(series=[dict(name="N", x=[1], y=[2], size=x)]) for x in ([1, 2], [0])],
            "pareto_chart": [dict(series=[dict(name="N", values=[4, 1, -1])]), dict(categories=list("AAB"))],
            "bullet_chart": [dict(items=[dict(label="A", actual=5, target=4, ranges=x)])
                             for x in ([0, 3, 4], [3, 2, 4], [1, 2])],
            "dumbbell_chart": [dict(categories=["A"]), dict(series=[dict(name="A", values=[1, 2, 3])])],
            "heatmap_chart": [dict(values=[[1], [2, 3]]), dict(rows=["one"]), dict(low_color="red")],
            "gantt_chart": [dict(today=1), dict(today="2023-02-29"),
                            dict(tasks=[dict(name="A", start=2, end=1)]),
                            dict(tasks=[dict(name="B", start=0, end=1, progress=1.1)])],
            "sankey_chart": [dict(nodes=[dict(id="A")]), dict(links=[dict(source="A", target="A", value=1)]),
                             dict(links=[dict(source="A", target="B", value=0)]),
                             dict(nodes=[dict(id=k, stage=1) for k in "ABC"])],
        }
        self.assertEqual(cases.keys(), ADVANCED.keys())
        for kind, invalid in cases.items():
            for fields in invalid:
                with self.subTest(kind=kind, fields=fields), self.assertRaises(ValueError):
                    render(dict(_spec(kind), **fields))

    def test_advanced_verification_rejects_changed_marks(self):
        edits = {"waterfall_chart": ("rect", "y"), "funnel_chart": ("rect", "x"),
                 "treemap_chart": ("rect", "width"), "pareto_chart": ("circle", "cy"),
                 "radar_chart": ("circle", "cx"), "bubble_chart": ("circle", "r")}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "marks.svg"
            for kind, (tag, field) in edits.items():
                with self.subTest(kind=kind):
                    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
                    group = ET.fromstring(render(_spec(kind)), parser=parser)
                    mark = group.find(f".//{tag}")
                    mark.set(field, str(float(mark.get(field)) + 12))
                    path.write_bytes(ET.tostring(group, encoding="utf-8"))
                    code, out, err = _cli("verify", str(path), "--json")
                    self.assertEqual((code, err), (1, ""), out)
                    self.assertGreater(json.loads(out)["results"][0]["max_drift_px"], 0.5)

    def test_chart_ex_preserves_series_name_in_metadata_and_native_xml(self):
        for kind in CHARTEX:
            with self.subTest(kind=kind):
                spec = _spec(kind)
                name = spec["series"][0]["name"]
                fragment = render(spec)
                _, chart = _native(fragment)
                self.assertEqual(chart.findtext(".//{*}series/{*}tx/{*}txData/{*}v"), name)
                self.assertEqual(_payload(ET.fromstring(fragment))["series"][0]["name"], name)

    def test_chart_ex_order_labels_and_subtotals(self):
        waterfall = ET.fromstring(render(_spec("waterfall_chart")))
        self.assertEqual(_payload(waterfall)["subtotals"], [0, 2, 4])
        start, gain, total, loss, end = waterfall.findall(".//rect")
        self.assertEqual(total.get("y"), gain.get("y"))
        self.assertEqual(start.get("fill"), end.get("fill"))
        self.assertNotEqual(gain.get("fill"), loss.get("fill"))
        self.assertAlmostEqual(float(end.get("y")), float(loss.get("y")) + float(loss.get("height")), delta=0.02)
        funnel = ET.fromstring(render(_spec("funnel_chart")))
        self.assertEqual([n["text"] for n in _payload(funnel)["notes"]], ["100%", "50%", "12%"])
        widths = [float(node.get("width")) for node in funnel.findall(".//rect")]
        self.assertAlmostEqual(widths[1] / widths[0], 0.5, places=4)
        pareto = ET.fromstring(render(_spec("pareto_chart")))
        payload = _payload(pareto)
        self.assertEqual(payload["categories"], list("ABC"))
        self.assertEqual(payload["series"][0]["values"], [50, 30, 20])
        self.assertTrue({"50", "30", "20", "80%", "100%"} <= {n["text"] for n in payload["notes"]})
        self.assertIsNotNone(pareto.find(".//line[@stroke-dasharray]"))
        tree = _payload(ET.fromstring(render(_spec("treemap_chart"))))
        self.assertEqual(tree["levels"], [["East", "West", "West", "East"], list("ABCD")])
        for group in (waterfall, funnel, pareto):
            self.assertFalse({"plot_area", "axes", "data_labels"} & _payload(group).keys())

    def test_radar_variants_and_bubble_area(self):
        for style, kind in (("standard", "radar"), ("markers", "radarMarkers"), ("filled", "radarFilled")):
            group = ET.fromstring(render(dict(_spec("radar_chart"), style=style)))
            self.assertEqual(_payload(group)["type"], kind)
            self.assertEqual(len(group.findall(".//circle")), 8 if style == "markers" else 0)
            self.assertTrue(_payload(group)["show_legend"])
        group = ET.fromstring(render(_spec("bubble_chart")))
        small, large = group.findall(".//circle")
        self.assertEqual(_payload(group)["series"][0]["fill_opacity"], float(small.get("fill-opacity")))
        self.assertAlmostEqual(float(large.get("r")) / float(small.get("r")), 2, delta=0.002)
        self.assertEqual([n["text"] for n in _payload(group)["notes"]], ["A", "B"])
        self.assertEqual(len(group.findall(".//line[@stroke-dasharray]")), 2)

    def test_bubble_labels_clear_the_native_marker_without_resizing_the_svg(self):
        spec = dict(_spec("bubble_chart"), frame=[10, 10, 640, 400],
                    series=[dict(name="Peers", x=[48, 80], y=[200, 300], size=[98, 97], labels=["A", "B"])])
        group = ET.fromstring(render(spec))
        vector = ET.fromstring(render(dict(spec, native=False)))
        circles = group.findall(".//circle")
        self.assertEqual([c.attrib for c in circles], [c.attrib for c in vector.findall(".//circle")])
        plot = _payload(group)["plot_area"]
        radius = min(plot["width"], plot["height"]) / 8
        note = _payload(group)["notes"][0]
        x, y = float(circles[0].get("cx")), float(circles[0].get("cy"))
        clearance = max(note["x"] - x, x - note["x"] - note["width"],
                        note["y"] - y, y - note["y"] - note["height"])
        self.assertGreaterEqual(clearance, radius)

    def test_native_bubble_reserves_the_preview_radius_at_axis_labels(self):
        for spec in (
            dict(key="near-axis", type="bubble_chart", frame=FRAME, font_size=14,
                 series=[dict(name="A", x=[2, 100], y=[12, 100], size=[100, 10])]),
            dict(key="near-guide", type="bubble_chart", frame=[40, 110, 320, 360],
                 reference_x=30, series=[dict(name="A", x=[5, 80], y=[4, 8], size=[12, 6])]),
        ):
            with self.subTest(key=spec["key"]):
                self.assertEqual(len(ET.fromstring(render(dict(spec, native=False))).findall(".//circle")), 2)
                with self.assertRaisesRegex(LayoutError, "overlaps axis labels"):
                    render(spec)

    def test_positive_bubble_and_reference_scales_stay_nonnegative_and_inside_axes(self):
        # Strictly positive bubble data should not expand to negative ticks.
        positive = dict(
            key="cables", type="bubble_chart", frame=[72, 188, 760, 424], font_size=14,
            x_unit="km", unit="Tbps",
            series=[
                dict(name="Atlantic", x=[4800, 6605, 6783], y=[320, 224, 400], size=[16, 8, 16],
                     labels=["Fastnet", "MAREA", "Amitié"]),
                dict(name="Pacific", x=[14800, 17184, 20000], y=[30, 260, 260], size=[2, 12, 12],
                     labels=["Humboldt", "Echo", "Bifrost"]),
                dict(name="Eurasia", x=[15000, 21700, 45000], y=[144, 132, 180], size=[12, 10, 16],
                     labels=["Equiano", "SMW-6", "2Africa"]),
            ],
        )
        pos_data = _payload(ET.fromstring(render(positive)))
        self.assertGreaterEqual(pos_data["axes"]["x"]["minimum"], 0)
        self.assertGreaterEqual(pos_data["axes"]["y"]["minimum"], 0)

        # Positive reference guides stay nonnegative, land on a major gridline,
        # and keep point labels strictly right of the Y-axis and above the X-axis.
        guided = dict(
            key="corridors", type="bubble_chart", frame=[72, 165, 710, 440],
            x_unit="k", unit="Tbps", reference_x=22, reference_y=350,
            series=[
                dict(name="Short", x=[7.0, 9.5], y=[750, 260], size=[22, 37], labels=["Atlantic", "亚洲区域内"]),
                dict(name="Long", x=[19.5, 45.0], y=[300, 180], size=[31, 24], labels=["Pacific", "2Africa"]),
                dict(name="Choke", x=[20.5, 50.0], y=[140, 480], size=[19, 28], labels=["RedSea", "Waterworth"]),
            ],
        )
        group = ET.fromstring(render(guided))
        data = _payload(group)
        for axis_key, ref in (("x", 22), ("y", 350)):
            ax = data["axes"][axis_key]
            self.assertGreaterEqual(ax["minimum"], 0)
            self.assertLessEqual(ax["minimum"], ref)
            self.assertGreaterEqual(ax["maximum"], ref)
            offset = (Decimal(str(ref)) - Decimal(str(ax["minimum"]))) / Decimal(str(ax["major_unit"]))
            self.assertEqual(offset, int(offset))
        plot = data["plot_area"]
        for note in data["notes"]:
            self.assertGreaterEqual(note["x"], plot["x"])
            self.assertLessEqual(note["x"] + note["width"], plot["x"] + plot["width"] + 0.01)
            self.assertLessEqual(note["y"] + note["height"], plot["y"] + plot["height"])

        # Positive reference values across reachable ranges never emit negative ticks and land on a real tick;
        # extreme near-zero references fail fast without unbounded tick allocation.
        from visualization_layout.geometry import scale as build_scale
        for bubbles in (True, False):
            for ref in (1, 15, 33, 50, 99, 100):
                sc = build_scale([1, 100], "", zero=False, reference=ref, bubbles=bubbles)
                self.assertGreaterEqual(sc.ticks[0], 0)
                self.assertIn(ref, sc.ticks)
        for vals, ref in (([1, 100], 2), ([1, 1_000_000_000], 2)):
            with self.assertRaisesRegex(ValueError, "nonnegative scale"):
                build_scale(vals, "", zero=False, reference=ref, bubbles=False)

        # Bubble colliding with ticks/bounds (including half of its 1.5px stroke) fails explicitly.
        for height, y_vals in ((720, [1, 100]), (614, [50, 100])):
            with self.subTest(height=height), self.assertRaisesRegex(LayoutError, "exceeds chart bounds|overlaps axis"):
                render(dict(key="edge-bubble", type="bubble_chart", frame=[0, 0, 920, height], font_size=14,
                            series=[dict(name="A", x=[1, 100], y=y_vals, size=[100, 10], labels=["Left", "Right"])]))

        # Out-of-range reference preserves bubble headroom above the top point;
        # positive reference equal to minimum y keeps zero-origin bubble padding.
        ref_out = _payload(ET.fromstring(render(dict(
            key="ref-out", type="bubble_chart", frame=[40, 110, 680, 360], reference_y=0,
            series=[dict(name="A", x=[20, 80], y=[98, 99], size=[100, 10], labels=["L", "R"])],
        ))))
        self.assertGreater(ref_out["axes"]["y"]["maximum"], 100)
        ref_edge = _payload(ET.fromstring(render(dict(
            key="ref-edge", type="bubble_chart", frame=[40, 110, 680, 360], font_size=14,
            reference_y=19, series=[dict(name="A", x=[20, 80], y=[19, 100], size=[100, 10])],
        ))))
        self.assertEqual((ref_edge["axes"]["y"]["minimum"], ref_edge["axes"]["y"]["major_unit"]), (0.0, 19.0))
        # When the padded grid's ticks collide in a compact frame, fall back to a sparser feasible grid.
        ref_compact_y = _payload(ET.fromstring(render(dict(
            key="ref-compact-y", type="bubble_chart", frame=[40, 110, 680, 240], font_size=14,
            reference_y=10, series=[dict(name="A", x=[20, 80], y=[15, 100], size=[1, 100])],
        ))))
        self.assertEqual(ref_compact_y["axes"]["y"]["minimum"], 10.0)
        ref_compact_x = _payload(ET.fromstring(render(dict(
            key="ref-compact-x", type="bubble_chart", frame=[40, 110, 480, 360], font_size=14,
            reference_x=10000, series=[dict(name="A", x=[15000, 100000], y=[20, 80], size=[1, 100])],
        ))))
        self.assertEqual(ref_compact_x["axes"]["x"]["minimum"], 10000.0)

        # Unrepresentable Decimal reference precision fails closed instead of dropping the guide.
        with self.assertRaisesRegex(ValueError, "representable"):
            render(dict(key="tiny-ref", type="scatter_chart", frame=[40, 110, 680, 360],
                        series=[dict(name="A", x=[-9, 9], y=[1, 5])], reference_x=1e-27))

        # Interior zero axes (both on and between major ticks) are avoided by labels,
        # and labels stay inside the right plot border.
        for spec_case, check_label in (
            (dict(key="zero-clear", type="bubble_chart", frame=[40, 110, 460, 360], reference_x=1,
                  series=[dict(name="A", x=[1, 3, 4], y=[-4, -0.3, 0], size=[10, 10, 10],
                               labels=["South", "East", "North"])]), "North"),
            (dict(key="zero-between", type="scatter_chart", frame=[40, 110, 680, 360], reference_y=1,
                  series=[dict(name="A", x=[1, 5, 9], y=[-10, 0, 10], labels=["A", "Mid", "C"])]), "Mid"),
        ):
            zero_data = _payload(ET.fromstring(render(spec_case)))
            zplot, zax = zero_data["plot_area"], zero_data["axes"]["y"]
            zero_y = zplot["y"] + zplot["height"] * (1 - (0 - zax["minimum"]) / (zax["maximum"] - zax["minimum"]))
            for note in zero_data["notes"]:
                self.assertLessEqual(note["x"] + note["width"], zplot["x"] + zplot["width"] + 0.01)
                if note["text"] == check_label:
                    self.assertTrue(note["y"] + note["height"] <= zero_y + 0.01 or note["y"] >= zero_y - 0.01)

        # Narrow frames adapt X tick count using actual plot width and always terminate cleanly.
        for narrow_spec in (
            dict(key="narrow-ref", type="scatter_chart", frame=[40, 110, 300, 240],
                 series=[dict(name="A", x=[10600, 24000], y=[1, 8])], reference_x=22000),
            dict(key="narrow-ytitle", type="scatter_chart", frame=[40, 110, 380, 360],
                 value_title="Sales", unit="USD", reference_x=4000,
                 series=[dict(name="A", x=[1000, 8000], y=[100000, 150000])]),
        ):
            narrow = _payload(ET.fromstring(render(narrow_spec)))
            self.assertGreaterEqual(narrow["axes"]["x"]["minimum"], 0)
        with self.assertRaisesRegex(LayoutError, "needs more space"):
            render(dict(key="narrow-stop", type="scatter_chart", frame=[40, 110, 300, 240],
                        reference_x=2000, series=[dict(name="A", x=[1000, 10000], y=[1, 8])]))

        # Dense impossible cluster produces an actionable hint instead of only "move chart".
        crowded = dict(
            key="crowded", type="bubble_chart", frame=[40, 110, 320, 240],
            series=[dict(name="A", x=[10, 10.1, 10.2, 10.3, 10.4], y=[10, 10.1, 10.2, 10.3, 10.4],
                         size=[10, 10, 10, 10, 10], labels=["LongLabelOne", "LongLabelTwo",
                         "LongLabelThree", "LongLabelFour", "LongLabelFive"])],
        )
        with self.assertRaisesRegex(LayoutError, "shorten labels"):
            render(crowded)

    def test_filled_radar_exports_translucent_series_and_top_legend_headroom(self):
        for st in ("standard", "markers", "filled"):
            g = ET.fromstring(render(dict(_spec("radar_chart"), style=st, frame=[60, 165, 560, 460], font_size=16)))
            self.assertTrue(all(item["line_width"] == 2.5 for item in _payload(g)["series"]))
        # Exact minimum radar height handles binary floating-point rounding cleanly.
        for fs, h in ((18, 252), (14, 196)):
            render(dict(_spec("radar_chart"), style="markers", frame=[60, 165, 262, h], font_size=fs))
        spec = dict(_spec("radar_chart"), style="filled", frame=[60, 165, 560, 460], font_size=16)
        group = ET.fromstring(render(spec))
        data = _payload(group)
        self.assertEqual(data["type"], "radarFilled")
        for item in data["series"]:
            self.assertEqual(item["fill_opacity"], 0.32)
            self.assertEqual(item["line_width"], 2.5)
        # Native top legend + 12 o'clock label outside inner plot require clear headroom.
        self.assertGreaterEqual(data["plot_area"]["y"] - spec["frame"][1], 5.0 * spec["font_size"])
        _, chart = _native(ET.tostring(group, encoding="unicode"))
        alphas = [el.get("val") for el in chart.findall(".//{*}radarChart/{*}ser/{*}spPr/{*}solidFill//{*}alpha")]
        self.assertEqual(alphas, ["32000", "32000"])
        self.assertEqual(len(chart.findall(".//{*}radarChart/{*}ser/{*}spPr/{*}ln/{*}solidFill")), 2)

        # Verify radar_contour handles comments in gradients, rotated start vertices,
        # closed-loop stroked polylines, and hidden fill layers paired with visible strokes.
        from visualization_layout.verify_charts import verify_charts
        import copy

        single_rad = render(dict(
            key="rad", type="radar_chart", style="filled",
            frame=[60, 165, 560, 460], categories=["A", "B", "C", "D"],
            series=[dict(name="S1", values=[4, 7, 6, 5])],
        ))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "radar.svg"
            defs_comment = (
                '<defs><linearGradient id="g">'
                '<stop offset="0" stop-color="#006F75" stop-opacity="0.32"/>'
                '<!-- transition -->'
                '<stop offset="1" stop-color="#006F75" stop-opacity="0.32"/>'
                '</linearGradient></defs>'
            )
            gradient_rad = single_rad.replace('fill="#006F75"', 'fill="url(#g)"', 1)
            p.write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
                f'{defs_comment}{gradient_rad}</svg>',
                encoding="utf-8",
            )
            self.assertEqual(verify_charts(p, 0.5)["failed"], 0)

            for variant in ("rotated-primary", "closed-polyline-stroke", "hidden-fill-layer"):
                with self.subTest(variant=variant):
                    doc = ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{single_rad}</svg>')
                    ca = doc.find(".//{*}g[@id='rad-chartArea']")
                    orig = ca.find("{*}polygon")
                    fl = copy.deepcopy(orig)
                    fl.set("stroke", "none")
                    sl = copy.deepcopy(orig)
                    sl.set("fill", "none")
                    if variant == "rotated-primary":
                        pts = fl.get("points").split()
                        fl.set("points", " ".join(pts[1:] + pts[:1]))
                    elif variant == "closed-polyline-stroke":
                        sl.tag = "{http://www.w3.org/2000/svg}polyline"
                        pts = sl.get("points").split()
                        sl.set("points", " ".join(pts + [pts[0]]))
                    elif variant == "hidden-fill-layer":
                        fl.set("fill-opacity", "0")
                    ca.remove(orig)
                    ca.extend([fl, sl])
                    p.write_text(ET.tostring(doc, encoding="unicode"), encoding="utf-8")
                    self.assertEqual(verify_charts(p, 0.5)["failed"], 0)

        # Reference-anchored scatter/bubble fallback tries same-count and denser ranked grids.
        for ref_spec in (
            dict(key="s", type="scatter_chart", frame=[40, 110, 210, 360],
                 reference_x=6100, series=[dict(name="A", x=[6000, 12000], y=[4, 8])]),
            dict(key="b", type="bubble_chart", frame=[40, 110, 320, 360],
                 reference_x=30, series=[dict(name="A", x=[5, 80], y=[4, 8], size=[5, 11])]),
        ):
            with self.subTest(key=ref_spec["key"]):
                frag = render(ref_spec)
                if ref_spec["type"] == "bubble_chart":
                    self.assertEqual(_payload(ET.fromstring(frag))["axes"]["x"]["major_unit"], 15)
                with tempfile.TemporaryDirectory() as tmp:
                    p = Path(tmp) / "ref.svg"
                    p.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{frag}</svg>', encoding="utf-8")
                    self.assertEqual(verify_charts(p, 0.5)["failed"], 0)

        # Highlighted solid-accent matrix header uses crisp dark/white contrast_text, not muddy gray.
        dark_matrix = ET.fromstring(render(dict(
            key="cmp", type="comparison_matrix", frame=[40, 100, 720, 320],
            headers=["Metric", "Before", "After"],
            rows=[["Pace", "2:00:25", "1:59:40"], ["Pacers", "32", "41"]],
            highlight_column=2,
            theme={"bg": "#0E1216", "surface": "#151C24", "text": "#F1F5F9", "accent": "#7CFF4F"},
        )))
        header_cell = _payload(dark_matrix)["columns"][2]
        self.assertEqual(header_cell["fill"], "#7CFF4F")
        self.assertEqual(header_cell["color"], "#080D12")

    def test_wrapped_treemap_names_keep_native_attribution(self):
        spec = dict(_spec("treemap_chart"), frame=[10, 10, 460, 300],
                    categories=["First  Second  Third Fourth Fifth", "B", "C", "D"])
        group = ET.fromstring(render(spec))
        self.assertTrue(group.findall(".//tspan"))
        self.assertEqual(_payload(group)["levels"][-1], spec["categories"])

    def test_vector_orientations_contrast_schedule_and_flow(self):
        for orientation in ("horizontal", "vertical"):
            bullet = ET.fromstring(render(dict(_spec("bullet_chart"), orientation=orientation)))
            self.assertEqual(len(bullet.findall(".//rect")), 4)
            dumbbell = ET.fromstring(render(dict(_spec("dumbbell_chart"), orientation=orientation)))
            self.assertEqual(len(dumbbell.findall(".//circle")), 8)
            self.assertIn("Δ -3", list(dumbbell.itertext()))
        heat = ET.fromstring(render(_spec("heatmap_chart")))
        colors = {t.text: t.get("fill") for t in heat.findall(".//*[@id='net-sales-cells']/text")}
        self.assertEqual((colors["-1"], colors["3"]), ("#080D12", "#FFFFFF"))
        hidden = ET.fromstring(render(dict(_spec("heatmap_chart"), show_values=False)))
        self.assertEqual(len(heat.findall(".//text")) - len(hidden.findall(".//text")), 4)
        gantt = ET.fromstring(render(_spec("gantt_chart")))
        self.assertIsNotNone(gantt.find(".//polygon"))
        self.assertIsNotNone(gantt.find(".//line[@stroke-dasharray]"))
        self.assertIn("2024-02-29", list(gantt.itertext()))
        numeric = dict(_spec("gantt_chart"), today=1, axis_labels=["A", "B"], tasks=[dict(name="Job", start=0, end=2)])
        self.assertIn("Job", render(numeric))
        nodes = [dict(id=x, stage=i) for i, x in enumerate("ABC")]
        flow = ET.fromstring(render(dict(_spec("sankey_chart"), nodes=nodes)))
        self.assertEqual(len(flow.findall(".//rect")), 3)
        self.assertEqual(len(flow.findall(".//path")), 3)
        self.assertTrue(all(" C " in p.get("d") and p.get("d").endswith("Z") for p in flow.findall(".//path")))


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

    def test_chartex_caption_keeps_exact_unit_once_in_svg_and_native_note(self):
        for kind in ("waterfall_chart", "funnel_chart", "pareto_chart"):
            for title, unit, expected in (
                ("Revenue (forecast)", "USD", "Revenue (forecast) (USD)"),
                ("Revenue (USDC)", "USD", "Revenue (USDC) (USD)"),
                ("营收（万元）", "万元", "营收（万元）"),
                ("Per Branch (£k / Year)", "k", "Per Branch (£k / Year)"),
                (None, "USD", "Receipts (USD)"),
            ):
                with self.subTest(kind=kind, title=title):
                    spec = dict(_spec(kind), unit=unit)
                    if title:
                        spec["value_title"] = title
                    else:
                        spec["series"] = [dict(spec["series"][0], name="Receipts (USD)")]
                    group = ET.fromstring(render(spec))
                    self.assertEqual(group.find(".//text").text, expected)
                    self.assertEqual(_payload(group)["notes"][0]["text"], expected)

    def test_newline_category_message_is_clear(self):
        bad_cat = dict(_spec(), categories=["Line 1\nLine 2", "B", "C", "D"])
        with self.assertRaisesRegex(ValueError, "single-line string"):
            render(bad_cat)

    def test_verify_reports_unannotated_hand_drawn_svg_charts_without_false_alarms(self):
        from visualization_layout.verify_charts import summary as verify_summary, verify_charts

        self.first.write_text(
            PAPER
            + '<g id="experiment-chart" data-pptx-bounds="64 174 840 462">'
            + '<rect x="64" y="174" width="840" height="462" fill="#FFFFFF"/>'
            + '<text x="372" y="578">0</text><text x="606" y="578">50</text><text x="840" y="578">100</text>'
            + '<rect x="372" y="240" width="393" height="14" fill="#A5ADF8"/><text x="775" y="253">84%</text>'
            + '<rect x="372" y="260" width="370" height="14" fill="#4E52C8"/><text x="752" y="273">79%</text>'
            + '<rect x="372" y="280" width="318" height="14" fill="#FF9E7A"/><text x="700" y="293">68%</text>'
            + '</g>'
            + '<g id="summary-table" data-pptx-bounds="64 60 400 80">'
            + '<text x="80" y="90">10</text><text x="160" y="90">20</text><text x="240" y="90">30</text>'
            + '<rect x="80" y="100" width="40" height="12"/><rect x="160" y="100" width="40" height="12"/>'
            + '<rect x="240" y="100" width="40" height="12"/></g></svg>',
            encoding="utf-8",
        )
        report = verify_charts(self.first, 0.5)
        self.assertTrue(report["ok"])
        self.assertEqual(report["checked"], 0)
        self.assertEqual(report["unverified_svg_charts"], [{"page": "01.svg", "key": "experiment-chart", "marks": 3}])
        text = verify_summary(report)
        self.assertIn("experiment-chart: unannotated SVG chart (3 marks", text)
        self.assertNotIn("summary-table", text)

    def test_cartesian_narrative_annotations_align_to_data_coords_and_export_natively(self):
        from svg_position_calculator import ChartArea, CoordinateSystem
        from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes
        from visualization_layout.verify_charts import verify_charts

        spec = dict(
            key="qec-trend",
            type="column_chart",
            frame=dict(x=80, y=120, width=760, height=440),
            categories=["2024", "2025", "2026", "2027"],
            unit="%",
            series=[dict(name="Readiness", values=[42, 58, 74, 86])],
            highlight_bands=[dict(start=70, end=90, label="Target Zone", color="#2E7D32", opacity=0.14)],
            reference_lines=[dict(value=75, label="75% Goal", color="#C0392B", dashed=True)],
            callouts=[dict(category="2026", value=74, label="Breakout Year", color="#1D4ED8")],
        )
        self.first.write_text(PAPER + _stub(spec) + "</svg>", encoding="utf-8")
        code, _, error = _cli("expand", str(self.first))
        self.assertEqual((code, error), (0, ""))

        # Native chart geometry verifier ignores -annotations chrome and confirms 0 drift on bars.
        report = verify_charts(self.first, 0.5)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["checked"], 1)

        # Verify data-coordinate accuracy <= 0.5 px for reference line and callout anchor.
        root = ET.parse(self.first).getroot()
        marker = root.find(".//{*}g[@id='qec-trend']")
        ann = marker.find(".//{*}g[@id='qec-trend-annotations']")
        self.assertIsNotNone(ann)
        payload = json.loads(marker.findtext("{*}metadata"))
        pa = payload["plot_area"]
        coord = CoordinateSystem(chart_area=ChartArea(pa["x"], pa["y"], pa["x"] + pa["width"], pa["y"] + pa["height"]))
        y_limits = (payload["axes"]["value"]["minimum"], payload["axes"]["value"]["maximum"])
        expected_ref_y = coord.data_to_svg_y(75.0, y_limits)
        lines = ann.findall("{*}line")
        ref_line = next(el for el in lines if el.get("stroke-dasharray") == "6 4")
        self.assertLessEqual(abs(float(ref_line.get("y1")) - expected_ref_y), 0.5)
        expected_callout_y = coord.data_to_svg_y(74.0, y_limits)
        dot = ann.find("{*}circle")
        self.assertLessEqual(abs(float(dot.get("cy")) - expected_callout_y), 0.5)

        # Verify native export keeps BOTH <p:graphicFrame> chart AND editable DrawingML annotations!
        xml, *_ = convert_svg_to_slide_shapes(self.first, resource_root=self.project, native_objects=True)
        self.assertIn("<p:graphicFrame>", xml)
        self.assertIn("75% Goal", xml)
        self.assertIn("Target Zone", xml)
        self.assertIn("Breakout Year", xml)

        # Also verify svg_quality_checker accepts annotated native charts cleanly.
        from svg_quality.checker import SVGQualityChecker
        qc = SVGQualityChecker().check_file(str(self.first))
        self.assertEqual(qc["errors"], [])
        self.assertFalse(
            [w for w in qc["warnings"] if "not projected" in w or "annotation" in w.lower()],
            qc["warnings"],
        )

        # Also test dual-axis secondary_y reference line and scatter x/y annotations.
        dual_spec = dict(
            key="dual-ann",
            type="dual_axis_line_chart",
            frame=dict(x=80, y=100, width=760, height=440),
            categories=["Q1", "Q2", "Q3", "Q4"],
            unit="M",
            secondary_unit="%",
            series=[
                dict(name="Revenue", values=[12, 18, 25, 31]),
                dict(name="Margin", values=[14, 17, 21, 24]),
            ],
            reference_lines=[dict(value=20, axis="secondary_y", label="20% Margin Floor")],
        )
        second = self.output / "02.svg"
        second.write_text(PAPER + _stub(dual_spec) + "</svg>", encoding="utf-8")
        code2, _, error2 = _cli("expand", str(second))
        self.assertEqual((code2, error2), (0, ""))
        xml2, *_ = convert_svg_to_slide_shapes(second, resource_root=self.project, native_objects=True)
        self.assertIn("<p:graphicFrame>", xml2)
        self.assertIn("20% Margin Floor", xml2)

        scatter_spec = dict(
            key="scatter-ann",
            type="scatter_chart",
            frame=dict(x=80, y=100, width=760, height=440),
            x_unit="ms",
            unit="%",
            series=[dict(name="Models", x=[10, 22, 38], y=[82, 91, 95])],
            highlight_bands=[dict(start=15, end=30, axis="x", label="Sweet Spot")],
            callouts=[dict(x=22, value=91, label="Best Balance")],
        )
        third = self.output / "03.svg"
        third.write_text(PAPER + _stub(scatter_spec) + "</svg>", encoding="utf-8")
        code3, _, error3 = _cli("expand", str(third))
        self.assertEqual((code3, error3), (0, ""))
        xml3, *_ = convert_svg_to_slide_shapes(third, resource_root=self.project, native_objects=True)
        self.assertIn("<p:graphicFrame>", xml3)
        self.assertIn("Sweet Spot", xml3)
        self.assertIn("Best Balance", xml3)

    def test_scan_unannotated_visuals_catches_structural_bars_and_tables_without_id_keywords(self):
        from visualization_layout.verify_charts import scan_unannotated_visuals

        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" data-pptx-page-role="content">'
            '<g id="p04-mix" data-pptx-bounds="64 520 848 110">'
            '<rect x="64" y="550" width="340" height="40" fill="#2E4A3A"/>'
            '<rect x="404" y="550" width="212" height="40" fill="#A84C2B"/>'
            '<rect x="616" y="550" width="169" height="40" fill="#B98A3E"/>'
            '<rect x="785" y="550" width="127" height="40" fill="#A9B8A2"/>'
            '<text x="200" y="575">40%</text><text x="500" y="575">25%</text>'
            '<text x="700" y="575">20%</text><text x="840" y="575">15%</text>'
            '</g>'
            '<g id="grid-records" data-pptx-bounds="64 120 1100 320">'
            '<line x1="64" y1="160" x2="1164" y2="160" stroke="#CCC"/>'
            '<line x1="64" y1="220" x2="1164" y2="220" stroke="#CCC"/>'
            '<line x1="64" y1="280" x2="1164" y2="280" stroke="#CCC"/>'
            '<line x1="64" y1="340" x2="1164" y2="340" stroke="#CCC"/>'
            + "".join(
                f'<text x="{80 + col * 240}" y="{148 + row * 60}">R{row}C{col}</text>'
                for row in range(4) for col in range(4)
            )
            + '</g></svg>'
        )
        self.first.write_text(svg, encoding="utf-8")
        found = scan_unannotated_visuals([self.first])
        self.assertEqual([c["key"] for c in found["charts"]], ["p04-mix"])
        self.assertEqual([t["key"] for t in found["tables"]], ["grid-records"])

    def test_point_colors_thousands_and_callout_clearance(self):
        spec = dict(
            key="tax-spike",
            type="column_chart",
            frame=dict(x=80, y=100, width=760, height=420),
            categories=["Q1", "Q2", "Q3", "Q4"],
            unit="%",
            thousands=True,
            labels="all",
            series=[dict(
                name="Rate",
                values=[15.8, 15.7, 50.2, 16.4],
                point_colors=["#0F766E", "#0F766E", "#C0392B", "#0F766E"],
            )],
            highlight_bands=[dict(start=14.7, end=16.4, color="#0F766E", label="Normal 14.7%-16.4%")],
            callouts=[dict(category="Q3", value=50.2, color="#C0392B", label="EU one-time spike")],
        )
        fragment = render(spec)
        group = ET.fromstring(fragment)
        bars = group.findall(".//*[@id='tax-spike-bars']/rect")
        self.assertEqual([b.get("fill") for b in bars], ["#0F766E", "#0F766E", "#C0392B", "#0F766E"])
        payload = _payload(group)
        self.assertEqual(payload["series"][0]["point_colors"], ["#0F766E", "#0F766E", "#C0392B", "#0F766E"])
        self.assertEqual(payload["axes"]["value"]["number_format"], '#,##0"%"')
        self.assertEqual(payload["data_labels"]["number_format"], '#,##0.0"%"')
        ann_texts = [t.text for t in group.findall(".//*[@id='tax-spike-annotations']/text")]
        self.assertIn("Normal 14.7%-16.4%", ann_texts)
        self.assertIn("EU one-time spike", ann_texts)
        # Verify narrow band label sits outside the 8px band rather than crushed inside it.
        band_rect = group.find(".//*[@id='tax-spike-annotations']/rect")
        band_y = float(band_rect.get("y"))
        band_h = float(band_rect.get("height"))
        band_label = group.find(".//*[@id='tax-spike-annotations']/text[.='Normal 14.7%-16.4%']")
        label_y = float(band_label.get("y"))
        self.assertTrue(label_y < band_y or label_y > band_y + band_h)
        # Verify native XML export emits point colors and thousands format cleanly.
        slide, chart = _native(fragment)
        self.assertIn("C0392B", ET.tostring(chart, encoding="unicode"))
        self.assertIn('#,##0.0&quot;%&quot;', ET.tostring(chart, encoding="unicode"))

        # Verify large numbers get comma grouping in SVG and native payload.
        big = dict(
            key="trade-vol",
            type="column_chart",
            frame=dict(x=80, y=100, width=760, height=420),
            categories=["General", "Machinery", "High-Tech"],
            thousands=True,
            labels="all",
            series=[dict(name="Export", values=[176411, 164683, 67806])],
        )
        big_group = ET.fromstring(render(big))
        bar_texts = [t.text for t in big_group.findall(".//*[@id='trade-vol-bars']/text")]
        self.assertEqual(bar_texts, ["176,411", "164,683", "67,806"])
        tick_texts = [t.text for t in big_group.findall(".//*[@id='trade-vol-value-axis']/text")]
        self.assertTrue(any("," in t for t in tick_texts), tick_texts)

        # Mismatched point_colors length is rejected.
        bad = dict(spec, series=[dict(name="Rate", values=[1, 2, 3, 4], point_colors=["#0F766E", "#C0392B"])])
        code, _, err = _cli("render", "--input", "-", stdin=json.dumps(bad))
        self.assertEqual(code, 2)
        self.assertIn("point_colors", err)
