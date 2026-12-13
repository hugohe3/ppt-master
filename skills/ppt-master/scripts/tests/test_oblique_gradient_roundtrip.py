#!/usr/bin/env python3
"""Exercise object-box projections and native unscaled gradient angles."""

from __future__ import annotations

import math
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pptx_to_svg.color_resolver import ColorPalette
from pptx_to_svg.emu_units import ANGLE_UNIT, EMU_PER_PX, NS
from pptx_to_svg.fill_to_svg import resolve_fill
from pptx_to_svg.ln_to_svg import resolve_stroke
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes
from svg_to_pptx.drawingml.styles import build_gradient_fill
from svg_to_pptx.drawingml.utils import project_gradient_errors


def _native(angle: int, scaled: str = "0") -> ET.Element:
    return ET.fromstring(
        f'<a:gradFill xmlns:a="{NS["a"]}"><a:gsLst>'
        '<a:gs pos="0"><a:srgbClr val="123456"/></a:gs>'
        '<a:gs pos="100000"><a:srgbClr val="ABCDEF"><a:alpha val="40000"/></a:srgbClr></a:gs>'
        f'</a:gsLst><a:lin ang="{angle}" scaled="{scaled}"/></a:gradFill>'
    )


def _export(defs: str, body: str) -> ET.Element:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / "slide.svg"
        source.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 600" lang="en-US">'
            f'<defs>{defs}</defs>{body}</svg>',
            encoding="utf-8",
        )
        slide_xml, *_ = convert_svg_to_slide_shapes(source, resource_root=root)
        return ET.fromstring(slide_xml)


class ObliqueGradientTests(unittest.TestCase):
    def test_physical_ramp_matches_corner_projections_and_rebuilds_without_payload(self) -> None:
        for width, height, angle in (
            (400, 100, 45 * ANGLE_UNIT),
            (100, 400, 125 * ANGLE_UNIT),
            (200, 100, 210 * ANGLE_UNIT),
            (500, 50, 290 * ANGLE_UNIT),
            (1, 350, 21599999),
        ):
            with self.subTest(width=width, height=height, angle=angle):
                props = ET.fromstring(
                    f'<p:spPr xmlns:p="{NS["p"]}" xmlns:a="{NS["a"]}"><a:xfrm>'
                    f'<a:ext cx="{width * EMU_PER_PX}" cy="{height * EMU_PER_PX}"/></a:xfrm></p:spPr>'
                )
                props.append(_native(angle))
                gradient = ET.fromstring(resolve_fill(props, None).defs[0])
                native = ET.fromstring(build_gradient_fill(gradient))
                self.assertEqual(native.find("a:lin", NS).attrib, props.find("a:gradFill/a:lin", NS).attrib)
                for attr in list(gradient.attrib):
                    if attr.startswith("data-pptx-gradient"):
                        del gradient.attrib[attr]
                self.assertEqual(project_gradient_errors(gradient), [])
                x1, y1, x2, y2 = (float(gradient.get(k)) for k in ("x1", "y1", "x2", "y2"))
                dx, dy = x2 - x1, y2 - y1
                rad = math.radians(angle / ANGLE_UNIT)
                corners = [(0, 0), (1, 0), (0, 1), (1, 1)]
                projected = [
                    u * width * math.cos(rad) + v * height * math.sin(rad)
                    for u, v in corners
                ]
                for (u, v), position in zip(corners, projected):
                    expected = (position - min(projected)) / (max(projected) - min(projected))
                    actual = ((u - x1) * dx + (v - y1) * dy) / (dx * dx + dy * dy)
                    self.assertAlmostEqual(actual, expected, places=10)
                slide = _export(
                    ET.tostring(gradient, encoding="unicode"),
                    f'<path d="M0 0 H{width} V{height} H0 Z" fill="url(#ggrad1)"/>',
                )
                direction = slide.find(".//a:gradFill/a:lin", NS)
                self.assertEqual(direction.attrib, {"ang": str(angle), "scaled": "0"})
                self.assertEqual(slide.find(".//a:alpha", NS).get("val"), "40000")

    def test_edited_stops_use_each_target_frame_for_fill_outline_and_background(self) -> None:
        props = ET.fromstring(f'<p:spPr xmlns:p="{NS["p"]}" xmlns:a="{NS["a"]}"><a:ln/></p:spPr>')
        props[0].append(_native(45 * ANGLE_UNIT))
        imported = resolve_stroke(props, None, gradient_frame=(10, 20, 300, 200))
        gradient = ET.fromstring(imported.defs[0])
        gradient[0].set("stop-color", "#FF0000")
        paint = imported.attrs["stroke"]
        slide = _export(
            ET.tostring(gradient, encoding="unicode"),
            f'<rect width="900" height="600" fill="{paint}"/>'
            f'<rect width="300" height="200" fill="{paint}" stroke="{paint}"/>'
            f'<ellipse cx="130" cy="200" rx="100" ry="150" fill="{paint}"/>',
        )
        directions = [d.attrib for d in slide.findall(".//a:gradFill/a:lin", NS)]
        self.assertEqual(directions[:3], [{"ang": str(45 * ANGLE_UNIT), "scaled": "0"}] * 3)
        self.assertEqual(len(directions), 4)
        expected = round(math.degrees(math.atan2(200 / 300, 300 / 200)) * ANGLE_UNIT)
        self.assertEqual(directions[-1], {"ang": str(expected), "scaled": "0"})
        self.assertEqual(len(slide.findall('.//a:srgbClr[@val="FF0000"]', NS)), 4)

    def test_preset_uses_declared_frame_before_emu_rounding(self) -> None:
        width, height = 17.12512334, 0.00521234
        imported = resolve_fill(_native(2700000), None, gradient_size=(width, height))
        gradient = ET.fromstring(imported.defs[0])
        gradient[0].set("stop-color", "#808080")
        slide = _export(
            ET.tostring(gradient, encoding="unicode"),
            f'<path data-pptx-frame="0 0 {width} {height}" data-pptx-prst="rect" '
            f'd="M0 0 H{width} V{height} H0 Z" fill="url(#ggrad1)"/>',
        )
        self.assertEqual(slide.find(".//a:lin", NS).attrib, {"ang": "2700000", "scaled": "0"})

    def test_cardinal_scaled_and_square_axes_remain_normalized(self) -> None:
        for angle, scaled, size, endpoints in (
            (90, "0", None, ["0.5", "0", "0.5", "1"]),
            (45, "true", (200, 20), ["0", "0", "1", "1"]),
            (45, "false", (100, 100), ["0", "0", "1", "1"]),
        ):
            with self.subTest(angle=angle, scaled=scaled):
                fill = resolve_fill(_native(angle * ANGLE_UNIT, scaled), None, gradient_size=size)
                gradient = ET.fromstring(fill.defs[0])
                self.assertEqual([gradient.get(k) for k in ("x1", "y1", "x2", "y2")], endpoints)

    def test_invalid_scaling_and_missing_frame_keep_strict_boundaries(self) -> None:
        with self.assertRaisesRegex(ValueError, "scaled value"):
            resolve_fill(_native(0, "maybe"), None, gradient_size=(100, 50))
        diagnostics = []
        palette = ColorPalette(None, None, strict=False, diagnostic_sink=lambda code, *_: diagnostics.append(code))
        for size in (None, (10, 0), (float("inf"), 10)):
            with self.assertRaisesRegex(ValueError, "positive frame"):
                resolve_fill(_native(2700000), None, gradient_size=size)
            self.assertTrue(resolve_fill(_native(2700000), palette, gradient_size=size).defs)
        self.assertEqual(diagnostics, ["gradient-scaling-normalized"] * 3)
