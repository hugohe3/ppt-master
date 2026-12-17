#!/usr/bin/env python3
"""PPT Master - Explicit alternative text on native pictures and groups.

Usage:
    python3 -m unittest tests.test_pptx_alt_text

Dependencies:
    Pillow and the local SVG checker and PPTX converter.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pptx_to_svg.preset_authoring import render_preset_shape_fragment  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx import create_pptx_with_native_svg  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402


NS = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main'}
PICTURE = '<image href="museum.png" x="100" y="100" width="200" height="200"'


class AltTextTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        Image.new('RGB', (600, 600), '#EBF2FA').save(self.root / 'museum.png')
        self.svg = self.root / '01_section.svg'

    def _write(self, body: str) -> None:
        self.svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            f'lang="en-US" data-pptx-page-role="content">{body}</svg>',
            encoding='utf-8',
        )

    def _convert(self, body: str) -> ET.Element:
        self._write(body)
        xml, *_ = convert_svg_to_slide_shapes(self.svg, resource_root=self.root)
        return ET.fromstring(xml)

    def _export_package(self) -> ET.Element:
        output = self.root / 'museum.pptx'
        self.assertTrue(create_pptx_with_native_svg(
            [self.svg], output, resource_root=self.root, pptx_structure='flat', verbose=False,
        ))
        with ZipFile(output) as package:
            return ET.fromstring(package.read('ppt/slides/slide1.xml'))

    def test_checker_and_native_package_preserve_explicit_descriptions(self) -> None:
        self._write(
            '<g id="section" data-pptx-bounds="100 100 540 200" '
            'data-pptx-alt="  Structural section diagram  ">'
            f'{PICTURE} data-pptx-alt="Front elevation of Suzhou Museum"/>'
            '<rect x="400" y="100" width="240" height="200" fill="#345678"/>'
            '</g>'
        )
        report = SVGQualityChecker(quick_generate=True).check_file(str(self.svg))
        self.assertEqual(report['errors'] + report['warnings'], [])
        slide = self._export_package()
        group = slide.find('.//p:grpSp', NS)
        props = group.find('p:nvGrpSpPr/p:cNvPr', NS)
        self.assertEqual(props.get('name'), 'section')
        self.assertEqual(props.get('descr'), 'Structural section diagram')
        picture = group.find('p:pic/p:nvPicPr/p:cNvPr', NS)
        self.assertEqual(picture.get('descr'), 'Front elevation of Suzhou Museum')
        self.assertNotIn('descr', group.find('p:sp/p:nvSpPr/p:cNvPr', NS).attrib)

    def test_single_child_group_and_picture_have_independent_escaped_text(self) -> None:
        self._write(
            '<g data-pptx-alt="A &amp; B &lt;section&gt;">'
            f'{PICTURE} data-pptx-alt="  &quot;West&quot; &amp; &lt;east&gt;  "/></g>'
        )
        slide = self._export_package()
        group = slide.find('.//p:grpSp', NS)
        self.assertEqual(group.find('p:nvGrpSpPr/p:cNvPr', NS).get('descr'), 'A & B <section>')
        self.assertEqual(group.find('p:pic/p:nvPicPr/p:cNvPr', NS).get('descr'), '"West" & <east>')

    def test_absent_and_blank_descriptions_never_use_filename_or_name(self) -> None:
        for attr in ('', ' data-pptx-alt="   "'):
            with self.subTest(attr=attr):
                slide = self._convert(f'<g id="section"{attr}><g{attr}>{PICTURE}{attr}/></g></g>')
                self.assertEqual(len(slide.findall('.//p:grpSp', NS)), 1)
                self.assertIsNotNone(slide.find('.//p:pic', NS))
                self.assertEqual(slide.findall('.//p:cNvPr[@descr]', NS), [])

    def test_nested_crop_reads_the_inner_image_description(self) -> None:
        slide = self._convert(
            '<svg x="100" y="100" width="200" height="200" viewBox="0.1 0.1 0.8 0.8" '
            'preserveAspectRatio="none"><image x="0" y="0" width="1" height="1" '
            'preserveAspectRatio="none" href="museum.png" data-pptx-alt="Roof detail"/></svg>'
        )
        self.assertEqual(slide.find('.//p:pic/p:nvPicPr/p:cNvPr', NS).get('descr'), 'Roof detail')

    def test_semantic_group_description_belongs_to_the_single_native_shape(self) -> None:
        slide = self._convert(
            '<g id="roof" data-pptx-semantic-object="shape" data-pptx-object="shape" '
            'data-pptx-frame="100 100 200 100" data-pptx-alt="Roof &amp; skylight">'
            '<rect x="100" y="100" width="200" height="100" fill="#345678" data-pptx-part="geometry"/>'
            '</g>'
        )
        self.assertIsNone(slide.find('.//p:grpSp', NS))
        self.assertEqual(slide.find('.//p:sp/p:nvSpPr/p:cNvPr', NS).get('descr'), 'Roof & skylight')

    def test_authored_preset_keeps_description_without_an_extra_group(self) -> None:
        preset = render_preset_shape_fragment(
            'rect', (10, 20, 400, 200), element_id='roof', style={'fill': '#112233', 'stroke': 'none'},
        )
        slide = self._convert(preset.replace('<g ', '<g data-pptx-alt="Roof detail" ', 1))
        report = SVGQualityChecker(quick_generate=True).check_file(str(self.svg))
        self.assertEqual(report['errors'] + report['warnings'], [])
        self.assertIsNone(slide.find('.//p:grpSp', NS))
        self.assertEqual(slide.find('.//p:sp/p:nvSpPr/p:cNvPr', NS).get('descr'), 'Roof detail')

    def test_source_chart_frame_replaces_descr_regardless_of_attr_order(self) -> None:
        import xml.etree.ElementTree as ET
        from svg_to_pptx.native_objects import _source_chart_frame_xml
        from svg_to_pptx.drawingml.converter import _set_first_cnvpr_descr

        pml = 'http://schemas.openxmlformats.org/presentationml/2006/main'
        dml = 'http://schemas.openxmlformats.org/drawingml/2006/main'
        rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
        cht = 'http://schemas.openxmlformats.org/drawingml/2006/chart'
        for attrs in (
            'id="1" name="Chart 1" descr="old"',
            'name="Chart 1" id="1" descr="old"',
            'id="1" name="Chart 1" title="Summary" descr="old"',
        ):
            with self.subTest(attrs=attrs):
                raw_frame = (
                    f'<p:graphicFrame xmlns:p="{pml}" xmlns:a="{dml}" xmlns:r="{rel}" xmlns:c="{cht}">'
                    f'<p:nvGraphicFramePr><p:cNvPr {attrs}/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>'
                    f'<a:graphic><a:graphicData uri="{cht}"><c:chart r:id="rId1"/></a:graphicData></a:graphic>'
                    f'</p:graphicFrame>'
                )
                xml = _source_chart_frame_xml(
                    ET.fromstring(raw_frame), shape_id=9, rel_id='rId5', alt_text='New & <alt>',
                )
                parsed = ET.fromstring(xml)
                cnvpr = parsed.find(f'{{{pml}}}nvGraphicFramePr/{{{pml}}}cNvPr')
                self.assertEqual(cnvpr.get('id'), '9')
                self.assertEqual(cnvpr.get('descr'), 'New & <alt>')
                rewritten = _set_first_cnvpr_descr(raw_frame, ' descr="Override &amp; check"')
                parsed2 = ET.fromstring(rewritten)
                self.assertEqual(
                    parsed2.find(f'{{{pml}}}nvGraphicFramePr/{{{pml}}}cNvPr').get('descr'),
                    'Override & check',
                )
