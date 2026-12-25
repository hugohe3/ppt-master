"""Native chart export follows the fallback drawing: order, markers, fills, spacing."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_to_pptx.native_objects.chart_data import _chart_data  # noqa: E402
from svg_to_pptx.native_objects.chart_style import (  # noqa: E402
    _inferred_bar_gap_width,
    _inferred_bar_overlap,
    _inferred_cross_between,
    _native_chart_chrome_warnings,
)
from svg_to_pptx.native_objects.chart_xml import _chart_xml  # noqa: E402
from pptx_to_svg.chart_to_svg import (  # noqa: E402
    _UnsupportedChart,
    _cache_point_values,
    _category_payload,
    _numeric_cache_values,
)
from pptx_to_svg.emu_units import NS, Xfrm  # noqa: E402
from pptx_to_svg.ooxml_loader import PartRef  # noqa: E402
from pptx_to_svg.normalized_chart_svg import render_normalized_chart_svg  # noqa: E402
from pptx_to_svg.shape_walker import GRAPHIC, ShapeNode  # noqa: E402
from pptx_to_svg.slide_to_svg import AssemblyContext, _convert_graphic_fallback  # noqa: E402
from svg_authoring_view import _render_projection  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"


def _marker(fallback: str) -> ET.Element:
    svg = ET.fromstring(
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
        '<g id="chart" data-pptx-replace-with="chart">'
        '<metadata type="application/json">{}</metadata>'
        f"{fallback}</g></svg>"
    )
    return svg.find(f"{{{SVG_NS}}}g")


def _render(payload: dict, fallback: str = "") -> str:
    elem = _marker(fallback)
    return _chart_xml(
        elem,
        payload,
        chart_rels_id="rId1",
        chart_data=_chart_data(payload),
        chart_bounds=(0, 0, 12192000, 6858000),
    ).decode("utf-8")


def _bar_payload(**extra: object) -> dict:
    payload = {
        "type": "bar",
        "categories": ["A", "B", "C"],
        "series": [{"name": "S", "values": [1, 2, 3]}],
    }
    payload.update(extra)
    return payload


class ChartImportTests(unittest.TestCase):
    def test_sparse_cache_preserves_missing_indices(self) -> None:
        cache = ET.fromstring(
            '<c:numCache xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart">'
            '<c:ptCount val="5"/><c:pt idx="3"><c:v>2.5</c:v></c:pt>'
            '<c:pt idx="1"><c:v>1</c:v></c:pt></c:numCache>'
        )
        self.assertEqual(_cache_point_values(cache), [None, "1", None, "2.5", None])
        self.assertEqual(_numeric_cache_values(cache), [None, 1, None, 2.5, None])

    def test_exported_line_gaps_survive_category_import(self) -> None:
        payload = {
            "type": "line", "categories": ["A", "B", "C", "D"],
            "series": [{"name": "S", "values": [1, None, 3, None]}],
        }
        chart = ET.fromstring(_render(payload)).find(
            ".//{http://schemas.openxmlformats.org/drawingml/2006/chart}lineChart"
        )
        imported = _category_payload(chart, "line", Xfrm(0, 0, 400, 200))
        self.assertEqual(imported["categories"], payload["categories"])
        self.assertEqual(imported["series"], payload["series"])

    def test_invalid_cache_indices_and_counts_remain_rejected(self) -> None:
        for contents in (
            '<c:ptCount val="1"/><c:pt idx="1"><c:v>2</c:v></c:pt>',
            '<c:ptCount val="2"/><c:pt idx="0"/><c:pt idx="0"/>',
            '<c:ptCount val="2"/><c:pt idx="-1"/>',
            '<c:ptCount val="-1"/>',
            '<c:ptCount val="bad"/>',
        ):
            with self.subTest(contents=contents):
                cache = ET.fromstring(
                    '<c:numCache xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart">'
                    f'{contents}</c:numCache>'
                )
                with self.assertRaises(_UnsupportedChart):
                    _cache_point_values(cache)

    def test_normalized_chart_preview_keeps_gaps(self) -> None:
        payload = {
            "type": "line", "x": 0, "y": 0, "width": 400, "height": 200,
            "categories": ["A", "B", "C", "D", "E", "F"],
            "series": [{"name": "S", "values": [None, 1, 2, None, 4, None]}],
            "line_style": "lineMarker",
        }
        rendered = render_normalized_chart_svg(payload, [])
        self.assertIsNotNone(rendered)
        root = ET.fromstring(f'<svg xmlns="{SVG_NS}">{rendered}</svg>')
        lines = root.findall(f'.//{{{SVG_NS}}}polyline')
        self.assertEqual([len(line.get("points").split()) for line in lines], [2])
        self.assertEqual(len(root.findall(f'.//{{{SVG_NS}}}circle')), 3)
        for chart_type in ("area", "bar", "column"):
            with self.subTest(type=chart_type):
                self.assertIsNotNone(render_normalized_chart_svg({**payload, "type": chart_type}, []))
        combo = {**payload, "type": "combo", "plots": [{"type": "line", "series": payload["series"]}]}
        self.assertIsNotNone(render_normalized_chart_svg(combo, []))

    def test_unsupported_graphic_placeholder_can_publish_authoring_projection(self) -> None:
        xml = ET.fromstring(
            f'<p:graphicFrame xmlns:p="{NS["p"]}" xmlns:a="{NS["a"]}">'
            '<a:graphic><a:graphicData '
            'uri="http://schemas.openxmlformats.org/drawingml/2006/chart"/>'
            '</a:graphic></p:graphicFrame>'
        )
        node = ShapeNode(GRAPHIC, xml, Xfrm(20, 20, 200, 100), name="unsupported", spid="2")
        ctx = AssemblyContext(
            palette=None, pkg=None,
            slide_part=PartRef("ppt/slides/slide1.xml", ET.Element("slide")),
            render_graphic_previews=False,
        )
        fallback = _convert_graphic_fallback(node, ctx, top_level=True)
        self.assertIn("unsupported-chart-reference", fallback)
        self.assertIn("[chart]", fallback)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "slide.svg"
            source.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 400 200">{fallback}</svg>',
                encoding="utf-8",
            )
            _, rendered, _ = _render_projection(source, Path(tmp) / "authoring.svg")
            root = ET.fromstring(rendered)
            self.assertTrue(root.get("font-family"))
            self.assertIn("[chart]", "".join(root.itertext()))


class NumberFormatTests(unittest.TestCase):
    def test_quoted_literal_prefix_and_suffix_render_without_scaling(self) -> None:
        from svg_to_pptx.native_objects.chart_style import _format_number_like_excel

        self.assertEqual(_format_number_like_excel(34.5, '0.0"%"'), '34.5%')
        self.assertEqual(_format_number_like_excel(0.345, '0.0%'), '34.5%')
        self.assertEqual(_format_number_like_excel(12345, '"$"#,##0'), '$12,345')
        self.assertIsNone(_format_number_like_excel(3, 'yyyy'))


class ChartExPayloadGuardTests(unittest.TestCase):
    def test_chartex_rejects_unrepresented_classic_titles_and_style(self) -> None:
        for kind in ("treemap", "sunburst", "histogram", "pareto", "waterfall", "funnel", "boxWhisker"):
            payload = {"type": kind, "series": [{"name": "Revenue", "values": [3, 4]}]}
            if kind not in {"histogram", "boxWhisker"}:
                payload["categories"] = ["A", "B"]
            self.assertEqual(_chart_data(payload)["kind"], "chartex")
            for scope, key, value in (
                ("", "axis_titles", {"value": "USD"}),
                ("style", "plot_area_fill", "#123456"),
                ("style", "grid_color", "#123456"),
                ("style", "axisTitles", {"category": "Month"}),
                ("", "valueAxisTitle", "Revenue"),
                ("", "plotBackground", "#abcdef"),
                ("", "gridlineColor", "#abcdef"),
            ):
                extra = {key: value}
                if scope:
                    extra = {scope: extra}
                with self.subTest(kind=kind, key=key), self.assertRaisesRegex(
                    RuntimeError, rf"{key}.*classic charts only",
                ):
                    _chart_data({**payload, **extra})

    def test_chartex_refuses_a_classic_axes_block(self) -> None:
        from svg_to_pptx.native_objects.chart_data import _chart_data

        payload = {
            "type": "waterfall",
            "categories": ["Start", "Step", "End"],
            "values": [10, 5, 15],
            "axes": {"value": {"kind": "value", "minimum": 0, "maximum": 24}},
        }
        with self.assertRaises(RuntimeError) as caught:
            _chart_data(payload)
        self.assertIn("classic charts only", str(caught.exception))
        payload.pop("axes")
        self.assertEqual(_chart_data(payload)["kind"], "chartex")


class ClassicSeriesStyleTests(unittest.TestCase):
    def test_bubble_fill_preserves_the_outline_and_other_series(self) -> None:
        points = {"x": [110, 108], "y": [100, 80], "size": [95, 95]}
        payload = {"type": "bubble", "series": [dict(points, fill_opacity=0.52), points]}
        chart = ET.fromstring(_render(payload))
        first, second = chart.findall(".//{*}bubbleChart/{*}ser")
        alpha = first.find("{*}spPr/{*}solidFill/{*}srgbClr/{*}alpha")
        self.assertEqual(alpha.get("val"), "52000")
        self.assertIsNone(first.find("{*}spPr/{*}ln//{*}alpha"))
        self.assertIsNone(second.find("{*}spPr//{*}alpha"))
        alias = {"type": "bubble", "series": [{"points": [[1, 2, 3]], "fillOpacity": 0}]}
        self.assertEqual(_chart_data(alias)["series"][0]["fill_opacity"], 0)
        alias["series"][0]["fill_opacity"] = 1
        with self.assertRaisesRegex(RuntimeError, "fillOpacity"):
            _chart_data(alias)
        for bad in (-0.01, 1.01, True):
            with self.subTest(bad=bad), self.assertRaisesRegex(RuntimeError, "fill_opacity"):
                _chart_data({"type": "bubble", "series": [dict(points, fill_opacity=bad)]})
        with self.assertRaisesRegex(RuntimeError, "fill_opacity"):
            _chart_data({"type": "scatter", "series": [{"x": [1], "y": [2], "fill_opacity": 0.52}]})

    def test_rejects_series_style_fields_the_chart_does_not_render(self) -> None:
        for key, value, kinds in (
            ("point_colors", ["#abcdef"] * 3, ("area", "radar", "radarMarkers", "radarFilled")),
            ("line_width", 2, ("column", "bar")),
            ("fill_opacity", 0, ("bar", "column", "line", "pie", "doughnut", "pieOfPie", "radar")),
        ):
            for kind in kinds:
                with self.subTest(kind=kind, key=key), self.assertRaisesRegex(RuntimeError, key):
                    _chart_data(_bar_payload(type=kind, series=[{"values": [1, 2, 3], key: value}]))
        with self.assertRaisesRegex(RuntimeError, "point_colors"):
            _chart_data(_bar_payload(type="area", pointColors=["#abcdef"] * 3))

    def test_combo_normalizes_plot_type_before_checking_series_style(self) -> None:
        chart = {"type": "combo", "categories": ["A", "B"]}
        area = {"type": "line", "area_fill": True, "values": [1, 2], "fillOpacity": 0.3, "lineWidth": 2}
        line = {"type": "line", "values": [3, 4], "line_width": 3, "pointColors": [None, "#123456"]}
        data = _chart_data({**chart, "series": [area, line]})
        self.assertEqual([plot["type"] for plot in data["plots"]], ["area", "line"])
        self.assertEqual(data["series"][0]["fill_opacity"], 0.3)
        self.assertEqual(data["series"][1]["line_width"], 3)
        for kind, key, value in (
            ("column", "line_width", 2), ("line", "fill_opacity", 0.4),
            ("area", "point_colors", ["#123456", "#abcdef"]),
        ):
            item = {"values": [4, 5], key: value}
            with self.subTest(kind=kind, key=key):
                with self.assertRaisesRegex(RuntimeError, key):
                    _chart_data({**chart, "series": [line, {"type": kind, **item}]})
                with self.assertRaisesRegex(RuntimeError, key):
                    _chart_data({**chart, "plots": [{"type": kind, "series": [item]}]})


class CategoryOrderTests(unittest.TestCase):
    def test_secondary_rank_axis_reverses_without_moving_hidden_baseline(self) -> None:
        xml = _render({
            "type": "combo", "categories": ["A", "B"],
            "plots": [
                {"type": "column", "series": [{"values": [4, 3]}]},
                {"type": "line", "axis": "secondary", "series": [{"values": [1, 2]}]},
            ],
            "axes": {"secondary_value": {"minimum": 0, "maximum": 3, "reverse": True}},
        })
        root = ET.fromstring(xml)
        self.assertEqual(
            [ax.get("val") for ax in root.findall(".//{*}valAx/{*}scaling/{*}orientation")],
            ["minMax", "maxMin"],
        )
        self.assertEqual(root.findall(".//{*}catAx/{*}crosses")[-1].get("val"), "autoZero")

    def test_pie_cache_needs_a_visible_label_carrier(self) -> None:
        fallback = _marker('<g id="legend"><text>Apr</text><text>May</text></g>')
        for kind in ("pie", "doughnut", "pieOfPie"):
            with self.subTest(kind=kind):
                payload = {"type": kind, "categories": ["Apr", "May"], "series": [{"values": [2, 3]}]}
                self.assertIn("'Apr', 'May'", " ".join(_native_chart_chrome_warnings(fallback, payload)))
                for labels in ({"notes": ["Apr", "May"]}, {"show_legend": True}):
                    self.assertEqual(_native_chart_chrome_warnings(fallback, {**payload, **labels}), [])

    def test_hidden_category_axis_uses_visible_point_labels_only(self) -> None:
        payload = _bar_payload(axes={"category": {"label_position": "none"}})
        fallback = _marker("<text>A</text>")
        self.assertIn("visible text not projected", " ".join(_native_chart_chrome_warnings(fallback, payload)))
        payload["data_labels"] = {"show_category": True}
        self.assertEqual(_native_chart_chrome_warnings(fallback, payload), [])

    def test_negative_bubble_sizes_are_reserved_for_source_charts(self) -> None:
        from svg_to_pptx.native_objects.chart_data import validate_chart_payload

        for data in ({"points": [[1, 2, -3]]}, {"x": [1], "y": [2], "size": [-3]}):
            payload = {"type": "bubble", "series": [data]}
            with self.subTest(data=data):
                with self.assertRaisesRegex(RuntimeError, "non-negative"):
                    _chart_data(payload)
                validate_chart_payload(payload)
                self.assertEqual(_chart_data(payload, preserve_source=True)["series"][0]["sizes"], [-3])

    def test_bar_categories_read_top_down_with_value_axis_at_bottom(self) -> None:
        xml = _render(_bar_payload())
        cat_ax = xml[xml.index("<c:catAx>"):xml.index("</c:catAx>")]
        val_ax = xml[xml.index("<c:valAx>"):xml.index("</c:valAx>")]
        self.assertIn('<c:orientation val="maxMin"/>', cat_ax)
        self.assertIn('<c:crosses val="autoZero"/>', cat_ax)
        self.assertIn('<c:axPos val="b"/>', val_ax)
        self.assertIn('<c:crosses val="max"/>', val_ax)

    def test_bar_reverse_false_restores_bottom_up_order(self) -> None:
        xml = _render(_bar_payload(axes={"category": {"reverse": False}}))
        cat_ax = xml[xml.index("<c:catAx>"):xml.index("</c:catAx>")]
        val_ax = xml[xml.index("<c:valAx>"):xml.index("</c:valAx>")]
        self.assertIn('<c:orientation val="minMax"/>', cat_ax)
        self.assertIn('<c:crosses val="autoZero"/>', val_ax)

    def test_column_value_axis_on_the_right_crosses_at_the_last_category(self) -> None:
        payload = _bar_payload(type="column", axes={"value": {"position": "right"}})
        xml = _render(payload)
        val_ax = xml[xml.index("<c:valAx>"):xml.index("</c:valAx>")]
        self.assertIn('<c:axPos val="r"/>', val_ax)
        self.assertIn('<c:crosses val="max"/>', val_ax)

    def test_combo_secondary_axes_keep_their_crossing(self) -> None:
        payload = {
            "type": "combo",
            "categories": ["A", "B"],
            "plots": [
                {"type": "column", "series": [{"name": "C", "values": [1, 2]}]},
                {"type": "line", "axis": "secondary", "series": [{"name": "L", "values": [3, 4]}]},
            ],
        }
        xml = _render(payload)
        crossings = [
            xml[idx:idx + 60]
            for idx in range(len(xml))
            if xml.startswith("<c:crosses", idx)
        ]
        self.assertEqual(len(crossings), 4)
        self.assertIn("autoZero", crossings[2])
        self.assertIn("max", crossings[3])

    def test_fallback_order_warning_names_the_expected_reverse(self) -> None:
        payload = _bar_payload(axes={"category": {"reverse": False}})
        fallback = (
            '<text x="10" y="20">A</text><text x="10" y="80">C</text>'
        )
        warnings = _native_chart_chrome_warnings(_marker(fallback), payload)
        self.assertTrue(any("axes.category.reverse: true" in item for item in warnings))
        self.assertEqual(_native_chart_chrome_warnings(_marker(fallback), _bar_payload()), [])


class LineMarkerTests(unittest.TestCase):
    def test_marker_palette_uses_emitted_defaults_and_explicit_nulls(self) -> None:
        payload = _bar_payload(
            type="line", line_style="lineMarker", colors=["#ABCDEF"],
            series=[{"values": [1, 2, 3]}, {"values": [4, 5, 6]}],
        )
        fallback = _marker('<circle cx="10" cy="10" r="5" fill="#ED7D31"/>')
        self.assertEqual(_native_chart_chrome_warnings(fallback, payload), [])
        self.assertIn('val="ED7D31"', _render(payload))
        for series in payload["series"]:
            series["point_colors"] = [None, None, None]
        self.assertIn("point marker(s)", " ".join(_native_chart_chrome_warnings(fallback, payload)))
        self.assertEqual(_render(payload).count('<c:dPt><c:idx val="0"/><c:marker><c:symbol val="none"/>'), 2)

    def test_line_marker_style_writes_sized_coloured_markers(self) -> None:
        payload = {
            "type": "line",
            "line_style": "lineMarker",
            "marker_size": 10,
            "categories": ["A", "B"],
            "series": [{"name": "S", "values": [1, 2]}],
            "style": {"colors": ["#111111"]},
        }
        xml = _render(payload)
        self.assertIn('<c:marker><c:symbol val="circle"/><c:size val="8"/>', xml)
        self.assertIn('<a:srgbClr val="111111"/></a:solidFill><a:ln>', xml)

    def test_point_colors_mark_single_points_and_leave_null_bare(self) -> None:
        payload = {
            "type": "line",
            "categories": ["A", "B", "C"],
            "series": [{
                "name": "S",
                "values": [1, 2, 3],
                "point_colors": [None, None, "#C8102E"],
            }],
        }
        xml = _render(payload)
        self.assertEqual(xml.count("<c:dPt>"), 3)
        self.assertIn(
            '<c:dPt><c:idx val="2"/><c:marker><c:symbol val="circle"/>'
            '<c:spPr><a:solidFill><a:srgbClr val="C8102E"/>',
            xml,
        )
        self.assertIn('<c:dPt><c:idx val="0"/><c:marker><c:symbol val="none"/>', xml)

    def test_bar_point_colors_still_require_colours(self) -> None:
        payload = _bar_payload(series=[{"name": "S", "values": [1, 2, 3], "point_colors": [None, "#111111", "#222222"]}])
        with self.assertRaises(RuntimeError):
            _chart_data(payload)

    def test_marker_warning_fires_only_without_markers(self) -> None:
        fallback = '<circle cx="10" cy="10" r="5" fill="#C8102E"/>'
        payload = {
            "type": "line",
            "categories": ["A", "B"],
            "series": [{"name": "S", "values": [1, 2]}],
            "style": {"colors": ["#111111"]},
        }
        warnings = _native_chart_chrome_warnings(_marker(fallback), payload)
        self.assertEqual(len(warnings), 2)
        self.assertIn("point marker(s)", warnings[0])
        self.assertIn("#C8102E", warnings[1])
        payload["series"][0]["point_colors"] = [None, "#C8102E"]
        self.assertEqual(_native_chart_chrome_warnings(_marker(fallback), payload), [])


class GapAndFillTests(unittest.TestCase):
    def test_wide_bar_cannot_become_a_chart_background(self) -> None:
        fallback = (
            '<rect x="0" y="130" width="140" height="130" fill="#4472C4"/>'
            '<rect x="160" y="0" width="140" height="260" fill="#4472C4"/>'
        )
        area = ET.fromstring(_render(_bar_payload(), fallback)).find("{*}spPr")
        self.assertIsNotNone(area.find("{*}noFill"))
        panel = '<rect width="300" height="260" fill="#123456"/>'
        area = ET.fromstring(_render(_bar_payload(), panel + fallback)).find("{*}spPr")
        self.assertEqual(area.find("{*}solidFill/{*}srgbClr").get("val"), "123456")

    def test_null_values_leave_gaps_in_the_cache(self) -> None:
        payload = {
            "type": "line",
            "categories": ["A", "B", "C"],
            "series": [{"name": "S", "values": [1, None, 3]}],
        }
        xml = _render(payload)
        num_cache = xml[xml.index("<c:numCache>"):xml.index("</c:numCache>")]
        self.assertIn('<c:ptCount val="3"/><c:pt idx="0"><c:v>1</c:v></c:pt><c:pt idx="2">', num_cache)
        self.assertNotIn('<c:pt idx="1">', num_cache)
        self.assertIn('<c:dispBlanksAs val="gap"/>', xml)

    def test_all_null_series_is_rejected(self) -> None:
        payload = {
            "type": "line",
            "categories": ["A", "B"],
            "series": [{"name": "S", "values": [None, None]}],
        }
        with self.assertRaises(RuntimeError):
            _chart_data(payload)

    def test_area_has_no_outline_unless_line_width_is_set(self) -> None:
        payload = {
            "type": "area",
            "categories": ["A", "B"],
            "series": [{"name": "S", "values": [1, 2], "fill_opacity": 0.14}],
            "style": {"colors": ["#111111"]},
        }
        xml = _render(payload)
        self.assertIn('<a:alpha val="14000"/>', xml)
        self.assertIn("<a:ln><a:noFill/></a:ln>", xml[xml.index("<c:ser>"):xml.index("</c:ser>")])
        payload["series"][0]["line_width"] = 3
        xml = _render(payload)
        self.assertIn('<a:ln w="28575">', xml[xml.index("<c:ser>"):xml.index("</c:ser>")])

    def test_area_sharing_requires_explicit_matching_plots(self) -> None:
        payload = {"type": "combo", "categories": ["A", "B"], "plots": [
            {"type": kind, "series": [{"name": "S", "values": [1, 2]}]} for kind in ("area", "line")
        ]}
        self.assertIn("Sheet1!$C$2:$C$3", _render(payload))
        payload["share_area_data"] = True
        payload["plots"][1]["series"][0]["values"][0] = 3
        with self.assertRaisesRegex(RuntimeError, "share_area_data"):
            _chart_data(payload)

    def test_area_warnings_report_translucency_and_overlaid_lines(self) -> None:
        fallback = (
            '<path d="M0 0 L10 10 L20 0 Z" fill="#111111" fill-opacity="0.14"/>'
            '<polyline points="0,0 10,10 20,0" fill="none" stroke="#111111"/>'
        )
        payload = {
            "type": "area",
            "categories": ["A", "B", "C"],
            "series": [{"name": "S", "values": [1, 2, 1]}],
        }
        warnings = _native_chart_chrome_warnings(_marker(fallback), payload)
        self.assertEqual(len(warnings), 2)
        self.assertIn("fill-opacity 0.14", warnings[0])
        self.assertIn('type "combo"', warnings[1])


class SpacingTests(unittest.TestCase):
    def test_explicit_gap_width_and_overlap_are_written(self) -> None:
        xml = _render(_bar_payload(type="column", gap_width=60, overlap=-20))
        self.assertIn('<c:gapWidth val="60"/><c:overlap val="-20"/>', xml)

    def test_gap_width_is_read_from_fallback_columns(self) -> None:
        payload = _bar_payload(
            type="column",
            plot_area={"x": 0, "y": 0, "width": 300, "height": 100},
        )
        fallback = (
            '<rect x="20" y="50" width="60" height="50" fill="#111111"/>'
            '<rect x="120" y="30" width="60" height="70" fill="#111111"/>'
            '<rect x="220" y="10" width="60" height="90" fill="#111111"/>'
        )
        elem = _marker(fallback)
        chart_data = _chart_data(payload)
        self.assertEqual(_inferred_bar_gap_width(elem, chart_data), 67)
        self.assertIn('<c:gapWidth val="67"/>', _render(payload, fallback))

    def test_overlap_is_read_from_clustered_bars(self) -> None:
        payload = {
            "type": "bar",
            "categories": ["A", "B"],
            "series": [{"name": "S1", "values": [1, 2]}, {"name": "S2", "values": [2, 3]}],
            "plot_area": {"x": 0, "y": 0, "width": 200, "height": 100},
        }
        fallback = (
            '<rect x="0" y="10" width="100" height="20" fill="#111111"/>'
            '<rect x="0" y="34" width="120" height="20" fill="#222222"/>'
            '<rect x="0" y="60" width="80" height="20" fill="#111111"/>'
            '<rect x="0" y="84" width="140" height="20" fill="#222222"/>'
        )
        chart_data = _chart_data(payload)
        self.assertEqual(_inferred_bar_overlap(_marker(fallback), chart_data), -20)

    def test_cross_between_follows_the_fallback_start(self) -> None:
        payload = {
            "type": "line",
            "categories": ["A", "B", "C", "D"],
            "series": [{"name": "S", "values": [1, 2, 3, 4]}],
            "plot_area": {"x": 100, "y": 0, "width": 400, "height": 100},
        }
        chart_data = _chart_data(payload)
        centred = '<polyline points="150,10 250,20 350,30 450,40" fill="none" stroke="#111111"/>'
        edged = '<polyline points="100,10 233,20 366,30 500,40" fill="none" stroke="#111111"/>'
        self.assertEqual(_inferred_cross_between(_marker(centred), chart_data), "between")
        self.assertEqual(_inferred_cross_between(_marker(edged), chart_data), "midCat")
        self.assertIn('<c:crossBetween val="midCat"/>', _render(payload, edged))
        self.assertIn('<c:crossBetween val="between"/>', _render(payload))

    def test_axis_text_colour_font_and_size_are_per_axis(self) -> None:
        payload = _bar_payload(axes={
            "category": {"color": "#1A1A1A"},
            "value": {"color": "#6E6E6E", "font_family": "Arial", "font_size": 16},
        })
        xml = _render(payload)
        cat_ax = xml[xml.index("<c:catAx>"):xml.index("</c:catAx>")]
        val_ax = xml[xml.index("<c:valAx>"):xml.index("</c:valAx>")]
        self.assertIn('<a:srgbClr val="1A1A1A"/>', cat_ax)
        self.assertIn('sz="1200"', val_ax)
        self.assertIn('<a:srgbClr val="6E6E6E"/>', val_ax)
        self.assertIn('<a:latin typeface="Arial"/>', val_ax)
        with self.assertRaises(RuntimeError):
            _chart_data(_bar_payload(axes={"value": {"color": "grey-ish"}}))

    def test_tick_marks_default_to_none_and_accept_out(self) -> None:
        self.assertIn('<c:majorTickMark val="none"/>', _render(_bar_payload()))
        xml = _render(_bar_payload(axes={"value": {"tick_marks": "out"}}))
        val_ax = xml[xml.index("<c:valAx>"):xml.index("</c:valAx>")]
        self.assertIn('<c:majorTickMark val="out"/>', val_ax)


class CompanionPlacementTests(unittest.TestCase):
    def test_svg_first_companion_may_carry_only_its_width(self) -> None:
        import json
        import re
        import tempfile

        from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes
        from svg_to_pptx.drawingml.utils import px_to_emu
        from svg_to_pptx.native_objects.fallback_hash import stamp_native_fallback_baseline

        payload = {
            "x": 100, "y": 100, "width": 600, "height": 300,
            "name": "chart-note",
            "type": "column",
            "categories": ["A", "B"],
            "series": [{"name": "S", "values": [1, 2]}],
            "plot_area": {"x": 140, "y": 130, "width": 540, "height": 250},
            "style": {"colors": ["#111111"], "text_color": "#111111"},
            # Only the width is authored; x/y/height come from the fallback text.
            "notes": [{"text": "Unit note", "width": 200, "font_size": 18}],
        }
        svg = (
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
            '<g id="chart-note" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
            '<rect x="140" y="130" width="540" height="250" fill="#FFFFFF"/>'
            '<text x="140" y="120" font-size="18" fill="#111111">Unit note</text>'
            '<text x="410" y="400" font-size="18" fill="#111111">A</text>'
            '<text x="410" y="400" font-size="18" fill="#111111">B</text>'
            "</g></svg>"
        )
        root = ET.fromstring(svg)
        stamp_native_fallback_baseline(root.find(f"{{{SVG_NS}}}g"), document_root=root)
        svg = ET.tostring(root, encoding="unicode")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "01.svg"
            path.write_text(svg, encoding="utf-8")
            slide_xml, *_ = convert_svg_to_slide_shapes(
                path, resource_root=Path(tmp), native_objects=True,
            )
        note = slide_xml[slide_xml.index("Chart Note"):]
        off_x = int(re.search(r'<a:off x="(\d+)" y="\d+"/>', note).group(1))
        off_y = int(re.search(r'<a:off x="\d+" y="(\d+)"/>', note).group(1))
        ext_cx = int(re.search(r'<a:ext cx="(\d+)" cy="\d+"/>', note).group(1))
        ext_cy = int(re.search(r'<a:ext cx="\d+" cy="(\d+)"/>', note).group(1))
        self.assertEqual(ext_cx, px_to_emu(200))
        self.assertEqual(off_x, px_to_emu(140))
        self.assertEqual(off_y + ext_cy, px_to_emu(120 + 18 * 0.25))

    def test_svg_first_companion_sits_on_the_fallback_baseline(self) -> None:
        import json
        import re
        import tempfile

        from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes

        payload = {
            "x": 100, "y": 100, "width": 600, "height": 300,
            "name": "chart-note",
            "type": "column",
            "categories": ["A", "B"],
            "series": [{"name": "S", "values": [1, 2]}],
            "plot_area": {"x": 140, "y": 130, "width": 540, "height": 250},
            "style": {"colors": ["#111111"], "text_color": "#111111"},
            # y copied from the SVG baseline: without fallback anchoring the
            # box would start at the baseline and cover the plot top.
            "notes": [{"text": "Unit note", "x": 140, "y": 120, "width": 200, "height": 24, "font_size": 18}],
        }
        svg = (
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
            '<g id="chart-note" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
            '<rect x="140" y="130" width="540" height="250" fill="#FFFFFF"/>'
            '<text x="140" y="120" font-size="18" fill="#111111">Unit note</text>'
            '<text x="410" y="400" font-size="18" fill="#111111">A</text>'
            '<text x="410" y="400" font-size="18" fill="#111111">B</text>'
            "</g></svg>"
        )
        from svg_to_pptx.native_objects.fallback_hash import stamp_native_fallback_baseline

        root = ET.fromstring(svg)
        stamp_native_fallback_baseline(root.find(f"{{{SVG_NS}}}g"), document_root=root)
        svg = ET.tostring(root, encoding="unicode")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "01.svg"
            path.write_text(svg, encoding="utf-8")
            slide_xml, *_ = convert_svg_to_slide_shapes(
                path,
                resource_root=Path(tmp),
                native_objects=True,
            )
        from svg_to_pptx.drawingml.utils import px_to_emu

        note = slide_xml[slide_xml.index("Chart Note"):]
        off_y = int(re.search(r'<a:off x="\d+" y="(\d+)"/>', note).group(1))
        ext_cy = int(re.search(r'<a:ext cx="\d+" cy="(\d+)"/>', note).group(1))
        # bottom edge = baseline 120px + 0.25em; box 1.6em tall, bottom anchored
        self.assertEqual(off_y + ext_cy, px_to_emu(120 + 18 * 0.25))
        self.assertEqual(ext_cy, px_to_emu(18 * 1.6))
        self.assertIn('anchor="b"', note[:note.index("</a:bodyPr>") + 1] if "</a:bodyPr>" in note else note[:900])


class FrameGrowthTests(unittest.TestCase):
    def test_frame_grows_below_the_plot_to_hold_value_axis_labels(self) -> None:
        from svg_to_pptx.native_objects import _grow_chart_frame_for_axis_labels

        payload = {"type": "bar", "categories": ["A"], "series": [{"name": "S", "values": [1]}],
                   "plot_area": {"x": 50, "y": 120, "width": 400, "height": 250}}
        bounds = (0, 100 * 9525, 500 * 9525, 300 * 9525)  # frame bottom 400, plot bottom 370
        grown = _grow_chart_frame_for_axis_labels(_chart_data(payload), bounds, axis_font_px=20)
        self.assertEqual(grown, (0, 100 * 9525, 500 * 9525, 310 * 9525))  # bottom 370 + 40
        roomy = (0, 100 * 9525, 500 * 9525, 320 * 9525)
        self.assertEqual(_grow_chart_frame_for_axis_labels(_chart_data(payload), roomy, axis_font_px=20), roomy)

    def test_frame_grows_above_for_a_top_axis_and_not_for_hidden_labels(self) -> None:
        from svg_to_pptx.native_objects import _grow_chart_frame_for_axis_labels

        base = {"type": "column", "categories": ["A"], "series": [{"name": "S", "values": [1]}],
                "plot_area": {"x": 50, "y": 120, "width": 400, "height": 250}}
        bounds = (0, 100 * 9525, 500 * 9525, 300 * 9525)  # plot top 120, frame top 100
        top = _chart_data({**base, "axes": {"category": {"position": "top"}}})
        self.assertEqual(_grow_chart_frame_for_axis_labels(top, bounds, axis_font_px=20),
                         (0, 80 * 9525, 500 * 9525, 320 * 9525))
        hidden = _chart_data({**base, "axes": {"category": {"label_position": "none"}}})
        self.assertEqual(_grow_chart_frame_for_axis_labels(hidden, bounds, axis_font_px=20), bounds)
        pie = _chart_data({"type": "pie", "categories": ["A"], "series": [{"name": "S", "values": [1]}],
                           "plot_area": {"x": 50, "y": 120, "width": 400, "height": 250}})
        self.assertEqual(_grow_chart_frame_for_axis_labels(pie, bounds, axis_font_px=20), bounds)

    def test_line_data_label_position_rejects_best_fit_and_supports_cardinal_positions(self) -> None:
        import xml.etree.ElementTree as ET
        from pptx_to_svg.chart_to_svg import _data_label_position_payload
        from svg_to_pptx.native_objects.chart_data import validate_data_label_position
        from svg_to_pptx.native_objects.chart_xml import _data_labels_xml

        # PowerPoint rejects bestFit on c:lineChart (valid only on pie charts).
        for bad in ("best_fit", "bestFit"):
            with self.assertRaisesRegex(RuntimeError, "above, below, center, left, right"):
                validate_data_label_position(bad, "line", "standard")

        expected = {
            "above": "t",
            "below": "b",
            "center": "ctr",
            "left": "l",
            "right": "r",
        }
        for name, ooxml_val in expected.items():
            validate_data_label_position(name, "line", "standard")
            xml = _data_labels_xml(
                {"show_value": True, "position": name},
                chart_type="line",
                grouping="standard",
                point_count=2,
                font_size=1000,
                default_color="#333333",
                default_font_face="Arial",
            )
            self.assertIn(f'<c:dLblPos val="{ooxml_val}"/>', xml)
            owner = ET.fromstring(
                f'<c:dLbls xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart">'
                f'<c:dLblPos val="{ooxml_val}"/></c:dLbls>'
            )
            self.assertEqual(_data_label_position_payload(owner), name)


if __name__ == "__main__":
    unittest.main()
