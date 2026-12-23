#!/usr/bin/env python3
"""PPT Master - Native Picture Clip Tests

Check the source window, picture transform and visible path together.

Usage:
    python3 -m unittest tests.test_image_clip_geometry

Examples:
    python3 -m unittest tests.test_image_clip_geometry.ImageClipTests

Dependencies:
    Pillow, skia-pathops and local PPT Master scripts.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

import pathops
from PIL import Image

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from pptx_to_svg.converter import ConvertOptions, convert_pptx_to_svg  # noqa: E402
from pptx_to_svg.emu_units import EMU_PER_PX, NS  # noqa: E402
from svg_to_pptx.drawingml import elements  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.pptx_package.builder import create_pptx_with_native_svg  # noqa: E402


def _frame(xfrm: ET.Element) -> tuple[int, int, int, int]:
    off, ext = xfrm.find("a:off", NS), xfrm.find("a:ext", NS)
    return int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))


def _path_bounds(path: ET.Element) -> tuple[float, float, float, float]:
    curve = pathops.Path()
    methods = {
        "moveTo": curve.moveTo, "lnTo": curve.lineTo,
        "cubicBezTo": curve.cubicTo, "close": curve.close,
    }
    for segment in path:
        method = methods[segment.tag.split("}")[-1]]
        method(*(int(pt.get(axis)) for pt in segment for axis in "xy"))
    return curve.bounds


class ImageClipTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "slide.svg"
        Image.new("RGB", (800, 400), "#305070").save(self.root / "a.png")

    def _export(self, shape: str, body: str, *, units: str = "userSpaceOnUse", defs: str = "") -> ET.Element:
        self.source.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            f'<defs><clipPath id="c" clipPathUnits="{units}">{shape}</clipPath>{defs}</defs>'
            f'{body}</svg>', encoding="utf-8",
        )
        xml, *_ = convert_svg_to_slide_shapes(self.source, resource_root=self.root)
        return ET.fromstring(xml)

    def _check_picture(self, slide, frame, margins, rotation=0) -> ET.Element:
        pic, = slide.findall(".//p:pic", NS)
        xfrm = pic.find("p:spPr/a:xfrm", NS)
        expected = tuple(round(v * EMU_PER_PX) for v in frame)
        self.assertEqual(_frame(xfrm), expected)
        self.assertEqual(int(xfrm.get("rot", "0")), rotation * 60000)
        crop = pic.find("p:blipFill/a:srcRect", NS)
        self.assertEqual(crop.attrib, dict(zip("ltrb", map(str, margins))))
        path = pic.find("p:spPr/a:custGeom/a:pathLst/a:path", NS)
        self.assertEqual((int(path.get("w")), int(path.get("h"))), expected[2:])
        for actual, target in zip(_path_bounds(path), (0, 0, *expected[2:])):
            self.assertAlmostEqual(actual, target, delta=1)
        return pic

    def test_roof_uses_cubic_extrema_and_preserves_control_points(self) -> None:
        # Both controls are above the frame. At t=1/2 the curve reaches y=20.
        slide = self._export(
            '<path d="M 60 80 C 60 0 180 0 180 80 L 180 90 L 60 90 Z"/>',
            '<image href="a.png" x="20" y="10" width="200" height="100" '
            'preserveAspectRatio="xMidYMid meet" clip-path="url(#c)"/>',
        )
        pic = self._check_picture(slide, (60, 20, 120, 70), (20000, 10000, 20000, 20000))
        control = pic.find(".//a:cubicBezTo/a:pt", NS)
        self.assertEqual(control.attrib, {"x": "0", "y": str(-20 * EMU_PER_PX)})

    def test_asymmetric_cubic_rounds_only_after_evaluating_the_extremum(self) -> None:
        slide = self._export(
            '<path d="M 50 100 C 50 7 150 30 150 100 Z"/>',
            '<image href="a.png" width="200" height="100" clip-path="url(#c)"/>',
        )
        # The derivative's interior root gives 367414.55833 EMU. In float32 the
        # bound can become 367414.5, which rounds down to the preceding even unit.
        top = 367415 / EMU_PER_PX
        self._check_picture(slide, (50, top, 100, 100 - top), (25000, 38574, 25000, 0))

    def test_noop_rect_allows_meet_letterboxing(self) -> None:
        slide = self._export(
            '<rect x="10" y="20" width="200" height="200"/>',
            '<image href="a.png" x="10" y="20" width="200" height="200" '
            'preserveAspectRatio="xMidYMax meet" clip-path="url(#c)"/>',
        )
        pic = slide.find(".//p:pic", NS)
        self.assertEqual(_frame(pic.find(".//a:xfrm", NS)), tuple(v * EMU_PER_PX for v in (10, 120, 200, 100)))
        self.assertIsNone(pic.find(".//a:srcRect", NS))
        self.assertEqual(pic.find(".//a:prstGeom", NS).get("prst"), "rect")

    def test_partial_primitives_compose_slice_before_optimization(self) -> None:
        for shape in (
            '<circle cx="0.4" cy="0.5" r="0.2"/>',
            '<ellipse cx="0.4" cy="0.5" rx="0.2" ry="0.2"/>',
            '<rect x="0.2" y="0.3" width="0.4" height="0.4" rx="0.05"/>',
        ):
            with self.subTest(shape=shape), patch.object(
                elements, "_optimize_image_for_pptx", wraps=elements._optimize_image_for_pptx,
            ) as optimize:
                slide = self._export(
                    shape, '<image href="a.png" x="30" y="50" width="200" height="200" '
                    'preserveAspectRatio="xMidYMid slice" clip-path="url(#c)"/>',
                    units="objectBoundingBox",
                )
                self._check_picture(slide, (70, 110, 80, 80), (35000, 30000, 45000, 30000))
                self.assertEqual(optimize.call_args.args[-2:], (80, 80))
                self.assertEqual(optimize.call_args.kwargs["visible_source_fraction"], (0.2, 0.4))

    def test_rotation_moves_the_tight_center_and_group_bounds(self) -> None:
        # (60, 40) rotates about (120, 60) to (140, 0), then scales and translates.
        slide = self._export(
            '<polygon points="30,30 90,30 70,50 30,50"/>',
            '<g id="photo" transform="translate(30 100) scale(2)">'
            '<image href="a.png" x="20" y="10" width="200" height="100" '
            'transform="rotate(90 120 60)" clip-path="url(#c)"/></g>',
        )
        self._check_picture(slide, (250, 80, 120, 40), (5000, 20000, 65000, 60000), 90)
        group = slide.find(".//p:grpSp/p:grpSpPr/a:xfrm", NS)
        self.assertEqual(_frame(group), tuple(v * EMU_PER_PX for v in (290, 40, 40, 120)))

    def test_reflection_and_nonuniform_scale_keep_local_crop_sides(self) -> None:
        slide = self._export(
            '<rect x="50" y="40" width="100" height="50"/>',
            '<image href="a.png" x="10" y="10" width="200" height="100" '
            'transform="translate(350 55) scale(-1 2)" clip-path="url(#c)"/>',
        )
        pic = self._check_picture(slide, (200, 135, 100, 100), (20000, 30000, 30000, 20000))
        self.assertEqual(pic.find(".//a:xfrm", NS).get("flipH"), "1")

    def test_overflow_intersects_the_contour_before_fitting(self) -> None:
        # Clamping the vertices or just intersecting the two boxes would retain y=0.
        slide = self._export(
            '<polygon points="-100,0 100,80 -100,80"/>',
            '<image href="a.png" width="200" height="100" clip-path="url(#c)"/>',
        )
        self._check_picture(slide, (0, 40, 100, 40), (0, 40000, 50000, 20000))

    def test_overflow_keeps_the_visible_cubic_segment(self) -> None:
        slide = self._export(
            '<path d="M -60 80 C -60 0 60 0 60 80 L 60 90 L -60 90 Z"/>',
            '<image href="a.png" width="200" height="100" clip-path="url(#c)"/>',
        )
        pic = self._check_picture(slide, (0, 20, 60, 70), (0, 20000, 70000, 10000))
        self.assertIsNotNone(pic.find(".//a:cubicBezTo", NS))

    def test_inner_and_outer_nested_crops_share_window_and_effects(self) -> None:
        for inner, shape in (
            (True, '<path d="M .3 .25 L .5 .25 L .5 .55 L .3 .55 Z"/>'),
            (True, '<rect x="0.3" y="0.25" width="0.2" height="0.3"/>'),
            (False, '<rect x="90" y="80" width="100" height="120"/>'),
        ):
            for dy, effect in ((3, "outerShdw"), (0, "glow")):
                with self.subTest(inner=inner, shape=shape, effect=effect):
                    clip = 'clip-path="url(#c)"'
                    slide = self._export(
                        shape,
                        '<g transform="translate(20 10)" opacity="0.5" filter="url(#fx)">'
                        '<svg x="40" y="60" width="300" height="200" viewBox="0.2 0.2 0.6 0.5" '
                        'preserveAspectRatio="none" data-pptx-crop="1" overflow="hidden" '
                        f'{"" if inner else clip}>'
                        '<image x="0" y="0" width="1" height="1" href="a.png" '
                        f'preserveAspectRatio="none" opacity="0.8" {clip if inner else ""}/></svg></g>',
                        defs=f'<filter id="fx"><feDropShadow dx="0" dy="{dy}" stdDeviation="3" '
                        'flood-color="#123456" flood-opacity="0.3"/></filter>',
                    )
                    pic = self._check_picture(slide, (110, 90, 100, 120), (30000, 25000, 50000, 45000))
                    self.assertIsNotNone(pic.find(f"p:spPr/a:effectLst/a:{effect}", NS))
                    self.assertEqual(pic.find(".//a:alphaModFix", NS).get("amt"), "40000")

    def test_nested_crop_keeps_signed_source_margins(self) -> None:
        slide = self._export(
            '<rect x="30" y="50" width="210" height="100"/>',
            '<svg x="0" y="0" width="300" height="200" viewBox="-0.2 0.1 1.5 0.6" '
            'preserveAspectRatio="none" data-pptx-crop="1" clip-path="url(#c)">'
            '<image x="0" y="0" width="1" height="1" href="a.png" preserveAspectRatio="none"/></svg>',
        )
        self._check_picture(slide, (30, 50, 210, 100), (-5000, 25000, 0, 45000))

    def test_picture_alpha_and_native_shadow_alpha_roundtrip_independently(self) -> None:
        self._export(
            '<rect width="200" height="100"/>',
            '<image href="a.png" width="200" height="100" opacity="0.5" '
            """data-pptx-outer-shadow='{"distance_pt":3,"alpha":0.4}'/>""",
        )
        deck = self.root / "shadow.pptx"
        self.assertTrue(create_pptx_with_native_svg(
            [self.source], deck, resource_root=self.root, pptx_structure="flat", verbose=False,
        ))
        imported = convert_pptx_to_svg(deck, self.root / "import", ConvertOptions(embed_images=True))
        self.source.write_text(imported.slides[0].svg, encoding="utf-8")
        xml, *_ = convert_svg_to_slide_shapes(self.source, resource_root=self.root)
        pic = ET.fromstring(xml).find(".//p:pic", NS)
        self.assertEqual(pic.find(".//a:alphaModFix", NS).get("amt"), "50000")
        self.assertEqual(pic.find(".//a:outerShdw/a:srgbClr/a:alpha", NS).get("val"), "40000")

    def test_reimport_and_reexport_do_not_apply_the_clip_twice(self) -> None:
        self._export(
            '<path d="M 60 80 C 60 0 180 0 180 80 L 180 90 L 60 90 Z"/>',
            '<image href="a.png" x="20" y="10" width="200" height="100" clip-path="url(#c)"/>',
        )
        deck = self.root / "roof.pptx"
        self.assertTrue(create_pptx_with_native_svg(
            [self.source], deck, resource_root=self.root, pptx_structure="flat", verbose=False,
        ))
        imported = convert_pptx_to_svg(deck, self.root / "import", ConvertOptions(embed_images=True))
        svg = imported.slides[0].svg
        self.assertIn('data-pptx-crop="1"', svg)
        self.source.write_text(svg, encoding="utf-8")
        xml, *_ = convert_svg_to_slide_shapes(self.source, resource_root=self.root)
        self._check_picture(ET.fromstring(xml), (60, 20, 120, 70), (20000, 10000, 20000, 20000))
