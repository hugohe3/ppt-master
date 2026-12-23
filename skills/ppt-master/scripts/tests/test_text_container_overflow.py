#!/usr/bin/env python3
"""PPT Master - Inferred text container regressions

Exercise the public SVG checker on self-contained slides with local backplates.

Usage:
    python3 -m unittest tests.test_text_container_overflow

Examples:
    python3 -m unittest tests.test_text_container_overflow.TextContainerTests

Dependencies:
    Standard library and the local SVG checker.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_quality_checker import SVGQualityChecker  # noqa: E402

_RECT = '<rect x="100" y="100" width="200" height="40" fill="#EAF2F1"/>'
_TEXT = '<text x="120" y="125" font-size="20">First<tspan x="120" dy="30">Last</tspan></text>'


class TextContainerTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.page = Path(temporary.name) / 'svg_output' / '03.svg'
        self.page.parent.mkdir()

    def _check(self, body: str, *, group: str = 'card', attributes: str = '') -> list[dict]:
        self.page.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            'lang="en-US" font-family="Arial" data-pptx-page-role="content">'
            f'<g id="{group}" {attributes}>{body}</g></svg>',
            encoding='utf-8',
        )
        self.checker = SVGQualityChecker()
        self.result = self.checker.check_file(str(self.page))
        # Some exclusion fixtures deliberately lack a native fallback payload.
        self.assertFalse(any('Failed to read file' in error for error in self.result['errors']))
        return [d for d in self.result['diagnostics'] if d['rule'] == 'text_container_overflow']

    def test_wrapped_copy_exceeds_its_rect_inside_expanded_group_bounds(self) -> None:
        cases = (
            (
                'p03-insight', '785.4 165.4 431.2 423.64',
                '<rect x="786" y="516" width="430" height="68" fill="#EAF2F1"/>'
                '<text x="802" y="560.92" font-size="15.2">全球数据中心用电 +17%；以 AI 为主的数据中心'
                '<tspan x="802" dy="22.8">+50%。</tspan></text>',
                [786, 516, 430, 68], 15.2, 36, 41.04, 5.04, 583.72,
            ),
            (
                'thesis-outcome-bar', '526 600.4 690 49.15',
                '<rect x="526" y="600.4" width="690" height="38" rx="5" fill="#E3EFF4"/>'
                '<text x="568" y="622.725" font-size="14.5" font-weight="bold">核心定价逻辑'
                '<tspan x="568" dy="21.75">力”</tspan></text>',
                [526, 600.4, 690, 38], 14.5, 28, 39.15, 11.15, 644.475,
            ),
        )
        for group, bounds, body, host, size, available, required, bottom, baseline in cases:
            with self.subTest(group=group):
                finding, = self._check(body, group=group, attributes=f'data-pptx-bounds="{bounds}"')
                self.assertEqual(self.result['errors'], [])
                self.assertEqual(finding['severity'], 'warning')
                self.assertEqual(finding['repair_kind'], 'layout_decision')
                self.assertEqual(finding['group_id'], group)
                self.assertIn('reflow', finding['fix_hint'])
                self.assertNotIn('data-pptx-bounds', finding['fix_hint'])
                metrics = finding['metrics']
                self.assertEqual(metrics['host_bounds'], host)
                self.assertEqual(metrics['host_kind'], 'rect')
                self.assertEqual(metrics['host_source'], 'inferred')
                self.assertEqual(metrics['font_size'], size)
                self.assertEqual(metrics['line_count'], 2)
                self.assertAlmostEqual(metrics['available_height'], available)
                self.assertAlmostEqual(metrics['required_height'], required)
                self.assertAlmostEqual(metrics['last_baseline'], baseline)
                self.assertAlmostEqual(metrics['overflow_bottom_px'], bottom)
                self.assertEqual(metrics['overflow_right_px'], 0)

    def test_circular_badge_requires_an_adjacent_centered_straddling_label(self) -> None:
        plate = '<circle cx="570" cy="342" r="18" fill="#B44732"/>'
        label = '<text x="570" y="366.375" font-size="17" text-anchor="middle" fill="#FFFDF7">01</text>'
        hit, = self._check('<circle cx="570" cy="342" r="21" fill="#FFFDF7"/>' + plate + label)
        self.assertEqual(hit['metrics']['host_kind'], 'circle')
        self.assertEqual(hit['metrics']['host_bounds'], [552, 324, 36, 36])
        self.assertIn('text_box', hit['fix_hint'])
        for y in ('348.375', '390'):
            self.assertEqual(self._check(plate + label.replace('366.375', y)), [])
        self.assertEqual(self._check(plate + label.replace('middle', 'start')), [])
        self.assertEqual(self._check(plate.replace('#B44732', 'none') + label), [])
        self.assertEqual(self._check(label + plate), [])

    def test_borderline_and_exact_threshold_do_not_warn(self) -> None:
        # The measured 0.75 px PDF spill corresponds to 1.66 px in the SVG.
        self.assertEqual(self._check(
            '<rect x="848" y="176" width="360" height="418" fill="#FFFFFF"/>'
            '<rect x="868" y="512" width="320" height="62" fill="#DCEBE7"/>'
            '<text x="884" y="553.22" font-size="13.2">年度电量约束与峰值接入容量是两套指标，'
            '<tspan x="884" dy="17.82">需分开建模。</tspan></text>'
        ), [])
        for height, expected in (('61.25', 0), ('57', 0), ('56.9', 1)):
            with self.subTest(height=height):
                rect = _RECT.replace('height="40"', f'height="{height}"')
                self.assertEqual(len(self._check(rect + _TEXT)), expected)

    def test_transformed_nested_hosts_use_the_innermost_and_positioned_lines(self) -> None:
        finding, = self._check(
            '<rect x="90" y="90" width="250" height="100" fill="white"/>'
            + _RECT + '<text id="body" x="0" y="0" font-size="20" text-anchor="middle">'
            '<tspan x="200" y="125">First</tspan><tspan x="200" dy="30">Last</tspan></text>',
            attributes='transform="translate(10,20) scale(2)"',
        )
        self.assertEqual(finding['element_id'], 'body')
        self.assertEqual(finding['metrics']['host_bounds'], [210, 220, 400, 80])
        self.assertEqual(finding['metrics']['overflow_bottom_px'], 44)
        self.assertEqual(finding['metrics']['last_baseline'], 330)

    def test_horizontal_checks_cover_all_lines_and_use_raw_width(self) -> None:
        for anchor, x, side in (('start', 120, 'right'), ('end', 280, 'left'), ('middle', 200, 'left')):
            with self.subTest(anchor=anchor):
                text = (
                    f'<text x="{x}" y="125" text-anchor="{anchor}" font-size="20">One'
                    f'<tspan x="{x}" dy="30">{"界" * 12}</tspan></text>'
                )
                finding, = self._check(_RECT.replace('height="40"', 'height="80"') + text)
                self.assertGreater(finding['metrics'][f'overflow_{side}_px'], 5)
                self.assertEqual(finding['metrics']['available_width'], 200 if anchor == 'middle' else 180)
                self.assertEqual(finding['metrics']['overflow_bottom_px'], 0)
        # Nine full-width glyphs fill exactly the visible 180 px. Export padding is irrelevant.
        self.assertEqual(self._check(_RECT + f'<text x="120" y="125" font-size="20">{"界" * 9}</text>'), [])

    def test_later_positioned_line_can_exceed_the_top(self) -> None:
        finding, = self._check(_RECT + (
            '<text font-size="20"><tspan x="120" y="132">First</tspan>'
            '<tspan x="120" y="105">Above</tspan></text>'
        ))
        self.assertEqual(finding['metrics']['overflow_top_px'], 12)
        self.assertEqual(finding['metrics']['required_height'], 51)
        self.assertEqual(finding['metrics']['available_height'], 39)
        self.assertIn('move the text down', finding['fix_hint'])

    def test_inherited_paint_and_gradient_visibility(self) -> None:
        rect = _RECT.replace(' fill="#EAF2F1"', '')
        text = _TEXT.replace('<text ', '<text fill="#000000" ')
        for opacity, count in (('0', 0), ('0.5', 1)):
            with self.subTest(opacity=opacity):
                defs = (
                    '<defs><linearGradient id="shade"><stop offset="0" stop-opacity="0"/>'
                    f'<stop offset="1" stop-color="#112233" stop-opacity="{opacity}"/></linearGradient></defs>'
                )
                findings = self._check(defs + rect + text, attributes='fill="url(#shade)"')
                self.assertEqual(len(findings), count)

    def test_centered_badge_text_uses_center_not_backplate_edge(self) -> None:
        def label(x, y=125):
            return f'<text x="{x}" y="{y}" font-size="20" text-anchor="middle">Sat 1</text>'

        issue, = self._check(_RECT + label(100))
        self.assertGreater(issue["metrics"]["overflow_left_px"], 15)
        self.assertEqual(self._check(_RECT + label(200)), [])
        self.assertEqual(self._check(_RECT + label(100, 115)), [])
        self.assertEqual(self._check(_RECT + _RECT.replace('x="100"', 'x="300"') + label(300)), [])
        self.assertEqual(self._check(_RECT.replace('height="40"', 'height="160"') + label(100, 186)), [])

    def test_disc_anchored_on_a_ribbon_owns_the_number_in_front(self) -> None:
        disc = '<circle cx="100" cy="120" r="20" fill="#FFFFFF"/>'
        number = '<text x="100" y="126" font-size="20" text-anchor="middle">02</text>'
        self.assertEqual(self._check(_RECT + disc + number), [])
        for other in (disc.replace('cx="100"', 'cx="150"'), disc.replace('cy="120"', 'cy="200"'),
                      disc.replace('fill="#FFFFFF"', 'fill="none"')):
            with self.subTest(other=other):
                issue, = self._check(_RECT + other + number)
                self.assertGreater(issue["metrics"]["overflow_left_px"], 5)

    def test_unrelated_or_ambiguous_rectangles_are_not_hosts(self) -> None:
        for name, body in {
            'canvas': '<rect width="1280" height="720"/>' + _TEXT.replace('dy="30"', 'dy="620"'),
            'full-height': '<rect width="200" height="650"/>' + _TEXT.replace('dy="30"', 'dy="560"'),
            'wide': '<rect y="100" width="1180" height="40"/>' + _TEXT,
            'header': '<rect y="100" width="960" height="40"/>' + _TEXT,
            'accent': '<rect x="117" y="100" width="6" height="40"/>' + _TEXT,
            'hairline': '<rect x="100" y="124" width="200" height="1"/>' + _TEXT,
            'later': _TEXT + _RECT,
            'another-group': f'<g>{_RECT}</g>' + _TEXT,
            'overlap': _RECT + _RECT.replace('x="100"', 'x="110"') + _TEXT,
            'outside-anchor': _RECT + _TEXT.replace('x="120"', 'x="96"'),
            'outside-baseline': _RECT + _TEXT.replace('y="125"', 'y="145"'),
        }.items():
            with self.subTest(name=name):
                self.assertEqual(self._check(body), [])

    def test_invisible_and_structural_elements_are_exempt(self) -> None:
        for paint in (
            'fill="none" stroke="red"', 'fill="transparent"', 'fill="#12345600"',
            'fill="rgba(0,0,0,0)"', 'fill-opacity="0%"', 'style="fill-opacity:0"',
            'data-pptx-role="background"', 'data-pptx-role="decoration"',
        ):
            with self.subTest(paint=paint):
                self.assertEqual(self._check(_RECT.replace('fill="#EAF2F1"', paint) + _TEXT), [])
        for attribute in (
            'opacity="0"', 'display="none"', 'visibility="hidden"', 'transform="rotate(15)"',
            'transform="rotate(180)"', 'clip-path="url(#cut)"', 'mask="url(#mask)"',
        ):
            for tag in ('rect', 'text', 'g'):
                with self.subTest(attribute=attribute, tag=tag):
                    body = (_RECT + _TEXT).replace(f'<{tag} ', f'<{tag} {attribute} ')
                    self.assertEqual(self._check(body, attributes=attribute if tag == 'g' else ''), [])
        for attribute in (
            'data-pptx-replace-with="chart"', 'data-pptx-replace-with="table"',
            'data-pptx-native="chart"', 'data-pptx-placeholder="body"',
            'data-pptx-morph-staging="true"', 'data-pptx-role="decoration"',
        ):
            with self.subTest(attribute=attribute):
                self.assertEqual(self._check(f'<g>{_RECT}{_TEXT}</g>', attributes=attribute), [])

    def test_image_rendering_metadata_is_never_palette_paint(self) -> None:
        lock = self.page.parent.parent / 'spec_lock.md'
        metadata = (
            '## colors\n- image_rendering: custom\n- image_rendering_behavior: red\n'
            '- image_rendering_references: #ffcc00\n'
        )
        lock.write_text(metadata, encoding='utf-8')
        self._check(_RECT)
        self.assertFalse(self.checker._lock_seen)
        self.assertNotIn('contextual_values', self.result['info'])
        lock.write_text(metadata + '- primary: #112233\n', encoding='utf-8')
        self._check(_RECT.replace('#EAF2F1', '#FFCC00'))
        self.assertTrue(self.checker._lock_seen)
        self.assertEqual(self.result['info']['contextual_values']['colors'], ['#FFCC00'])
