#!/usr/bin/env python3
"""Exercise authored SVG geometry and effective paints through native conversion."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pptx_to_svg.effect_to_svg import convert_effects  # noqa: E402
from pptx_to_svg.emu_units import EMU_PER_PX, NS, Xfrm  # noqa: E402
from pptx_to_svg.ln_to_svg import resolve_stroke  # noqa: E402
from pptx_to_svg.preset_authoring import render_preset_shape_fragment  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_slide import Slide  # noqa: E402
from svg_to_pptx.drawingml.converter import (  # noqa: E402
    SvgNativeConversionError,
    convert_svg_to_slide_shapes,
)


_STOPS = (
    '<stop offset="0" stop-color="#000000" stop-opacity="0"/>'
    '<stop offset="50%" stop-color="#808080" stop-opacity="0.5"/>'
    '<stop offset="1" stop-color="#FFFFFF"/>'
)


class DrawingMLPaintGeometryTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "01_slide.svg"

    def _write(self, body: str, defs: str = "") -> None:
        self.source.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            f'<defs>{defs}</defs>{body}</svg>',
            encoding="utf-8",
        )

    def _export(self) -> ET.Element:
        xml, *_ = convert_svg_to_slide_shapes(self.source, resource_root=self.source.parent)
        return ET.fromstring(xml)

    def test_curve_after_close_starts_at_the_latest_moveto(self) -> None:
        from svg_to_pptx.drawingml.paths import normalize_path_commands, parse_svg_path, svg_path_to_absolute

        def cubic(path):
            commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(path)))
            return [cmd.args for cmd in commands if cmd.cmd == "C"]

        for prefix in ("M10 10 L100 100 Z", "M3 4L5 6z M10 10 L100 100 z"):
            for curve in ("Q100 20 140 20", "S100 20 140 20", "A80 50 0 0 1 140 20"):
                with self.subTest(prefix=prefix, curve=curve):
                    actual = cubic(f"{prefix} {curve}")
                    self.assertTrue(actual)
                    self.assertEqual(actual, cubic(f"{prefix} M10 10 {curve}"))

    def test_polyline_closes_only_the_fill(self) -> None:
        self._write(
            '<g fill="#CC2200" fill-opacity="0.5">'
            '<polyline points="100,100 350,200 100,300 100,100" stroke="none"/>'
            '<polyline points="100,100 350,200 100,300" stroke="#000000"/>'
            '<polyline points="100,100 350,200 100,300" fill="none" stroke="#000000"/>'
            '</g>'
        )
        closed, partial, unfilled = self._export().findall(".//p:sp/p:spPr", NS)
        for shape in (closed, partial):
            color = shape.find("a:solidFill/a:srgbClr", NS)
            self.assertEqual(color.get("val"), "CC2200")
            self.assertEqual(color.find("a:alpha", NS).get("val"), "50000")
            self.assertIsNotNone(shape.find('.//a:path[@stroke="0"]/a:close', NS))
        outline = partial.find('.//a:path[@fill="none"]', NS)
        self.assertIsNone(outline.find("a:close", NS))
        self.assertEqual(len(outline.findall("a:lnTo", NS)), 2)
        self.assertIsNotNone(unfilled.find("a:noFill", NS))
        self.assertIsNone(unfilled.find(".//a:close", NS))

    def test_freeform_gradient_keeps_local_rotation_and_reflection(self) -> None:
        self._write(
            '<path transform="rotate(90 100 100)" d="M0 0 H200 V100 H0 Z" fill="url(#ramp)"/>'
            '<g transform="translate(400 0) scale(-1 1)">'
            '<polygon points="0,0 200,0 200,100" fill="url(#spot)" stroke="url(#ramp)"/></g>',
            f'<linearGradient id="ramp">{_STOPS}</linearGradient>'
            f'<radialGradient id="spot" fx="0.2" fy="0.5">{_STOPS}</radialGradient>',
        )
        path, polygon = self._export().findall(".//p:sp/p:spPr", NS)
        self.assertEqual(path.find("a:xfrm", NS).get("rot"), "5400000")
        self.assertEqual(int(path.find("a:xfrm/a:ext", NS).get("cx")), 200 * EMU_PER_PX)
        self.assertEqual(path.find("a:gradFill/a:lin", NS).get("ang"), "0")
        self.assertEqual(polygon.find("a:xfrm", NS).get("flipH"), "1")
        self.assertEqual(polygon.find("a:gradFill/a:path/a:fillToRect", NS).get("l"), "20000")
        self.assertEqual(polygon.find("a:ln/a:gradFill", NS).get("rotWithShape"), "1")

    def test_local_linear_ramps_project_stops_and_alpha(self) -> None:
        for attrs, positions in (
            ('x1="50%" x2="60%"', [50000, 55000, 60000]),
            ('x1="0.9" x2="0.6"', [10000, 25000, 40000]),
            ('x1="0.5" y1="0" x2="1" y2="0.5"', [25000, 50000, 75000]),
            ('x1="0" x2="1"', [0, 50000, 100000]),
        ):
            with self.subTest(attrs=attrs):
                self._write(
                    '<rect width="200" height="100" fill="url(#ramp)"/>',
                    f'<linearGradient id="ramp" {attrs}>{_STOPS}</linearGradient>',
                )
                stops = self._export().findall(".//a:gs", NS)
                self.assertEqual([int(stop.get("pos")) for stop in stops], positions)
                self.assertEqual(stops[1].find(".//a:alpha", NS).get("val"), "50000")

    def test_linear_ramp_clips_by_interpolating_boundary_color(self) -> None:
        self._write(
            '<rect width="200" height="100" fill="url(#ramp)"/>',
            f'<linearGradient id="ramp" x1="-0.1" x2="0.9">{_STOPS}</linearGradient>',
        )
        stops = self._export().findall(".//a:gs", NS)
        self.assertEqual([int(stop.get("pos")) for stop in stops], [0, 40000, 90000])
        self.assertEqual(stops[0].find("a:srgbClr", NS).get("val"), "1A1A1A")
        self.assertEqual(stops[0].find(".//a:alpha", NS).get("val"), "10000")

    def test_shadow_vector_and_radius_follow_accumulated_transform(self) -> None:
        shadow = (
            '<filter id="shade"><feDropShadow dx="10" dy="0" stdDeviation="3" '
            'flood-color="#222222" flood-opacity="0.4"/></filter>'
        )
        for transform, direction, distance, radius in (
            ("translate(40 10)", 0, 10, 6),
            ("scale(2)", 0, 20, 12),
            ("rotate(90 100 100)", 90, 10, 6),
            ("translate(400 0) scale(-1 1)", 180, 10, 6),
            ("rotate(90 100 100) scale(2)", 90, 20, 12),
        ):
            with self.subTest(transform=transform):
                self._write(
                    f'<g transform="{transform}"><g><rect width="50" height="25" '
                    'fill="#123456" filter="url(#shade)"/></g></g>',
                    shadow,
                )
                native = self._export().find(".//a:outerShdw", NS)
                self.assertEqual(native.get("rotWithShape"), "0")
                self.assertEqual(int(native.get("dir")), direction * 60000)
                self.assertEqual(int(native.get("dist")), distance * EMU_PER_PX)
                self.assertEqual(int(native.get("blurRad")), radius * EMU_PER_PX)

    def test_bare_blur_and_anisotropic_radius_are_diagnosed(self) -> None:
        self._write(
            '<g transform="scale(4 1)"><rect width="50" height="25" '
            'fill="#123456" filter="url(#blur)"/></g>',
            '<filter id="blur"><feGaussianBlur stdDeviation="3"/></filter>',
        )
        result = SVGQualityChecker().check_file(str(self.source))
        warnings = " ".join(result["warnings"])
        self.assertIn("bare feGaussianBlur", warnings)
        self.assertIn("non-uniform scaling", warnings)
        self.assertEqual(int(self._export().find(".//a:glow", NS).get("rad")), 6 * EMU_PER_PX)

    def test_imported_page_fixed_shadow_does_not_rotate_twice(self) -> None:
        props = ET.fromstring(
            f'<p:spPr xmlns:p="{NS["p"]}" xmlns:a="{NS["a"]}"><a:effectLst>'
            '<a:outerShdw dist="95250" dir="1800000" blurRad="57150" rotWithShape="0">'
            '<a:srgbClr val="222222"/></a:outerShdw></a:effectLst></p:spPr>'
        )
        transforms = (Xfrm(rot=90, flip_h=True), Xfrm(rot=30, flip_v=True))
        imported = convert_effects(
            props, None, target_rotation_degrees=120, target_transforms=transforms,
        )
        self._write(
            f'<g transform="{transforms[0].to_svg_transform()}">'
            f'<g transform="{transforms[1].to_svg_transform()}">'
            f'<rect width="200" height="100" filter="url(#{imported.filter_id})"/></g></g>',
            "".join(imported.defs),
        )
        native = self._export().find(".//a:outerShdw", NS)
        self.assertEqual(native.get("dir"), "1800000")
        self.assertEqual(native.get("dist"), "95250")
        self.assertEqual(native.get("blurRad"), "57150")

    def test_shadow_alpha_is_calibrated_only_on_initial_export(self) -> None:
        slide = Slide()
        slide.group("caption").text(60, 50, 400, "Shadow", size=40, filter=slide.drop_shadow(opacity=0.2))
        self.source.write_text(slide.render(), encoding="utf-8")
        props = self._export().find(".//p:spPr[a:effectLst]", NS)
        alpha_path = "a:effectLst/a:outerShdw/a:srgbClr/a:alpha"
        self.assertEqual(props.find(alpha_path, NS).get("val"), "15000")

        for expected in ("15000", "40000", "12345", "100000", "0"):
            with self.subTest(alpha=expected):
                props.find(alpha_path, NS).set("val", expected)
                for _ in range(2):
                    imported = convert_effects(props, None)
                    self._write(
                        f'<rect width="180" height="90" filter="url(#{imported.filter_id})"/>',
                        "".join(imported.defs),
                    )
                    props = self._export().find(".//p:spPr[a:effectLst]", NS)
                    self.assertEqual(props.find(alpha_path, NS).get("val"), expected)

        # The SVG paint remains authoritative when edited, including parent alpha.
        primitive = ET.fromstring(imported.defs[0])
        primitive[0].set("flood-opacity", "0.6")
        self._write(
            f'<rect width="180" height="90" opacity="0.5" filter="url(#{imported.filter_id})"/>',
            ET.tostring(primitive, encoding="unicode"),
        )
        self.assertEqual(self._export().find(f".//{alpha_path}", NS).get("val"), "30000")

    def test_zero_area_primitives_warn_without_rejecting_source(self) -> None:
        self._write(
            '<rect width="0" height="30"/><circle r="0"/><ellipse rx="10" ry="0"/>'
            '<ellipse rx="10" cx="30" cy="60"/>'
            '<line x1="10" x2="10" y1="10" y2="80" stroke="#112233"/>'
            '<rect width="20" height="0" display="none"/>'
        )
        result = SVGQualityChecker().check_file(str(self.source))
        warnings = [warning for warning in result["warnings"] if "zero area" in warning]
        self.assertEqual(len(warnings), 3, warnings)
        self.assertEqual(len(self._export().findall(".//p:sp", NS)), 2)

    def test_authored_zero_thickness_presets_need_a_stroke(self) -> None:
        for preset, key in (("donut", "adj"), ("blockArc", "adj3")):
            with self.subTest(preset=preset):
                for value in (0, -100):
                    with self.assertRaisesRegex(ValueError, "zero thickness"):
                        render_preset_shape_fragment(
                            preset, (100, 100, 200, 100), adjustments={key: value}, element_id="ring",
                            style={"fill": "#123456", "stroke": "none"},
                        )
                self._write(render_preset_shape_fragment(
                    preset, (100, 100, 200, 100), adjustments={key: 0}, element_id="ring",
                    style={"fill": "none", "stroke": "#123456"},
                ))
                self.assertEqual(self._export().find(".//a:prstGeom", NS).get("prst"), preset)

    def test_corner_limits_apply_before_shape_and_clip_selection(self) -> None:
        image = (
            'data:image/png;base64,'
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC'
        )
        for radius in ('rx="200"', 'ry="200"', 'rx="200" ry="50"'):
            with self.subTest(radius=radius):
                rect = f'<rect width="400" height="100" {radius}/>'
                self._write(
                    f'{rect}<image href="{image}" width="400" height="100" '
                    'clip-path="url(#mask)" preserveAspectRatio="xMidYMid slice"/>',
                    f'<clipPath id="mask">{rect}</clipPath>',
                )
                slide = self._export()
                geometries = slide.findall(".//a:custGeom", NS)
                self.assertEqual(len(geometries), 2)
                for geom in geometries:
                    start = geom.find(".//a:moveTo/a:pt", NS)
                    self.assertEqual(int(start.get("x")), 200 * EMU_PER_PX)
                    self.assertEqual(len(geom.findall(".//a:cubicBezTo", NS)), 4)
        self._write('<rect width="400" height="100" rx="10" ry="0"/>')
        self.assertEqual(self._export().find(".//a:prstGeom", NS).get("prst"), "rect")
        self._write(
            '<svg x="10" y="10" width="400" height="100" viewBox="0 0 1 0.25" '
            'data-pptx-crop="1" overflow="hidden" preserveAspectRatio="none">'
            '<image x="0" y="0" width="1" height="1" preserveAspectRatio="none" '
            f'href="{image}" clip-path="url(#clip)"/></svg>',
            '<clipPath id="clip"><rect width="1" height="0.25" rx="0.5"/></clipPath>',
        )
        start = self._export().find(".//p:pic//a:moveTo/a:pt", NS)
        self.assertEqual(int(start.get("x")), 200 * EMU_PER_PX)

    def test_marker_requires_area_and_outward_direction_per_endpoint(self) -> None:
        body = '<line x2="100" y2="20" stroke="#123456" marker-start="url(#tip)" marker-end="url(#tip)"/>'
        for orient, geometry in (
            ("auto", '<polygon points="0,0 10,5 0,10"/>'),
            ("auto-start-reverse", '<polygon points="0,0 5,5 10,10"/>'),
            ("auto-start-reverse", '<path d="M0 0 L5 5 L10 10 Z"/>'),
            ("auto-start-reverse", '<path d="M10 0 L0 5 L10 10 Z"/>'),
        ):
            with self.subTest(orient=orient, geometry=geometry):
                self._write(body, f'<marker id="tip" orient="{orient}" fill="#123456">{geometry}</marker>')
                self.assertTrue(SVGQualityChecker().check_file(str(self.source))["errors"])
                with self.assertRaisesRegex(SvgNativeConversionError, "line-end marker"):
                    self._export()
        self._write(
            body,
            '<marker id="tip" orient="auto-start-reverse">'
            '<path d="M0 0 l10 5 l-10 5 Z" fill="#123456"/></marker>',
        )
        slide = self._export()
        self.assertEqual(slide.find(".//a:headEnd", NS).get("type"), "triangle")
        self.assertEqual(slide.find(".//a:tailEnd", NS).get("type"), "triangle")

    def test_absolute_marker_sizes_use_effective_line_width(self) -> None:
        self._write(
            '<g transform="scale(2)" stroke="#123456">'
            '<line x2="100" y2="10" stroke-width="1" marker-end="url(#tip)"/>'
            '<line x2="100" y2="20" stroke-width="10" marker-end="url(#tip)"/>'
            '<line x2="100" y2="30" stroke-width="6" vector-effect="non-scaling-stroke" '
            'marker-end="url(#tip)"/></g>',
            '<marker id="tip" markerUnits="userSpaceOnUse" markerWidth="10" markerHeight="10" orient="auto">'
            '<polygon points="0,0 10,5 0,10" fill="#123456"/></marker>',
        )
        markers = self._export().findall(".//a:tailEnd", NS)
        self.assertEqual([end.get("len") for end in markers], ["lg", "sm", "med"])

    def test_imported_line_ends_keep_both_orientations(self) -> None:
        for kind in ("triangle", "arrow", "stealth", "diamond", "oval"):
            with self.subTest(kind=kind):
                props = ET.fromstring(
                    f'<p:spPr xmlns:p="{NS["p"]}" xmlns:a="{NS["a"]}"><a:ln w="19050">'
                    '<a:solidFill><a:srgbClr val="001122"/></a:solidFill>'
                    f'<a:headEnd type="{kind}"/><a:tailEnd type="{kind}"/></a:ln></p:spPr>'
                )
                stroke = resolve_stroke(props, None)
                line = ET.Element("line", {"x2": "100", "y2": "100", **stroke.attrs})
                self._write(ET.tostring(line, encoding="unicode"), "".join(stroke.defs))
                native = self._export()
                for endpoint in ("headEnd", "tailEnd"):
                    self.assertEqual(native.find(f".//a:{endpoint}", NS).get("type"), kind)
