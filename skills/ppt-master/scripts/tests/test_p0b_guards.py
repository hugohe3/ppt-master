"""Regression tests for P0-B guards: partial rect clip+meet, semantic-shape extra children,
pseudo-markers & Native-ready reconciliation, chart JSON strict keys, and attribution parity.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image as PILImage

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pptx_to_svg.chart_to_svg import extract_native_chart_payload  # noqa: E402
from pptx_to_svg.color_resolver import ColorPalette  # noqa: E402
from pptx_to_svg.emu_units import Xfrm  # noqa: E402
from pptx_to_svg.ooxml_loader import OoxmlPackage, PartRef  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx.drawingml.converter import (  # noqa: E402
    SvgNativeConversionError,
    convert_svg_to_slide_shapes,
)
from svg_to_pptx.native_objects import (  # noqa: E402
    native_object_projection_warnings,
    parse_design_spec_native_ready,
    reconcile_design_spec_native_ready,
)
from svg_to_pptx.native_objects.chart_data import (  # noqa: E402
    _chart_data,
    validate_chart_payload,
)
from svg_to_pptx.native_objects.chart_xml import _chart_xml  # noqa: E402
from svg_to_pptx.native_objects.marker_status import (  # noqa: E402
    native_marker_status_errors,
    parse_design_spec_native_ready_by_slide,
)
from svg_to_pptx.native_objects.workbook import _minimal_workbook  # noqa: E402
from svg_to_pptx.pptx_package.cli import (  # noqa: E402
    PptxPostflightValidationError,
    _package_part_counts,
    _write_postflight_report,
    main as export_main,
)
from tests.test_pptx_opc_validation import _write_roster  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"


class ChartLabelProjectionTests(unittest.TestCase):
    @staticmethod
    def _check(payload: dict, text: str, index: int = 0) -> tuple[list[str], ET.Element]:
        marker = ET.fromstring(
            '<g id="labels" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
            '<text x="100" y="220">A</text><text x="300" y="220">B</text>'
            f'<text x="{100 + 200 * index}" y="80">{text}</text></g>'
        )
        chart = _chart_xml(
            marker, payload, chart_rels_id="rId1", chart_data=_chart_data(payload),
            chart_bounds=(0, 0, 4000000, 3000000),
        )
        return native_object_projection_warnings(marker), ET.fromstring(chart)

    def test_point_indices_follow_writer_normalization_and_delete_unlisted_values(self) -> None:
        for idx in (0, 0.0, "0", {"idx": "0"}, {"idx": 0.0}):
            with self.subTest(idx=idx):
                payload = {
                    "type": "column", "categories": ["A", "B"],
                    "series": [{"name": "S", "values": [1, 2]}],
                    "data_labels": {"points": [idx], "number_format": "0.0"},
                }
                warnings, chart = self._check(payload, "1.0")
                self.assertEqual(warnings, [])
                first, second = chart.findall(".//{*}dLbl")
                self.assertEqual(first.find("{*}idx").get("val"), "0")
                self.assertEqual(first.find("{*}showVal").get("val"), "1")
                self.assertEqual(second.find("{*}delete").get("val"), "1")
                warnings, _ = self._check(payload, "2", index=1)
                self.assertIn("visible text not projected: '2'", " ".join(warnings))

    def test_label_visibility_matches_series_plot_and_point_xml(self) -> None:
        for scope, config, flag in (
            ("plot", {"show_value": False}, "showVal"),
            ("series", {"showValue": False, "showCategory": True}, "showVal"),
            ("series", {"show_value": True, "points": [{"idx": 0, "delete": True}]}, "delete"),
            ("plot", {"points": [{"idx": 0, "show_value": False, "show_category": True}]}, "showVal"),
            ("plot", {"show_value": True, "points": [{"idx": "0", "showValue": False}]}, "showVal"),
        ):
            with self.subTest(scope=scope, config=config):
                series = {"name": "S", "values": [1, 2]}
                plot = {"type": "column", "series": [series]}
                owner = series if scope == "series" else plot
                owner["data_labels"] = {"number_format": "0.0", **config}
                payload = {
                    "type": "combo", "categories": ["A", "B"],
                    "plots": [plot, {"type": "line", "series": [{"name": "L", "values": [3, 4]}]}],
                }
                for text in ("1", "1.0"):
                    warnings, chart = self._check(payload, text)
                    self.assertIn(f"visible text not projected: {text!r}", " ".join(warnings))
                    self.assertEqual(chart.find(f".//{{*}}{flag}").get("val"), "1" if flag == "delete" else "0")
                if config.get("show_value") is True:
                    self.assertEqual(self._check(payload, "2.0", index=1)[0], [])

    def test_custom_text_and_point_value_are_independent(self) -> None:
        payload = {
            "type": "line", "categories": ["A", "B"],
            "series": [{"name": "S", "values": [1, 2]}],
            "data_labels": {
                "show_value": False, "show_series": True,
                "points": [{"idx": 0, "text": "Peak"}, {"idx": 1, "value": True, "format": "0.00"}],
            },
        }
        warnings, chart = self._check(payload, "Peak")
        self.assertEqual(warnings, [])
        self.assertEqual([node.get("val") for node in chart.findall(".//{*}dLbl/{*}showVal")], ["0", "1"])
        self.assertIn("visible text not projected: '1'", " ".join(self._check(payload, "1")[0]))
        self.assertEqual(self._check(payload, "2.00", index=1)[0], [])

    def test_disabled_labels_do_not_inherit_raw_values_from_the_cache(self) -> None:
        for config in (False, {"show_value": False}, {"show_value": False, "show_category": True}):
            with self.subTest(config=config):
                payload = {
                    "type": "bar", "categories": ["A", "B"],
                    "series": [{"name": "S", "values": [1, 2]}],
                    "data_labels": config,
                }
                warnings, chart = self._check(payload, "1")
                self.assertIn("visible text not projected: '1'", " ".join(warnings))
                self.assertIsNone(chart.find('.//{*}showVal[@val="1"]'))

    def test_alias_conflicts_are_rejected_at_each_nested_scope(self) -> None:
        series = {"name": "S", "values": [1, 2]}
        combo = {"type": "combo", "categories": ["A", "B"]}
        line = {"type": "line", "series": [series]}
        for aliases in (
            {"type": "column", "chart_type": "line"},
            {"axis": "primary", "value_axis": "secondary"},
            {"axis": "primary", "secondary_axis": True},
            {"grouping": "clustered", "chart_grouping": "stacked"},
            {"gap_width": 100, "gapWidth": 200},
            {"area_fill": False, "areaFill": True},
        ):
            plot = {"type": "column", **aliases}
            for payload in (
                {**combo, "plots": [{**plot, "series": [series]}, line]},
                {**combo, "series": [{**plot, **series}, {"type": "line", **series}]},
            ):
                with self.subTest(payload=payload), self.assertRaisesRegex(RuntimeError, "conflicting alias"):
                    validate_chart_payload(payload)
        for spec in (
            {"line_style": "line", "lineStyle": "lineMarker"},
            {"line_width": 1, "lineWidth": 2},
            {"marker_size": 5, "markerSize": 10},
            {"fill_opacity": 0.2, "fillOpacity": 0.8},
            {"point_colors": ["#000", "#111"], "pointColors": ["#333", "#444"]},
            {"data_labels": {"points": [{"idx": 0, "show_value": False, "showValue": True}]}},
            {"data_labels": {"points": [{"idx": 0, "format": "0.00", "numberFormat": "0"}]}},
            {"data_labels": {"points": [{"idx": 0, "font_face": "Arial", "fontFamily": "Calibri"}]}},
        ):
            with self.subTest(spec=spec), self.assertRaisesRegex(RuntimeError, "conflicting alias"):
                validate_chart_payload({**line, "categories": ["A", "B"], "series": [{**series, **spec}]})

    def test_only_bubbles_accept_sizes_on_series_or_points(self) -> None:
        for series in (
            {"points": [[1, 2, 98765]]},
            {"points": [{"x": 1, "y": 2, "size": 98765}]},
            {"points": [{"x": 1, "y": 2, "bubble_size": 98765}]},
            *({"x": [1], "y": [2], key: [98765]} for key in ("size", "sizes", "bubble_size")),
        ):
            with self.subTest(series=series):
                with self.assertRaisesRegex(RuntimeError, "scatter.*size"):
                    validate_chart_payload({"type": "scatter", "series": [series]})
                data = _chart_data({"type": "bubble", "series": [series]})
                self.assertEqual(data["series"][0]["sizes"], [98765])
        validate_chart_payload({"type": "scatter", "series": [{"points": [[1, 2]]}]})


class PartialRectClipMeetGuardTests(unittest.TestCase):
    def _check_with_clip(self, clip_xml: str, preserve: str = "xMidYMid meet") -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img_path = root / "photo.png"
            PILImage.new("RGB", (800, 400), (40, 80, 120)).save(img_path)
            svg_path = root / "slide.svg"
            svg_path.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                f"<defs>{clip_xml}</defs>"
                f'<image x="100" y="100" width="400" height="400" '
                f'href="photo.png" preserveAspectRatio="{preserve}" '
                f'clip-path="url(#c1)"/>'
                "</svg>",
                encoding="utf-8",
            )
            checker = SVGQualityChecker()
            with contextlib.redirect_stdout(io.StringIO()):
                return checker.check_file(str(svg_path))

    def test_partial_or_offset_plain_rect_clip_with_meet_is_blocked(self) -> None:
        cases = (
            ("partial_width", '<clipPath id="c1"><rect x="100" y="100" width="240" height="400"/></clipPath>'),
            ("offset_x", '<clipPath id="c1"><rect x="140" y="100" width="400" height="400"/></clipPath>'),
            (
                "obb_partial",
                '<clipPath id="c1" clipPathUnits="objectBoundingBox">'
                '<rect x="0.1" y="0" width="0.8" height="1"/></clipPath>',
            ),
        )
        for name, clip_xml in cases:
            with self.subTest(case=name):
                res = self._check_with_clip(clip_xml)
                self.assertTrue(
                    any("combines clip-path with preserveAspectRatio" in e for e in res["errors"]),
                    res["errors"],
                )

    def test_full_frame_plain_rect_clip_with_meet_stays_allowed(self) -> None:
        cases = (
            ("user_space", '<clipPath id="c1"><rect x="100" y="100" width="400" height="400"/></clipPath>'),
            (
                "obb_full",
                '<clipPath id="c1" clipPathUnits="objectBoundingBox">'
                '<rect x="0" y="0" width="1" height="1"/></clipPath>',
            ),
        )
        for name, clip_xml in cases:
            with self.subTest(case=name):
                res = self._check_with_clip(clip_xml)
                self.assertFalse(
                    any("combines clip-path with preserveAspectRatio" in e for e in res["errors"]),
                    res["errors"],
                )

    def test_data_uri_px_units_and_implicit_meet_cannot_bypass_clip_meet_guard(self) -> None:
        buf = io.BytesIO()
        PILImage.new("RGB", (800, 400), (40, 80, 120)).save(buf, format="PNG")
        b64_png = base64.b64encode(buf.getvalue()).decode("ascii")
        data_uri = "data:image/png;base64," + b64_png
        spaced_b64_uri = "data:image/png; base64," + b64_png
        svg_payload = f'<svg xmlns="{SVG_NS}" width="800" height="400" viewBox="0 0 800 400"><rect width="800" height="400" fill="#285078"/></svg>'
        svg_data_uri = "data:image/svg+xml;base64," + base64.b64encode(svg_payload.encode("utf-8")).decode("ascii")
        clip_xml = '<clipPath id="c1"><rect x="100" y="100" width="240" height="400"/></clipPath>'
        cases = (
            ("data_uri_explicit_meet", data_uri, 'width="400" height="400" preserveAspectRatio="xMidYMid meet"'),
            ("data_uri_implicit_meet", data_uri, 'width="400" height="400"'),
            ("data_uri_spaced_base64", spaced_b64_uri, 'width="400" height="400"'),
            ("data_uri_svg_xml", svg_data_uri, 'width="400" height="400"'),
            ("external_px_units", "photo.png", 'width="400px" height="400px" preserveAspectRatio="xMidYMid meet"'),
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            PILImage.new("RGB", (800, 400), (40, 80, 120)).save(root / "photo.png")
            for name, href, attrs in cases:
                with self.subTest(case=name):
                    svg_path = root / f"{name}.svg"
                    svg_path.write_text(
                        f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                        f"<defs>{clip_xml}</defs>"
                        f'<image x="100" y="100" {attrs} href="{href}" clip-path="url(#c1)"/>'
                        "</svg>",
                        encoding="utf-8",
                    )
                    checker = SVGQualityChecker()
                    with contextlib.redirect_stdout(io.StringIO()):
                        res = checker.check_file(str(svg_path))
                    self.assertTrue(
                        any("combines clip-path with preserveAspectRatio" in e for e in res["errors"]),
                        res["errors"],
                    )


class SemanticShapeForeignChildrenGuardTests(unittest.TestCase):
    def test_extra_visible_child_and_forged_part_are_rejected(self) -> None:
        cases = (
            ("extra_rect", '<rect x="40" y="40" width="20" height="20" fill="#FF0000"/>'),
            ("extra_circle", '<circle cx="80" cy="80" r="10" fill="#00FF00"/>'),
            ("extra_group", '<g><path d="M 30 30 L 60 60" stroke="#000"/></g>'),
            ("forged_txbody", '<circle data-pptx-part="txbody" cx="80" cy="80" r="10" fill="#FF0000"/>'),
            ("forged_placeholder_sppr", '<rect data-pptx-part="placeholder-sppr" x="40" y="40" width="20" height="20" fill="#FF0000"/>'),
            ("forged_geometry_preview", '<circle data-pptx-part="geometry-preview" cx="80" cy="80" r="10" fill="#FF0000"/>'),
            ("forged_geometry_detail", '<path data-pptx-part="geometry-detail" d="M 30 30 L 60 60" stroke="#000"/>'),
            ("duplicate_geometry", '<rect data-pptx-part="geometry" x="40" y="40" width="20" height="20" fill="#FF0000"/>'),
        )
        for name, extra in cases:
            with self.subTest(case=name):
                with tempfile.TemporaryDirectory() as tmp:
                    svg_path = Path(tmp) / "slide.svg"
                    svg_path.write_text(
                        f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" font-family="Arial">'
                        '<g id="card" data-pptx-semantic-object="shape" data-pptx-frame="20 20 500 100">'
                        '<rect data-pptx-part="geometry" x="20" y="20" width="500" height="100" fill="#EEEEEE"/>'
                        f"{extra}"
                        '<text x="40" y="70" font-size="20">Label</text>'
                        "</g></svg>",
                        encoding="utf-8",
                    )
                    checker = SVGQualityChecker()
                    with contextlib.redirect_stdout(io.StringIO()):
                        res = checker.check_file(str(svg_path))
                    self.assertTrue(
                        any("extra child element(s) that single-shape export would drop" in e for e in res["errors"]),
                        res["errors"],
                    )
                    with self.assertRaisesRegex(
                        SvgNativeConversionError,
                        "extra child element\\(s\\) that single-shape export would drop|exactly one direct geometry carrier",
                    ):
                        convert_svg_to_slide_shapes(str(svg_path), resource_root=svg_path.parent)

    @staticmethod
    def _preset_shape(preset: str = "cube", fill: str = "#FF0000") -> ET.Element:
        from pptx_to_svg.preset_registry_to_svg import render_preset_geometry
        from pptx_to_svg.preset_svg_markup import serialize_preset_layers

        markup = serialize_preset_layers(
            render_preset_geometry(preset, Xfrm(20, 20, 100, 100)).paths,
            {"data-pptx-object": "shape", "data-pptx-prst": preset, "data-pptx-frame": "20 20 100 100"},
            {"fill": fill},
        )
        return ET.fromstring(
            f'<g xmlns="{SVG_NS}" data-pptx-semantic-object="shape" '
            f'data-pptx-object="shape" data-pptx-prst="{preset}" data-pptx-frame="20 20 100 100">'
            f"{markup.markup}</g>"
        )

    def test_valid_imported_preset_preview_and_metadata_children_stay_allowed_while_forged_fail(self) -> None:
        from svg_authoring_view import semantic_shape_foreign_children

        valid_shape = self._preset_shape()
        valid_shape.append(ET.fromstring(
            '<metadata data-pptx-part="txbody" data-pptx-encoding="base64">e30=</metadata>'
        ))
        valid_shape.append(ET.fromstring('<text x="40" y="70" font-size="20">Cube</text>'))
        self.assertEqual(semantic_shape_foreign_children(valid_shape), [])

        # M2: forged direct geometry-detail on a preset-context shape AND forged preview hash must be rejected.
        forged_direct_detail = ET.fromstring(
            f'<g xmlns="{SVG_NS}" data-pptx-semantic-object="shape" '
            'data-pptx-frame="20 20 500 100" data-pptx-prst="rect">'
            '<rect data-pptx-part="geometry" x="20" y="20" width="500" height="100" fill="#EEEEEE"/>'
            '<path data-pptx-part="geometry-detail" d="M 40 40 L 60 40 L 60 60 Z" fill="#FF0000"/>'
            "</g>"
        )
        self.assertEqual(len(semantic_shape_foreign_children(forged_direct_detail)), 1)

        forged_hash_shape = self._preset_shape()
        forged_hash_shape[0].set("data-pptx-preview-sha256", "forged-not-matching")
        self.assertEqual(len(semantic_shape_foreign_children(forged_hash_shape)), 1)

    def test_imported_preset_uses_exact_source_emus_at_rounding_ties(self) -> None:
        from pptx_to_svg.emu_units import emu_to_px, fmt_num
        from pptx_to_svg.preset_registry_to_svg import render_preset_geometry
        from pptx_to_svg.preset_svg_markup import serialize_preset_layers
        from svg_authoring_view import semantic_shape_foreign_children

        frame = [emu_to_px(v) for v in (5419978, 3249867, 4037495, 1039495)]
        attrs = {
            "data-pptx-object": "shape",
            "data-pptx-prst": "actionButtonInformation",
            "data-pptx-frame": " ".join(fmt_num(v, 8) for v in frame),
        }
        layers = render_preset_geometry(attrs["data-pptx-prst"], Xfrm(*frame)).paths
        markup = serialize_preset_layers(layers, attrs, {"fill": "#FF0000"})
        shape = ET.fromstring(f'<g xmlns="{SVG_NS}" data-pptx-semantic-object="shape">{markup.markup}</g>')
        shape.attrib.update(attrs)
        self.assertEqual(semantic_shape_foreign_children(shape), [])
        shape[0].set("fill", "#808080")
        self.assertEqual(semantic_shape_foreign_children(shape), [shape[1]])

    def test_preset_preview_must_represent_the_exported_geometry_and_paint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "slide.svg"
            for change in ("none", "swap", "both_presets", "fill", "path", "frame", "adjustment", "import", "raw_swap"):
                with self.subTest(change=change):
                    shape = self._preset_shape()
                    if change in ("import", "raw_swap"):
                        del shape.attrib["data-pptx-semantic-object"]
                    if change in ("swap", "raw_swap"):
                        swapped = self._preset_shape("rect", "#808080")[0]
                        swapped.set("data-pptx-preview-sha256", shape[0].get("data-pptx-preview-sha256"))
                        shape[0] = swapped
                    elif change == "both_presets":
                        shape.set("data-pptx-prst", "rect")
                        shape[0].set("data-pptx-prst", "rect")
                    elif change == "fill":
                        shape[0].set("fill", "#808080")
                    elif change == "path":
                        shape[0].set("d", "M20 20H120V120Z")
                    elif change == "frame":
                        shape[0].set("data-pptx-frame", "20 20 200 100")
                    elif change == "adjustment":
                        shape[0].set("data-pptx-av-adj", "val 45000")
                    root = ET.Element(f"{{{SVG_NS}}}svg", {"viewBox": "0 0 1280 720"})
                    root.append(shape)
                    ET.ElementTree(root).write(svg, encoding="utf-8")
                    with contextlib.redirect_stdout(io.StringIO()):
                        errors = SVGQualityChecker().check_file(str(svg))["errors"]
                    if change in ("none", "import"):
                        self.assertEqual(errors, [])
                        xml = convert_svg_to_slide_shapes(svg, resource_root=svg.parent)[0]
                        self.assertIn('prst="cube"', xml)
                        self.assertIn("FF0000", xml)
                    else:
                        self.assertTrue(any("preset preview" in err or "extra child" in err for err in errors), errors)
                        with self.assertRaises(SvgNativeConversionError):
                            convert_svg_to_slide_shapes(svg, resource_root=svg.parent)


class PseudoMarkerAndNativeDeliveryGuardTests(unittest.TestCase):
    def test_unexpanded_visual_stubs_block_both_export_routes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            slide = project / "input" / "01_data.svg"
            slide.parent.mkdir()
            slide.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                '<rect width="1280" height="720" fill="#FFFFFF"/>'
                '<g id="sales" data-pptx-visual-spec="1">'
                '<metadata type="application/json">{"type":"column_chart"}</metadata>'
                '</g></svg>',
                encoding="utf-8",
            )
            action = "data_visual_svg.py expand"
            errors = SVGQualityChecker().check_file(str(slide))["errors"]
            self.assertTrue(any(action in err for err in errors), errors)
            with self.assertRaisesRegex(SvgNativeConversionError, action):
                convert_svg_to_slide_shapes(slide, resource_root=project)
            output = project / "out.pptx"
            for flags in ([], ["--native-charts-and-tables"]):
                stderr = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                    code = export_main([str(project), "--source", "input", *flags, "-o", str(output)])
                self.assertEqual(code, 1)
                self.assertIn(action, stderr.getvalue())
                self.assertFalse(output.exists())

    def test_pseudo_marker_attributes_are_rejected_in_checker_and_cli(self) -> None:
        for attr in (
            "data-pptx-chart",
            "data-pptx-table",
            "data-pptx-formula",
            "data-pptx-native-chart",
            "data-pptx-native-table",
            "data-pptx-native-formula",
        ):
            with self.subTest(attr=attr):
                elem = ET.fromstring(f'<g id="bad" {attr}="1"/>')
                errs = native_marker_status_errors(elem)
                self.assertTrue(any("unsupported pseudo-marker attribute" in e for e in errs), errs)

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            svg_dir = project / "input"
            svg_dir.mkdir(parents=True)
            slide = svg_dir / "01_data.svg"
            slide.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                '<rect width="1280" height="720" fill="#FFFFFF"/>'
                '<g id="regional-chart" data-pptx-chart="{&quot;type&quot;:&quot;bar&quot;}">'
                '<rect x="100" y="100" width="200" height="100" fill="#2563EB"/>'
                "</g></svg>",
                encoding="utf-8",
            )
            checker = SVGQualityChecker(quick_generate=True)
            with contextlib.redirect_stdout(io.StringIO()):
                res = checker.check_file(str(slide))
            self.assertTrue(
                any("unsupported pseudo-marker attribute 'data-pptx-chart'" in e for e in res["errors"]),
                res["errors"],
            )

            stderr = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                rc = export_main([
                    str(project), "--source", "input", "--native-charts-and-tables",
                    "-o", str(project / "out.pptx"),
                ])
            self.assertEqual(rc, 1)
            self.assertIn("data-pptx-chart", stderr.getvalue())

    def test_marker_free_native_flag_keeps_standard_export_and_naming(self) -> None:
        cases = (
            (
                None,
                '<text x="100" y="100" font-family="Arial" font-size="24">Plain slide</text>',
            ),
            (
                "chosen.pptx",
                '<g id="fb1" data-pptx-replacement-status="unsupported-chart-type">'
                '<rect x="100" y="100" width="250" height="250" fill="#2563EB"/>'
                "</g>",
            ),
        )
        for output_name, body in cases:
            with self.subTest(output=output_name), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp) / "proj"
                svg_dir = project / "input"
                svg_dir.mkdir(parents=True)
                (svg_dir / "01_slide.svg").write_text(
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{body}</svg>',
                    encoding="utf-8",
                )
                args = [
                    str(project), "--source", "input", "--native-charts-and-tables",
                    "--primary-language", "en-US",
                ]
                if output_name:
                    args.extend(["-o", str(project / output_name)])
                stderr, stdout = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    rc = export_main(args)
                self.assertEqual(rc, 0, stderr.getvalue())
                self.assertIn("found 0 chart/table markers", stderr.getvalue())
                self.assertNotIn("Warning:", stderr.getvalue())
                self.assertNotIn("[NATIVE]", stdout.getvalue())
                if output_name:
                    output = project / output_name
                else:
                    output, = (project / "exports").glob("*.pptx")
                    self.assertRegex(output.name, r"^proj_\d{8}_\d{6}\.pptx$")
                self.assertTrue(output.is_file())
                report_path = project / "validation" / f"{output.stem}.report.json"
                package = json.loads(report_path.read_text(encoding="utf-8"))["package"]
                self.assertEqual((package["slides"], package["charts"], package["tables"]), (1, 0, 0))

    def test_declared_but_unreachable_native_markers_fail_closed(self) -> None:
        cases = (
            (
                "hidden_display_none",
                '<g display="none">'
                '<g id="c1" data-pptx-replace-with="chart" data-pptx-native-authority="json">'
                '<metadata type="application/json">'
                '{"x":60,"y":80,"width":500,"height":280,"name":"c1","type":"column",'
                '"categories":["Q1","Q2"],"series":[{"name":"Rev","values":[10,20]}]}'
                "</metadata>"
                '<rect x="60" y="80" width="500" height="280" fill="#F8FAFC"/>'
                "</g></g>",
            ),
            (
                "inside_defs",
                "<defs>"
                '<g id="c1" data-pptx-replace-with="chart" data-pptx-native-authority="json">'
                '<metadata type="application/json">'
                '{"x":60,"y":80,"width":500,"height":280,"name":"c1","type":"column",'
                '"categories":["Q1","Q2"],"series":[{"name":"Rev","values":[10,20]}]}'
                "</metadata>"
                '<rect x="60" y="80" width="500" height="280" fill="#F8FAFC"/>'
                "</g></defs>",
            ),
        )
        for name, body in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp) / "proj"
                svg_dir = project / "input"
                svg_dir.mkdir(parents=True)
                (svg_dir / "01_slide.svg").write_text(
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                    '<rect width="1280" height="720" fill="#FFFFFF"/>'
                    f"{body}</svg>",
                    encoding="utf-8",
                )
                stderr = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                    rc = export_main([
                        str(project), "--source", "input", "--native-charts-and-tables",
                        "-o", str(project / "out.pptx"),
                    ])
                self.assertEqual(rc, 1, stderr.getvalue())
                self.assertIn("found 0 visible active", stderr.getvalue())

    def test_invalid_native_markers_never_trigger_noop(self) -> None:
        for marker, error in (
            ('<g data-pptx-replace-with="unknown"/>', "unsupported data-pptx-replace-with"),
            ('<metadata data-pptx-replace-with="chart"/>', "found 0 visible active"),
            ('<metadata data-pptx-visual-spec="1"/>', "data_visual_svg.py expand"),
            ('<g data-pptx-replace-with="chart"/>', "requires JSON metadata"),
            (
                '<g data-pptx-replace-with="table"><metadata type="application/json">!</metadata></g>',
                "not valid JSON",
            ),
        ):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                (project / "input").mkdir()
                (project / "input" / "01.svg").write_text(
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{marker}</svg>', encoding="utf-8",
                )
                stderr = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                    rc = export_main([str(project), "--source", "input", "--native-charts-and-tables"])
                self.assertEqual(rc, 1)
                self.assertIn(error, stderr.getvalue())
                self.assertNotIn("no-op", stderr.getvalue())
                self.assertFalse((project / "exports").exists())

    def test_postflight_rejects_zero_delivered_native_objects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            svg_dir = project / "svg_output"
            svg_dir.mkdir(parents=True)
            slide_svg = svg_dir / "01.svg"
            slide_svg.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720"/>',
                encoding="utf-8",
            )
            pptx_path = project / "empty_native.pptx"
            with zipfile.ZipFile(pptx_path, "w") as zf:
                _write_roster(zf, ["ppt/slides/slide1.xml"])
                zf.writestr(
                    "ppt/slides/slide1.xml",
                    '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>',
                )
            with self.assertRaisesRegex(
                PptxPostflightValidationError,
                "produced 0 native charts and 0 native tables",
            ):
                _write_postflight_report(
                    project_path=project,
                    output_path=pptx_path,
                    svg_files=[slide_svg],
                    layout_definition_files=[],
                    pptx_structure="flat",
                    backup_path=None,
                    conversion_trace_path=None,
                    deck_motion={},
                    dangerous_nonconforming_export=False,
                    authoring_roundtrip=None,
                    native_objects_requested=True,
                )

    def test_parse_design_spec_native_ready_and_per_slide_reconciliation(self) -> None:
        spec = (
            "## II. Style Notes\n"
            "- **Native-ready**: ignored-outside-ix=yes\n\n"
            "## IX. Content Outline\n\n"
            "#### Slide 01 - Regional Revenue\n"
            "- **Native-ready**: `p07-arr=yes`; p07-growth=yes; p07-spark=no\n\n"
            "#### Slide 02 - Matrix\n"
            "- **Native-ready**: p08-matrix=yes\n"
        )
        keys, bare = parse_design_spec_native_ready(spec)
        self.assertEqual(keys, ["p07-arr", "p07-growth", "p08-matrix"])
        self.assertFalse(bare)

        chart_xml = (
            '<g id="{id}"{extra} data-pptx-replace-with="chart" data-pptx-native-authority="json">'
            '<metadata type="application/json">'
            '{{"x":100,"y":100,"width":400,"height":240,"name":"{name}","type":"column",'
            '"categories":["A","B"],"series":[{{"name":"S","values":[10,20]}}]}}'
            "</metadata>"
            '<rect x="100" y="100" width="400" height="240" fill="#F8FAFC"/>'
            "</g>"
        )

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            svg_dir = project / "input"
            svg_dir.mkdir(parents=True)
            (project / "design_spec.md").write_text(spec, encoding="utf-8")
            (svg_dir / "01.svg").write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" font-family="Arial">'
                '<rect width="1280" height="720" fill="#FFFFFF"/>'
                + chart_xml.format(id="p07-arr", extra="", name="p07-arr")
                + "</svg>",
                encoding="utf-8",
            )
            stderr = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                rc = export_main([
                    str(project), "--source", "input", "--native-charts-and-tables",
                    "-o", str(project / "out.pptx"),
                ])
            self.assertEqual(rc, 1)
            self.assertIn("p07-growth", stderr.getvalue())
            self.assertIn("p08-matrix", stderr.getvalue())
            self.assertNotIn("ignored-outside-ix", stderr.getvalue())

            # Repro A: same key on Slide 01 & Slide 02, only Slide 01 has marker.
            same_key_spec = (
                "## IX. Content Outline\n"
                "#### Slide 01 - Rev A\n- **Native-ready**: revenue=yes\n"
                "#### Slide 02 - Rev B\n- **Native-ready**: revenue=yes\n"
            )
            s1 = svg_dir / "01_a.svg"
            s2 = svg_dir / "02_b.svg"
            s1.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                + chart_xml.format(id="revenue", extra="", name="revenue")
                + "</svg>",
                encoding="utf-8",
            )
            s2.write_text(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720"/>', encoding="utf-8")
            errs_same = reconcile_design_spec_native_ready(same_key_spec, [s1, s2])
            self.assertTrue(any("Slide 02" in e and "revenue" in e for e in errs_same), errs_same)

            # Repro B: 1 marker carrying id="rev", data-name="profit", json.name="sales"
            # cannot satisfy rev=yes; profit=yes; sales=yes.
            multi_alias_spec = (
                "## IX. Content Outline\n"
                "#### Slide 01 - Alias\n- **Native-ready**: rev=yes; profit=yes; sales=yes\n"
            )
            s_alias = svg_dir / "01_alias.svg"
            s_alias.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                + chart_xml.format(id="rev", extra=' data-name="profit"', name="sales")
                + "</svg>",
                encoding="utf-8",
            )
            errs_alias = reconcile_design_spec_native_ready(multi_alias_spec, [s_alias])
            self.assertTrue(any("profit" in e for e in errs_alias), errs_alias)
            self.assertTrue(any("identity disagrees" in e or "1-to-1" in e for e in errs_alias), errs_alias)

            # H3: id != metadata.name, undeclared extra marker, and bare yes with 2 markers all fail.
            strict_spec = (
                "## IX. Content Outline\n"
                "#### Slide 01 - Data\n- **Native-ready**: rev=yes\n"
            )
            s_id_mismatch = svg_dir / "01_id_mismatch.svg"
            s_id_mismatch.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                + chart_xml.format(id="rev", extra="", name="sales")
                + "</svg>",
                encoding="utf-8",
            )
            errs_id_mismatch = reconcile_design_spec_native_ready(strict_spec, [s_id_mismatch])
            self.assertTrue(any("identity disagrees" in e for e in errs_id_mismatch), errs_id_mismatch)

            s_extra = svg_dir / "01_extra.svg"
            s_extra.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                + chart_xml.format(id="rev", extra="", name="rev")
                + chart_xml.format(id="extra", extra="", name="extra")
                + "</svg>",
                encoding="utf-8",
            )
            # Executor-added valid native marker (matching id==name, no =no ban) is permitted.
            self.assertEqual(reconcile_design_spec_native_ready(strict_spec, [s_extra]), [])

            bare_yes_spec = (
                "## IX. Content Outline\n"
                "#### Slide 01 - Bare\n- **Native-ready**: yes\n"
            )
            errs_bare_two = reconcile_design_spec_native_ready(bare_yes_spec, [s_extra])
            self.assertTrue(any("exactly 1 active marker" in e for e in errs_bare_two), errs_bare_two)

            # Duplicate markers matching one =yes key and active marker on =no key.
            dup_and_no_spec = (
                "## IX. Content Outline\n"
                "#### Slide 01 - DupNo\n- **Native-ready**: rev=yes; spark=no\n"
            )
            s_dup = svg_dir / "01_dup.svg"
            s_dup.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                + chart_xml.format(id="rev", extra="", name="rev")
                + chart_xml.format(id="rev", extra="", name="rev")
                + chart_xml.format(id="spark", extra="", name="spark")
                + "</svg>",
                encoding="utf-8",
            )
            errs_dup = reconcile_design_spec_native_ready(dup_and_no_spec, [s_dup])
            self.assertTrue(any("expected exactly 1" in e for e in errs_dup), errs_dup)
            self.assertTrue(any("spark=no" in e for e in errs_dup), errs_dup)

    def test_package_part_counts_handles_roundtrip_hashed_charts_and_rejects_bogus_rels(self) -> None:
        rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
        r_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        c_ns = "http://schemas.openxmlformats.org/drawingml/2006/chart"
        p_ns = "http://schemas.openxmlformats.org/presentationml/2006/main"
        mc_ns = "http://schemas.openxmlformats.org/markup-compatibility/2006"
        with tempfile.TemporaryDirectory() as tmp:
            pptx_path = Path(tmp) / "roundtrip.pptx"
            with zipfile.ZipFile(pptx_path, "w") as zf:
                _write_roster(zf, ["ppt/slides/slide1.xml", "ppt/slides/slide2.xml"])
                for slide_i in (1, 2):
                    zf.writestr(
                        f"ppt/slides/slide{slide_i}.xml",
                        f'<p:sld xmlns:p="{p_ns}" xmlns:c="{c_ns}" xmlns:r="{r_ns}">'
                        '<c:chart r:id="rId2"/></p:sld>',
                    )
                    zf.writestr(
                        f"ppt/slides/_rels/slide{slide_i}.xml.rels",
                        f'<Relationships xmlns="{rel_ns}">'
                        '<Relationship Id="rId2" '
                        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart" '
                        'Target="../charts/chart1_data_b29937bc27252cdd1af0.xml"/>'
                        "</Relationships>",
                    )
                zf.writestr(
                    "ppt/charts/chart1_data_b29937bc27252cdd1af0.xml",
                    f'<c:chartSpace xmlns:c="{c_ns}" xmlns:r="{r_ns}">'
                    '<c:externalData r:id="rId1"/></c:chartSpace>',
                )
                zf.writestr(
                    "ppt/charts/_rels/chart1_data_b29937bc27252cdd1af0.xml.rels",
                    f'<Relationships xmlns="{rel_ns}">'
                    '<Relationship Id="rId1" '
                    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/package" '
                    'Target="../embeddings/Microsoft_Excel_Worksheet1.xlsx"/>'
                    '<Relationship Id="rId9" '
                    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/package" '
                    'Target="../embeddings/unused_rel.xlsx"/>'
                    "</Relationships>",
                )
                zf.writestr("ppt/embeddings/Microsoft_Excel_Worksheet1.xlsx", _minimal_workbook([[1]]))
                zf.writestr("ppt/embeddings/unused_rel.xlsx", b"PK\x05\x06" + b"\x00" * 18)
                # Unreferenced orphan chart & workbook must NOT be counted.
                zf.writestr("ppt/charts/chart99.xml", f'<c:chartSpace xmlns:c="{c_ns}"/>')
                zf.writestr("ppt/embeddings/orphan.xlsx", b"PK\x05\x06" + b"\x00" * 18)
            counts = _package_part_counts(pptx_path)
            self.assertEqual(counts["charts"], 2)
            self.assertEqual(counts["workbooks"], 1)

            # M1: wrong relationship type (image PNG) and dual mc:Choice must not inflate counts.
            bogus_pptx = Path(tmp) / "bogus.pptx"
            with zipfile.ZipFile(bogus_pptx, "w") as zf:
                _write_roster(zf, ["ppt/slides/slide1.xml"])
                zf.writestr(
                    "ppt/slides/slide1.xml",
                    f'<p:sld xmlns:p="{p_ns}" xmlns:c="{c_ns}" xmlns:r="{r_ns}" xmlns:mc="{mc_ns}">'
                    '<c:chart r:id="rIdBad"/>'
                    '<mc:AlternateContent>'
                    '<mc:Choice Requires="c14"><c:chart r:id="rIdGood"/></mc:Choice>'
                    '<mc:Choice Requires="c15"><c:chart r:id="rIdGood"/></mc:Choice>'
                    '<mc:Fallback><c:chart r:id="rIdGood"/></mc:Fallback>'
                    "</mc:AlternateContent></p:sld>",
                )
                zf.writestr(
                    "ppt/slides/_rels/slide1.xml.rels",
                    f'<Relationships xmlns="{rel_ns}">'
                    '<Relationship Id="rIdBad" '
                    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                    'Target="../media/image1.png"/>'
                    '<Relationship Id="rIdGood" '
                    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart" '
                    'Target="../charts/chart1.xml"/>'
                    "</Relationships>",
                )
                zf.writestr("ppt/media/image1.png", b"\x89PNG\r\n\x1a\n")
                zf.writestr("ppt/charts/chart1.xml", f'<c:chartSpace xmlns:c="{c_ns}"/>')
            bogus_counts = _package_part_counts(bogus_pptx)
            self.assertEqual(bogus_counts["charts"], 1)
            self.assertEqual(bogus_counts["workbooks"], 0)

    def test_postflight_resolves_scoped_choices_and_checks_workbook_parts(self) -> None:
        rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
        r_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        c_ns = "http://schemas.openxmlformats.org/drawingml/2006/chart"
        mc_ns = "http://schemas.openxmlformats.org/markup-compatibility/2006"
        ns = f'xmlns:c="{c_ns}" xmlns:r="{r_ns}" xmlns:mc="{mc_ns}"'
        workbook = _minimal_workbook([["A", 1]])
        missing_sheet = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(workbook)) as source, zipfile.ZipFile(missing_sheet, "w") as target_zip:
            for path in source.namelist():
                if not path.startswith("xl/worksheets/"):
                    target_zip.writestr(path, source.read(path))
        for rel_type, target, data, expected in (
            (f"{r_ns}/package", "book.xlsx", workbook, 1),
            (f"{r_ns}/image", "book.xlsx", workbook, 0),
            ("urn:other/package", "book.xlsx", workbook, 0),
            (f"{r_ns}/package", "slide.xml", workbook, 0),
            (f"{r_ns}/package", "book.xlsx", b"<slide/>", 0),
            (f"{r_ns}/package", "book.xlsx", missing_sheet.getvalue(), 0),
            (f"{r_ns}/package", "book.xlsx", b"PK\x05\x06" + b"\x00" * 18, 0),
        ):
            with self.subTest(rel_type=rel_type, target=target, expected=expected):
                package = io.BytesIO()
                with zipfile.ZipFile(package, "w") as archive:
                    _write_roster(archive, ["ppt/slides/slide1.xml"])
                    archive.writestr(
                        "ppt/slides/slide1.xml",
                        f'<sld {ns} xmlns:alias="{c_ns}"><mc:AlternateContent>'
                        '<mc:Choice xmlns:alias="urn:unknown" Requires="c alias"/>'
                        '<mc:Choice Requires="alias"><c:chart r:id="one"/></mc:Choice>'
                        '<mc:Fallback/></mc:AlternateContent></sld>',
                    )
                    archive.writestr(
                        "ppt/slides/_rels/slide1.xml.rels",
                        f'<Relationships xmlns="{rel_ns}"><Relationship Id="one" '
                        f'Type="{r_ns}/chart" Target="../charts/chart.xml"/></Relationships>',
                    )
                    archive.writestr(
                        "ppt/charts/chart.xml",
                        f'<c:chartSpace {ns}><mc:AlternateContent>'
                        '<mc:Choice Requires="unknown"><c:externalData r:id="other"/></mc:Choice>'
                        '<mc:Fallback><c:externalData r:id="data"/></mc:Fallback>'
                        '</mc:AlternateContent></c:chartSpace>',
                    )
                    archive.writestr(
                        "ppt/charts/_rels/chart.xml.rels",
                        f'<Relationships xmlns="{rel_ns}"><Relationship Id="data" '
                        f'Type="{rel_type}" Target="{target}"/><Relationship Id="other" '
                        f'Type="{r_ns}/package" Target="orphan.xlsx"/></Relationships>',
                    )
                    archive.writestr(f"ppt/charts/{target}", data)
                    archive.writestr("ppt/charts/orphan.xlsx", workbook)
                counts = _package_part_counts(package)
                self.assertEqual(counts["charts"], 1)
                self.assertEqual(counts["workbooks"], expected)

    def test_postflight_receipt_and_report_include_native_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "proj"
            svg_dir = project / "input"
            svg_dir.mkdir(parents=True)
            (svg_dir / "01.svg").write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" font-family="Arial">'
                '<rect width="1280" height="720" fill="#FFFFFF"/>'
                '<g id="c1" data-pptx-replace-with="chart" data-pptx-native-authority="json">'
                '<metadata type="application/json">'
                '{"x":60,"y":80,"width":500,"height":280,"name":"c1","type":"column",'
                '"categories":["Q1","Q2"],"series":[{"name":"Rev","values":[10,20]}]}'
                "</metadata>"
                '<rect x="60" y="80" width="500" height="280" fill="#F8FAFC"/>'
                "</g>"
                '<g id="t1" data-pptx-replace-with="table" data-pptx-native-authority="json">'
                '<metadata type="application/json">'
                '{"schema":"ppt-master.semantic-table.v2","x":620,"y":80,"width":500,"height":200,'
                '"columns":["Col A","Col B"],"rows":[["R1","10"]]}'
                "</metadata>"
                '<rect x="620" y="80" width="500" height="200" fill="#F8FAFC"/>'
                "</g></svg>",
                encoding="utf-8",
            )
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
                rc = export_main([
                    str(project), "--source", "input", "--native-charts-and-tables",
                ])
            self.assertEqual(rc, 0, stdout.getvalue())
            self.assertIn("[NATIVE] charts=1 tables=1 workbooks=1", stdout.getvalue())
            out_pptx, = (project / "exports").glob("*.pptx")
            self.assertRegex(out_pptx.name, r"^proj_\d{8}_\d{6}_native_charts_tables\.pptx$")
            report_path = project / "validation" / f"{out_pptx.stem}.report.json"
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["package"]["charts"], 1)
            self.assertEqual(report["package"]["tables"], 1)
            self.assertEqual(report["package"]["workbooks"], 1)


class ChartJsonStrictValidationTests(unittest.TestCase):
    def test_unknown_chart_fields_are_rejected(self) -> None:
        base = {
            "type": "column",
            "categories": ["Q1", "Q2"],
            "series": [{"name": "Rev", "values": [10, 20]}],
        }
        invalid_payloads = (
            ("top_trendline", {**base, "trendline": {"type": "linear"}}),
            ("top_error_bars", {**base, "error_bars": {"value": 2}}),
            ("top_schema", {**base, "schema": "unknown"}),
            ("pie_start_angle", {"type": "pie", "categories": ["A", "B"], "series": [{"name": "S", "values": [1, 2]}], "pie": {"start_angle": 90}}),
            ("histogram_bin_width", {"type": "histogram", "values": [1, 2, 3], "histogram": {"bin_width": 5}}),
            ("of_pie_split_pos", {"type": "of_pie", "categories": ["A", "B"], "series": [{"name": "S", "values": [1, 2]}], "of_pie": {"split_pos": 2}}),
            ("series_trendline", {**base, "series": [{"name": "Rev", "values": [10, 20], "trendline": True}]}),
            ("style_unknown", {**base, "style": {"shadow_blur": 8}}),
            ("data_labels_unknown", {**base, "data_labels": {"show_value": True, "callout": True}}),
            ("point_label_unknown", {**base, "data_labels": {"points": [{"idx": 0, "glow": True}]}}),
            ("xy_series_unknown", {"type": "scatter", "series": [{"name": "S", "x": [1], "y": [2], "trendline": True}]}),
            ("xy_point_unknown", {"type": "scatter", "series": [{"name": "S", "points": [{"x": 1, "y": 2, "label": "P1"}]}]}),
            ("box_whisker_unknown", {"type": "boxWhisker", "series": [{"name": "S", "values": [1, 2, 3], "whisker_mode": "iqr"}]}),
            ("style_unconsumed_fontSize", {**base, "style": {"fontSize": 14}}),
            ("column_stray_plots", {**base, "plots": [{"type": "line", "series": [{"name": "L", "values": [1, 2]}]}]}),
            ("histogram_series_trendline", {"type": "histogram", "series": [{"values": [1, 2, 3], "trendline": True}]}),
        )
        for name, payload in invalid_payloads:
            with self.subTest(case=name):
                with self.assertRaisesRegex(RuntimeError, "unsupported field"):
                    validate_chart_payload(payload)

        # Mutual-exclusion & chart-type-scoped rejections (H2).
        semantic_rejects = (
            ("histogram_two_series", {"type": "histogram", "series": [{"values": [1, 2]}, {"values": [3, 4]}]}),
            ("histogram_values_and_series", {"type": "histogram", "values": [1, 2], "series": [{"values": [3, 4]}]}),
            (
                "combo_root_data_labels",
                {
                    "type": "combo",
                    "categories": ["A", "B"],
                    "plots": [
                        {"type": "column", "series": [{"name": "A1", "values": [20, 10]}]},
                        {"type": "line", "series": [{"name": "L1", "values": [5, 10]}]},
                    ],
                    "data_labels": {"show_value": True, "number_format": "0.0"},
                },
            ),
            (
                "combo_plots_and_root_series",
                {
                    "type": "combo",
                    "categories": ["A", "B"],
                    "plots": [{"type": "column", "series": [{"name": "A1", "values": [20, 10]}]}],
                    "series": [{"name": "Ignored", "type": "line", "values": [5, 10]}],
                },
            ),
            (
                "combo_typed_series_nested_series",
                {
                    "type": "combo",
                    "categories": ["A", "B"],
                    "series": [{
                        "name": "A1", "type": "column", "values": [1, 2],
                        "series": [{"values": [88, 99], "trendline": True}],
                    }],
                },
            ),
            (
                "conflicting_data_labels_aliases",
                {
                    **base,
                    "data_labels": False,
                    "dataLabels": {"show_value": True, "number_format": "0.0"},
                },
            ),
            (
                "waterfall_conflicting_subtotals",
                {
                    "type": "waterfall",
                    "categories": ["A", "B", "C"],
                    "values": [10, 20, 30],
                    "subtotals": [0],
                    "subtotal_indices": [2],
                },
            ),
            (
                "xy_conflicting_y_and_values",
                {
                    "type": "scatter",
                    "series": [{"name": "S", "x": [1, 2], "y": [3, 4], "values": [5, 6]}],
                },
            ),
        )
        for name, payload in semantic_rejects:
            with self.subTest(case=name):
                with self.assertRaises(RuntimeError):
                    validate_chart_payload(payload)

        # H2-A: single-point number_format must NOT project formatted label for deleted/unlisted point.
        combo_point_fmt_payload = {
            "x": 0, "y": 0, "width": 400, "height": 260,
            "type": "combo",
            "categories": ["A", "B"],
            "plots": [
                {
                    "type": "column",
                    "series": [{
                        "name": "S",
                        "values": [1, 2],
                        "data_labels": {"points": [{"idx": 0, "number_format": "0.0"}]},
                    }],
                },
                {"type": "line", "series": [{"name": "L", "values": [3, 4]}]},
            ],
        }
        combo_point_fmt_el = ET.fromstring(
            '<g id="c_ptfmt" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(combo_point_fmt_payload)}</metadata>'
            '<text x="100" y="220">A</text><text x="300" y="220">B</text>'
            '<text x="100" y="100">1.0</text><text x="300" y="60">2.0</text>'
            "</g>"
        )
        pt_warnings = native_object_projection_warnings(combo_point_fmt_el)
        self.assertTrue(any("2.0" in w and "not projected" in w for w in pt_warnings), pt_warnings)

        # H2-B: chart_plots alias formats labels properly without false-positive warning.
        combo_alias_payload = {
            "x": 0, "y": 0, "width": 400, "height": 260,
            "type": "combo",
            "categories": ["A", "B"],
            "chart_plots": [
                {
                    "type": "column",
                    "data_labels": {"show_value": True, "number_format": "0.0"},
                    "series": [{"name": "S", "values": [1, 2]}],
                },
                {"type": "line", "series": [{"name": "L", "values": [3, 4]}]},
            ],
        }
        combo_alias_el = ET.fromstring(
            '<g id="c_alias" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(combo_alias_payload)}</metadata>'
            '<text x="100" y="220">A</text><text x="300" y="220">B</text>'
            '<text x="100" y="100">1.0</text><text x="300" y="60">2.0</text>'
            "</g>"
        )
        self.assertEqual(native_object_projection_warnings(combo_alias_el), [])

    def test_writer_to_importer_roundtrip_accepts_point_data_label_flags_and_root_colors(self) -> None:
        # H1: Writer -> extract_native_chart_payload() -> validate_chart_payload() roundtrip.
        cases = (
            ("points_idx", {"points": [0]}),
            ("point_colors", {"colors": ["#CCCCCC", "#112233"]}),
            (
                "point_flag_overrides",
                {
                    "show_value": True,
                    "points": [{"idx": 0, "show_category": True, "show_value": False}],
                },
            ),
        )
        elem = ET.fromstring('<g id="c1" data-pptx-replace-with="chart" data-pptx-native-authority="json"/>')
        for name, dl_cfg in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                payload = {
                    "type": "column",
                    "categories": ["A", "B"],
                    "series": [{"name": "S", "values": [1, 2]}],
                    "data_labels": dl_cfg,
                }
                xml_bytes = _chart_xml(
                    elem,
                    payload,
                    chart_rels_id="rId1",
                    chart_data=_chart_data(payload),
                    chart_bounds=(0, 0, 4000000, 3000000),
                )
                src_pptx = Path(tmp) / "roundtrip.pptx"
                with zipfile.ZipFile(src_pptx, "w") as zf:
                    zf.writestr("ppt/charts/chart1.xml", xml_bytes)
                    zf.writestr(
                        "ppt/presentation.xml",
                        '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:sldIdLst/></p:presentation>',
                    )
                slide = PartRef("ppt/slides/slide1.xml", ET.Element("slide"), {
                    "rId1": {"target": "ppt/charts/chart1.xml"},
                })
                graphic = ET.fromstring(
                    '<a:graphicData xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                    'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                    'uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
                    '<c:chart r:id="rId1"/></a:graphicData>'
                )
                palette = ColorPalette(None, None)
                with OoxmlPackage(src_pptx) as pkg:
                    result = extract_native_chart_payload(
                        graphic, Xfrm(0.0, 0.0, 400.0, 300.0), slide, pkg, palette,
                    )
                self.assertIsNone(
                    result.native_status,
                    f"importer rejected roundtrip chart: {result.native_status}",
                )
                self.assertIsNotNone(result.native_payload)
                validate_chart_payload(result.native_payload)
                # Mutate extracted data, re-export to chart XML, and re-import (complete H1 closure).
                edited = dict(result.native_payload)
                edited["series"] = [{**edited["series"][0], "values": [3, 4]}]
                re_xml = _chart_xml(
                    elem,
                    edited,
                    chart_rels_id="rId1",
                    chart_data=_chart_data(edited),
                    chart_bounds=(0, 0, 4000000, 3000000),
                )
                re_pptx = Path(tmp) / "roundtrip_re.pptx"
                with zipfile.ZipFile(re_pptx, "w") as zf:
                    zf.writestr("ppt/charts/chart1.xml", re_xml)
                    zf.writestr(
                        "ppt/presentation.xml",
                        '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:sldIdLst/></p:presentation>',
                    )
                with OoxmlPackage(re_pptx) as pkg2:
                    result2 = extract_native_chart_payload(
                        graphic, Xfrm(0.0, 0.0, 400.0, 300.0), slide, pkg2, palette,
                    )
                self.assertIsNone(result2.native_status, result2.native_status)
                self.assertEqual(result2.native_payload["series"][0]["values"], [3, 4])

        # H2: Root colors actually change emitted chart XML on classic charts.
        base_payload = {
            "type": "column",
            "categories": ["A", "B"],
            "series": [{"name": "S", "values": [1, 2]}],
        }
        colored_payload = {**base_payload, "colors": ["#112233"]}
        xml_plain = _chart_xml(
            elem, base_payload, chart_rels_id="rId1",
            chart_data=_chart_data(base_payload), chart_bounds=(0, 0, 4000000, 3000000),
        )
        xml_colored = _chart_xml(
            elem, colored_payload, chart_rels_id="rId1",
            chart_data=_chart_data(colored_payload), chart_bounds=(0, 0, 4000000, 3000000),
        )
        self.assertIn(b"112233", xml_colored)
        self.assertNotEqual(xml_plain, xml_colored)


class DataAttributionParityTests(unittest.TestCase):
    @staticmethod
    def _chart_warnings(body: str, **payload: object) -> list[str]:
        data = {"x": 0, "y": 0, "width": 440, "height": 260, **payload}
        marker = ET.fromstring(
            '<g id="chart" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(data)}</metadata>{body}</g>'
        )
        return native_object_projection_warnings(marker)

    def test_numeric_categories_and_values_share_text_but_have_distinct_lanes(self) -> None:
        body = (
            '<rect x="95" y="20" width="60" height="180" fill="#4472C4"/>'
            '<rect x="245" y="110" width="60" height="90" fill="#4472C4"/>'
            '<text x="125" y="16">100</text><text x="275" y="106">50</text>'
            '<text x="125" y="220">50</text><text x="275" y="220">100</text>'
        )
        for reversed_axis, wrong in ((False, True), (True, False)):
            with self.subTest(reversed_axis=reversed_axis):
                warnings = self._chart_warnings(
                    body, type="column", categories=["100", "50"],
                    series=[{"name": "Score", "values": [50, 100]}],
                    data_labels={"show_value": True}, axes={"category": {"reverse": reversed_axis}},
                )
                if wrong:
                    self.assertEqual(len(warnings), 1, warnings)
                    self.assertIn("axes.category.reverse: true", warnings[0])
                else:
                    self.assertEqual(warnings, [])

    def test_value_axis_ticks_are_excluded_even_next_to_an_outer_category(self) -> None:
        for role, x in (("", 49), ('id="value-axis"', 50), ('class="secondary_value_axis_ticks"', 56)):
            with self.subTest(role=role, x=x):
                body = (
                    f'<g {role}><text x="{x}" y="200" text-anchor="end">0</text>'
                    f'<text x="{x}" y="20" text-anchor="end">100</text></g>'
                    '<polyline points="50,110 350,20" fill="none" stroke="#4472C4"/>'
                    '<text x="50" y="220">A</text><text x="350" y="220">B</text>'
                )
                warnings = self._chart_warnings(
                    body, type="line", categories=["A", "B"], series=[{"name": "S", "values": [50, 100]}],
                    axes={"value": {"minimum": 0, "maximum": 100, "major_unit": 100, "cross_between": "mid_category"}},
                )
                self.assertEqual(warnings, [])

    def test_single_cluster_uses_signed_geometry_and_keeps_labels_at_tick_values(self) -> None:
        for chart_type, body, labels in (
            (
                "column",
                '<rect x="90" y="40" width="40" height="80" fill="#1F77B4"/>'
                '<rect x="170" y="120" width="40" height="80" fill="#FF7F0E"/>'
                '<text x="150" y="240">Total</text>',
                '<text x="110" y="35">{}</text><text x="190" y="215">{}</text>',
            ),
            (
                "bar",
                '<rect x="150" y="40" width="80" height="40" fill="#1F77B4"/>'
                '<rect x="70" y="120" width="80" height="40" fill="#FF7F0E"/>'
                '<text x="15" y="100">Total</text>',
                '<text x="235" y="60">{}</text><text x="48" y="140">{}</text>',
            ),
        ):
            for with_labels in (True, False):
                for reverse in (False, True):
                    with self.subTest(chart_type=chart_type, labels=with_labels, reverse=reverse):
                        values = [-10, 10] if reverse else [10, -10]
                        payload = {
                            "type": chart_type, "categories": ["Total"],
                            "style": {"colors": ["#1F77B4", "#FF7F0E"]},
                            "axes": {"value": {"minimum": -10, "maximum": 10, "major_unit": 10, "reverse": reverse}},
                            "series": [{"name": "A", "values": [values[0]]}, {"name": "B", "values": [values[1]]}],
                        }
                        fixture = body
                        if with_labels:
                            payload["data_labels"] = {"show_value": True}
                            fixture += labels.format(*values)
                        self.assertEqual(self._chart_warnings(fixture, **payload), [])
                        payload["series"][0]["values"], payload["series"][1]["values"] = [values[1]], [values[0]]
                        warnings = self._chart_warnings(fixture, **payload)
                        self.assertTrue(any("bar geometry" in w for w in warnings), warnings)
                        if with_labels:
                            self.assertTrue(any("attribution mismatch" in w for w in warnings), warnings)

    def test_bar_role_takes_precedence_over_subject_words_in_group_ids(self) -> None:
        for group_id in ("power-grid-bars", "microgrid_columns", "axisymmetric-bars-2"):
            with self.subTest(group_id=group_id):
                body = (
                    f'<g id="{group_id}"><rect x="75" y="110" width="40" height="90" fill="#4472C4"/>'
                    '<rect x="180" y="20" width="40" height="180" fill="#4472C4"/></g>'
                    '<g id="gridlines"><rect x="75" y="20" width="40" height="180" fill="#EEEEEE"/></g>'
                    '<text x="95" y="225">A</text><text x="200" y="225">B</text>'
                )
                warnings = self._chart_warnings(
                    body, type="column", categories=["A", "B"], series=[{"name": "S", "values": [100, 50]}],
                )
                self.assertTrue(any("bar geometry" in w for w in warnings), warnings)

    def test_doughnut_stroke_separates_inner_percentages_from_external_legend(self) -> None:
        payload = {
            "type": "doughnut", "categories": ["East", "West"],
            "series": [{"name": "Share", "values": [70, 30]}],
            "show_legend": True, "notes": ["70%", "30%"],
        }
        for ring in (
            '<circle cx="130" cy="130" r="70" fill="none" stroke="#4472C4" stroke-width="50"/>',
            '<g transform="scale(2)" style="stroke-width:25px">'
            '<circle cx="65" cy="65" r="35" fill="none" stroke="#4472C4"/></g>',
        ):
            with self.subTest(ring=ring):
                body = (
                    f'{ring}<text x="214" y="150">70%</text><text x="50" y="110">30%</text>'
                    '<g id="legend"><text x="260" y="110">East</text><text x="260" y="150">West</text></g>'
                )
                self.assertEqual(self._chart_warnings(body, **payload), [])
                swapped = body + '<text x="360" y="110">30%</text><text x="360" y="150">70%</text>'
                warnings = self._chart_warnings(swapped, **payload)
                self.assertTrue(any("attribution mismatch" in w for w in warnings), warnings)

    def _bar_chart_marker(self, values: list[int], categories: list[str] | None = None, *, with_labels: bool = True) -> ET.Element:
        cats = categories or ["Alpha", "Beta", "Gamma"]
        payload = {
            "x": 100, "y": 100, "width": 500, "height": 240,
            "type": "bar",
            "categories": cats,
            "plot_area": {"x": 220, "y": 110, "width": 320, "height": 210},
            "series": [{"name": "Score", "values": values}],
        }
        if with_labels:
            payload["data_labels"] = {"show_value": True}
        labels_xml = (
            '<text x="530" y="150">90</text>'
            '<text x="410" y="220">50</text>'
            '<text x="310" y="290">20</text>'
            if with_labels else ""
        )
        return ET.fromstring(
            '<g id="bar1" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
            '<text x="200" y="150" text-anchor="end">Alpha</text>'
            '<text x="200" y="220" text-anchor="end">Beta</text>'
            '<text x="200" y="290" text-anchor="end">Gamma</text>'
            '<rect x="220" y="130" width="300" height="30" fill="#4472C4"/>'
            '<rect x="220" y="200" width="180" height="30" fill="#4472C4"/>'
            '<rect x="220" y="270" width="80" height="30" fill="#4472C4"/>'
            f"{labels_xml}"
            "</g>"
        )

    def test_chart_swapped_values_and_middle_categories_are_caught(self) -> None:
        self.assertEqual(native_object_projection_warnings(self._bar_chart_marker([90, 50, 20])), [])

        swapped_vals = native_object_projection_warnings(self._bar_chart_marker([20, 50, 90]))
        self.assertTrue(any("attribution mismatch" in w for w in swapped_vals), swapped_vals)
        self.assertTrue(any("bar geometry" in w for w in swapped_vals), swapped_vals)

        # Even without data labels, bar geometry rank catches swapped values.
        geom_only = native_object_projection_warnings(
            self._bar_chart_marker([20, 50, 90], with_labels=False)
        )
        self.assertTrue(any("bar geometry" in w for w in geom_only), geom_only)

        # Middle category swap (first and last unchanged!) is caught.
        payload = {
            "x": 100, "y": 100, "width": 500, "height": 240,
            "type": "column",
            "categories": ["Q1", "Q3", "Q2", "Q4"],
            "series": [{"name": "S", "values": [10, 20, 30, 40]}],
        }
        col_marker = ET.fromstring(
            '<g id="col1" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
            '<text x="150" y="320">Q1</text>'
            '<text x="250" y="320">Q2</text>'
            '<text x="350" y="320">Q3</text>'
            '<text x="450" y="320">Q4</text>'
            "</g>"
        )
        cat_warn = native_object_projection_warnings(col_marker)
        self.assertTrue(any("out of order" in w for w in cat_warn), cat_warn)

    def test_pie_slice_value_swap_is_caught(self) -> None:
        def make_pie(vals: list[int]) -> ET.Element:
            payload = {
                "x": 100, "y": 100, "width": 400, "height": 300,
                "type": "pie",
                "categories": ["North", "South"],
                "series": [{"name": "Share", "values": vals}],
                "notes": ["North", "70", "South", "30"],
            }
            return ET.fromstring(
                '<g id="pie1" data-pptx-replace-with="chart">'
                f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
                '<text x="180" y="180">North</text><text x="180" y="200">70</text>'
                '<text x="400" y="180">South</text><text x="400" y="200">30</text>'
                "</g>"
            )

        self.assertEqual(native_object_projection_warnings(make_pie([70, 30])), [])
        swapped = native_object_projection_warnings(make_pie([30, 70]))
        self.assertTrue(any("attribution mismatch" in w for w in swapped), swapped)

    def test_table_swapped_cells_are_caught_both_with_and_without_column_widths(self) -> None:
        for include_widths in (True, False):
            with self.subTest(include_widths=include_widths):
                def make_table(rows: list[list[str]]) -> ET.Element:
                    payload: dict = {
                        "schema": "ppt-master.semantic-table.v2",
                        "x": 100, "y": 100, "width": 400, "height": 150,
                        "columns": [
                            {"text": "Metric", "align": "l"},
                            {"text": "Value", "align": "l"},
                        ],
                        "rows": rows,
                    }
                    if include_widths:
                        payload["column_widths"] = [200, 200]
                    return ET.fromstring(
                        '<g id="tbl1" data-pptx-replace-with="table">'
                        f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
                        '<rect x="100" y="100" width="400" height="50" fill="#1E293B"/>'
                        '<rect x="100" y="150" width="400" height="50" fill="#FFFFFF"/>'
                        '<rect x="100" y="200" width="400" height="50" fill="#F8FAFC"/>'
                        '<text x="120" y="130" fill="#FFFFFF">Metric</text>'
                        '<text x="320" y="130" fill="#FFFFFF">Value</text>'
                        '<text x="120" y="180" fill="#1F2937">Latency</text>'
                        '<text x="320" y="180" fill="#1F2937">12ms</text>'
                        '<text x="120" y="230" fill="#1F2937">Uptime</text>'
                        '<text x="320" y="230" fill="#1F2937">99.9%</text>'
                        "</g>"
                    )

                ok = native_object_projection_warnings(
                    make_table([["Latency", "12ms"], ["Uptime", "99.9%"]])
                )
                self.assertFalse(any("attribution mismatch" in w for w in ok), ok)

                swapped_rows = native_object_projection_warnings(
                    make_table([["Latency", "99.9%"], ["Uptime", "12ms"]])
                )
                self.assertTrue(any("attribution mismatch" in w for w in swapped_rows), swapped_rows)

                swapped_cols = native_object_projection_warnings(
                    make_table([["12ms", "Latency"], ["Uptime", "99.9%"]])
                )
                self.assertTrue(any("attribution mismatch" in w for w in swapped_cols), swapped_cols)

    def test_table_pure_text_per_cell_rects_group_bounds_ancestor_transform_seams_and_merges(self) -> None:
        base_payload = {
            "schema": "ppt-master.semantic-table.v2",
            "x": 0, "y": 0, "width": 400, "height": 100,
            "column_widths": [1, 1], "row_heights": [1, 1],
            "rows": [["A", "20"], ["B", "10"]],
        }
        # H5: pure-text and per-cell-rect layouts both catch swapped cells.
        pure_text = ET.fromstring(
            '<g id="t_text" data-pptx-replace-with="table">'
            f'<metadata type="application/json">{json.dumps(base_payload)}</metadata>'
            '<text x="10" y="30">A</text><text x="210" y="30">10</text>'
            '<text x="10" y="80">B</text><text x="210" y="80">20</text>'
            "</g>"
        )
        self.assertTrue(
            any("attribution mismatch" in w for w in native_object_projection_warnings(pure_text)),
        )
        per_cell = ET.fromstring(
            '<g id="t_cells" data-pptx-replace-with="table">'
            f'<metadata type="application/json">{json.dumps(base_payload)}</metadata>'
            '<rect x="0" y="0" width="200" height="50" fill="#FFFFFF"/>'
            '<rect x="200" y="0" width="200" height="50" fill="#FFFFFF"/>'
            '<rect x="0" y="50" width="200" height="50" fill="#F8FAFC"/>'
            '<rect x="200" y="50" width="200" height="50" fill="#F8FAFC"/>'
            '<text x="10" y="30">A</text><text x="210" y="30">10</text>'
            '<text x="10" y="80">B</text><text x="210" y="80">20</text>'
            "</g>"
        )
        self.assertTrue(
            any("attribution mismatch" in w for w in native_object_projection_warnings(per_cell)),
        )
        # H5: group-attribute bounds data-pptx-x/y/width/height.
        attr_payload = {
            "schema": "ppt-master.semantic-table.v2",
            "column_widths": [1, 1], "row_heights": [1, 1],
            "rows": [["A", "20"], ["B", "10"]],
        }
        attr_bounds = ET.fromstring(
            '<g id="t_attr" data-pptx-replace-with="table" '
            'data-pptx-x="0" data-pptx-y="0" data-pptx-width="400" data-pptx-height="100">'
            f'<metadata type="application/json">{json.dumps(attr_payload)}</metadata>'
            '<rect x="0" y="0" width="400" height="50" fill="#FFFFFF"/>'
            '<rect x="0" y="50" width="400" height="50" fill="#F8FAFC"/>'
            '<text x="10" y="30">A</text><text x="210" y="30">10</text>'
            '<text x="10" y="80">B</text><text x="210" y="80">20</text>'
            "</g>"
        )
        self.assertTrue(
            any("attribution mismatch" in w for w in native_object_projection_warnings(attr_bounds)),
        )

        # H5: <text><tspan x y> and <text transform="translate(x,y)"> cannot bypass table attribution.
        for name, text_nodes in (
            (
                "tspan_positioned",
                '<text><tspan x="10" y="30">A</tspan></text>'
                '<text><tspan x="210" y="30">10</tspan></text>'
                '<text><tspan x="10" y="80">B</tspan></text>'
                '<text><tspan x="210" y="80">20</tspan></text>',
            ),
            (
                "text_translate_only",
                '<text transform="translate(10,30)">A</text>'
                '<text transform="translate(210,30)">10</text>'
                '<text transform="translate(10,80)">B</text>'
                '<text transform="translate(210,80)">20</text>',
            ),
        ):
            with self.subTest(case=name):
                tbl_pos = ET.fromstring(
                    '<g id="t_pos" data-pptx-replace-with="table">'
                    f'<metadata type="application/json">{json.dumps(base_payload)}</metadata>'
                    f"{text_nodes}</g>"
                )
                self.assertTrue(
                    any("attribution mismatch" in w for w in native_object_projection_warnings(tbl_pos)),
                )

        # H6: partial explicit bounds (omitting y) under ancestor translate(250,0) matches exporter space.
        partial_bounds_payload = {
            "schema": "ppt-master.semantic-table.v2",
            "x": 0, "width": 400, "height": 100,
            "column_widths": [1, 1], "row_heights": [1, 1],
            "rows": [["A", "10"], ["B", "20"]],
        }
        partial_root = ET.fromstring(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
            '<g transform="translate(250,0)">'
            '<g id="t_partial" data-pptx-replace-with="table">'
            f'<metadata type="application/json">{json.dumps(partial_bounds_payload)}</metadata>'
            '<rect x="0" y="0" width="400" height="50" fill="#FFFFFF"/>'
            '<rect x="0" y="50" width="400" height="50" fill="#F8FAFC"/>'
            '<text x="10" y="30">A</text><text x="210" y="30">10</text>'
            '<text x="10" y="80">B</text><text x="210" y="80">20</text>'
            "</g></g></svg>"
        )
        self.assertFalse(
            any(
                "attribution mismatch" in w
                for w in native_object_projection_warnings(
                    partial_root[0][0], ancestors=(partial_root[0],), document_root=partial_root,
                )
            )
        )

        # H6: legal ancestor translate must align coordinates without false positives.
        shifted_payload = {
            "schema": "ppt-master.semantic-table.v2",
            "x": 20, "y": 0, "width": 400, "height": 100,
            "column_widths": [1, 1], "row_heights": [1, 1],
            "rows": [["A", "10"], ["B", "20"]],
        }
        root = ET.fromstring(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
            '<g transform="translate(20,0)">'
            '<g id="t_shift" data-pptx-replace-with="table">'
            f'<metadata type="application/json">{json.dumps(shifted_payload)}</metadata>'
            '<rect x="0" y="0" width="400" height="50" fill="#FFFFFF"/>'
            '<rect x="0" y="50" width="400" height="50" fill="#F8FAFC"/>'
            '<text x="10" y="30">A</text><text x="210" y="30">10</text>'
            '<text x="10" y="80">B</text><text x="210" y="80">20</text>'
            "</g></g></svg>"
        )
        wrapper = root[0]
        marker = wrapper[0]
        self.assertFalse(
            any(
                "attribution mismatch" in w
                for w in native_object_projection_warnings(marker, ancestors=(wrapper,), document_root=root)
            )
        )

        # M3: zero-padding Col 2 text starting on seam x=200 / x=201 stays in Col 2.
        for col2_x in (200, 201):
            with self.subTest(col2_x=col2_x):
                seam_payload = {
                    "schema": "ppt-master.semantic-table.v2",
                    "x": 0, "y": 0, "width": 400, "height": 100,
                    "column_widths": [1, 1], "row_heights": [1, 1],
                    "rows": [["A", "10"], ["B", "20"]],
                }
                seam_tbl = ET.fromstring(
                    '<g id="t_seam" data-pptx-replace-with="table">'
                    f'<metadata type="application/json">{json.dumps(seam_payload)}</metadata>'
                    '<rect x="0" y="0" width="400" height="50" fill="#FFFFFF"/>'
                    '<rect x="0" y="50" width="400" height="50" fill="#F8FAFC"/>'
                    f'<text x="0" y="30" text-anchor="start">A</text><text x="{col2_x}" y="30" text-anchor="start">10</text>'
                    f'<text x="0" y="80" text-anchor="start">B</text><text x="{col2_x}" y="80" text-anchor="start">20</text>'
                    "</g>"
                )
                self.assertFalse(
                    any("attribution mismatch" in w for w in native_object_projection_warnings(seam_tbl)),
                )

        # M4: merged col_span=2 without column_widths catches swapped C vs M.
        merge_payload = {
            "schema": "ppt-master.semantic-table.v2",
            "x": 0, "y": 0, "width": 600, "height": 50,
            "rows": [[{"text": "M", "col_span": 2}, {"merge_continuation": True}, "C"]],
        }
        merge_swapped = ET.fromstring(
            '<g id="t_merge" data-pptx-replace-with="table">'
            f'<metadata type="application/json">{json.dumps(merge_payload)}</metadata>'
            '<rect x="0" y="0" width="600" height="50" fill="#FFFFFF"/>'
            '<text x="100" y="30">C</text><text x="500" y="30">M</text>'
            "</g>"
        )
        self.assertTrue(
            any("column order mismatch" in w for w in native_object_projection_warnings(merge_swapped)),
        )

    def test_chart_two_tick_axis_numeric_categories_multiseries_null_neg_and_pie_legend(self) -> None:
        # M5a: 2-tick value axis (0, 100 at x=43) without data_labels must NOT false-positive.
        for with_plot_area in (True, False):
            with self.subTest(with_plot_area=with_plot_area):
                payload_2tick: dict = {
                    "x": 0, "y": 0, "width": 400, "height": 240,
                    "type": "column",
                    "categories": ["A", "B"],
                    "series": [{"name": "S", "values": [50, 100]}],
                    "axes": {"value": {"minimum": 0, "maximum": 100, "major_unit": 100}},
                }
                if with_plot_area:
                    payload_2tick["plot_area"] = {"x": 50, "y": 20, "width": 300, "height": 180}
                m_2tick = ET.fromstring(
                    '<g id="c_2tick" data-pptx-replace-with="chart">'
                    f'<metadata type="application/json">{json.dumps(payload_2tick)}</metadata>'
                    '<text x="43" y="200" text-anchor="end">0</text>'
                    '<text x="43" y="20" text-anchor="end">100</text>'
                    '<rect x="95" y="110" width="60" height="90" fill="#4472C4"/>'
                    '<rect x="245" y="20" width="60" height="180" fill="#4472C4"/>'
                    '<text x="125" y="220" text-anchor="middle">A</text>'
                    '<text x="275" y="220" text-anchor="middle">B</text>'
                    "</g>"
                )
                self.assertEqual(native_object_projection_warnings(m_2tick), [])

        # M5b: numeric categories ["50", "100"] colliding with values [100, 50].
        num_cat_payload = {
            "x": 0, "y": 0, "width": 400, "height": 240,
            "type": "column",
            "plot_area": {"x": 50, "y": 20, "width": 300, "height": 180},
            "categories": ["50", "100"],
            "series": [{"name": "S", "values": [100, 50]}],
            "data_labels": {"show_value": True},
        }
        m_num_cat = ET.fromstring(
            '<g id="c_numcat" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(num_cat_payload)}</metadata>'
            '<rect x="95" y="20" width="60" height="180" fill="#4472C4"/>'
            '<rect x="245" y="110" width="60" height="90" fill="#4472C4"/>'
            '<text x="125" y="16" text-anchor="middle">100</text>'
            '<text x="275" y="106" text-anchor="middle">50</text>'
            '<text x="125" y="220" text-anchor="middle">50</text>'
            '<text x="275" y="220" text-anchor="middle">100</text>'
            "</g>"
        )
        self.assertEqual(native_object_projection_warnings(m_num_cat), [])

        # M5c: mid_category line chart without plot_area with 2 outer ticks at x=43 (cat centers 50, 350).
        mid_cat_payload = {
            "x": 0, "y": 0, "width": 400, "height": 240,
            "type": "line",
            "categories": ["A", "B"],
            "series": [{"name": "S", "values": [50, 100]}],
            "axes": {"value": {"minimum": 0, "maximum": 100, "major_unit": 100, "cross_between": "mid_category"}},
        }
        m_mid_cat = ET.fromstring(
            '<g id="c_mid" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(mid_cat_payload)}</metadata>'
            '<text x="43" y="200" text-anchor="end">0</text>'
            '<text x="43" y="20" text-anchor="end">100</text>'
            '<polyline points="50,110 350,20" fill="none" stroke="#4472C4"/>'
            '<text x="50" y="220" text-anchor="middle">A</text>'
            '<text x="350" y="220" text-anchor="middle">B</text>'
            "</g>"
        )
        self.assertEqual(native_object_projection_warnings(m_mid_cat), [])

        # M6: clustered 2-series same-category swap is caught WITH and WITHOUT plot_area, and for 1 category.
        def _multi_marker(n_vals: list[int], s_vals: list[int], *, with_pa: bool = True) -> ET.Element:
            p: dict = {
                "x": 0, "y": 0, "width": 400, "height": 260,
                "type": "column",
                "style": {"colors": ["#1F77B4", "#FF7F0E"]},
                "categories": ["A", "B"],
                "series": [
                    {"name": "N", "values": n_vals},
                    {"name": "S", "values": s_vals},
                ],
                "data_labels": {"show_value": True},
            }
            if with_pa:
                p["plot_area"] = {"x": 40, "y": 20, "width": 320, "height": 180}
            return ET.fromstring(
                '<g id="c_multi" data-pptx-replace-with="chart">'
                f'<metadata type="application/json">{json.dumps(p)}</metadata>'
                '<rect x="70" y="155" width="40" height="45" fill="#1F77B4"/>'
                '<rect x="120" y="110" width="40" height="90" fill="#FF7F0E"/>'
                '<rect x="230" y="65" width="40" height="135" fill="#1F77B4"/>'
                '<rect x="280" y="20" width="40" height="180" fill="#FF7F0E"/>'
                '<text x="90" y="150" text-anchor="middle">10</text>'
                '<text x="140" y="105" text-anchor="middle">20</text>'
                '<text x="250" y="60" text-anchor="middle">30</text>'
                '<text x="300" y="15" text-anchor="middle">40</text>'
                '<text x="115" y="220" text-anchor="middle">A</text>'
                '<text x="275" y="220" text-anchor="middle">B</text>'
                "</g>"
            )

        for with_pa in (True, False):
            with self.subTest(multi_with_pa=with_pa):
                self.assertEqual(native_object_projection_warnings(_multi_marker([10, 30], [20, 40], with_pa=with_pa)), [])
                swapped_multi = native_object_projection_warnings(_multi_marker([20, 30], [10, 40], with_pa=with_pa))
                self.assertTrue(any("bar geometry" in w for w in swapped_multi), swapped_multi)
                self.assertTrue(any("attribution mismatch" in w for w in swapped_multi), swapped_multi)

        # M6 single-category multi-series swap caught with and without plot_area.
        for with_pa in (True, False):
            with self.subTest(single_cat_multi_with_pa=with_pa):
                def _single_cat_multi(n_val: int, s_val: int) -> ET.Element:
                    p1: dict = {
                        "x": 0, "y": 0, "width": 300, "height": 260,
                        "type": "column",
                        "style": {"colors": ["#1F77B4", "#FF7F0E"]},
                        "categories": ["Total"],
                        "series": [
                            {"name": "North", "values": [n_val]},
                            {"name": "South", "values": [s_val]},
                        ],
                        "data_labels": {"show_value": True},
                    }
                    if with_pa:
                        p1["plot_area"] = {"x": 40, "y": 20, "width": 220, "height": 180}
                    return ET.fromstring(
                        '<g id="c_multi1" data-pptx-replace-with="chart">'
                        f'<metadata type="application/json">{json.dumps(p1)}</metadata>'
                        '<rect x="90" y="110" width="40" height="90" fill="#1F77B4"/>'
                        '<rect x="170" y="20" width="40" height="180" fill="#FF7F0E"/>'
                        '<text x="110" y="104" text-anchor="middle">10</text>'
                        '<text x="190" y="14" text-anchor="middle">20</text>'
                        '<text x="150" y="220" text-anchor="middle">Total</text>'
                        "</g>"
                    )
                self.assertEqual(native_object_projection_warnings(_single_cat_multi(10, 20)), [])
                swapped_1 = native_object_projection_warnings(_single_cat_multi(20, 10))
                self.assertTrue(any("bar geometry" in w for w in swapped_1), swapped_1)
                self.assertTrue(any("attribution mismatch" in w for w in swapped_1), swapped_1)

        # M7: null gap, negative value, omitted plot_area, AND marker id containing "grid" ("power-grid").
        for name, vals, include_pa, marker_id in (
            ("with_null", [100, 50, None], True, "c_m7"),
            ("with_neg", [100, 50, -10], True, "c_m7"),
            ("no_plot_area", [100, 50], False, "c_m7"),
            ("power_grid_id", [100, 50, None], True, "power-grid"),
        ):
            with self.subTest(case=name):
                cats = ["A", "B", "C"][:len(vals)]
                p: dict = {
                    "x": 0, "y": 0, "width": 400, "height": 260,
                    "type": "column",
                    "categories": cats,
                    "series": [{"name": "S", "values": vals}],
                }
                if include_pa:
                    p["plot_area"] = {"x": 40, "y": 20, "width": 320, "height": 180}
                extra_cat = '<text x="310" y="225" text-anchor="middle">C</text>' if len(vals) == 3 else ""
                m_m7 = ET.fromstring(
                    f'<g id="{marker_id}" data-pptx-replace-with="chart">'
                    f'<metadata type="application/json">{json.dumps(p)}</metadata>'
                    '<rect x="75" y="110" width="40" height="90" fill="#4472C4"/>'
                    '<rect x="180" y="20" width="40" height="180" fill="#4472C4"/>'
                    '<text x="95" y="225" text-anchor="middle">A</text>'
                    '<text x="200" y="225" text-anchor="middle">B</text>'
                    f"{extra_cat}</g>"
                )
                w_m7 = native_object_projection_warnings(m_m7)
                self.assertTrue(any("bar geometry" in w for w in w_m7), w_m7)

        # M8a: pie chart swapped values inside <g id="legend"> are caught.
        pie_legend_payload = {
            "x": 0, "y": 0, "width": 440, "height": 260,
            "type": "pie",
            "categories": ["East", "West"],
            "series": [{"name": "S", "values": [70, 30]}],
            "show_legend": True,
            "notes": ["70%", "30%"],
        }
        pie_swapped_legend = ET.fromstring(
            '<g id="pie_leg" data-pptx-replace-with="chart">'
            f'<metadata type="application/json">{json.dumps(pie_legend_payload)}</metadata>'
            '<circle cx="130" cy="130" r="90" fill="#4472C4"/>'
            '<g id="legend">'
            '<text x="280" y="110">East</text><text x="360" y="110">30%</text>'
            '<text x="280" y="150">West</text><text x="360" y="150">70%</text>'
            "</g></g>"
        )
        w_pie_leg = native_object_projection_warnings(pie_swapped_legend)
        self.assertTrue(any("attribution mismatch" in w for w in w_pie_leg), w_pie_leg)

        # M8b: valid pie chart with interior slice labels and right-hand legend
        # must NOT false-positive (both <circle> and real SVG A-arc 252°/108° wedges)
        # even when interior 70% sits geometrically closer to West than East.
        pie_arc_wedges = (
            '<path d="M 130 130 L 130 40 A 90 90 0 1 1 44.4 157.8 Z" fill="#4472C4"/>'
            '<path d="M 130 130 L 44.4 157.8 A 90 90 0 0 1 130 40 Z" fill="#ED7D31"/>'
        )
        for geom_name, geom_svg in (("circle", '<circle cx="130" cy="130" r="90" fill="#4472C4"/>'), ("arc_wedges", pie_arc_wedges)):
            for wrap_legend in (False, True):
                with self.subTest(pie_geom=geom_name, wrap_legend=wrap_legend):
                    leg_open = '<g id="legend">' if wrap_legend else ""
                    leg_close = "</g>" if wrap_legend else ""
                    pie_ok = ET.fromstring(
                        '<g id="pie_ok" data-pptx-replace-with="chart">'
                        f'<metadata type="application/json">{json.dumps(pie_legend_payload)}</metadata>'
                        f"{geom_svg}"
                        '<text x="190" y="160">70%</text>'
                        '<text x="90" y="95">30%</text>'
                        f'{leg_open}<text x="260" y="100">East</text>'
                        f'<text x="260" y="160">West</text>{leg_close}'
                        "</g>"
                    )
                    self.assertEqual(native_object_projection_warnings(pie_ok), [])


class NativeMarkerCoordinateTests(unittest.TestCase):
    @staticmethod
    def _export(root: ET.Element, *, native: bool) -> ET.Element:
        from svg_to_pptx.native_objects import stamp_native_fallback_baseline

        marker = root.find(".//*[@data-pptx-replace-with]")
        assert marker is not None
        stamp_native_fallback_baseline(marker, document_root=root)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "01.svg"
            ET.ElementTree(root).write(path, encoding="utf-8")
            xml, *_ = convert_svg_to_slide_shapes(path, resource_root=path.parent, native_objects=native)
        return ET.fromstring(xml)

    @staticmethod
    def _text_offsets(slide: ET.Element) -> dict[str, tuple[int, int]]:
        offsets = {}
        for shape in slide.findall(".//{*}sp"):
            text = shape.findtext(".//{*}t")
            if text:
                off = shape.find(".//{*}off")
                offsets[text] = (int(off.attrib["x"]), int(off.attrib["y"]))
        return offsets

    def test_companion_uses_each_ancestor_marker_and_descendant_transform_once(self) -> None:
        payload = {
            "x": 650, "y": 0, "width": 400, "height": 260, "type": "column", "name": "rev",
            "categories": ["A", "B"], "series": [{"name": "S", "values": [10, 20]}],
            "notes": [{"text": "Source", "x": 690, "y": 224, "width": 120, "height": 20, "font_size": 12}],
        }
        for parent, marker, x, y in (
            ("translate(0,0)", "translate(650,0)", 690, 240),
            ("translate(50,20)", "translate(600,15) scale(1.25)", 700, 335),
            ("translate(100,50) scale(2)", "translate(275,0) scale(0.5)", 690, 290),
        ):
            with self.subTest(parent=parent, marker=marker):
                root = ET.fromstring(
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" font-family="Arial">'
                    f'<g transform="{parent}"><g id="rev" transform="{marker}" '
                    'data-pptx-bounds="650 0 400 260" data-pptx-replace-with="chart">'
                    f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
                    '<rect x="80" y="100" width="40" height="80" fill="#4472C4"/>'
                    '<rect x="200" y="20" width="40" height="160" fill="#4472C4"/>'
                    '<text x="100" y="200" text-anchor="middle">A</text>'
                    '<text x="220" y="200" text-anchor="middle">B</text>'
                    '<text transform="translate(40,240)">Source</text></g></g></svg>'
                )
                self.assertEqual(native_object_projection_warnings(root[0][0], document_root=root), [])
                plain = self._text_offsets(self._export(root, native=False))
                self.assertAlmostEqual(plain["Source"][0] / 9525, x, delta=1)
                offsets = self._text_offsets(self._export(root, native=True))
                self.assertEqual(offsets["Source"], (x * 9525, round((y - 1.35 * 12) * 9525)))

    def test_tspan_origin_and_inferred_table_frame_match_drawingml(self) -> None:
        explicit = {"x": 250, "y": 100, "width": 400, "height": 100}
        partial = {"x": 0, "width": 400, "height": 100}
        for case, bounds, row_a, row_b in (
            ("position", explicit,
             '<text x="10" y="180"><tspan x="210" y="130">10</tspan></text>',
             '<text x="10" y="130"><tspan x="210" y="180">20</tspan></text>'),
            ("relative", explicit,
             '<text x="10" y="180"><tspan dx="200" dy="-50">10</tspan></text>',
             '<text x="10" y="130"><tspan dx="200" dy="50">20</tspan></text>'),
            ("mixed", explicit,
             '<text x="10" y="180"><tspan x="90" dx="120" y="75" dy="55">10</tspan></text>',
             '<text x="10" y="130"><tspan x="90" dx="120" y="235" dy="-55">20</tspan></text>'),
            ("partial", partial,
             '<text><tspan x="210" y="130">10</tspan></text>',
             '<text><tspan x="210" y="180">20</tspan></text>'),
        ):
            with self.subTest(case=case):
                payload = {
                    **bounds, "schema": "ppt-master.semantic-table.v2", "name": "tbl",
                    "column_widths": [1, 1], "row_heights": [1, 1], "rows": [["A", "10"], ["B", "20"]],
                }
                root = ET.fromstring(
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" font-family="Arial">'
                    '<g transform="translate(200,0)"><g transform="translate(50,0)" '
                    'id="tbl" data-pptx-bounds="250 100 440 100" data-pptx-replace-with="table">'
                    f'<metadata type="application/json">{json.dumps(payload)}</metadata>'
                    '<rect x="0" y="100" width="400" height="100" fill="#FFFFFF"/>'
                    f'<text><tspan x="10" y="130">A</tspan></text>{row_a}'
                    f'<text><tspan x="10" y="180">B</tspan></text>{row_b}</g></g></svg>'
                )
                marker = root[0][0]
                self.assertEqual(native_object_projection_warnings(marker, document_root=root), [])
                offsets = self._text_offsets(self._export(root, native=False))
                self.assertEqual(offsets["A"][1], offsets["10"][1])
                self.assertEqual(offsets["B"][1], offsets["20"][1])
                self.assertGreater(offsets["10"][0], 450 * 9525)
                frame = self._export(root, native=True).find(".//{*}graphicFrame/{*}xfrm")
                self.assertEqual(frame.find("{*}off").attrib, {"x": str(250 * 9525), "y": str(100 * 9525)})
                self.assertEqual(frame.find("{*}ext").get("cx"), str(400 * 9525))
                payload["rows"] = [["A", "20"], ["B", "10"]]
                marker[0].text = json.dumps(payload)
                warnings = native_object_projection_warnings(marker, document_root=root)
                self.assertTrue(any("attribution mismatch" in w for w in warnings), warnings)


class NativeReadyCoverageTests(unittest.TestCase):
    def test_legacy_slide_separators_enforce_yes_and_no(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            chart = Path(tmp) / "01_sales.svg"
            empty = Path(tmp) / "01_empty.svg"
            chart.write_text(
                f'<svg xmlns="{SVG_NS}"><g id="trend" data-pptx-replace-with="chart">'
                '<metadata type="application/json">{"name":"trend"}</metadata></g></svg>',
                encoding="utf-8",
            )
            empty.write_text(f'<svg xmlns="{SVG_NS}"/>', encoding="utf-8")
            for heading in ("#### Slide 01：销售", "#### Slide 01 | Sales", "  ### Slide 01 (Sales) ###"):
                for flag, good, bad in (("yes", chart, empty), ("no", empty, chart)):
                    with self.subTest(heading=heading, flag=flag):
                        spec = f"## IX. Content Outline\n{heading}\n- **Native-ready**: trend={flag}\n"
                        self.assertEqual(reconcile_design_spec_native_ready(spec, [good]), [])
                        errors = reconcile_design_spec_native_ready(spec, [bad])
                        self.assertEqual(len(errors), 1, errors)
                        self.assertIn("Slide 01", errors[0])
                        self.assertIn("trend", errors[0])

    def test_versioned_outline_keeps_legacy_looking_subheading_on_its_parent_slide(self) -> None:
        spec = (
            "<!-- ppt-master-schema: design-spec/v1 -->\n## IX. Content Outline\n"
            "#### Slide 01 - Heading\n##### Slide 02 | Review\n- **Native-ready**: trend=no\n"
            "#### Slide 02 - Result\n- **Native-ready**: total=yes\n"
        )
        declarations = parse_design_spec_native_ready_by_slide(spec)
        self.assertEqual(declarations[1]["no_keys"], ["trend"])
        self.assertEqual(declarations[2]["no_keys"], [])
        self.assertEqual(declarations[2]["yes_keys"], ["total"])

    def test_legacy_outline_ignores_examples_parts_and_open_plans(self) -> None:
        spec = (
            "~~~md\n## IX. Content Outline\n#### Slide 01\n- **Native-ready**: example=yes\n~~~\n"
            "  ## IX. Content Outline ##\n  #### Slide 02 | Sales\n- **Native-ready**: trend=yes\n"
            "```md\n- **Native-ready**: sample=yes\n#### Slide 03\n- **Native-ready**: fake=yes\n```\n"
            "### Next part\n- **Native-ready**: part=yes\n"
            "  ## X. Speaker Notes\n#### Slide 04\n- **Native-ready**: notes=yes\n"
        )
        self.assertEqual(parse_design_spec_native_ready(spec), (["trend"], False))
        errors = reconcile_design_spec_native_ready(spec, [])
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("Slide 02", errors[0])
        for open_spec in (
            spec.replace("Outline ##", "Outline (Reference) ##"),
            "  ## I. Project Information ##\n- **Outline Mode**: unrestricted\n" + spec,
        ):
            with self.subTest(open_spec=open_spec):
                self.assertEqual(parse_design_spec_native_ready(open_spec), ([], False))
                self.assertEqual(reconcile_design_spec_native_ready(open_spec, []), [])

    def test_all_files_must_match_the_slide_declarations_and_marker_identity(self) -> None:
        outline = "## IX. Content Outline\n#### Slide 01 - Revenue\n"
        named = outline + "- **Native-ready**: rev=yes\n"
        bare = outline + "- **Native-ready**: yes\n"
        with tempfile.TemporaryDirectory() as tmp:
            def slide(filename: str, key: str, name: str) -> Path:
                path = Path(tmp) / filename
                path.write_text(
                    f'<svg xmlns="{SVG_NS}"><g id="{key}" data-pptx-replace-with="table">'
                    f'<metadata type="application/json">{{"name":"{name}"}}</metadata></g></svg>',
                    encoding="utf-8",
                )
                return path

            first = slide("01_a.svg", "rev", "rev")
            second = slide("01_b.svg", "cost", "cost")
            self.assertEqual(reconcile_design_spec_native_ready(bare, [first]), [])
            self.assertEqual(reconcile_design_spec_native_ready("## VIII. Notes", [first]), [])
            for files in ([first, second], [second, first]):
                self.assertEqual(reconcile_design_spec_native_ready(named, files), [])
                self.assertTrue(any("exactly 1" in e for e in reconcile_design_spec_native_ready(bare, files)))
            duplicate = slide("slide_01.svg", "rev", "rev")
            self.assertTrue(any("expected exactly 1" in e for e in reconcile_design_spec_native_ready(
                named, [first, duplicate],
            )))
            for key, name in (("rev", "sales"), ("rev", ""), ("", "")):
                mismatched = slide("01_bad.svg", key, name)
                errors = reconcile_design_spec_native_ready(bare, [mismatched])
                self.assertTrue(any("identity disagrees" in e for e in errors), errors)
            for filename in ("01.svg", "02.svg", "unnumbered.svg"):
                undeclared = slide(filename, "cost", "cost")
                self.assertEqual(reconcile_design_spec_native_ready(outline, [undeclared]), [])
                bad_undeclared = slide(filename, "cost", "other")
                errors = reconcile_design_spec_native_ready(outline, [bad_undeclared])
                self.assertTrue(any("identity disagrees" in e and filename in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
