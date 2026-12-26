#!/usr/bin/env python3
"""
PPT Master - Native Text Baseline Regression Tests

Check exported frame positions against PowerPoint-rendered baseline samples.
Fixtures are self-contained and never read installed fonts.

Usage:
    python3 -m unittest tests.test_text_baseline

Examples:
    Run the module from the scripts directory.

Dependencies:
    Standard library and the local SVG-to-PPTX converter.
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

from svg_to_pptx.drawingml.context import ConvertContext  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.drawingml.elements import convert_text  # noqa: E402
from text_measure import measure_text  # noqa: E402


NS = {
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'm': 'http://schemas.openxmlformats.org/officeDocument/2006/math',
    'mc': 'http://schemas.openxmlformats.org/markup-compatibility/2006',
    'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
}
EMU_PER_PX = 9525


class TextBaselineTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.svg_path = self.root / '01_baseline.svg'

    def _export(self, body: str, *, text_flow: str = 'split') -> ET.Element:
        self.svg_path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            f'{body}</svg>',
            encoding='utf-8',
        )
        xml, *_rest = convert_svg_to_slide_shapes(
            self.svg_path, resource_root=self.root, text_flow=text_flow,
        )
        return ET.fromstring(xml)

    def _assert_top(self, shape: ET.Element, expected_px: float) -> None:
        offset = shape.find('p:spPr/a:xfrm/a:off', NS)
        self.assertIsNotNone(offset)
        self.assertAlmostEqual(
            int(offset.get('y')), expected_px * EMU_PER_PX, delta=1,
        )

    def _single_shape(self, slide: ET.Element) -> ET.Element:
        shapes = slide.findall('.//p:sp', NS)
        self.assertEqual(len(shapes), 1)
        return shapes[0]

    def test_default_spacing_uses_each_fonts_rendered_baseline(self) -> None:
        # Mac PowerPoint 16.113.2: observed offsets rounded to the native pt grid.
        samples = (
            ('Arial', 38.6666666667),
            ('Calibri', 37.3333333333),
            ('SimSun', 41.3333333333),
            ('SimHei', 41.3333333333),
            ('Microsoft YaHei', 38.6666666667),
        )
        for family, baseline_offset in samples:
            with self.subTest(family=family):
                slide = self._export(
                    f'<text x="100" y="200" font-size="40" '
                    f'font-family="{family}">Hgpq</text>'
                )
                shape = self._single_shape(slide)
                self._assert_top(shape, 200 - baseline_offset)
                self.assertIsNone(shape.find('.//a:lnSpc', NS))
                body = shape.find('p:txBody/a:bodyPr', NS)
                self.assertEqual(body.get('tIns'), '0')
                self.assertEqual(body.get('anchor'), 't')

    def test_font_metric_fields_distinguish_windows_and_typographic_metrics(self) -> None:
        for family, size, expected_offset in (
            ('Candara', 40, 37.3333333333),
            ('Aptos', 80, 73.3333333333),
            ('Segoe UI', 24, 24.0),
        ):
            with self.subTest(family=family):
                slide = self._export(
                    f'<text x="100" y="200" font-size="{size}" '
                    f'font-family="{family}">Hgpq</text>'
                )
                self._assert_top(self._single_shape(slide), 200 - expected_offset)

    def test_half_point_baseline_rounds_up(self) -> None:
        # The rendered 64 px SimSun sample resolves a 49.5 pt offset to 50 pt.
        slide = self._export(
            '<text x="100" y="200" font-size="64" font-family="SimSun">Hgpq</text>'
        )
        self._assert_top(self._single_shape(slide), 133.3333333333)

    def test_family_alias_and_unknown_family_have_deterministic_positions(self) -> None:
        for family in ('微软雅黑', 'Noto Sans SC', 'Unlisted Baseline Test Font'):
            with self.subTest(family=family):
                slide = self._export(
                    f'<text x="100" y="200" font-size="40" '
                    f'font-family="{family}">Hgpq</text>'
                )
                self._assert_top(self._single_shape(slide), 161.3333333333)

    def test_larger_font_size_controls_mixed_size_line_in_either_order(self) -> None:
        for sizes, expected_top in (
            ((20, 40), 161.3333333333),
            ((40, 20), 161.3333333333),
            ((24, 64), 138.6666666667),
            ((64, 24), 138.6666666667),
        ):
            with self.subTest(sizes=sizes):
                slide = self._export(
                    '<text x="100" y="200" font-size="20" font-family="Microsoft YaHei">'
                    f'<tspan font-size="{sizes[0]}">Hg</tspan>'
                    f'<tspan font-size="{sizes[1]}">pq</tspan></text>'
                )
                shape = self._single_shape(slide)
                self._assert_top(shape, expected_top)
                self.assertEqual(len(shape.findall('.//a:r', NS)), 2)

    def test_mixed_scripts_use_both_active_font_faces(self) -> None:
        for text in ('Hg中文pq', '中文Hgpq'):
            with self.subTest(text=text):
                slide = self._export(
                    '<text x="100" y="200" font-size="40" '
                    f'font-family="Calibri, SimSun">{text}</text>'
                )
                self._assert_top(self._single_shape(slide), 161.3333333333)

    def test_unused_east_asian_font_does_not_affect_latin_baseline(self) -> None:
        slide = self._export(
            '<text x="100" y="200" font-size="40" '
            'font-family="Calibri, SimSun">Hgpq</text>'
        )
        self._assert_top(self._single_shape(slide), 162.6666666667)

    def test_mixed_font_runs_share_position_regardless_of_order(self) -> None:
        runs = (
            '<tspan font-family="Calibri">Hg</tspan>',
            '<tspan font-family="SimSun">中文</tspan>',
        )
        for ordered_runs in (runs, runs[::-1]):
            with self.subTest(runs=ordered_runs):
                slide = self._export(
                    '<text x="100" y="200" font-size="40">'
                    + ''.join(ordered_runs) + '</text>'
                )
                self._assert_top(self._single_shape(slide), 161.3333333333)

    def test_preserved_lines_follow_fixed_spacing_baseline_transition(self) -> None:
        samples = (
            (40, '45.3333333333333', '3400', 164.0),
            (40, '48', '3600', 161.3333333333),
            (40, '49.3333333333333', '3700', 162.6666666667),
            # PowerPoint rounds 57.6 pt fixed spacing to 58 pt before choosing
            # the baseline branch, while the stored OOXML retains 5760.
            (64, '76.8', '5760', 141.3333333333),
        )
        for size, dy, spacing, expected_top in samples:
            with self.subTest(size=size, dy=dy):
                slide = self._export(
                    f'<text x="100" y="200" font-size="{size}" font-family="Microsoft YaHei">'
                    '<tspan x="100" dy="0">第一行</tspan>'
                    f'<tspan x="100" dy="{dy}">第二行</tspan></text>',
                    text_flow='preserve',
                )
                shape = self._single_shape(slide)
                self._assert_top(shape, expected_top)
                self.assertEqual(
                    [node.get('val') for node in shape.findall('.//a:lnSpc/a:spcPts', NS)],
                    [spacing],
                )
                self.assertEqual(len(shape.findall('.//a:br', NS)), 1)
                break_properties = shape.find('.//a:br/a:rPr', NS)
                self.assertIsNotNone(break_properties)
                self.assertEqual(break_properties.get('sz'), '4800' if size == 64 else '3000')
                self.assertEqual(
                    break_properties.find('a:latin', NS).get('typeface'), 'Microsoft YaHei',
                )
                self.assertEqual(
                    break_properties.find('a:ea', NS).get('typeface'), 'Microsoft YaHei',
                )

    def test_reflow_width_only_changes_horizontal_geometry_of_ordinary_paragraphs(self) -> None:
        body = (
            '<text x="100" y="200" font-size="40" font-family="Microsoft YaHei" {attrs}>'
            'First<tspan x="100" dy="48">second</tspan></text>'
        )
        for flow in ('reflow', 'preserve', 'split'):
            for attrs in ('', 'data-pptx-frame="80 100 500 200"', 'data-pptx-carrier="true"'):
                with self.subTest(flow=flow, attrs=attrs):
                    base = self._export(body.format(attrs=attrs), text_flow=flow)
                    marked = self._export(
                        body.format(attrs=attrs + ' data-pptx-reflow-width="400"'), text_flow=flow,
                    )
                    if flow != 'reflow' or attrs:
                        self.assertEqual(ET.tostring(marked), ET.tostring(base))
                        continue
                    shape = self._single_shape(marked)
                    self._assert_top(shape, 161.3333333333)
                    self.assertEqual(shape.findtext('.//a:t', namespaces=NS), 'First second')
                    self.assertIsNotNone(shape.find('.//a:bodyPr[@wrap="square"]/a:noAutofit', NS))
                    frame = self._single_shape(base).find('p:spPr/a:xfrm', NS)
                    frame.find('a:off', NS).set('x', str(100 * EMU_PER_PX))
                    frame.find('a:ext', NS).set('cx', str(400 * EMU_PER_PX))
                    self.assertEqual(ET.tostring(marked), ET.tostring(base))

    def test_explicit_reflow_paragraphs_use_headroom_only_without_a_usable_width(self) -> None:
        family = 'Calibri, Microsoft YaHei'
        last = '2025-09 大连厂切换后继续服务'
        safe = measure_text(last, size=16, family=family)
        raw = measure_text(last, size=16, family=family, include_headroom=False)
        limit = (raw + safe) / 2
        for anchor, offset in (('start', 0), ('middle', 0.5), ('end', 1)):
            for hint, width in (('', safe), ('1', safe), ('inf', safe), (str(limit), limit), ('400', 400)):
                with self.subTest(anchor=anchor, hint=hint):
                    attrs = f'data-pptx-reflow-width="{hint}"' if hint else ''
                    body = (
                        f'<text x="600" y="100" font-size="16" font-family="{family}" '
                        f'text-anchor="{anchor}" {attrs}>首行<tspan x="600" dy="22.4" '
                        f'data-paragraph-soft-break="0" data-paragraph-line-break="1">{last}</tspan></text>'
                    )
                    shape = self._single_shape(self._export(body, text_flow='reflow'))
                    frame = shape.find('p:spPr/a:xfrm', NS)
                    self.assertAlmostEqual(int(frame.find('a:ext', NS).get('cx')), width * EMU_PER_PX, delta=1)
                    self.assertAlmostEqual(int(frame.find('a:off', NS).get('x')),
                                           (600 - width * offset) * EMU_PER_PX, delta=1)
                    self.assertEqual([p.findtext('.//a:t', namespaces=NS) for p in shape.findall('.//a:p', NS)],
                                     ['首行', last])
                    self.assertIsNotNone(shape.find('.//a:bodyPr[@wrap="square"]/a:noAutofit', NS))

    def test_invalid_or_undersized_reflow_width_cannot_shrink_a_frame(self) -> None:
        body = '<text x="100" y="100" {attrs}>One<tspan x="100" dy="24">two</tspan></text>'
        base = self._single_shape(self._export(body.format(attrs=''), text_flow='reflow'))
        for value in ('0', '-10', 'NaN', 'inf', 'invalid', '1'):
            with self.subTest(value=value):
                xml = body.format(attrs=f'data-pptx-reflow-width="{value}"')
                shape = self._single_shape(self._export(xml, text_flow='reflow'))
                self.assertEqual(shape.find('.//a:ext', NS).attrib, base.find('.//a:ext', NS).attrib)
                self.assertEqual(ET.tostring(shape), ET.tostring(base))
        single = '<text x="100" y="100" {attrs}>One</text>'
        self.assertEqual(
            ET.tostring(self._export(single.format(attrs='data-pptx-reflow-width="400"'), text_flow='reflow')),
            ET.tostring(self._export(single.format(attrs=''), text_flow='reflow')),
        )

    def test_reflow_width_scales_once_before_local_translation_or_rotation(self) -> None:
        # Text-bearing group scale is restricted at authoring time. Exercise
        # the converter context directly, including an X-reflected axis matrix.
        for attrs, transform, expected_x, align in (
            (dict(scale_x=2, translate_x=30), 'translate(5 0)', 240, 'l'),
            (dict(use_transform_matrix=True, transform_matrix=(-2, 0, 0, 1, 800, 0)),
             'translate(5 0)', 190, 'r'),
            (dict(scale_x=2, translate_x=30), 'rotate(180 100 100)', -170, 'l'),
        ):
            with self.subTest(transform=transform, attrs=attrs):
                elem = ET.fromstring(
                    '<text xmlns="http://www.w3.org/2000/svg" x="100" y="100" '
                    f'transform="{transform}" data-pptx-reflow-width="200" data-paragraph-line-height="24">'
                    '<tspan>One</tspan><tspan data-paragraph-soft-break="1">two</tspan></text>'
                )
                result = convert_text(elem, ConvertContext(text_flow='reflow', **attrs))
                shape = ET.fromstring(f'<root xmlns:p="{NS["p"]}" xmlns:a="{NS["a"]}">{result.xml}</root>')
                frame = shape.find('.//a:xfrm', NS)
                self.assertAlmostEqual(int(frame.find('a:off', NS).get('x')), expected_x * EMU_PER_PX, delta=1)
                self.assertEqual(int(frame.find('a:ext', NS).get('cx')), 400 * EMU_PER_PX)
                self.assertEqual(shape.find('.//a:pPr', NS).get('algn'), align)

    def test_positioned_break_markers_keep_legacy_precedence(self) -> None:
        for markers, preserve, reflow in (
            ('', 'line', 'Alpha Beta'),
            ('data-paragraph-line-break="1"', 'line', 'Alpha Beta'),
            ('data-paragraph-soft-break="1"', 'Alpha Beta', 'Alpha Beta'),
            ('data-paragraph-join-space="0"', 'line', 'AlphaBeta'),
            ('data-paragraph-soft-break="0"', 'paragraph', 'paragraph'),
            ('data-paragraph-soft-break="0" data-paragraph-line-break="1"', 'line', 'paragraph'),
        ):
            for flow, expected in (('preserve', preserve), ('reflow', reflow)):
                with self.subTest(markers=markers, flow=flow):
                    body = (f'<text x="100" y="150" font-size="20">Alpha'
                            f'<tspan x="100" dy="24" {markers}>Beta</tspan></text>')
                    shape = self._single_shape(self._export(body, text_flow=flow))
                    self.assertEqual(len(shape.findall('.//a:br', NS)), int(expected == 'line'))
                    self.assertEqual(len(shape.findall('.//a:p', NS)), 2 if expected == 'paragraph' else 1)
                    text = ''.join(t.text for t in shape.findall('.//a:t', NS))
                    self.assertEqual(text, 'AlphaBeta' if expected in ('line', 'paragraph') else expected)

    def test_first_line_leading_space_survives_multiline_text(self) -> None:
        for space, lead, expected in (
            ('xml:space="preserve"', '   ', '   '),
            ('xml:space="preserve"', '\u3000\u3000', '\u3000\u3000'),
            ('', '   ', ''),
            ('', '\u00a0\u00a0', '\u00a0\u00a0'),
        ):
            for kind, markers in (
                ('soft', 'data-paragraph-join-space="1"'),
                ('hard', 'data-paragraph-soft-break="0" data-paragraph-line-break="1"'),
            ):
                for flow in ('split', 'preserve', 'reflow'):
                    with self.subTest(space=space, lead=lead, kind=kind, flow=flow):
                        body = (f'<text x="100" y="150" font-size="20" {space}>{lead}Alpha'
                                f'<tspan x="100" dy="24" {markers}>Beta</tspan></text>')
                        slide = self._export(body, text_flow=flow)
                        shapes = slide.findall('.//p:sp', NS)
                        if flow == 'split':
                            self.assertEqual(len(shapes), 2)
                            self.assertEqual(
                                [''.join(t.text for t in sp.findall('.//a:t', NS)) for sp in shapes],
                                [f'{expected}Alpha', 'Beta'],
                            )
                            continue
                        self.assertEqual(len(shapes), 1)
                        paragraphs = [
                            ''.join(t.text for t in p.findall('.//a:t', NS))
                            for p in shapes[0].findall('.//a:p', NS)
                        ]
                        breaks = shapes[0].findall('.//a:br', NS)
                        if flow == 'preserve':
                            self.assertEqual(len(breaks), 1)
                            self.assertEqual(paragraphs, [f'{expected}AlphaBeta'])
                        elif kind == 'soft':
                            self.assertEqual(breaks, [])
                            self.assertEqual(paragraphs, [f'{expected}Alpha Beta'])
                        else:
                            self.assertEqual(breaks, [])
                            self.assertEqual(paragraphs, [f'{expected}Alpha', 'Beta'])

        # Pure non-XML whitespace first line survives when followed by positive dy.
        for lead in ('\u3000\u3000', '\u00a0\u00a0'):
            for flow in ('preserve', 'reflow'):
                with self.subTest(pure_lead=lead, flow=flow):
                    body = (
                        f'<text x="100" y="150" font-size="20" xml:space="preserve">{lead}'
                        '<tspan x="100" dy="24" data-paragraph-soft-break="0" '
                        'data-paragraph-line-break="1">Second</tspan></text>'
                    )
                    shape = self._single_shape(self._export(body, text_flow=flow))
                    paragraphs = [
                        ''.join(t.text for t in p.findall('.//a:t', NS))
                        for p in shape.findall('.//a:p', NS)
                    ]
                    if flow == 'preserve':
                        self.assertEqual(len(shape.findall('.//a:br', NS)), 1)
                        self.assertEqual(paragraphs, [f'{lead}Second'])
                    else:
                        self.assertEqual(paragraphs, [lead, 'Second'])

        # Non-XML whitespace ahead of a dy="0" first tspan must not break paragraph merging.
        dy_zero = (
            '<text x="100" y="150" font-size="20" xml:space="preserve">\u3000'
            '<tspan x="100" dy="0">First</tspan>'
            '<tspan x="100" dy="24">Second</tspan></text>'
        )
        for flow in ('preserve', 'reflow'):
            with self.subTest(dy_zero=True, flow=flow):
                shape = self._single_shape(self._export(dy_zero, text_flow=flow))
                text = ''.join(t.text for t in shape.findall('.//a:t', NS))
                self.assertEqual(text, 'FirstSecond' if flow == 'preserve' else 'First Second')

    def test_multi_space_join_count_restores_exact_spaces_and_bounds_invalid_values(self) -> None:
        body = (
            '<text x="100" y="150" font-size="20" xml:space="preserve">Dark'
            '<tspan x="100" dy="24" data-paragraph-join-space="4">blue</tspan></text>'
        )
        reflow = self._single_shape(self._export(body, text_flow='reflow'))
        self.assertEqual(''.join(t.text for t in reflow.findall('.//a:t', NS)), 'Dark    blue')
        preserve = self._single_shape(self._export(body, text_flow='preserve'))
        self.assertEqual(len(preserve.findall('.//a:br', NS)), 1)
        self.assertEqual(''.join(t.text for t in preserve.findall('.//a:t', NS)), 'Darkblue')

        # Out-of-range or non-ASCII counts fall back safely without unbounded expansion.
        for bad in ('999999', '-1', 'abc', '\u00b2'):
            with self.subTest(bad=bad):
                malformed = (
                    '<text x="100" y="150" font-size="20">Dark'
                    f'<tspan x="100" dy="24" data-paragraph-join-space="{bad}">blue</tspan></text>'
                )
                shape = self._single_shape(self._export(malformed, text_flow='reflow'))
                self.assertEqual(''.join(t.text for t in shape.findall('.//a:t', NS)), 'Dark blue')

    def test_split_lines_each_use_their_own_default_spacing_baseline(self) -> None:
        slide = self._export(
            '<text x="100" y="200" font-size="40" font-family="Microsoft YaHei">'
            '<tspan x="100" dy="0">第一行</tspan>'
            '<tspan x="100" dy="48">第二行</tspan></text>'
        )
        shapes = slide.findall('.//p:sp', NS)
        self.assertEqual(len(shapes), 2)
        for shape, expected_top in zip(shapes, (161.3333333333, 209.3333333333)):
            self._assert_top(shape, expected_top)
            self.assertIsNone(shape.find('.//a:lnSpc', NS))

    def test_split_retains_unpositioned_imported_rows_in_one_frame(self) -> None:
        for model, boundary in (
            ('lines', 'data-paragraph-line-break="1"'),
            ('paragraphs', 'data-paragraph-space-before="6"'),
        ):
            for attrs in ('', 'data-pptx-carrier="true"', 'data-pptx-frame="80 100 500 200"'):
                with self.subTest(model=model, attrs=attrs):
                    body = (
                        f'<text x="100" y="150" font-size="20" data-pptx-text-model="{model}" '
                        f'data-paragraph-line-height="24" {attrs}><tspan>ABC</tspan>'
                        f'<tspan {boundary}>DEF</tspan></text>'
                    )
                    shape = self._single_shape(self._export(body, text_flow='split'))
                    self.assertEqual([t.text for t in shape.findall('.//a:t', NS)], ['ABC', 'DEF'])
                    self.assertEqual(len(shape.findall('.//a:br', NS)), int(model == 'lines'))
                    self.assertEqual(len(shape.findall('.//a:p', NS)), 1 if model == 'lines' else 2)
                    if model == 'paragraphs':
                        self.assertEqual(shape.find('.//a:spcBef/a:spcPts', NS).get('val'), '450')
                    if attrs:
                        self.assertIsNotNone(shape.find('.//a:bodyPr/a:noAutofit', NS))

    def test_split_does_not_treat_mixed_inline_content_as_imported_rows(self) -> None:
        body = (
            '<text x="100" y="150" font-size="20" data-paragraph-line-height="24">'
            'Alpha<tspan font-weight="bold">Beta</tspan>Gamma<tspan>Delta</tspan></text>'
        )
        shape = self._single_shape(self._export(body, text_flow='split'))
        self.assertEqual(''.join(t.text for t in shape.findall('.//a:t', NS)), 'AlphaBetaGammaDelta')
        self.assertEqual(len(shape.findall('.//a:p', NS)), 1)

    def test_larger_later_line_does_not_move_first_visual_line(self) -> None:
        slide = self._export(
            '<text x="100" y="200" font-size="40" font-family="Microsoft YaHei">'
            '<tspan x="100" dy="0">第一行</tspan>'
            '<tspan x="100" dy="48" font-size="64">第二行</tspan></text>',
            text_flow='preserve',
        )
        shape = self._single_shape(slide)
        self._assert_top(shape, 161.3333333333)
        self.assertEqual(
            [run.get('sz') for run in shape.findall('.//a:rPr', NS)],
            ['3000', '4800'],
        )
        self.assertEqual(
            [spacing.get('val') for spacing in shape.findall('.//a:lnSpc/a:spcPts', NS)],
            ['3600', '3600'],
        )

    def test_relative_group_font_size_is_resolved_once_for_baseline(self) -> None:
        # Text-bearing group transforms reject scale; inherited em sizes are
        # the supported public converter path for this effective-size check.
        slide = self._export(
            '<g font-size="20">'
            '<text x="100" y="200" font-size="2em" font-family="Microsoft YaHei">'
            'Hgpq</text></g>'
        )
        shape = self._single_shape(slide)
        self._assert_top(shape, 161.3333333333)
        self.assertEqual(shape.find('.//a:rPr', NS).get('sz'), '3000')

    def test_consecutive_bullets_start_native_paragraphs_in_one_frame(self) -> None:
        for flow in ('preserve', 'reflow'):
            for marker in '·•●▪■◆◇◦‣':
                with self.subTest(flow=flow, marker=marker):
                    slide = self._export(
                        '<text x="100" y="200" font-size="40">'
                        f'<tspan x="100" dy="0">{marker} First</tspan>'
                        f'<tspan x="100" dy="48">{marker}Second</tspan></text>',
                        text_flow=flow,
                    )
                    paragraphs = self._single_shape(slide).findall('p:txBody/a:p', NS)
                    self.assertEqual(len(paragraphs), 2)
                    expected = '•' if marker == '·' else marker
                    for paragraph, text in zip(paragraphs, ('First', 'Second')):
                        bullets = paragraph.findall('a:pPr/a:buChar', NS)
                        self.assertEqual([node.get('char') for node in bullets], [expected])
                        self.assertEqual(paragraph.findtext('a:r/a:t', namespaces=NS), text)

    def test_other_list_markers_still_start_paragraphs_without_promotion(self) -> None:
        for marker in ('・', '- ', '– ', '— ', '* ', '2. ', '2) ', '2、 ', '(2)', '（2）'):
            with self.subTest(marker=marker):
                slide = self._export(
                    '<text x="100" y="200" font-size="40">First'
                    f'<tspan x="100" dy="48">{marker}Second</tspan></text>',
                    text_flow='reflow',
                )
                paragraphs = self._single_shape(slide).findall('p:txBody/a:p', NS)
                self.assertEqual(len(paragraphs), 2)
                self.assertIsNone(paragraphs[1].find('a:pPr/a:buChar', NS))
                text = paragraphs[1].findtext('a:r/a:t', namespaces=NS)
                self.assertEqual(text, marker + 'Second')

    def test_extracted_bullet_size_does_not_move_the_text_baseline(self) -> None:
        for marker_size in (40, 80):
            with self.subTest(marker_size=marker_size):
                slide = self._export(
                    '<text x="100" y="200" font-size="40" font-family="Calibri">'
                    '<tspan x="100" dy="0">'
                    f'<tspan font-size="{marker_size}">• </tspan>First</tspan>'
                    '<tspan x="100" dy="48">Second</tspan></text>',
                    text_flow='preserve',
                )
                shape = self._single_shape(slide)
                self._assert_top(shape, 162.6666666667)
                paragraph = shape.find('.//a:pPr', NS)
                self.assertIsNotNone(paragraph.find('a:buSzTx', NS))
                self.assertIsNotNone(paragraph.find('a:buFontTx', NS))
                self.assertEqual(paragraph.find('a:buChar', NS).get('char'), '•')
                self.assertEqual(
                    [run.get('sz') for run in shape.findall('.//a:r/a:rPr', NS)],
                    ['3000', '3000'],
                )
                self.assertEqual(shape.find('.//a:br/a:rPr', NS).get('sz'), '3000')
                self.assertEqual(
                    [text.text for text in shape.findall('.//a:t', NS)],
                    ['First', 'Second'],
                )

    def test_missing_bold_italic_metrics_fall_back_to_the_bold_face(self) -> None:
        # Yu Gothic bundles regular and bold, but no italic metrics; synthetic
        # italic must preserve the selected weight's baseline rather than reset it.
        offsets = {}
        for weight, style in (('400', 'normal'), ('bold', 'normal'), ('bold', 'italic')):
            slide = self._export(
                '<text x="100" y="200" font-size="140" font-family="Yu Gothic" '
                f'font-weight="{weight}" font-style="{style}">Hgpq</text>'
            )
            shape = self._single_shape(slide)
            offsets[weight, style] = shape.find('p:spPr/a:xfrm/a:off', NS).get('y')
            run = shape.find('.//a:rPr', NS)
            self.assertEqual(run.get('b'), '1' if weight == 'bold' else None)
            self.assertEqual(run.get('i'), '1' if style == 'italic' else None)
        self.assertNotEqual(offsets['400', 'normal'], offsets['bold', 'normal'])
        self.assertEqual(offsets['bold', 'normal'], offsets['bold', 'italic'])

    def test_mixed_size_frame_contains_the_larger_fonts_line_height(self) -> None:
        slide = self._export(
            '<text x="100" y="200" font-size="20" font-family="Microsoft YaHei">'
            '<tspan font-size="20">Hg</tspan><tspan font-size="64">pq</tspan></text>'
        )
        shape = self._single_shape(slide)
        self._assert_top(shape, 138.6666666667)
        height_px = int(shape.find('p:spPr/a:xfrm/a:ext', NS).get('cy')) / EMU_PER_PX
        # A 64 px run needs its 76.8 px natural line, even when its parent is 20 px.
        self.assertGreaterEqual(height_px, 76.8)
        self.assertEqual(
            [run.get('sz') for run in shape.findall('.//a:rPr', NS)],
            ['1500', '4800'],
        )

    def test_super_and_subscript_keep_existing_shifted_run_positioning(self) -> None:
        for shift, drawingml_shift in (('super', '30000'), ('sub', '-25000')):
            with self.subTest(shift=shift):
                slide = self._export(
                    '<text x="100" y="200" font-size="40" font-family="Microsoft YaHei">'
                    f'Hg<tspan baseline-shift="{shift}">2</tspan>pq</text>'
                )
                shape = self._single_shape(slide)
                self._assert_top(shape, 166)
                self.assertEqual(
                    [run.get('baseline') for run in shape.findall('.//a:rPr', NS)
                     if run.get('baseline') is not None],
                    [drawingml_shift],
                )

    def test_exact_imported_frame_preserves_frame_and_inset_reconstruction(self) -> None:
        slide = self._export(
            '<text x="100" y="200" font-size="40" font-family="Microsoft YaHei" '
            'data-pptx-frame="80 100 500 200">Hgpq</text>'
        )
        shape = self._single_shape(slide)
        self._assert_top(shape, 100)
        self.assertEqual(
            shape.find('p:spPr/a:xfrm/a:ext', NS).attrib,
            {'cx': '4762500', 'cy': '1905000'},
        )
        self.assertEqual(shape.find('p:txBody/a:bodyPr', NS).get('tIns'), '628650')

    def test_second_line_fraction_does_not_raise_or_enlarge_first_line(self) -> None:
        start = '<text x="100" y="100" font-size="24">'
        fraction = r'<tspan data-pptx-inline-formula="\frac{1}{2}">½</tspan>'
        body = f'{start}alpha<tspan x="100" dy="30">{fraction}</tspan></text>'
        single = self._export(f'{start}{fraction}</text>').find('.//mc:Choice/p:sp', NS)
        expected_height = int(single.find('.//a:ext', NS).get('cy')) + 30 * EMU_PER_PX
        for flow in ('preserve', 'reflow'):
            with self.subTest(flow=flow):
                shape = self._export(body, text_flow=flow).find('.//mc:Choice/p:sp', NS)
                self.assertEqual(len(shape.findall('.//m:oMath/m:f', NS)), 1)
                self.assertEqual(len(shape.findall('.//a:br', NS)), int(flow == 'preserve'))
                self._assert_top(shape, 100 - 24 * 0.85)
                self.assertAlmostEqual(int(shape.find('.//a:ext', NS).get('cy')), expected_height, delta=1)

    def test_inline_formula_retains_native_math_positioning(self) -> None:
        slide = self._export(
            '<text x="100" y="200" font-size="40" font-family="Microsoft YaHei">'
            'Hg<tspan data-pptx-inline-formula="x">x</tspan>pq</text>'
        )
        shapes = slide.findall('.//mc:Choice/p:sp', NS)
        self.assertEqual(len(shapes), 1)
        shape = shapes[0]
        self._assert_top(shape, 166)
        self.assertIsNotNone(shape.find('.//m:oMath', NS))
