#!/usr/bin/env python3
"""PPT Master - Project-local, multi-color architectural drawings.

Usage:
    python3 -m unittest tests.test_custom_vector_diagrams

Dependencies:
    Local SVG tools, Flask and the native PPTX exporter.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from finalize_svg import finalize_project  # noqa: E402
from pptx_opc_validation import verify_internal_relationships  # noqa: E402
from svg_editor.server import create_app  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx import create_pptx_with_native_svg  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.drawingml.utils import EMU_PER_PX  # noqa: E402


NS = {
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
}
SECTION = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 100">
  <path d="M20 85V45L150 10L280 45V85" fill="none" stroke="#173B57" stroke-width="2"/>
  <line x1="295" y1="85" x2="5" y2="85" stroke="#A95231" stroke-width="1" stroke-dasharray="7 3"/>
  <rect x="52" y="55" width="30" height="30" fill="#CAE5EF" stroke="#235279" stroke-width="1.5"/>
  <circle cx="150" cy="35" r="9" fill="#FFDA64" stroke="#D46529" stroke-width="2.5"/>
  <polygon points="220,64 230,52 240,64" fill="#64B6A9" stroke="#21655F" stroke-width="1"/>
  <polyline points="100,85 100,80 110,80 110,75 120,75" fill="none" stroke="#513D76" stroke-width="2"/>
</svg>"""
# Lucide is a project-local namespace here. Use a self-contained outline
# fixture and exercise a shipped library separately.
COMPASS = """<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
  <circle cx="12" cy="12" r="10"/><path d="M16 8L13 13L8 16L11 11Z"/>
</svg>"""


class CustomVectorDiagramTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.drawing = self.project / 'icons/custom/arch_section.svg'
        self.drawing.parent.mkdir(parents=True)
        self.drawing.write_text(SECTION, encoding='utf-8')
        compass = self.project / 'icons/lucide/compass.svg'
        compass.parent.mkdir()
        compass.write_text(COMPASS, encoding='utf-8')
        self.slide = self.project / 'svg_output/01_section.svg'
        self.slide.parent.mkdir()
        self.source = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
            'data-pptx-page-role="content"><g id="plate" data-pptx-bounds="100 100 780 200">'
            '<use id="section" data-icon="custom/arch_section" x="100" y="100" width="600" height="200" '
            'data-icon-style="preserve-color" data-pptx-alt="Structural section diagram"/>'
            '<use id="north" data-icon="lucide/compass" x="810" y="130" size="48" fill="#314252"/>'
            '</g></svg>'
        )
        self.slide.write_text(self.source, encoding='utf-8')

    def _check(self) -> dict:
        return SVGQualityChecker(quick_generate=True).check_file(str(self.slide))

    def _assert_native_section(self, root: ET.Element) -> None:
        plate = root.find('p:cSld/p:spTree/p:grpSp', NS)
        section, compass = plate.findall('p:grpSp', NS)
        self.assertIsNone(root.find('.//p:pic', NS))
        self.assertEqual(section.find('p:nvGrpSpPr/p:cNvPr', NS).get('descr'), 'Structural section diagram')
        self.assertEqual(compass.find('.//a:ln/a:solidFill/a:srgbClr', NS).get('val'), '314252')
        props = section.findall('p:sp/p:spPr', NS)
        expected = (
            (None, '173B57', 2, None, (20, 10, 260, 75)),
            ('line', 'A95231', 1, None, (5, 85, 290, 0)),
            ('rect', '235279', 1.5, 'CAE5EF', (52, 55, 30, 30)),
            ('ellipse', 'D46529', 2.5, 'FFDA64', (141, 26, 18, 18)),
            (None, '21655F', 1, '64B6A9', (220, 52, 20, 12)),
            (None, '513D76', 2, None, (100, 75, 20, 10)),
        )
        self.assertEqual(len(props), len(expected))
        for shape, (preset, stroke, width, fill, box) in zip(props, expected):
            with self.subTest(stroke=stroke):
                if preset:
                    self.assertEqual(shape.find('a:prstGeom', NS).get('prst'), preset)
                else:
                    self.assertIsNotNone(shape.find('a:custGeom/a:pathLst/a:path', NS))
                self.assertEqual(shape.find('a:ln/a:solidFill/a:srgbClr', NS).get('val'), stroke)
                self.assertEqual(int(shape.find('a:ln', NS).get('w')), round(width * 2 * EMU_PER_PX))
                if fill:
                    self.assertEqual(shape.find('a:solidFill/a:srgbClr', NS).get('val'), fill)
                else:
                    self.assertIsNotNone(shape.find('a:noFill', NS))
                x, y, w, h = box
                offset = shape.find('a:xfrm/a:off', NS)
                extent = shape.find('a:xfrm/a:ext', NS)
                self.assertEqual(int(offset.get('x')), (100 + 2 * x) * EMU_PER_PX)
                self.assertEqual(int(offset.get('y')), (100 + 2 * y) * EMU_PER_PX)
                self.assertEqual(int(extent.get('cx')), 2 * w * EMU_PER_PX)
                self.assertEqual(int(extent.get('cy')), max(1, 2 * h * EMU_PER_PX))
        self.assertEqual(props[1].find('a:xfrm', NS).get('flipH'), '1')
        dash = props[1].find('a:ln/a:custDash/a:ds', NS)
        self.assertEqual(dash.attrib, {'d': '700000', 'sp': '300000'})

    def test_checker_preview_finalize_and_native_package_agree(self) -> None:
        result = self._check()
        self.assertEqual(result['errors'] + result['warnings'], [])
        client = create_app(str(self.project), idle_timeout=0).test_client()
        preview = client.get('/api/slide/01_section.svg').get_json()
        self.assertEqual(preview['warnings'], [])
        self.assertTrue(finalize_project(self.project, {'embed_icons': True}, quiet=True))
        final = self.project / 'svg_final' / self.slide.name
        self.assertEqual(self.slide.read_text(encoding='utf-8'), self.source)
        for svg in (ET.fromstring(preview['content']), ET.parse(final).getroot()):
            self.assertIsNone(svg.find('.//{*}use'))
            section, compass = svg[0]
            self.assertEqual(section.get('transform'), 'translate(100, 100) scale(2)')
            self.assertEqual(compass.get('transform'), 'translate(810, 130) scale(2)')
            self.assertEqual([node.attrib for node in section], [node.attrib for node in ET.fromstring(SECTION)])
        direct, *_ = convert_svg_to_slide_shapes(self.slide, resource_root=self.project)
        self._assert_native_section(ET.fromstring(direct))
        output = self.project / 'diagram.pptx'
        self.assertTrue(create_pptx_with_native_svg(
            [final], output, resource_root=self.project, pptx_structure='flat', verbose=False,
        ))
        unpacked = self.project / 'unpacked'
        with ZipFile(output) as package:
            package.extractall(unpacked)
        self._assert_native_section(ET.parse(unpacked / 'ppt/slides/slide1.xml').getroot())
        self.assertEqual(verify_internal_relationships(unpacked), [])

    def test_preview_refreshes_edited_icon_without_slide_edits(self) -> None:
        client = create_app(str(self.project), idle_timeout=0).test_client()
        url = '/api/slide/01_section.svg'
        self.assertIn('#173B57', client.get(url).get_json()['content'])
        self.drawing.write_text(SECTION.replace('#173B57', '#D13E21'), encoding='utf-8')
        self.assertIn('#D13E21', client.get(url).get_json()['content'])

    def test_custom_coexists_with_bundled_outline_and_size_preserves_ratio(self) -> None:
        icon = 'tabler-outline/compass.svg'
        local = self.project / 'icons' / icon
        local.parent.mkdir()
        local.write_bytes((SCRIPTS_DIR.parent / 'templates/icons' / icon).read_bytes())
        source = self.source.replace('lucide/', 'tabler-outline/').replace('width="600" height="200"', 'size="600"')
        self.slide.write_text(source, encoding='utf-8')
        result = self._check()
        self.assertEqual(result['errors'] + result['warnings'], [])
        direct, *_ = convert_svg_to_slide_shapes(self.slide, resource_root=self.project)
        self._assert_native_section(ET.fromstring(direct))

    def test_missing_malformed_and_invalid_viewbox_assets_are_identified(self) -> None:
        for asset, message in (
            (None, 'not found'),
            ('<svg>', 'cannot read SVG'),
            (SECTION.replace('300 100', '0 100'), 'viewBox'),
        ):
            with self.subTest(message=message):
                if asset is None:
                    source = self.source.replace('arch_section', 'absent')
                else:
                    source = self.source
                    self.drawing.write_text(asset, encoding='utf-8')
                self.slide.write_text(source, encoding='utf-8')
                errors = self._check()['errors']
                self.assertTrue(any('custom/' in error and message in error for error in errors), errors)
