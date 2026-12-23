#!/usr/bin/env python3
"""PPT Master - DrawingML Pattern Round-trip Tests

Exercise both native paints on a generated page through the full SVG import.

Usage:
    python3 -m unittest tests.test_roundtrip_patterns

Examples:
    Run the module from the scripts directory.

Dependencies:
    Standard library and the local PPTX converters.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from pptx_to_svg.converter import ConvertOptions, convert_pptx_to_svg
from pptx_to_svg.emu_units import NS
from pptx_to_svg.ln_to_svg import resolve_stroke
from svg_slide import Slide
from svg_to_pptx.drawingml.styles import OOXML_PATTERN_PRESETS
from svg_to_pptx.pptx_package.builder import create_pptx_with_native_svg


class PatternRoundtripTests(unittest.TestCase):
    def _export(self, page: Path, target: Path) -> ET.Element:
        self.assertTrue(create_pptx_with_native_svg(
            [page], target, resource_root=target.parent, pptx_structure="flat",
            use_compat_mode=False, transition=None, workers=1, verbose=False,
        ))
        with ZipFile(target) as package:
            return ET.fromstring(package.read("ppt/slides/slide1.xml"))

    def test_all_presets_preserve_both_colors_and_alphas_for_fills_and_strokes(self) -> None:
        presets = sorted(OOXML_PATTERN_PRESETS)
        self.assertEqual(len(presets), 54)
        slide = Slide()
        group = slide.group("textures")
        for i, preset in enumerate(presets):
            fill = slide.pattern(preset, "#345678", "#A1B2C3", fg_opacity=0.12345, bg_opacity=0.67891)
            stroke = slide.pattern(preset, "#844421", "#C3B2A1", fg_opacity=0.31415, bg_opacity=0)
            group.rect(80 + 120 * (i % 9), 60 + 100 * (i // 9), 92, 72,
                       fill=fill, stroke=stroke, stroke_width=4)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.pptx"
            page = slide.save(root / "svg_output/01.svg")
            before = self._export(page, source)
            imported = convert_pptx_to_svg(source, options=ConvertOptions(inheritance_mode="flat", strict=True))
            rebuilt = root / "reimported.svg"
            rebuilt.write_text(imported.slides[0].svg, encoding="utf-8")
            tiles = ET.parse(rebuilt).findall("./{*}defs/{*}pattern")
            self.assertEqual(len({tile.get("id") for tile in tiles}), 108)
            authored = ET.parse(page).findall("./{*}defs/{*}pattern")
            for original, tile in zip(authored, tiles, strict=True):
                self.assertEqual(tile.get("data-pptx-pattern"), original.get("data-pptx-pattern"))
                self.assertEqual([(n.tag, n.attrib) for n in tile], [(n.tag, n.attrib) for n in original])
            after = self._export(rebuilt, root / "rebuilt.pptx")

        for path, fg, bg in (
            (".//p:spPr/a:pattFill", ("345678", "12345"), ("A1B2C3", "67891")),
            (".//p:spPr/a:ln/a:pattFill", ("844421", "31415"), ("C3B2A1", "0")),
        ):
            for phase, xml in (("source", before), ("rebuilt", after)):
                paints = xml.findall(path, NS)
                self.assertEqual([paint.get("prst") for paint in paints], presets, (phase, path))
                for paint in paints:
                    with self.subTest(phase=phase, path=path, preset=paint.get("prst")):
                        for tag, expected in (("fgClr", fg), ("bgClr", bg)):
                            color = paint.find(f"a:{tag}/a:srgbClr", NS)
                            self.assertEqual((color.get("val"), color.find("a:alpha", NS).get("val")), expected)

    def test_horizontal_pattern_line_uses_foreground_for_arrow_preview(self) -> None:
        props = ET.fromstring(
            f'<p:spPr xmlns:p="{NS["p"]}" xmlns:a="{NS["a"]}">'
            '<a:ln w="19050"><a:pattFill prst="wave">'
            '<a:fgClr><a:srgbClr val="884411"/></a:fgClr>'
            '<a:bgClr><a:srgbClr val="FFFFFF"/></a:bgClr>'
            '</a:pattFill><a:tailEnd type="triangle"/></a:ln></p:spPr>'
        )
        result = resolve_stroke(props, None, gradient_frame=(40, 30, 100, 0))
        tile, marker = map(ET.fromstring, result.defs)
        self.assertEqual(result.attrs["stroke"], f'url(#{tile.get("id")})')
        self.assertEqual(result.attrs["marker-end"], f'url(#{marker.get("id")})')
        self.assertNotIn("gradientUnits", tile.attrib)
        self.assertEqual(marker[0].get("fill"), "#884411")
