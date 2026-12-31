"""Native chart export follows the fallback drawing: order, markers, fills, spacing."""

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
                if kind == "waterfall" and key in {"grid_color", "gridlineColor"}:
                    self.assertEqual(_chart_data({**payload, **extra})["type"], "waterfall")
                    continue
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
    def test_radar_colors_follow_data_geometry_before_paint_order(self) -> None:
        from svg_to_pptx.native_objects import (
            native_object_projection_warnings,
            validate_native_object_marker_with_warnings,
        )
        from svg_to_pptx.pptx_package.cli import _native_object_preflight_findings
        from visualization_layout import render
        from visualization_layout.verify_charts import verify_charts

        radar = render({
            "key": "rad", "type": "radar_chart", "frame": [60, 165, 560, 460], "style": "filled",
            "categories": ["A", "B", "C", "D"],
            "series": [{"name": "S1", "values": [4, 7, 6, 5]}, {"name": "S2", "values": [2, 5, 3, 8]}],
        })
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "01.svg"
            for edit in ("palette", "fill", "stroke", "winding", "zero-ends"):
                with self.subTest(edit=edit):
                    root = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{radar}</svg>')
                    marker = root[0]
                    area = marker.find("{*}g")
                    first, second = area.findall("{*}polygon")
                    if edit == "palette":
                        metadata = marker.find("{*}metadata")
                        payload = json.loads(metadata.text)
                        payload["style"]["colors"].reverse()
                        metadata.text = json.dumps(payload)
                    elif edit == "zero-ends":
                        metadata = marker.find("{*}metadata")
                        payload = json.loads(metadata.text)
                        payload["series"][0]["values"] = [0, 7, 6, 0]
                        metadata.text = json.dumps(payload)
                        ring = first.get("points").split()
                        area_box = payload["plot_area"]
                        cx = area_box["x"] + area_box["width"] / 2
                        cy = area_box["y"] + area_box["height"] / 2
                        ring[0] = ring[-1] = f"{cx},{cy}"
                        first.set("points", " ".join(ring))
                    elif edit == "winding":
                        ring = first.get("points").split()
                        first.set("points", " ".join(reversed(ring[1:] + ring[:1])))
                        area.remove(first)
                        area.append(first)
                    else:
                        first.set(edit, second.get(edit))
                    path.write_bytes(ET.tostring(root))
                    warnings = native_object_projection_warnings(marker, document_root=root)
                    verification = verify_charts(path, .5)
                    if edit in ("winding", "zero-ends"):
                        self.assertEqual(warnings, [])
                        self.assertEqual(verification["failed"], 0, verification)
                        continue
                    self.assertTrue(any("series 1" in w and "series color" in w for w in warnings), warnings)
                    self.assertEqual(verification["failed"], 1, verification)
                    self.assertIn("series color", verification["results"][0]["error"])
                    if edit == "palette":
                        reported = validate_native_object_marker_with_warnings(marker, document_root=root)
                        self.assertTrue(all("blocks --native-charts-and-tables" in w for w in reported), reported)
                        _, findings = _native_object_preflight_findings([path])
                        self.assertTrue(any("series 2" in w for _, _, w in findings), findings)

    def test_dominant_text_color_counts_visible_characters_across_tspans(self) -> None:
        from svg_to_pptx.native_objects.chart_style import _fallback_chart_colors

        for label in (
            '123456789',
            '1<tspan font-weight="bold">2</tspan>3<tspan>4</tspan>5<tspan>6</tspan>7<tspan>8</tspan>9',
        ):
            with self.subTest(label=label):
                marker = _marker(
                    '<text fill="#112233">Volume</text><text fill="#112233">Units</text>'
                    f'<text fill="#CC0000">      {label}     <tspan opacity="0">Hidden</tspan></text>'
                )
                self.assertEqual(_fallback_chart_colors(marker)["text_color"], "112233")
                warnings = _native_chart_chrome_warnings(marker, _bar_payload(style={"text_color": "#112233"}))
                self.assertFalse(any("style.text_color" in warning for warning in warnings))

    def test_projected_gradient_paints_match_export_beyond_visible_axis(self) -> None:
        from svg_to_pptx.drawingml.styles import build_gradient_fill, extract_gradient_stop_paints
        from svg_to_pptx.native_objects import native_object_projection_warnings
        from visualization_layout import render

        gradient = (
            '<linearGradient id="off" x1="101%" x2="110%" y1="0" y2="0">'
            '<stop offset="0" stop-color="#006F75" stop-opacity="0"/>'
            '<stop offset="1" stop-color="#006F75" stop-opacity="1"/></linearGradient>'
        )
        grad = ET.fromstring(gradient)
        self.assertEqual(extract_gradient_stop_paints(grad, .32), [("006F75", 0)] * 2)
        self.assertEqual(build_gradient_fill(grad, .32).count('<a:alpha val="0"/>'), 2)
        radar = render({
            "key": "rad", "type": "radar_chart", "frame": [60, 165, 560, 460], "style": "filled",
            "categories": ["A", "B", "C", "D"], "series": [{"name": "S1", "values": [4, 7, 6, 5]}],
        })
        root = ET.fromstring(f'<svg xmlns="{SVG_NS}"><defs>{gradient}</defs>{radar}</svg>')
        root[1].find("./{*}g/{*}polygon").set("fill", "url(#off)")
        warnings = native_object_projection_warnings(root[1], document_root=root)
        self.assertTrue(any("fill-opacity (0)" in msg for msg in warnings), warnings)
        # Gradients may shade the series color, which must be a visible stop.
        projected = root[0][0]
        projected.attrib.update(x1="0%", x2="100%")
        projected[0].set("stop-opacity", "1")
        projected[1].set("stop-color", "#045052")
        self.assertEqual(native_object_projection_warnings(root[1], document_root=root), [])
        projected[0].set("stop-color", "#CC3333")
        warnings = native_object_projection_warnings(root[1], document_root=root)
        self.assertTrue(any("fallback fill" in msg and "series color" in msg for msg in warnings), warnings)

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

    def test_radar_filled_preserves_fill_opacity_and_optional_outline(self) -> None:
        from pptx_to_svg.chart_to_svg import _payload_from_chart_xml
        from svg_to_pptx.native_objects import validate_native_object_marker_with_warnings
        from visualization_layout import render as render_visual

        payload = {
            "type": "radarFilled",
            "categories": ["A", "B", "C", "D"],
            "series": [
                {"name": "S1", "values": [4, 7, 6, 5], "fill_opacity": 0.32, "line_width": 2.5},
                {"name": "S2", "values": [2, 5, 3, 8], "fillOpacity": 0.4},
            ],
        }
        chart = ET.fromstring(_render(payload))
        first, second = chart.findall(".//{*}radarChart/{*}ser")
        self.assertEqual(first.find("{*}spPr/{*}solidFill/{*}srgbClr/{*}alpha").get("val"), "32000")
        self.assertIsNotNone(first.find("{*}spPr/{*}ln/{*}solidFill"))
        self.assertEqual(second.find("{*}spPr/{*}solidFill/{*}srgbClr/{*}alpha").get("val"), "40000")
        self.assertIsNotNone(second.find("{*}spPr/{*}ln/{*}noFill"))

        # Roundtrip import preserves fill_opacity, explicit outline width, transparent/auto strokes, and noFill.
        imported, _ = _payload_from_chart_xml(chart, Xfrm(0, 0, 500, 400), palette=None)
        self.assertAlmostEqual(imported["series"][0]["fill_opacity"], 0.32, places=2)
        self.assertAlmostEqual(imported["series"][0]["line_width"], 2.5, places=1)
        self.assertAlmostEqual(imported["series"][1]["fill_opacity"], 0.4, places=2)
        self.assertNotIn("line_width", imported["series"][1])
        import re as _re
        xml_str = _render(payload)
        xml_alpha0 = _re.sub(
            r'(<a:ln w="[^"]+"><a:solidFill><a:srgbClr val="[^"]+")/>',
            r'\1><a:alpha val="0"/></a:srgbClr>',
            xml_str, count=1,
        )
        imp_alpha0, _ = _payload_from_chart_xml(ET.fromstring(xml_alpha0), Xfrm(0, 0, 500, 400), palette=None)
        self.assertNotIn("line_width", imp_alpha0["series"][0])
        xml_auto = _re.sub(r'<a:ln w="23812">.*?</a:ln>', '<a:ln w="23812"/>', xml_str, count=1)
        imp_auto, _ = _payload_from_chart_xml(ET.fromstring(xml_auto), Xfrm(0, 0, 500, 400), palette=None)
        self.assertAlmostEqual(imp_auto["series"][0]["line_width"], 2.5, places=1)
        xml_nofill = _re.sub(r'<a:solidFill>.*?</a:solidFill>(?=<a:ln)', '<a:noFill/>', xml_str, count=1)
        imp_nf, _ = _payload_from_chart_xml(ET.fromstring(xml_nofill), Xfrm(0, 0, 500, 400), palette=None)
        self.assertEqual(imp_nf["series"][0]["fill_opacity"], 0.0)

        # SVG-first parity handles key="power-grid", exact DrawingML quantization, split strokes,
        # zero-width strokes, and zero fill-opacity without false positives or false negatives.
        from svg_to_pptx.native_objects import native_object_projection_warnings
        rf_svg = render_visual({
            "key": "power-grid", "type": "radar_chart", "frame": [60, 165, 560, 460], "style": "filled",
            "categories": ["A", "B", "C", "D"],
            "series": [{"name": "S1", "values": [4, 7, 6, 5]}, {"name": "S2", "values": [2, 5, 3, 8]}],
        })
        for field, value in (("fill_opacity", 1), ("fill_opacity", 0.28), ("line_width", 1.5), ("line_width", None)):
            doc = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
            marker = doc[0]
            meta = json.loads(marker.findtext(f"{{{SVG_NS}}}metadata"))
            if value is None:
                meta["series"][0].pop(field)
            else:
                meta["series"][0][field] = value
            marker.find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta)
            self.assertTrue(native_object_projection_warnings(marker, document_root=doc), (field, value))

        # stroke-width="0" with omitted line_width and split fill/stroke polygons produce zero warnings.
        doc_w0 = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
        m_w0 = doc_w0[0]
        meta_w0 = json.loads(m_w0.findtext(f"{{{SVG_NS}}}metadata"))
        for s in meta_w0["series"]:
            s.pop("line_width", None)
        m_w0.find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_w0)
        for poly in m_w0.findall(f".//{{{SVG_NS}}}polygon"):
            if poly.get("fill") not in (None, "none"):
                poly.set("stroke-width", "0")
        self.assertEqual(native_object_projection_warnings(m_w0, document_root=doc_w0), [])

        doc_split = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
        m_split = doc_split[0]
        area_split = m_split.find(f"{{{SVG_NS}}}g")
        for poly in list(area_split.findall(f"{{{SVG_NS}}}polygon")):
            if poly.get("fill") not in (None, "none"):
                outline = ET.Element(f"{{{SVG_NS}}}polygon", {
                    "points": poly.get("points"), "fill": "none",
                    "stroke": poly.get("stroke"), "stroke-width": poly.get("stroke-width"),
                })
                poly.set("stroke", "none")
                area_split.append(outline)
        self.assertEqual(native_object_projection_warnings(m_split, document_root=doc_split), [])

        # fill-opacity="0" in SVG caught against 0.32 payload.
        doc_f0 = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
        for poly in doc_f0[0].findall(f".//{{{SVG_NS}}}polygon"):
            if poly.get("fill") not in (None, "none"):
                poly.set("fill-opacity", "0")
                break
        self.assertTrue(native_object_projection_warnings(doc_f0[0], document_root=doc_f0))

        # Standard radar missing line_width against explicit fallback stroke-width (including 1.5px) is caught.
        for stroke_w in ("2.5", "1.5"):
            rs_svg = render_visual({
                "key": "power-grid", "type": "radar_chart", "frame": [60, 165, 560, 460], "style": "standard",
                "categories": ["A", "B", "C", "D"], "series": [{"name": "S1", "values": [4, 7, 6, 5]}],
            })
            doc_rs = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rs_svg}</svg>')
            meta_rs = json.loads(doc_rs[0].findtext(f"{{{SVG_NS}}}metadata"))
            meta_rs["series"][0].pop("line_width")
            doc_rs[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_rs)
            for p in doc_rs[0].findall(f".//{{{SVG_NS}}}polygon"):
                if p.get("stroke-width") == "2.5":
                    p.set("stroke-width", stroke_w)
            self.assertTrue(native_object_projection_warnings(doc_rs[0], document_root=doc_rs), stroke_w)

        # Distinct radar contours sharing an outer bounding box stay separate for parity checks.
        star_svg = render_visual({
            "key": "star", "type": "radar_chart", "frame": [60, 165, 560, 460], "style": "filled",
            "categories": [f"D{i}" for i in range(8)],
            "series": [{"name": "S1", "values": [6, 1, 6, 1, 6, 1, 6, 1]},
                       {"name": "S2", "values": [6, 3, 6, 3, 6, 3, 6, 3]}],
        })
        doc_star = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{star_svg}</svg>')
        meta_star = json.loads(doc_star[0].findtext(f"{{{SVG_NS}}}metadata"))
        meta_star["series"][1]["line_width"] = 15
        meta_star["series"][1]["fill_opacity"] = 1
        doc_star[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_star)
        self.assertEqual(len(native_object_projection_warnings(doc_star[0], document_root=doc_star)), 2)

        # Compatible stroke color formats (#RRGGBBFF, inherited stroke-opacity=0, rgba alpha 0)
        # and quantize_ooxml_alpha rounding match the exporter verbatim.
        doc_hex8 = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
        for p in doc_hex8[0].findall(f".//{{{SVG_NS}}}polygon"):
            if p.get("fill") not in (None, "none"):
                p.set("stroke", p.get("stroke") + "FF")
        self.assertEqual(native_object_projection_warnings(doc_hex8[0], document_root=doc_hex8), [])

        for mutate in ("parent-opacity", "rgba-zero"):
            doc_inv = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
            meta_inv = json.loads(doc_inv[0].findtext(f"{{{SVG_NS}}}metadata"))
            for s in meta_inv["series"]:
                s.pop("line_width", None)
            doc_inv[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_inv)
            if mutate == "parent-opacity":
                doc_inv[0].find(f"{{{SVG_NS}}}g").set("stroke-opacity", "0")
            else:
                for p in doc_inv[0].findall(f".//{{{SVG_NS}}}polygon"):
                    if p.get("fill") not in (None, "none"):
                        p.set("stroke", "rgba(0,111,117,0)")
            self.assertEqual(native_object_projection_warnings(doc_inv[0], document_root=doc_inv), [], mutate)

        for svg_op, pl_op, expect_warn in (("0.32", 0.320005, True), ("0.32001", 0.320005, False)):
            doc_q = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
            meta_q = json.loads(doc_q[0].findtext(f"{{{SVG_NS}}}metadata"))
            meta_q["series"][0]["fill_opacity"] = pl_op
            doc_q[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_q)
            for p in doc_q[0].findall(f".//{{{SVG_NS}}}polygon"):
                if p.get("fill") not in (None, "none"):
                    p.set("fill-opacity", svg_op)
                    break
            self.assertEqual(bool(native_object_projection_warnings(doc_q[0], document_root=doc_q)), expect_warn)

        # R4 parity regressions: non-radar id="bar-1" preserved, invisible radar contours caught,
        # space-separated split points merged, distinct same-geometry series kept separate,
        # ancestor stroke-opacity inherited, non-scaling-stroke honored, marker-root stroke-width
        # caught, DrawingML alpha-zero threshold and exact EMU line-width comparison matched,
        # and #RRGGBBAA dominant stroke colors recognized.
        col_svg = render_visual({
            "key": "bar", "type": "column_chart", "frame": [40, 110, 680, 360],
            "categories": ["A", "B", "C"], "series": [{"name": "S", "values": [2, 3, 4]}],
        })
        doc_col = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{col_svg}</svg>')
        bars_g = doc_col.find(f".//{{{SVG_NS}}}g[@id='bar-bars']")
        bars_g.set("id", "bar-1")
        bars_g.find(f"{{{SVG_NS}}}rect").set("fill", "#C90A4F")
        self.assertTrue(any("#C90A4F" in w for w in native_object_projection_warnings(doc_col[0], document_root=doc_col)))

        rm_svg = render_visual({
            "key": "rm", "type": "radar_chart", "frame": [60, 165, 560, 460], "style": "markers",
            "categories": ["A", "B", "C", "D"], "series": [{"name": "S1", "values": [4, 7, 6, 5]}],
        })
        doc_rm = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rm_svg}</svg>')
        for p in doc_rm[0].findall(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon"):
            p.set("stroke-opacity", "0")
        self.assertTrue(native_object_projection_warnings(doc_rm[0], document_root=doc_rm))

        doc_hid2 = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
        polys_h2 = doc_hid2[0].findall(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon")
        polys_h2[0].set("fill-opacity", "0")
        polys_h2[0].set("stroke-opacity", "0")
        meta_h2 = json.loads(doc_hid2[0].findtext(f"{{{SVG_NS}}}metadata"))
        meta_h2["series"][1]["fill_opacity"] = 0.8
        meta_h2["series"][1]["line_width"] = 15
        doc_hid2[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_h2)
        w_h2 = native_object_projection_warnings(doc_hid2[0], document_root=doc_hid2)
        self.assertTrue(any("series 2" in w and "fill-opacity" in w for w in w_h2)
                        and any("series 2" in w and "line_width" in w for w in w_h2))

        doc_sp = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
        meta_sp = json.loads(doc_sp[0].findtext(f"{{{SVG_NS}}}metadata"))
        meta_sp["series"][0]["fill_opacity"] = 0.6
        meta_sp["series"][0]["line_width"] = 15
        doc_sp[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_sp)
        area_sp = doc_sp[0].find(f"{{{SVG_NS}}}g")
        p0_sp = area_sp.find(f"{{{SVG_NS}}}polygon")
        area_sp.append(ET.Element(f"{{{SVG_NS}}}polygon", {
            "points": p0_sp.get("points").replace(",", " "), "fill": "none",
            "stroke": p0_sp.get("stroke"), "stroke-width": p0_sp.get("stroke-width"),
        }))
        p0_sp.set("stroke", "none")
        self.assertEqual(len(native_object_projection_warnings(doc_sp[0], document_root=doc_sp)), 2)

        same_svg = render_visual({
            "key": "same", "type": "radar_chart", "frame": [60, 165, 560, 460], "style": "filled",
            "categories": ["A", "B", "C", "D"],
            "series": [{"name": "S1", "values": [4, 7, 6, 5]}, {"name": "S2", "values": [4, 7, 6, 5]}],
        })
        doc_same = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{same_svg}</svg>')
        ps_same = doc_same[0].findall(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon")
        ps_same[0].set("stroke", "none")
        ps_same[1].set("fill", "none")
        meta_same = json.loads(doc_same[0].findtext(f"{{{SVG_NS}}}metadata"))
        meta_same["series"][0].pop("line_width", None)
        meta_same["series"][1]["fill_opacity"] = 0.8
        meta_same["series"][1]["line_width"] = 15
        doc_same[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_same)
        self.assertGreaterEqual(len(native_object_projection_warnings(doc_same[0], document_root=doc_same)), 2)

        doc_ext = ET.fromstring(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720"><g stroke-opacity="0">{rf_svg}</g></svg>'
        )
        m_ext = doc_ext[0][0]
        m_ext.attrib.pop("stroke-opacity", None)
        m_ext.find(f".//{{{SVG_NS}}}g[@id='power-grid-grid']").set("stroke-opacity", "1")
        meta_ext = json.loads(m_ext.findtext(f"{{{SVG_NS}}}metadata"))
        for s in meta_ext["series"]:
            s.pop("line_width", None)
        m_ext.find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_ext)
        self.assertEqual(native_object_projection_warnings(m_ext, document_root=doc_ext), [])

        doc_ve = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
        p_ve = doc_ve[0].find(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon")
        pts_ve = [tuple(float(v) for v in pair.split(",")) for pair in p_ve.get("points").split()]
        p_ve.set("points", " ".join(f"{x * 2:g},{y * 2:g}" for x, y in pts_ve))
        p_ve.set("transform", "scale(0.5)")
        p_ve.set("vector-effect", "non-scaling-stroke")
        self.assertEqual(native_object_projection_warnings(doc_ve[0], document_root=doc_ve), [])

        doc_rw = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rm_svg}</svg>')
        doc_rw[0].set("stroke-width", "1.5")
        doc_rw[0].find(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon").attrib.pop("stroke-width", None)
        meta_rw = json.loads(doc_rw[0].findtext(f"{{{SVG_NS}}}metadata"))
        meta_rw["series"][0].pop("line_width", None)
        doc_rw[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_rw)
        self.assertTrue(native_object_projection_warnings(doc_rw[0], document_root=doc_rw))

        for op_s, expect_w in (("0.000004", False), ("0.000005", True)):
            doc_op = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
            meta_op = json.loads(doc_op[0].findtext(f"{{{SVG_NS}}}metadata"))
            for s in meta_op["series"]:
                s.pop("line_width", None)
            doc_op[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_op)
            for p in doc_op[0].findall(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon"):
                p.set("stroke-opacity", op_s)
            self.assertEqual(bool(native_object_projection_warnings(doc_op[0], document_root=doc_op)), expect_w)

        for fb_w, pl_w in (("1.5", 1.51), ("2.5", 2.51)):
            doc_dw = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rm_svg}</svg>')
            doc_dw[0].find(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon").set("stroke-width", fb_w)
            meta_dw = json.loads(doc_dw[0].findtext(f"{{{SVG_NS}}}metadata"))
            meta_dw["series"][0]["line_width"] = pl_w
            doc_dw[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_dw)
            self.assertEqual(len(native_object_projection_warnings(doc_dw[0], document_root=doc_dw)), 1)

        doc_ax8 = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
        doc_ax8[0].find(f".//{{{SVG_NS}}}g[@id='power-grid-grid']").set("stroke", "#CAD1D6FF")
        meta_ax8 = json.loads(doc_ax8[0].findtext(f"{{{SVG_NS}}}metadata"))
        meta_ax8.setdefault("style", {}).update({"axis_color": "#CAD1D6", "grid_color": "#CAD1D6"})
        doc_ax8[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_ax8)
        self.assertEqual(native_object_projection_warnings(doc_ax8[0], document_root=doc_ax8), [])

        # R5 parity regressions: bar-cells + power-grid line_chart roles, split hidden layers,
        # filled polyline + stroked polygon merge, color-matched paint order, <a> ancestor
        # inheritance via checker/CLI, visibility="collapse"/case-insensitive, EMU contour
        # equivalence, translucent stroke warning, and verify_charts split radar parity.
        demo_col = render_visual({
            "key": "demo", "type": "column_chart", "frame": [40, 110, 680, 360],
            "categories": ["A", "B", "C"], "series": [{"name": "S", "values": [2, 3, 4]}],
        })
        doc_dc = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{demo_col}</svg>')
        bc = doc_dc.find(f".//{{{SVG_NS}}}g[@id='demo-bars']")
        bc.set("id", "bar-cells")
        bc.find(f"{{{SVG_NS}}}rect").set("fill", "#C90A4F")
        self.assertTrue(any("#C90A4F" in w for w in native_object_projection_warnings(doc_dc[0], document_root=doc_dc)))

        pg_line = render_visual({
            "key": "power-grid", "type": "line_chart", "frame": [40, 110, 680, 360],
            "categories": ["A", "B", "C"], "series": [{"name": "S", "values": [2, 3, 4]}],
        })
        doc_pgl = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{pg_line}</svg>')
        doc_pgl.find(f".//{{{SVG_NS}}}circle").set("fill", "#C90A4F")
        self.assertTrue(any("#C90A4F" in w for w in native_object_projection_warnings(doc_pgl[0], document_root=doc_pgl)))

        doc_sh = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
        p0_sh = doc_sh[0].findall(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon")[0]
        doc_sh[0].append(ET.Element(f"{{{SVG_NS}}}polygon", {
            "points": p0_sh.get("points"), "fill": "none",
            "stroke": p0_sh.get("stroke"), "stroke-width": p0_sh.get("stroke-width"),
            "stroke-opacity": "0",
        }))
        p0_sh.set("stroke", "none")
        p0_sh.set("fill-opacity", "0")
        w_sh = native_object_projection_warnings(doc_sh[0], document_root=doc_sh)
        self.assertTrue(any("series 1" in w and "fill-opacity" in w for w in w_sh)
                        and any("series 1" in w and "line_width" in w for w in w_sh))

        doc_pl = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_svg}</svg>')
        area_pl = doc_pl[0].find(f"{{{SVG_NS}}}g")
        p0_pl = area_pl.find(f"{{{SVG_NS}}}polygon")
        area_pl.insert(0, ET.Element(f"{{{SVG_NS}}}polyline", {
            "points": p0_pl.get("points"), "fill": p0_pl.get("fill"),
            "fill-opacity": p0_pl.get("fill-opacity"), "stroke": "none",
        }))
        p0_pl.set("fill", "none")
        meta_pl = json.loads(doc_pl[0].findtext(f"{{{SVG_NS}}}metadata"))
        meta_pl["series"][0]["fill_opacity"] = 0.6
        meta_pl["series"][0]["line_width"] = 15
        doc_pl[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_pl)
        self.assertEqual(len(native_object_projection_warnings(doc_pl[0], document_root=doc_pl)), 2)

        doc_sw = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{same_svg}</svg>')
        area_sw = doc_sw[0].find(f"{{{SVG_NS}}}g")
        ps_sw = area_sw.findall(f"{{{SVG_NS}}}polygon")
        ps_sw[0].set("fill-opacity", "0.7")
        ps_sw[0].set("stroke-width", "10")
        area_sw.remove(ps_sw[0])
        area_sw.append(ps_sw[0])
        meta_sw = json.loads(doc_sw[0].findtext(f"{{{SVG_NS}}}metadata"))
        meta_sw["series"][1]["fill_opacity"] = 0.7
        meta_sw["series"][1]["line_width"] = 10
        doc_sw[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_sw)
        self.assertEqual(len(native_object_projection_warnings(doc_sw[0], document_root=doc_sw)), 4)

        doc_a = ET.fromstring(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
            f'<g id="outer"><a href="https://example.com" stroke-opacity="0">{rf_svg}</a></g></svg>'
        )
        m_a = doc_a[0][0][0]
        m_a.attrib.pop("stroke-opacity", None)
        m_a.find(f".//{{{SVG_NS}}}g[@id='power-grid-grid']").set("stroke-opacity", "1")
        self.assertTrue(any("no visible outline" in w for w in native_object_projection_warnings(
            m_a, ancestors=(doc_a[0],), document_root=doc_a
        )))

        for vis_val in ("collapse", "HIDDEN", " hidden "):
            doc_v = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rm_svg}</svg>')
            doc_v[0].find(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon").set("visibility", vis_val)
            self.assertTrue(native_object_projection_warnings(doc_v[0], document_root=doc_v), vis_val)

        for sop_val in ("0.000005", "0.25"):
            doc_so = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rm_svg}</svg>')
            doc_so[0].find(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon").set("stroke-opacity", sop_val)
            self.assertTrue(any("translucent" in w for w in native_object_projection_warnings(
                doc_so[0], document_root=doc_so
            )), sop_val)

        from svg_to_pptx.native_objects.chart_style import _fallback_data_shapes, _merged_radar_contours
        rf1_svg = render_visual({
            "key": "emu-merge", "type": "radar_chart", "frame": [100, 165, 560, 460], "style": "filled",
            "categories": ["A", "B", "C", "D"], "series": [{"name": "S1", "values": [4, 7, 6, 5]}],
        })
        for dx_a, dx_b, expect_merged in ((0.00004, 0.00006, True), (0.0, 0.0004, False), (0.00049, 0.00051, False)):
            doc_em = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf1_svg}</svg>')
            area_em = doc_em[0].find(f"{{{SVG_NS}}}g")
            p0_em = area_em.find(f"{{{SVG_NS}}}polygon")
            pts_em = [tuple(float(v) for v in pair.split(",")) for pair in p0_em.get("points").split()]
            p0_em.set("points", " ".join(
                f"{x:.6f},{y:.6f}" for x, y in [(pts_em[0][0] + dx_a, pts_em[0][1])] + pts_em[1:]
            ))
            area_em.append(ET.Element(f"{{{SVG_NS}}}polygon", {
                "points": " ".join(
                    f"{x:.6f},{y:.6f}" for x, y in [(pts_em[0][0] + dx_b, pts_em[0][1])] + pts_em[1:]
                ),
                "fill": "none", "stroke": p0_em.get("stroke"), "stroke-width": p0_em.get("stroke-width"),
            }))
            p0_em.set("stroke", "none")
            meta_em = json.loads(doc_em[0].findtext(f"{{{SVG_NS}}}metadata"))
            meta_em["series"][0]["fill_opacity"] = 0.6
            meta_em["series"][0]["line_width"] = 15
            doc_em[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_em)
            merged_em = _merged_radar_contours(_fallback_data_shapes(doc_em[0], include_invisible=True), expected_count=1)
            self.assertEqual(len(merged_em) == 1, expect_merged)
            self.assertEqual(len(native_object_projection_warnings(doc_em[0], document_root=doc_em)), 2)

        # Verify split complementary radar passes verify_charts while extra polygon fails.
        import tempfile
        from pathlib import Path
        from visualization_layout.verify_charts import verify_charts
        with tempfile.TemporaryDirectory() as tmpdir:
            svg_file = Path(tmpdir) / "01.svg"
            svg_file.write_text(ET.tostring(doc_split, encoding="unicode"), encoding="utf-8")
            self.assertEqual(verify_charts(svg_file, 0.5)["failed"], 0)
            area_split.append(ET.Element(f"{{{SVG_NS}}}polygon", {
                "points": area_split.find(f"{{{SVG_NS}}}polygon").get("points"),
                "fill": "#FF0000", "stroke": "none",
            }))
            svg_file.write_text(ET.tostring(doc_split, encoding="unicode"), encoding="utf-8")
            self.assertEqual(verify_charts(svg_file, 0.5)["failed"], 1)

        # Visible gradient fill with a zero-opacity stop cannot match payload fill_opacity=0,
        # and a zero-opacity stop cannot forge a color match across split layers.
        defs_zero = (
            f'<defs><linearGradient id="ink">'
            f'<stop offset="0" stop-color="#006F75" stop-opacity="1"/>'
            f'<stop offset="1" stop-color="#006F75" stop-opacity="0"/>'
            f'</linearGradient></defs>'
        )
        doc_gf = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{defs_zero}{rf1_svg}</svg>')
        poly_gf = doc_gf[1].find(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon")
        poly_gf.set("fill", "url(#ink)")
        poly_gf.set("fill-opacity", "1")
        poly_gf.set("stroke", "none")
        meta_gf = json.loads(doc_gf[1].findtext(f"{{{SVG_NS}}}metadata"))
        meta_gf["series"][0]["fill_opacity"] = 0
        meta_gf["series"][0].pop("line_width", None)
        doc_gf[1].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_gf)
        self.assertTrue(any(
            "visible fill" in w and "fill_opacity (0)" in w
            for w in native_object_projection_warnings(doc_gf[1], document_root=doc_gf)
        ))

        defs_trans = (
            f'<defs><linearGradient id="redfade">'
            f'<stop offset="0" stop-color="#FF0000" stop-opacity=".32"/>'
            f'<stop offset="1" stop-color="#FF0000" stop-opacity=".32"/>'
            f'<stop offset="1" stop-color="#006F75" stop-opacity="0"/>'
            f'</linearGradient></defs>'
        )
        doc_tr = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{defs_trans}{rf1_svg}</svg>')
        area_tr = doc_tr[1].find(f"{{{SVG_NS}}}g")
        orig_tr = area_tr.find(f"{{{SVG_NS}}}polygon")
        fl_tr = ET.Element(f"{{{SVG_NS}}}polygon", {
            "points": orig_tr.get("points"), "fill": "url(#redfade)", "fill-opacity": "1", "stroke": "none",
        })
        sl_tr = ET.Element(f"{{{SVG_NS}}}polygon", {
            "points": orig_tr.get("points"), "fill": "none",
            "stroke": orig_tr.get("stroke"), "stroke-width": orig_tr.get("stroke-width"),
        })
        area_tr.remove(orig_tr)
        area_tr.extend([fl_tr, sl_tr])
        self.assertTrue(native_object_projection_warnings(doc_tr[1], document_root=doc_tr))

        # Same-color multi-series with an extra contour still validates per-layer stroke widths.
        rf_same = render_visual({
            "key": "same", "type": "radar_chart", "frame": [60, 165, 560, 460], "style": "filled",
            "categories": ["A", "B", "C", "D"], "theme": {"palette": ["#003344"]},
            "series": [{"name": "S1", "values": [4, 7, 6, 5]}, {"name": "S2", "values": [2, 5, 3, 8]}],
        })
        doc_same = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf_same}</svg>')
        polys_same = doc_same[0].findall(f"./{{{SVG_NS}}}g/{{{SVG_NS}}}polygon")
        doc_same[0].append(ET.fromstring(ET.tostring(polys_same[0])))
        polys_same[0].set("stroke-width", "10")
        self.assertTrue(any(
            "stroke-width (10)" in w
            for w in native_object_projection_warnings(doc_same[0], document_root=doc_same)
        ))

        # Unified text visibility: visibility="collapse" cannot pollute font inference and
        # fill-opacity="0" tspans cannot satisfy payload title visibility.
        from svg_to_pptx.native_objects.chart_style import _chart_text_sizes, _classic_chart_style
        from svg_to_pptx.native_objects.marker_common import fallback_text_inheritance, inherited_text_attrs

        doc_col_txt = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf1_svg}</svg>')
        meta_ct = json.loads(doc_col_txt[0].findtext(f"{{{SVG_NS}}}metadata"))
        for k in ("font_family", "font_size", "style"):
            meta_ct.pop(k, None)
        g_col = ET.SubElement(doc_col_txt[0], f"{{{SVG_NS}}}g", visibility="collapse")
        for _ in range(7):
            t = ET.SubElement(g_col, f"{{{SVG_NS}}}text", x="10", y="10", **{"font-size": "64", "font-family": "Impact"})
            t.text = "Hidden"
        with fallback_text_inheritance(inherited_text_attrs((doc_col_txt,)), ancestor_chain=(doc_col_txt,)):
            self.assertNotEqual(_classic_chart_style(meta_ct, doc_col_txt[0])["font_face"], "Impact")
            self.assertLess(_chart_text_sizes(meta_ct, doc_col_txt[0])["axis"], 3000)

        doc_sec = ET.fromstring(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{rf1_svg}</svg>')
        meta_sec = json.loads(doc_sec[0].findtext(f"{{{SVG_NS}}}metadata"))
        meta_sec["title"] = "Secret"
        doc_sec[0].find(f"{{{SVG_NS}}}metadata").text = json.dumps(meta_sec)
        t_sec = ET.SubElement(doc_sec[0], f"{{{SVG_NS}}}text", x="130", y="185")
        ET.SubElement(t_sec, f"{{{SVG_NS}}}tspan", **{"fill-opacity": "0"}).text = "Secret"
        with self.assertRaisesRegex(RuntimeError, "title='Secret'"):
            native_object_projection_warnings(doc_sec[0], document_root=doc_sec)

        # Standard and marker radars keep rejecting fill_opacity while accepting and roundtripping line_width.
        for kind in ("radar", "radarMarkers"):
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(RuntimeError, "fill_opacity"):
                    _chart_data(_bar_payload(type=kind, series=[{"values": [1, 2, 3], "fill_opacity": 0.5}]))
                xml = ET.fromstring(_render(_bar_payload(type=kind, series=[{"values": [1, 2, 3], "line_width": 3}])))
                ln = xml.find(".//{*}radarChart/{*}ser/{*}spPr/{*}ln")
                self.assertIsNotNone(ln.get("w"))
                rt, _ = _payload_from_chart_xml(xml, Xfrm(0, 0, 500, 400), palette=None)
                self.assertAlmostEqual(rt["series"][0]["line_width"], 3.0, places=1)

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
    def test_chart_chrome_uses_ancestor_stroke_and_document_gradient_in_export(self) -> None:
        from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes
        from svg_to_pptx.native_objects import (
            native_object_projection_warnings,
            stamp_native_fallback_baseline,
            validate_native_object_marker_with_warnings,
        )

        payload = _bar_payload(x=100, y=100, width=600, height=300, title="Sales",
                               axis_titles={"value": "USD"})
        for visible in (True, False):
            with self.subTest(visible=visible), tempfile.TemporaryDirectory() as tmp:
                paint = 'stroke="#006F75" fill="none"' if visible else 'fill="url(#hidden)"'
                root = ET.fromstring(
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                    '<defs><linearGradient id="hidden">'
                    '<stop offset="0" stop-color="#123456" stop-opacity="0"/>'
                    '<stop offset="1" stop-color="#123456" stop-opacity="0"/>'
                    '</linearGradient></defs>'
                    f'<g {paint}><g id="sales" data-pptx-replace-with="chart">'
                    f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
                    '<text x="120" y="120">Sales</text><text x="120" y="210">USD</text>'
                    '</g></g></svg>'
                )
                marker = root[1][0]
                stamp_native_fallback_baseline(marker, document_root=root)
                for check in (native_object_projection_warnings, validate_native_object_marker_with_warnings):
                    if visible:
                        self.assertEqual(check(marker, document_root=root), [])
                    else:
                        with self.assertRaisesRegex(RuntimeError, "title='Sales'.*axis_titles.value='USD'"):
                            check(marker, document_root=root)
                path = Path(tmp) / "01.svg"
                path.write_bytes(ET.tostring(root))
                _, _, _, _, parts, _ = convert_svg_to_slide_shapes(path, resource_root=path.parent, native_objects=True)
                chart = next(data for name, data in parts.items() if name.startswith("ppt/charts/chart"))
                for text in (b"Sales", b"USD"):
                    self.assertEqual(text in chart, visible)

                marker.find("{*}metadata").text = json.dumps(
                    _bar_payload(x=100, y=100, width=600, height=300, notes=["Sales", "USD"])
                )
                warnings = native_object_projection_warnings(marker, document_root=root)
                self.assertEqual(any("companion text is not visible" in w for w in warnings), not visible)

    def test_svg_first_companion_may_carry_only_its_width(self) -> None:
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
