#!/usr/bin/env python3
"""Regression tests for factual image treatments and checked-slide relationships."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_quality.cli import main as check_main  # noqa: E402


PNG = (
    'data:image/png;base64,'
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC'
)
CIRCLE = '<clipPath id="round"><circle cx="50" cy="50" r="50"/></clipPath>'
RECT = '<rect width="100" height="100" fill="#112233"/>'


def _image(attributes: str = '') -> str:
    return f'<image href="{PNG}" x="0" y="0" width="100" height="100" {attributes}/>'


def _crop(outer: str = '', inner: str = '') -> str:
    return (
        '<svg x="20" y="30" width="200" height="200" viewBox="0.25 0.25 0.5 0.5" '
        f'preserveAspectRatio="none" overflow="hidden" {outer}>'
        f'<image href="{PNG}" x="0" y="0" width="1" height="1" preserveAspectRatio="none" {inner}/>'
        '</svg>'
    )


class CarrierReceiptTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / 'svg_output'
        self.output.mkdir()
        self.checker = SVGQualityChecker()

    def _page(self, name: str, body: str = RECT, *, studies: str = '') -> Path:
        page = self.output / name
        provenance = f' data-pptx-studies="{studies}"' if studies else ''
        page.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            f'lang="en-US" data-pptx-page-role="content"{provenance}>'
            f'<g id="module" data-pptx-bounds="0 0 400 400">{body}</g></svg>',
            encoding='utf-8',
        )
        return page

    def _spec(self, values: list[str]) -> None:
        blocks = ''.join(
            f'#### Slide {i:02d} - Page {i}\n- **Audience move**: a → b\n- **Relationships**: {value}\n'
            for i, value in enumerate(values, 1)
        )
        (self.root / 'design_spec.md').write_text(
            f'## IX. Content Outline\n### Part A\n{blocks}## X. Notes\n- **Relationships**: order\n',
            encoding='utf-8',
        )

    def _console(self) -> str:
        log = io.StringIO()
        with redirect_stdout(log):
            self.checker._print_carrier_receipt_summary()
        return log.getvalue()

    def test_study_declarations_are_ordered_informational_and_invisible_to_export(self) -> None:
        from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes

        page = self._page('01.svg')
        original = convert_svg_to_slide_shapes(page, resource_root=self.root)[0]
        declarations = [
            (' studio:145, C077, ,studio:145,', ['studio:145', 'C077']),
            ('C077,B012,custom:7', ['C077', 'B012', 'custom:7']),
            (' , ', []),
            ('', []),
        ]
        for index, (declaration, expected) in enumerate(declarations, 1):
            path = self._page(f'{index:02d}.svg', studies=declaration)
            result = self.checker.check_file(str(path))
            self.assertEqual(result['errors'], [])
            self.assertEqual(result['warnings'], [])
            self.assertEqual(result['info']['carrier_receipt']['studies'], expected)
        self.assertEqual(convert_svg_to_slide_shapes(page, resource_root=self.root)[0], original)
        receipt = self.checker._carrier_receipt_summary()
        self.assertEqual(receipt['scope'], 'informational-not-a-quota')
        self.assertEqual(receipt['pages_with']['studies'], 2)
        self.assertEqual(receipt['studies'], {'pages': 2, 'handles': ['studio:145', 'C077', 'B012', 'custom:7']})
        self.assertIn('Studies: 2 pages (studio:145, C077, B012, custom:7)', self._console())

    def test_clips_count_visible_instances_and_distinct_pages(self) -> None:
        defs = (
            f'<defs>{CIRCLE}<clipPath id="unused"><circle r="20"/></clipPath>'
            f'<clipPath id="plain">{RECT}</clipPath>'
            '<clipPath id="unit" clipPathUnits="objectBoundingBox"><rect width="1" height="1"/></clipPath>'
            '<clipPath id="partial"><rect width="60" height="90"/></clipPath></defs>'
        )
        shaped = _image('clip-path="url(#round)" preserveAspectRatio="xMinYMax slice"')
        body = (
            defs + shaped * 2 + _image('clip-path="url(#plain)"') + _image('clip-path="url(#unit)"')
            + f'<g opacity="0">{shaped}</g><g display="none">{shaped}</g>'
        )
        self.checker.check_file(str(self._page('01.svg', body)))
        self.checker.check_file(str(self._page('02.svg', defs + _image('clip-path="url(#partial)"'))))
        self.checker.check_file(str(self._page('03.svg', defs + _image())))
        receipt = self.checker._carrier_receipt_summary()
        self.assertEqual(receipt['totals']['image_placements'], 6)
        self.assertEqual(receipt['totals']['shaped_clips'], 3)
        self.assertEqual(receipt['pages_with']['shaped_clips'], 2)
        self.assertEqual(receipt['pages_with']['images'], 3)
        self.assertEqual(receipt['image_fit_modes'], {'meet': 4, 'slice': 2, 'none': 0})

    def test_empty_unresolved_and_invalid_clips_do_not_count_or_mask_valid_sibling(self) -> None:
        defs = (
            f'<defs>{CIRCLE}<clipPath id="empty"/>'
            '<clipPath id="hidden"><circle r="30" visibility="hidden"/></clipPath>'
            '<clipPath id="invalid"><circle r="0"/></clipPath>'
            '<clipPath id="duplicate"><circle r="20"/></clipPath>'
            '<clipPath id="duplicate"><circle r="30"/></clipPath>'
            '<linearGradient id="paint"/></defs>'
        )
        refs = ('empty', 'hidden', 'invalid', 'duplicate', 'paint', 'missing', 'round')
        body = defs + ''.join(_image(f'clip-path="url(#{key})"') for key in refs)
        result = self.checker.check_file(str(self._page('01.svg', body)))
        self.assertFalse(result['passed'])
        self.assertEqual(result['info']['carrier_receipt']['images']['shaped_clips'], 1)

    def test_static_use_counts_rendered_images_instead_of_definitions(self) -> None:
        image = _image('clip-path="url(#round)"')
        body = (
            f'<defs>{CIRCLE}<g id="photo">{image}</g>{image}</defs>'
            '<use href="#photo"/><use href="#photo" x="100"/>'
        )
        result = self.checker.check_file(str(self._page('01.svg', body)))
        images = result['info']['carrier_receipt']['images']
        self.assertEqual((images['placements'], images['shaped_clips']), (2, 2))

    def test_nested_crop_is_one_placement_and_excluded_from_ordinary_fits(self) -> None:
        result = self.checker.check_file(str(self._page('01.svg', _crop())))
        self.assertTrue(result['passed'], result['errors'])
        images = result['info']['carrier_receipt']['images']
        self.assertEqual(images['placements'], 1)
        self.assertEqual(images['nested_crops'], 1)
        self.assertEqual(images['max_frame_share'], round(200 * 200 / (1280 * 720), 4))
        self.assertEqual(images['fit_modes'], {'meet': 0, 'slice': 0, 'none': 0})
        fits = ('xMinYMax meet', 'xMaxYMid slice', 'none', 'xMidYMid')
        body = _image() + ''.join(_image(f'preserveAspectRatio="{mode}"') for mode in fits)
        self.checker.check_file(str(self._page('02.svg', body)))
        receipt = self.checker._carrier_receipt_summary()
        self.assertEqual(receipt['totals']['image_placements'], 6)
        self.assertEqual(receipt['totals']['nested_crops'], 1)
        self.assertEqual(receipt['image_fit_modes'], {'meet': 3, 'slice': 1, 'none': 1})
        lines = [line for line in self._console().splitlines() if 'Image treatments:' in line]
        self.assertEqual(lines, [
            '  Image treatments: shaped clips 0 (pages 0) | nested crops 1 | fit meet=3, slice=1, none=1',
        ])

    def test_inner_and_outer_crop_clips_use_their_own_coordinate_spaces(self) -> None:
        defs = (
            '<defs><clipPath id="window"><rect x="0.25" y="0.25" width="0.5" height="0.5"/></clipPath>'
            '<clipPath id="inner"><circle cx="0.5" cy="0.5" r="0.25"/></clipPath>'
            '<clipPath id="outer"><circle cx="120" cy="130" r="100"/></clipPath></defs>'
        )
        marker = 'data-pptx-crop="1"'
        body = (
            defs + _crop(marker, 'clip-path="url(#window)"') + _crop(marker, 'clip-path="url(#inner)"')
            + _crop(f'{marker} clip-path="url(#outer)"') + f'<g visibility="hidden">{_crop()}</g>'
        )
        result = self.checker.check_file(str(self._page('01.svg', body)))
        images = result['info']['carrier_receipt']['images']
        self.assertEqual((images['placements'], images['nested_crops'], images['shaped_clips']), (3, 3, 2))
        self.assertEqual(sum(images['fit_modes'].values()), 0)

    def test_invalid_wrapper_and_fit_do_not_create_inferred_treatments(self) -> None:
        body = _crop().replace('viewBox="0.25 0.25 0.5 0.5"', '') + _image('preserveAspectRatio="bad"')
        result = self.checker.check_file(str(self._page('01.svg', body)))
        images = result['info']['carrier_receipt']['images']
        self.assertEqual(images['placements'], 2)
        self.assertEqual(images['nested_crops'], 0)
        self.assertEqual(sum(images['fit_modes'].values()), 0)
        self.assertNotIn('Failed to read file', str(result['errors']))

    def test_receipt_preserves_pass_fail_errors_and_warnings(self) -> None:
        valid = f'<defs>{CIRCLE}</defs>' + _image('clip-path="url(#round)"') + _crop()
        invalid = _image('preserveAspectRatio="bad" clip-path="url(#missing)"')
        control = SVGQualityChecker()
        for index, body in enumerate((valid, _image('preserveAspectRatio="xMidYMid"'), invalid), 1):
            page = str(self._page(f'{index:02d}.svg', body))
            with patch.object(control, '_record_carrier_receipt'):
                baseline = control.check_file(page)
            result = self.checker.check_file(page)
            self.assertEqual(result['passed'], body != invalid, result['errors'])
            for key in ('passed', 'errors', 'warnings'):
                self.assertEqual(result[key], baseline[key])
        self.assertIn('Image treatments:', self._console())
        self.assertEqual(self.checker.summary, control.summary)
        self.assertEqual(self.checker.issue_types, control.issue_types)
        self.assertEqual(self.checker.summary, {'total': 3, 'passed': 1, 'warnings': 1, 'errors': 1})

    def test_early_cli_maps_only_checked_numbers_in_a_larger_outline(self) -> None:
        self._spec(['none', 'link', 'order', 'contrast', 'parent', 'overlap', 'order', 'none', 'link', 'order'])
        (self.root / 'spec_lock.md').write_text(
            '<!-- ppt-master-schema: spec-lock/v1 -->\n# Execution Lock\n'
            '\n## canvas\n- viewBox: 0 0 1280 720\n'
            '\n## communication\n- audience: team\n- objective: read\n- core_message: facts\n'
            '\n## pptx_structure\n- mode: flat\n'
            '\n## typography\n- title: 36\n- body: 20\n- font_family: Arial\n'
            '\n## colors\n- accent: #112233\n',
            encoding='utf-8',
        )
        for number in (1, 2, 4, 6, 8):
            self._page(f'{number:02d}_page.svg')
        log = io.StringIO()
        report = self.root / 'early.json'
        argv = ['svg_quality_checker.py', str(self.root), '--stage', 'early', '--json-output', str(report)]
        with patch.object(sys, 'argv', argv), redirect_stdout(log), self.assertRaises(SystemExit) as result:
            check_main()
        self.assertEqual(result.exception.code, 0, log.getvalue())
        receipt = json.loads(report.read_text(encoding='utf-8'))['carrier_receipt']
        self.assertEqual(receipt['pages'], 5)
        self.assertEqual(receipt['relationship_pages'], 3)
        self.assertEqual(receipt['relationship_none_pages'], 2)
        self.assertIn('Relationship pages: 3', log.getvalue())
        self.assertIn('\n  Pages carrying a preset or connector: 0\n', log.getvalue())
        self.assertNotIn('Image treatments:', log.getvalue())

    def test_named_atoms_and_chinese_phrases_are_counted_once_per_slide(self) -> None:
        values = [
            'order', 'link', 'parent', 'membership', 'contrast', 'overlap',
            '步骤按时间顺序排列', '两组数据一一对应', '组织与部门是父子层级',
            '各项目属于同一组', '新旧方案形成对照', '两者存在交集',
            'contrast + overlap\n- **Relationships (binding)**：link',
        ]
        self._spec(values)
        for i in range(1, len(values) + 1):
            self.checker.check_file(str(self._page(f'{i:02d}_page.svg')))
        receipt = self.checker._carrier_receipt_summary()
        self.assertEqual(receipt['relationship_pages'], len(values))
        self.assertEqual(receipt['relationship_none_pages'], 0)
        self.assertEqual(receipt['relationship_unparsed_pages'], 0)

    def test_quick_without_spec_has_no_relationship_counts(self) -> None:
        self.checker = SVGQualityChecker(quick_generate=True)
        self.checker.check_file(str(self._page('01.svg')))
        receipt = self.checker._carrier_receipt_summary()
        self.assertEqual(receipt['studies'], {'pages': 0, 'handles': []})
        self.assertEqual(receipt['pages_with']['studies'], 0)
        self.assertIn('Studies: 0 pages', self._console())
        self.assertIsNone(receipt['relationship_pages'])
        self.assertIsNone(receipt['relationship_none_pages'])
        self.assertIsNone(receipt['relationship_unparsed_pages'])
        self.assertNotIn('Relationship pages:', self._console())

    def test_explicit_none_is_distinct_from_unparsed_lines(self) -> None:
        self._spec(['none', '`none`（无先后关系）', '无', '待确认', 'border hyperlink', ''])
        for i in range(1, 7):
            self.checker.check_file(str(self._page(f'{i:02d}.svg')))
        receipt = self.checker._carrier_receipt_summary()
        self.assertEqual(receipt['relationship_pages'], 0)
        self.assertEqual(receipt['relationship_none_pages'], 3)
        self.assertEqual(receipt['relationship_unparsed_pages'], 3)
        self.assertIn('none=3, unparsed=3', self._console())

    def test_negations_do_not_assert_relationships_and_plain_fields_are_read(self) -> None:
        self._spec([
            '无先后顺序', '两组没有交集', 'A 与 B 不重叠', 'no link', '图像对比度',
            '无先后关系，但存在交集', '待定\n- Relationships: contrast',
        ])
        for i in range(1, 8):
            self.checker.check_file(str(self._page(f'{i:02d}.svg')))
        receipt = self.checker._carrier_receipt_summary()
        self.assertEqual(receipt['relationship_pages'], 2)
        self.assertEqual(receipt['relationship_unparsed_pages'], 5)

    def test_duplicate_slide_heading_is_ambiguous(self) -> None:
        self._spec(['link\n#### Slide 01 - Again\n- **Relationships**: overlap'])
        self.checker.check_file(str(self._page('01.svg')))
        self.assertIsNone(self.checker._carrier_receipt_summary()['relationship_pages'])

    def test_unrelated_fields_and_other_sections_cannot_supply_a_missing_relationship(self) -> None:
        (self.root / 'design_spec.md').write_text(
            '## IX. Content Outline\n#### Slide 07 - Last\n- **Audience move**: order\n'
            '## X. Notes\n#### Slide 07 - Example\n- **Relationships**: contrast\n',
            encoding='utf-8',
        )
        self.checker.check_file(str(self._page('07_only.svg')))
        receipt = self.checker._carrier_receipt_summary()
        self.assertEqual(receipt['relationship_pages'], 0)
        self.assertEqual(receipt['relationship_unparsed_pages'], 1)

    def test_ambiguous_or_unmapped_pages_never_fall_back_to_whole_spec(self) -> None:
        self._spec(['link', 'parent'])
        for names in (('cover.svg',), ('03.svg',), ('01.svg', '01_other.svg')):
            with self.subTest(names=names):
                self.checker = SVGQualityChecker()
                for name in names:
                    self.checker.check_file(str(self._page(name)))
                self.assertIsNone(self.checker._carrier_receipt_summary()['relationship_pages'])
                self.assertNotIn('Relationship pages:', self._console())

    def test_expressive_presets_exclude_basic_primitives_and_connectors(self) -> None:
        from pptx_shapes import CONNECTOR_PRESET_TYPES
        from pptx_to_svg.preset_authoring import render_preset_shape_fragment

        basic = CONNECTOR_PRESET_TYPES | {'rect', 'roundRect', 'ellipse'}
        shapes = [
            render_preset_shape_fragment(
                name, (20, 25 * i, 160, 20), element_id=name,
                object_kind='connector' if name in CONNECTOR_PRESET_TYPES else 'shape',
                style={'fill': 'none', 'stroke': '#334155', 'stroke-width': '2'},
            )
            for i, name in enumerate(sorted(basic))
        ]
        expr = render_preset_shape_fragment(
            'chevron', (20, 40, 180, 60), element_id='stage', style={'fill': '#2A5C45', 'stroke': 'none'},
        )
        self.checker.check_file(str(self._page('01_basic.svg', ''.join(shapes))))
        self.checker.check_file(str(self._page('02_expr.svg', expr)))
        receipt = self.checker._carrier_receipt_summary()
        self.assertEqual(receipt['preset_names'], dict.fromkeys(basic | {'chevron'}, 1))
        self.assertEqual(receipt['totals']['preset_shapes'], len(basic) + 1)
        self.assertEqual(receipt['totals']['expressive_preset_shapes'], 1)
        self.assertEqual(receipt['pages_with']['presets'], 2)
        self.assertEqual(receipt['pages_with']['expressive_presets'], 1)
        self.assertEqual(receipt['expressive_preset_names'], {'chevron': 1})
        self.assertIn('expressive=1', self._console())

    def test_preset_image_clip_counts_separately_from_expressive_shapes(self) -> None:
        from pptx_to_svg.preset_shorthand import expand_preset_shorthands_in_file
        from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes

        clip = ('<defs><clipPath id="photo-cut" data-pptx-preset="snip1Rect" '
                'data-pptx-frame="640 100 520 420"/></defs>')
        photo = (f'<image href="{PNG}" x="640" y="100" width="520" height="420" '
                 'preserveAspectRatio="xMidYMid slice" clip-path="url(#photo-cut)"/>')
        page = self._page('01_photo.svg', clip + photo)
        self.assertEqual(expand_preset_shorthands_in_file(page).clips, 1)
        self.assertEqual(self.checker.check_file(str(page))['errors'], [])
        totals = self.checker._carrier_receipt_summary()['totals']
        self.assertEqual((totals['expressive_preset_shapes'], totals['shaped_clips']), (0, 1))
        native = convert_svg_to_slide_shapes(page, resource_root=self.root)[0]
        self.assertIn('<p:pic>', native)
        self.assertIn('<a:custGeom>', native)
