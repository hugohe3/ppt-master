#!/usr/bin/env python3
"""End-to-end tests for DrawingML joins, preset dashes and editable line ends."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pptx_to_svg.emu_units import NS
from pptx_to_svg.ln_to_svg import resolve_stroke
from pptx_to_svg.preset_authoring import render_preset_shape_fragment
from svg_quality.checker import SVGQualityChecker
from svg_slide import Slide
from svg_to_pptx.drawingml.context import ConvertContext
from svg_to_pptx.drawingml.converter import SvgNativeConversionError, convert_svg_to_slide_shapes
from svg_to_pptx.drawingml.styles import build_stroke_xml
from svg_to_pptx.drawingml.utils import parse_project_stroke_miterlimit
from svg_to_pptx.shape_boolean import render_boolean_spec_fragments, render_boolean_svg_fragments_from_xml

SVG_NS = "http://www.w3.org/2000/svg"


def _make_sp_pr(lim: str | None) -> ET.Element:
    sp_pr = ET.Element(f"{{{NS['p']}}}spPr")
    ln = ET.SubElement(sp_pr, f"{{{NS['a']}}}ln", {"w": "12700"})
    sf = ET.SubElement(ln, f"{{{NS['a']}}}solidFill")
    ET.SubElement(sf, f"{{{NS['a']}}}srgbClr", {"val": "1F3A93"})
    miter = ET.SubElement(ln, f"{{{NS['a']}}}miter")
    if lim is not None:
        miter.set("lim", lim)
    return sp_pr


class StrokeMiterLimitTests(unittest.TestCase):
    def _slide(self, body: str) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "01.svg"
        path.write_text(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{body}</svg>', encoding="utf-8",
        )
        return path

    def _export(self, body: str) -> str:
        path = self._slide(body)
        result = SVGQualityChecker().check_file(str(path))
        self.assertEqual(result["errors"], [])
        return convert_svg_to_slide_shapes(path, resource_root=path.parent)[0]

    def test_ln_to_svg_imports_non_default_miter_limits(self) -> None:
        default_res = resolve_stroke(_make_sp_pr("800000"), None)
        self.assertEqual(default_res.attrs.get("stroke-linejoin"), "miter")
        self.assertEqual(default_res.attrs["stroke-miterlimit"], "8")

        implicit_res = resolve_stroke(_make_sp_pr(None), None)
        self.assertEqual(implicit_res.attrs.get("stroke-linejoin"), "miter")
        self.assertNotIn("stroke-miterlimit", implicit_res.attrs)

        svg_std = resolve_stroke(_make_sp_pr("400000"), None)
        self.assertEqual(svg_std.attrs.get("stroke-linejoin"), "miter")
        self.assertEqual(svg_std.attrs.get("stroke-miterlimit"), "4")

        fractional = resolve_stroke(_make_sp_pr("101600"), None)
        self.assertEqual(fractional.attrs.get("stroke-linejoin"), "miter")
        self.assertEqual(fractional.attrs.get("stroke-miterlimit"), "1.016")

    def test_explicit_eight_overrides_inherited_two_and_omission_uses_export_default(self) -> None:
        attrs = resolve_stroke(_make_sp_pr("800000"), None).attrs
        path = ET.Element("path", {**attrs, "d": "M10 10 L50 80 L90 10", "fill": "none"})
        xml = self._export(
            '<g stroke-miterlimit="2">' + ET.tostring(path, encoding="unicode") + '</g>'
        )
        self.assertIn('<a:miter lim="800000"/>', xml)
        path.attrib.pop("stroke-miterlimit")
        self.assertIn('<a:miter lim="800000"/>', build_stroke_xml(path, ConvertContext()))

    def test_inherited_svg_default_changes_preset_miter_and_warns(self) -> None:
        fragment = render_preset_shape_fragment(
            "triangle", (100, 100, 120, 60), element_id="pointer",
            style={"stroke": "#336699", "fill": "none", "stroke-linejoin": "miter"},
        )
        for declaration in ('stroke-miterlimit="4"', 'style="stroke-miterlimit:4.0"'):
            path = self._slide(f'<g {declaration}>{fragment}</g>')
            result = SVGQualityChecker().check_file(str(path))
            self.assertTrue(any("stroke-miterlimit" in warning for warning in result["warnings"]), result)
            xml, *_ = convert_svg_to_slide_shapes(path, resource_root=path.parent)
            self.assertIn('<a:miter lim="400000"/>', xml)

    def test_all_preset_dashes_survive_import_and_export(self) -> None:
        patterns = set()
        for preset in ("solid", "dot", "dash", "lgDash", "dashDot", "lgDashDot", "lgDashDotDot",
                       "sysDot", "sysDash", "sysDashDot", "sysDashDotDot"):
            with self.subTest(preset=preset):
                props = _make_sp_pr(None)
                ET.SubElement(props[0], f'{{{NS["a"]}}}prstDash', {"val": preset})
                attrs = resolve_stroke(props, None).attrs
                pattern = attrs["stroke-dasharray"]
                self.assertNotIn(pattern, patterns)
                patterns.add(pattern)
                path = ET.Element("path", {**attrs, "d": "M10 10 L50 80 L90 10", "fill": "none"})
                body = ET.tostring(path, encoding="unicode")
                xml = self._export(body)
                self.assertIn(f'<a:prstDash val="{preset}"/>', xml)
                self.assertNotIn("<a:custDash>", xml)
                self.assertFalse(any("first-pair" in warning for warning in
                                     SVGQualityChecker().check_file(str(self._slide(body)))["warnings"]))
        line = ET.Element("line", {"stroke": "#123456", "stroke-dasharray": "6,3"})
        self.assertIn('<a:prstDash val="dash"/>', build_stroke_xml(line, ConvertContext()))
        line.set("stroke-dasharray", "4,5")
        self.assertIn("<a:custDash>", build_stroke_xml(line, ConvertContext()))

    def test_oval_markers_on_both_ends_of_a_dashed_line(self) -> None:
        xml = self._export(
            '<defs><marker id="dotEnd" orient="auto" viewBox="0 0 8 8" refX="4" refY="4" '
            'markerWidth="6" markerHeight="6"><circle cx="4" cy="4" r="3" fill="#1A73E8"/>'
            '</marker></defs><line x1="100" y1="420" x2="500" y2="420" stroke="#1A73E8" '
            'stroke-width="2" stroke-dasharray="4,4" marker-start="url(#dotEnd)" marker-end="url(#dotEnd)"/>'
        )
        for end in ("headEnd", "tailEnd"):
            self.assertEqual(ET.fromstring(xml).find(f".//a:{end}", NS).get("type"), "oval")

    def test_custom_dashes_keep_every_pair_and_repeat_odd_lists(self) -> None:
        for dash, expected in (
            ("10.2 4 4 1", [(510000, 200000), (200000, 50000)]),
            ("5,2,1,2,3,4", [(250000, 100000), (50000, 100000), (150000, 200000)]),
            ("9 3 2", [(450000, 150000), (100000, 450000), (150000, 100000)]),
        ):
            with self.subTest(dash=dash):
                slide = Slide()
                slide.rule(60, 100, 900, 100, width=2, dash=dash)
                line = ET.fromstring(slide.render()).find("./{*}line")
                for _ in range(2):
                    body = ET.tostring(line, encoding="unicode")
                    warnings = SVGQualityChecker().check_file(str(self._slide(body)))["warnings"]
                    self.assertFalse(any("stroke-dasharray" in warning for warning in warnings))
                    props = ET.fromstring(self._export(body)).find(".//p:spPr[a:ln]", NS)
                    stops = props.findall("a:ln/a:custDash/a:ds", NS)
                    self.assertEqual([(int(ds.get("d")), int(ds.get("sp"))) for ds in stops], expected)
                    line = ET.Element("line", {"x2": "840", **resolve_stroke(props, None).attrs})

    def test_ln_to_svg_rejects_invalid_or_sub_unit_miter_limits(self) -> None:
        for bad in ("0", "50000", "99999", "-400000", "400000%", "abc", "999999999999"):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "miter limit"):
                    resolve_stroke(_make_sp_pr(bad), None)

    def test_svg_to_pptx_exports_and_roundtrips_miter_limit(self) -> None:
        ctx = ConvertContext()
        elem = ET.fromstring(
            f'<path xmlns="{SVG_NS}" d="M 0 0 L 100 0 L 50 80 Z" '
            'fill="none" stroke="#1F3A93" stroke-width="2" '
            'stroke-linejoin="miter" stroke-miterlimit="4"/>'
        )
        xml = build_stroke_xml(elem, ctx)
        self.assertIn('<a:miter lim="400000"/>', xml)

        # Round-trip back through ln_to_svg
        sp_pr = ET.fromstring(
            f'<p:spPr xmlns:p="{NS["p"]}" xmlns:a="{NS["a"]}">'
            f'{xml}</p:spPr>'
        )
        back = resolve_stroke(sp_pr, None)
        self.assertEqual(back.attrs.get("stroke-miterlimit"), "4")

        # Implicit miter join with explicit stroke-miterlimit
        elem_implicit = ET.fromstring(
            f'<path xmlns="{SVG_NS}" d="M 0 0 L 100 0 L 50 80 Z" '
            'fill="none" stroke="#1F3A93" stroke-width="2" '
            'stroke-miterlimit="1.016"/>'
        )
        xml_implicit = build_stroke_xml(elem_implicit, ctx)
        self.assertIn('<a:miter lim="101600"/>', xml_implicit)

        # Round join still emits <a:round/> while validating stroke-miterlimit
        elem_round = ET.fromstring(
            f'<path xmlns="{SVG_NS}" d="M 0 0 L 100 0 L 50 80 Z" '
            'fill="none" stroke="#1F3A93" stroke-width="2" '
            'stroke-linejoin="round" stroke-miterlimit="4"/>'
        )
        xml_round = build_stroke_xml(elem_round, ctx)
        self.assertIn("<a:round/>", xml_round)
        self.assertNotIn("<a:miter", xml_round)

        # Inherited stroke-miterlimit from ancestor <g>
        svg = (
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
            '<g stroke="#1F3A93" stroke-width="2" stroke-linejoin="miter" stroke-miterlimit="4">'
            '<path d="M 100 100 L 200 100 L 150 180 Z" fill="none"/>'
            "</g></svg>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            svg_file = Path(tmp) / "slide.svg"
            svg_file.write_text(svg, encoding="utf-8")
            slide_xml, *_ = convert_svg_to_slide_shapes(svg_file, resource_root=Path(tmp))
        self.assertIn('<a:miter lim="400000"/>', slide_xml)

    def test_invalid_stroke_miterlimit_fails_closed_in_checker_and_exporter(self) -> None:
        checker = SVGQualityChecker()
        for bad in ("0.5", "0", "-4", "4px", "abc", "+4", "1e2", "\uff14", "9" * 306,
                    "0.999999999999999999", "21474.83647000000000001", "NaN", "Infinity"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_project_stroke_miterlimit(bad)
                svg = (
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                    f'<path d="M 100 100 L 200 100 L 150 180 Z" fill="none" '
                    f'stroke="#1F3A93" stroke-width="2" stroke-miterlimit="{bad}"/>'
                    "</svg>"
                )
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "slide.svg"
                    path.write_text(svg, encoding="utf-8")
                    res = checker.check_file(str(path))
                    self.assertTrue(
                        any("stroke-miterlimit" in err for err in res["errors"]),
                        res["errors"],
                    )
                    with self.assertRaisesRegex(
                        (ValueError, SvgNativeConversionError),
                        "stroke-miterlimit",
                    ):
                        convert_svg_to_slide_shapes(path, resource_root=Path(tmp))

    def test_exact_decimal_boundaries_and_canonical_recommendation(self) -> None:
        for ratio, expected in (("1", 100000), ("1.1234549", 112345), ("1.123455", 112346),
                                ("1.123454" + "9" * 48, 112345), ("21474.83647", 2147483647)):
            with self.subTest(ratio=ratio):
                body = f'<path d="M100 100L180 160L200 100" stroke="#123456" stroke-miterlimit=" {ratio} "/>'
                path = self._slide(body)
                warnings = SVGQualityChecker().check_file(str(path))["warnings"]
                self.assertTrue(any(f'stroke-miterlimit="{ratio}"' in msg for msg in warnings), warnings)
                xml, *_ = convert_svg_to_slide_shapes(path, resource_root=path.parent)
                self.assertIn(f'<a:miter lim="{expected}"/>', xml)
                props = ET.fromstring(xml).find(".//p:spPr", NS)
                limit = resolve_stroke(props, None).attrs["stroke-miterlimit"]
                rebuilt = ET.Element("path", {"stroke": "#123456", "stroke-miterlimit": limit})
                self.assertIn(f'<a:miter lim="{expected}"/>', build_stroke_xml(rebuilt, ConvertContext()))

    def test_stroked_text_cannot_inherit_a_miter_limit(self) -> None:
        for content in (
            '<text x="30" y="90" stroke="#123456">Text</text>',
            '<text x="30" y="90"><tspan style="stroke:#123456">Span</tspan></text>',
            '<g stroke="#123456"><text x="30" y="90">Text</text></g>',
        ):
            path = self._slide(f'<g style="stroke-miterlimit:4">{content}</g>')
            errors = SVGQualityChecker().check_file(str(path))["errors"]
            self.assertTrue(any("stroke-miterlimit" in err for err in errors), errors)
            with self.assertRaisesRegex(SvgNativeConversionError, "stroke-miterlimit"):
                convert_svg_to_slide_shapes(path, resource_root=path.parent)
        self._export('<g stroke-miterlimit="4" stroke="#123456">'
                     '<text x="30" y="90" style="stroke:none">Text</text></g>')
        self._export('<g stroke-miterlimit="4" stroke="#123456"><text x="30" y="90">\n'
                     '  <tspan stroke="none">Text</tspan>\n</text></g>')

    def test_boolean_miter_validation_after_inheritance_and_overrides(self) -> None:
        def merged(limit: str, override: str | None = None) -> str:
            return render_boolean_svg_fragments_from_xml(
                f'<svg xmlns="{SVG_NS}"><g stroke="#123456" style="stroke-miterlimit:{limit}">'
                '<rect id="a" x="10" y="10" width="50" height="80"/></g>'
                '<rect id="b" x="40" y="10" width="50" height="80"/></svg>',
                operation="union", source_ids=["a", "b"], output_id="shape",
                style={"stroke-miterlimit": override} if override else None,
            )

        for bad in ("0.5", "4px", "9" * 306):
            with self.assertRaisesRegex(ValueError, "stroke-miterlimit"):
                merged(bad)
            with self.assertRaisesRegex(ValueError, "stroke-miterlimit"):
                merged("4", bad)
        spec = render_boolean_spec_fragments({
            "operation": "union", "id": "combined", "stroke": "#123456",
            "stroke_miterlimit": 1.1234549,
            "operands": [{"type": "rect", "frame": [10, 10, 50, 80]},
                         {"type": "rect", "frame": [40, 10, 50, 80]}],
        })
        for fragment in (merged("1.1234549"), merged("4", "1.1234549"), spec):
            self.assertIn('<a:miter lim="112345"/>', self._export(fragment))

    def test_boolean_spec_accepts_valid_and_rejects_invalid_stroke_miterlimit(self) -> None:
        frag = render_boolean_spec_fragments({
            "operation": "union",
            "id": "b1",
            "fill": "none",
            "stroke": "#1F3A93",
            "stroke_width": 2,
            "stroke_linejoin": "miter",
            "stroke_miterlimit": 4,
            "operands": [
                {"type": "rect", "frame": [100, 100, 80, 60]},
                {"type": "rect", "frame": [140, 120, 80, 60]},
            ],
        })
        self.assertIn('stroke-miterlimit="4"', frag)
        with self.assertRaises(ValueError):
            render_boolean_spec_fragments({
                "operation": "union",
                "id": "b2",
                "fill": "none",
                "stroke": "#1F3A93",
                "stroke_width": 2,
                "stroke_miterlimit": 0.5,
                "operands": [
                    {"type": "rect", "frame": [100, 100, 80, 60]},
                    {"type": "rect", "frame": [140, 120, 80, 60]},
                ],
            })
