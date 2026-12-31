#!/usr/bin/env python3
"""PPT Master - Check native slide text, Layout prompts and Master typography.

Usage / Examples:
    python3 -m unittest tests.test_structured_text_projection

Dependencies:
    Standard library and local SVG-to-PPTX modules.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.drawingml.theme_fonts import (  # noqa: E402
    infer_master_text_style_spec, load_theme_font_spec_from_pages,
)
from svg_to_pptx.pptx_package.builder import _patch_slide_placeholder, _placeholder_text_body  # noqa: E402
from svg_to_pptx.pptx_package.template_structure import TemplateElementSpec  # noqa: E402

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
}


class StructuredTextProjectionTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.page = self.project / "svg_output" / "01.svg"
        self.page.parent.mkdir()
        self.body = TemplateElementSpec(element_id="body", order=1, tag="g", placeholder="body")

    def _slide(self, body: str, attrs: str = "") -> ET.Element:
        self.page.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" {attrs}>{body}</svg>',
            encoding="utf-8",
        )
        xml, *_ = convert_svg_to_slide_shapes(self.page, resource_root=self.project)
        return ET.fromstring(xml)

    def test_inline_underline_and_layout_link_scope(self) -> None:
        slide = self._slide(
            '<text x="100" y="150"><a href="https://example.org"><tspan fill="#FFCCAA">A</tspan>'
            '<tspan text-decoration="underline">B</tspan></a> plain</text>'
            '<a href="https://example.org"><text x="100" y="300">Whole</text></a>'
        )
        shape, whole = slide.findall(".//p:sp", NS)
        props = shape.findall(".//a:r/a:rPr", NS)
        self.assertEqual([pr.get("u") for pr in props], ["none", "sng", None])
        self.assertIsNotNone(whole.find("p:nvSpPr/p:cNvPr/a:hlinkClick", NS))
        self.assertIsNone(whole.find(".//a:rPr/a:hlinkClick", NS))
        layout = _placeholder_text_body(shape, self.body)
        self.assertIsNone(layout.find(".//a:hlinkClick", NS))
        self.assertEqual(len(shape.findall(".//a:hlinkClick", NS)), 2)
        self.assertEqual(layout.find(".//a:rPr/a:solidFill/a:srgbClr", NS).get("val"), "FFCCAA")

    def test_body_preserves_explicit_bullets_only(self) -> None:
        slide = self._slide('<text x="80" y="100">• Revenue</text><text x="80" y="200">Prose</text>')
        bullet, prose = slide.findall(".//p:sp", NS)
        before = ET.tostring(bullet.find(".//a:pPr", NS))
        for index, shape in enumerate((bullet, prose), 1):
            _patch_slide_placeholder(shape, self.body, index)
        self.assertEqual(ET.tostring(bullet.find(".//a:pPr", NS)), before)
        self.assertEqual(bullet.find(".//a:buChar", NS).get("char"), "•")
        self.assertIsNotNone(prose.find(".//a:buNone", NS))

    def test_slot_frame_preserves_anchor_translation_and_explicit_overrides(self) -> None:
        for anchor, x, left, right in (("start", 30, 30, 0), ("middle", 320, 40, 0), ("end", 580, 0, 20)):
            with self.subTest(anchor=anchor):
                body = (
                    '<g id="heading" data-pptx-placeholder="title" transform="translate(80 110)">'
                    f'<text x="{x}" y="60" text-anchor="{anchor}" data-pptx-carrier="true">Title</text></g>'
                    '<g id="body" data-pptx-placeholder="body">'
                    '<text x="100" y="270" data-pptx-frame="100 240 200 60" data-pptx-carrier="true">Text</text>'
                    '</g>'
                )
                self._slide(body)
                xml, *_ = convert_svg_to_slide_shapes(
                    self.page, resource_root=self.project,
                    text_slot_bounds={"heading": (80, 110, 600, 100), "body": (80, 240, 600, 100)},
                )
                title, local = ET.fromstring(xml).findall(".//p:sp", NS)
                props = title.find("p:txBody/a:bodyPr", NS)
                self.assertEqual((int(props.get("lIns")), int(props.get("rIns"))), (left * 9525, right * 9525))
                self.assertGreater(int(props.get("tIns")), 0)
                self.assertEqual(int(title.find("p:spPr/a:xfrm/a:off", NS).get("x")), 80 * 9525)
                self.assertEqual(int(title.find("p:spPr/a:xfrm/a:ext", NS).get("cx")), 600 * 9525)
                self.assertEqual(int(local.find("p:spPr/a:xfrm/a:ext", NS).get("cx")), 200 * 9525)

    def test_bare_rotation_uses_local_origin(self) -> None:
        for transform in ("translate(0 0)", "translate(120 70)"):
            frames = []
            for rotation in ("25", "25 0 0"):
                slide = self._slide(
                    f'<g transform="{transform}"><text x="340" y="100" '
                    f'transform="rotate({rotation})">Label</text></g>'
                )
                frames.append(ET.tostring(slide.find(".//p:sp/p:spPr/a:xfrm", NS)))
            self.assertEqual(*frames)

    def test_quick_master_and_theme_resolve_ancestor_styles(self) -> None:
        self._slide(
            '<text x="50" y="20" opacity="0" font-size="100" font-family="Verdana">Hidden</text>'
            '<g data-pptx-placeholder="body"><text data-pptx-carrier="true" x="10" y="200">Body</text></g>'
            '<g style="font-size:56px"><text x="10" y="100">Title</text></g>'
            '<text x="10" y="260" font-family="Courier New" font-size="18">Small</text>',
            'font-family="Arial" font-size="48"',
        )
        spec, _, _ = infer_master_text_style_spec([self.page])
        self.assertEqual(spec.body_hpt, 3600)
        theme = load_theme_font_spec_from_pages(self.project)
        self.assertEqual((theme.major_family, theme.minor_family), ("Arial", "Arial"))

    def test_quick_theme_prefers_semantic_carriers(self) -> None:
        self._slide(
            '<g data-pptx-placeholder="body" style="font-family:Calibri;font-size:24px">'
            '<text data-pptx-carrier="true" x="20" y="100">Body</text></g>'
            '<g data-pptx-placeholder="title" font-family="Arial">'
            '<text data-pptx-carrier="true" x="20" y="200">Heading</text></g>'
            '<text x="20" y="300" font-size="80" font-family="Courier New">42</text>'
        )
        theme = load_theme_font_spec_from_pages(self.project)
        self.assertEqual((theme.major_family, theme.minor_family), ("Arial", "Calibri"))
