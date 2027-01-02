#!/usr/bin/env python3
"""Focused tests for the authoring-time text measurement CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_to_pptx.drawingml.elements import (  # noqa: E402
    estimate_single_line_text_frame_width,
)
from svg_to_pptx.drawingml.utils import estimate_text_cluster_widths  # noqa: E402
from text_measure import (  # noqa: E402
    _CLOSING_PUNCTUATION,
    _OPENING_PUNCTUATION,
    _render_wrapped_svg,
    measure_text,
    text_box,
    wrap_text,
    wrap_text_with_joins,
)
from svg_quality.checker import SVGQualityChecker  # noqa: E402


SCRIPT = SCRIPTS_DIR / 'text_measure.py'
SAMPLE = 'Current macro-free package; the main editable format in modern PowerPoint'
CJK_PARAGRAPHS = (
    '通体蓝瓦圆顶对应天穹，不靠体量压人，而用“圆”与“空”消解人与天地的隔阂；'
    '蓝瓦贴合青天之色，模糊人间与天宇的边界。',
    '三层汉白玉圆台层层递进，暗藏天时历法；古人在此祭天，以高台承接天地阳气，'
    '把四时流转、阴阳交替的规律固化为仪式。',
)


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


class CalibrateRoleWeightTests(unittest.TestCase):
    def test_preview_diagnostics_separate_font_coverage_from_bundled_widths(self) -> None:
        from text_measure import _font_diagnostics, _format_font_diagnostic

        roles = {
            'title': {'family': 'Georgia, Microsoft YaHei Light'},
            'subtitle': {'family': 'Missing Family'},
        }
        with patch('text_measure.subprocess.run') as run:
            run.side_effect = [
                subprocess.CompletedProcess([], 0, 'Georgia\n20-7e'),
                subprocess.CompletedProcess([], 0, 'Microsoft YaHei,Microsoft YaHei Light\n4e00-9fff'),
                subprocess.CompletedProcess([], 0, 'Verdana\n20-7e 2192'),
                subprocess.CompletedProcess([], 0, 'Microsoft YaHei\n4e00-9fff'),
            ]
            title, east_asian, subtitle, _ = _font_diagnostics(roles, ['A→中'])
        self.assertEqual(title['advance_source'], 'bundled')
        self.assertEqual(title['missing_glyphs'], ['→'])
        self.assertEqual(len(title['digit_widths_em']), 9)
        message = _format_font_diagnostic(title)
        for phrase in ('old-style', '0.430–0.614em', 'U+2192'):
            self.assertIn(phrase, message)
        self.assertFalse(east_asian['substituted'])
        self.assertEqual(east_asian['missing_glyphs'], [])
        self.assertEqual(subtitle['advance_source'], 'heuristic')
        self.assertTrue(subtitle['substituted'])
        self.assertEqual(subtitle['preview'], 'Verdana')
        self.assertEqual(subtitle['missing_glyphs'], [])

    def test_calibration_without_fontconfig_keeps_tabular_digit_metrics(self) -> None:
        from text_measure import _font_diagnostics

        roles = {name: {'family': name} for name in ('Cambria', 'Arial', 'Consolas')}
        with patch('text_measure.subprocess.run', side_effect=FileNotFoundError):
            diagnostics = _font_diagnostics(roles, ['A→'])
        for info, width in zip(diagnostics, (0.5537, 0.5562, 0.55)):
            self.assertIsNone(info['preview'])
            self.assertIsNone(info['missing_glyphs'])
            self.assertEqual(info['digit_widths_em'], [width])
            self.assertFalse(info['old_style_numerals'])

    def test_calibration_cli_reports_target_and_digit_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = _run_cli('calibrate', tmp, '--role', 'title:Georgia:40', '--sample', '→')
            self.assertEqual(result.returncode, 0, result.stderr)
            for phrase in ('target=Georgia', 'preview=', 'advances=bundled', 'old-style'):
                self.assertIn(phrase, result.stdout)
            path = Path(tmp) / 'validation' / 'text_calibration.json'
            info, = json.loads(path.read_text(encoding='utf-8'))['font_diagnostics']
            self.assertEqual(info['target'], 'Georgia')

    def test_role_argument_distinguishes_size_from_optional_weight(self) -> None:
        from text_measure import _role_argument

        self.assertEqual(_role_argument('title:Arial:36'), ('title', 'Arial', 36.0, 'normal'))
        self.assertEqual(_role_argument('title:Arial:100'), ('title', 'Arial', 100.0, 'normal'))
        for weight in ('normal', 'bold', *(str(n) for n in range(100, 1000, 100))):
            with self.subTest(weight=weight):
                self.assertEqual(
                    _role_argument(f'title:Arial:36:{weight}'), ('title', 'Arial', 36.0, weight),
                )

    def test_numeric_weight_calibrates_the_requested_face_and_size(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = _run_cli(
                'calibrate', tmp, '--role', 'body:Calibri:24:700', '--role', 'title:Calibri:24:bold', '--json',
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        body = payload['roles']['body']
        self.assertEqual((body['family'], body['size'], body['weight']), ('Calibri', 24, '700'))
        self.assertEqual(body['latin_chars_per_100px'], payload['roles']['title']['latin_chars_per_100px'])
        self.assertTrue(any('body' in note and 'bold' in note for note in payload['notes']))

    def test_role_rejects_invalid_weight_before_writing_calibration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for weight in ('750', 'heavy', ''):
                with self.subTest(weight=weight):
                    result = _run_cli('calibrate', tmp, '--role', f'body:Calibri:24:{weight}')
                    self.assertEqual(result.returncode, 2)
                    self.assertIn('invalid WEIGHT', result.stderr)
                    self.assertIn('700', result.stderr)
            self.assertFalse((Path(tmp) / 'validation').exists())

    def test_bold_role_calibrates_wider(self) -> None:
        from text_measure import _calibration_payload

        with tempfile.TemporaryDirectory() as tmp:
            normal = _calibration_payload(
                [('title', 'Arial', 36.0)], project_path=Path(tmp),
                source='--role', include_outline=False,
            )['roles']['title']
            bold = _calibration_payload(
                [('title', 'Arial', 36.0)], project_path=Path(tmp),
                source='--role', include_outline=False, weights={'title': 'bold'},
            )['roles']['title']
        self.assertEqual(bold['weight'], 'bold')
        self.assertLess(bold['latin_chars_per_100px'], normal['latin_chars_per_100px'])


class WrapUnitTests(unittest.TestCase):
    def test_percent_sign_stays_with_its_number(self) -> None:
        from text_measure import wrap_text

        lines, _widths, _oversized = wrap_text(
            'xxxx yyyy 71% of the cohort', size=26, max_width=175, family='Arial',
        )
        self.assertEqual(lines, ['xxxx yyyy', '71% of the', 'cohort'])

    def test_wrap_joins_extend_the_existing_three_results(self) -> None:
        for space in ('', ' '):
            with self.subTest(space=space):
                text = f'系统集成方案页面主标题{space}Wi-Fi'
                options = dict(size=20, max_width=240, weight='bold', family='Arial, Microsoft YaHei')
                result = wrap_text_with_joins(text, **options)
                self.assertEqual(wrap_text(text, **options), result[:3])
                self.assertEqual(result[0], ['系统集成方案页面主标题', 'Wi-Fi'])
                self.assertEqual(result[3], [bool(space)])

    def test_explicit_nbsp_does_not_break_and_preserves_code_point(self) -> None:
        text = 'p.\u00a016'
        expected_width = measure_text(text, size=14)

        lines, widths, oversized = wrap_text(text, size=14, max_width=21)
        self.assertEqual(lines, [text])
        self.assertEqual(widths, [expected_width])
        self.assertEqual(oversized, [(text, expected_width)])

        narrow_cli = _run_cli(
            'wrap', text, '--max-width', '21', '--x', '0', '--dy', '14', '--size', '14',
        )
        self.assertEqual(narrow_cli.returncode, 0)
        self.assertEqual(narrow_cli.stdout, f'{text}\n')
        self.assertIn('Warning: token exceeds max width', narrow_cli.stderr)

        wide_cli = _run_cli(
            'wrap', text, '--max-width', '100', '--x', '0', '--dy', '14', '--size', '14',
            '--y', '20',
        )
        self.assertEqual(wide_cli.returncode, 0, wide_cli.stderr)
        self.assertEqual(wide_cli.stderr, '')
        self.assertEqual(wide_cli.stdout, f'<text x="0" y="20">{text}</text>\n')

        json_cli = subprocess.run(
            [
                sys.executable, str(SCRIPT), 'wrap', '--stdin', '--json',
                '--max-width', '100', '--x', '0', '--dy', '14', '--size', '14',
            ],
            input=f'A & {text}\n',
            capture_output=True,
            text=True,
            encoding='utf-8',
            check=False,
        )
        self.assertEqual(json_cli.returncode, 0, json_cli.stderr)
        payload = json.loads(json_cli.stdout)
        self.assertEqual(payload['lines'], [f'A & {text}'])
        self.assertAlmostEqual(payload['widths'][0], measure_text(f'A & {text}', size=14))

    def test_ordinary_whitespace_still_breaks_and_collapses_around_nbsp(self) -> None:
        for separator in (' ', '\t', '\n', '  \t '):
            with self.subTest(separator=separator):
                lines, _widths, oversized = wrap_text(
                    f'p.{separator}16', size=14, max_width=21,
                )
                self.assertEqual(lines, ['p.', '16'])
                self.assertEqual(oversized, [])
                wide_lines, _wide_widths, wide_oversized = wrap_text(
                    f'  p.{separator}16  ', size=14, max_width=100,
                )
                self.assertEqual(wide_lines, ['p. 16'])
                self.assertEqual(wide_oversized, [])

        for text, narrow_expected in (
            ('a \u00a0b', ['a', '\u00a0b']),
            ('a\u00a0 b', ['a\u00a0', 'b']),
        ):
            with self.subTest(text=text):
                narrow_lines, _widths, _oversized = wrap_text(text, size=14, max_width=12)
                self.assertEqual(narrow_lines, narrow_expected)
                wide_lines, _widths, oversized = wrap_text(text, size=14, max_width=100)
                self.assertEqual(wide_lines, [text])
                self.assertEqual(oversized, [])

    def test_consecutive_edge_and_standalone_nbsp_survive_wrapping(self) -> None:
        for text in ('a\u00a0\u00a0b', '\u00a0a\u00a0', '\u00a0'):
            with self.subTest(text=text):
                lines, widths, oversized = wrap_text(text, size=14, max_width=100)
                self.assertEqual(lines, [text])
                self.assertEqual(widths, [measure_text(text, size=14)])
                self.assertEqual(oversized, [])

        blank_lines, blank_widths, blank_oversized = wrap_text(' \t\n ', size=14, max_width=100)
        self.assertEqual(blank_lines, [''])
        self.assertEqual(blank_widths, [0.0])
        self.assertEqual(blank_oversized, [])

    def test_nbsp_nnbsp_and_figure_space_glue_cjk_french_and_korean(self) -> None:
        cjk_lines, _widths, cjk_oversized = wrap_text('第\u00a01\u00a0章', size=14, max_width=21)
        self.assertEqual(cjk_lines, ['第\u00a01\u00a0章'])
        self.assertEqual(len(cjk_oversized), 1)

        outer_cjk_lines, _widths, outer_cjk_oversized = wrap_text(
            '中文第\u00a01\u00a0章', size=14, max_width=50,
        )
        self.assertEqual(outer_cjk_lines, ['中文', '第\u00a01\u00a0章'])
        self.assertEqual(outer_cjk_oversized, [])

        nnbsp_text = 'p.\u202f16'
        nnbsp_width = measure_text(nnbsp_text, size=14)
        nnbsp_narrow, nnbsp_narrow_widths, nnbsp_narrow_oversized = wrap_text(
            nnbsp_text, size=14, max_width=20,
        )
        self.assertEqual(nnbsp_narrow, [nnbsp_text])
        self.assertEqual(nnbsp_narrow_widths, [nnbsp_width])
        self.assertEqual(nnbsp_narrow_oversized, [(nnbsp_text, nnbsp_width)])

        nnbsp_lines, _widths, nnbsp_oversized = wrap_text(nnbsp_text, size=14, max_width=29.7)
        self.assertEqual(nnbsp_lines, [nnbsp_text])
        self.assertEqual(nnbsp_oversized, [])

        french_lines, _widths, french_oversized = wrap_text('mot\u202f!', size=14, max_width=100)
        self.assertEqual(french_lines, ['mot\u202f!'])
        self.assertEqual(french_oversized, [])

        figure_text = '1\u2007000'
        figure_width = measure_text(figure_text, size=14)
        figure_lines, _widths, figure_oversized = wrap_text(figure_text, size=14, max_width=20)
        self.assertEqual(figure_lines, [figure_text])
        self.assertEqual(figure_oversized, [(figure_text, figure_width)])

        korean_lines, _widths, korean_oversized = wrap_text(
            '한국어\u00a0단어 다음', size=14, max_width=90,
        )
        self.assertEqual(korean_lines, ['한국어\u00a0단어', '다음'])
        self.assertEqual(korean_oversized, [])

        cjk_hangul_lines, _widths, cjk_hangul_oversized = wrap_text(
            '甲乙丙\u00a0한', size=14, max_width=36,
        )
        self.assertEqual(cjk_hangul_lines, ['甲乙', '丙\u00a0한'])
        self.assertEqual(cjk_hangul_oversized, [])

    def test_combining_marks_and_punctuation_edges_around_spaces(self) -> None:
        # Ordinary control whitespace before a combining mark collapses before
        # clustering so raw CRLF / form-feed never leaks into XML output.
        for raw in ('a\r\n\u0301b', 'a\f\u0301b'):
            with self.subTest(raw=raw):
                lines, _widths, oversized = wrap_text(raw, size=14, max_width=100)
                self.assertEqual(lines, ['a \u0301b'])
                self.assertEqual(oversized, [])
                cli = subprocess.run(
                    [
                        sys.executable, str(SCRIPT), 'wrap', '--stdin',
                        '--max-width', '100', '--x', '0', '--dy', '14',
                        '--size', '14', '--y', '20',
                    ],
                    input=f'{raw}\n',
                    capture_output=True,
                    text=True,
                    encoding='utf-8',
                    check=False,
                )
                self.assertEqual(cli.returncode, 0, cli.stderr)
                self.assertEqual(ET.fromstring(cli.stdout.strip()).text, 'a \u0301b')

        # Non-breaking spaces carrying combining marks or join controls still
        # glue both sides.
        for sample in ('a\u00a0\u0301b', 'a\u202f\u200db', 'a\u2007\u034fb'):
            with self.subTest(sample=sample):
                expected_width = measure_text(sample, size=14)
                lines, widths, oversized = wrap_text(sample, size=14, max_width=15)
                self.assertEqual(lines, [sample])
                self.assertEqual(widths, [expected_width])
                self.assertEqual(oversized, [(sample, expected_width)])

        # Closing punctuation after ordinary spaces plus explicit non-breaking
        # spaces stays attached to the preceding visible unit.
        for sample, width, expected in (
            ('mot \u202f!', 27, ['mot \u202f!']),
            ('mot \u00a0 \u202f!', 28, ['mot \u00a0 \u202f!']),
            ('mot \u202f\u200e!', 28, ['mot \u202f\u200e!']),
            ('甲 \u00a0，乙', 30, ['甲 \u00a0，', '乙']),
            ('“甲”“乙”', 45, ['“甲”', '“乙”']),
        ):
            with self.subTest(sample=sample):
                lines, _widths, _oversized = wrap_text(sample, size=14, max_width=width)
                self.assertEqual(lines, expected)

        # Opening punctuation and preferred CJK clause breaks see past trailing
        # explicit non-breaking spaces and variation selectors on punctuation.
        for paren_sample, max_width in (
            ('(\u00a0 b)', 14),
            ('(\u00a0\u0301 b)', 14),
            ('（\ufe00\u00a0 甲）', 21),
        ):
            with self.subTest(paren_sample=paren_sample):
                paren_lines, _widths, _oversized = wrap_text(
                    paren_sample, size=14, max_width=max_width,
                )
                self.assertEqual(paren_lines, [paren_sample])

        for clause_sample, first_line in (
            ('甲乙丙丁，\u00a0 戊己庚辛', '甲乙丙丁，\u00a0'),
            ('甲乙丙丁，\u00a0\u0301 戊己庚辛', '甲乙丙丁，\u00a0\u0301'),
            ('甲乙丙丁，\ufe00\u00a0 戊己庚辛', '甲乙丙丁，\ufe00\u00a0'),
        ):
            with self.subTest(clause_sample=clause_sample):
                clause_lines, _widths, clause_oversized = wrap_text(
                    clause_sample, size=14, max_width=96,
                )
                self.assertEqual(clause_lines, [first_line, '戊己庚辛'])
                self.assertEqual(clause_oversized, [])

        # Arabic localized percent numbers (including decimal separator,
        # leading sign, currency prefix, and trailing Arabic letter mark) stay
        # atomic across NBSP.
        for sample, max_width in (
            ('نمو\u00a0١٢٪', 37),
            ('نمو\u00a0١٢٫٥٪', 42),
            ('نمو\u00a0١٢٪\u061c', 42),
            ('إجمالي\u00a0-١٢٪', 50),
            ('إجمالي\u00a0\u061c-١٢٪', 50),
            ('USD\u00a0\u200e123', 40),
            ('Budget\u00a0$125', 50),
            ('Delta\u00a0-$125', 50),
            ('\u200e−\u200e$۱۲۵٫۰۰', 65),
            ('12\u200e%\u200e', 40),
            ('-$\u00a0125,00', 53),
            ('125\u00a0$US', 32),
            ('125\u00a0US$', 32),
            ('US$\u00a0125', 32),
            ('US$125', 32),
            ('-US$125.00', 69),
            ('S/\u00a0125.00', 51),
            ('€\u00a0125,00-', 50),
            ('Only\u00a0$.99', 30),
        ):
            with self.subTest(sample=sample):
                expected_width = measure_text(sample, size=14)
                lines, _widths, oversized = wrap_text(sample, size=14, max_width=max_width)
                self.assertEqual(lines, [sample])
                self.assertEqual(oversized, [(sample, expected_width)])

        cjk_currency_lines, _widths, cjk_currency_oversized = wrap_text(
            '预算$125', size=14, max_width=40,
        )
        self.assertEqual(cjk_currency_lines, ['预算', '$125'])
        self.assertEqual(cjk_currency_oversized, [])

        fullwidth_yen_lines, _widths, fullwidth_yen_oversized = wrap_text(
            '现价\u00a0￥899', size=14, max_width=38,
        )
        self.assertEqual(fullwidth_yen_lines, ['现', '价\u00a0￥899'])
        self.assertEqual(len(fullwidth_yen_oversized), 1)

        soft_hyphen_lines, _widths, soft_hyphen_oversized = wrap_text(
            'con\u00adcrete', size=24, max_width=72,
        )
        self.assertEqual(soft_hyphen_lines, ['con\u00ad', 'crete'])
        self.assertEqual(soft_hyphen_oversized, [])

        # Leading directional marks after an ordinary space stay with the
        # following token instead of pulling onto the preceding line.
        for sample, max_width, expected in (
            ('USD \u200e123', 32, ['USD', '\u200e123']),
            ('USD \u061c-١٢', 32, ['USD', '\u061c-١٢']),
        ):
            with self.subTest(sample=sample):
                lines, _widths, oversized = wrap_text(sample, size=14, max_width=max_width)
                self.assertEqual(lines, expected)
                self.assertEqual(oversized, [])


class TextMeasureTests(unittest.TestCase):
    def test_font_aliases_preserve_literal_dash_and_json_shapes(self) -> None:
        width = measure_text('-', family='Arial', size=24, weight='700')
        for command, options, expected in (
            ('measure', (), [{'text': '-', 'width': width}]),
            ('wrap', ('--max-width', '200', '--x', '0', '--dy', '28'),
             {'lines': ['-'], 'widths': [width], 'max_width': 200, 'height': 1.2 * 24}),
            ('box', ('--x', '0', '--y', '24', '--lines', '1'),
             {'x': 0, 'y': 3.6, 'top': 3.6, 'width': round(width, 2), 'height': 28.8, 'bottom': 32.4}),
        ):
            with self.subTest(command=command):
                result = _run_cli(
                    command, '-', *options, '--font-family', 'Arial', '--font-size', '24',
                    '--font-weight', '700', '--json',
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), expected)

    def test_help_explains_stdin_and_measure_json_array(self) -> None:
        for command in ('measure', 'wrap', 'box'):
            with self.subTest(command=command):
                result = _run_cli(command, '--help')
                self.assertEqual(result.returncode, 0, result.stderr)
                help_text = ' '.join(result.stdout.split())
                self.assertIn('--stdin', help_text)
                self.assertIn('"-" is literal', help_text)
                self.assertIn('measure --json', help_text)
                self.assertIn('JSON array [{"text": ..., "width": ...}]', help_text)

    def test_measure_matches_checker_estimator(self) -> None:
        run = {
            'text': SAMPLE,
            'font_size': 22.0,
            'font_family': 'Calibri',
            'font_weight': 'normal',
            'letter_spacing': 0.0,
        }
        expected = estimate_single_line_text_frame_width([run])

        self.assertAlmostEqual(measure_text(SAMPLE, size=22), expected)
        result = _run_cli('measure', SAMPLE, '--size', '22')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f'736.5\t{SAMPLE}\n')

    def test_arial_raw_width_matches_reference_lines(self) -> None:
        cases = (
            (
                'The dissemination layer covers the poster you stand next to at a conference session',
                16, 'normal', 596,
            ),
            (
                'The fill loop is discrete: five verdict bands, one section edited per round,',
                28, 'bold', 966,
            ),
        )
        for text, size, weight, expected in cases:
            with self.subTest(weight=weight):
                actual = measure_text(
                    text, size=size, family='Arial', weight=weight,
                    include_headroom=False,
                )
                self.assertAlmostEqual(actual, expected, delta=expected * 0.02)

    def test_unknown_family_keeps_crude_width(self) -> None:
        text = 'The dissemination layer covers the poster you stand next to at a conference session'
        crude = sum(estimate_text_cluster_widths(text, 16))
        self.assertAlmostEqual(crude, 661.6)
        for family in ('Aptos', 'Unlisted Sans', 'Aptos, Arial'):
            with self.subTest(family=family):
                self.assertEqual(
                    measure_text(text, size=16, family=family, include_headroom=False),
                    crude,
                )

    def test_cjk_latin_advances_match_unscaled_hmtx(self) -> None:
        from svg_to_pptx.drawingml.utils import get_font_advances

        # Sum of hmtx advances at 40px, without kerning or frame headroom.
        for family, weight, expected in (
            ('Microsoft YaHei', 'normal', 503.49609375),
            ('Microsoft YaHei', 'bold', 526.015625),
            ('Microsoft YaHei Light', 'normal', 480.13671875),
            ('SimSun', 'normal', 460.0),
            ('DengXian', 'normal', 441.42578125),
            ('DengXian', 'bold', 461.50390625),
            ('DengXian Light', 'normal', 432.578125),
        ):
            with self.subTest(family=family, weight=weight):
                advances = get_font_advances(family, weight)
                self.assertTrue({chr(n) for n in range(32, 127)} <= advances.keys())
                self.assertTrue(set('¥€£–—·\u00a0“”‘’…') <= advances.keys())
                width = measure_text('FY2026 Cloud FinOps 43%', size=40, family=family,
                                     weight=weight, include_headroom=False)
                self.assertLess(abs(width / expected - 1), 0.005)

    def test_bundled_families_use_each_run_style(self) -> None:
        # Sum of the supplied A, i, W, and e-acute advances in each face.
        advances = {
            'Arial': (2.3892, 2.5, 2.3892, 2.5),
            'Times New Roman': (2.3876, 2.4438, 2.1654, 2.2778),
            'Georgia': (2.4229, 2.8101, 2.4156, 2.8076),
            'Verdana': (2.5425, 2.9107, 2.5429, 2.9107),
            'Calibri': (2.1954, 2.2612, 2.1757, 2.2495),
        }
        styles = (
            ('400', 'normal'), ('bold', 'normal'),
            ('400', 'italic'), ('bold', 'italic'),
        )
        for family, widths in advances.items():
            for (weight, style), width in zip(styles, widths):
                with self.subTest(family=family, weight=weight, style=style):
                    run = dict(
                        text='AiWé', font_size=20, font_family=family,
                        font_weight=weight, font_style=style,
                    )
                    self.assertAlmostEqual(
                        estimate_single_line_text_frame_width([run], include_headroom=False),
                        width * 20,
                    )

    def test_primary_family_and_style_aliases(self) -> None:
        for family in ('Arial', '  "ARIAL", sans-serif', "'arial', Consolas"):
            for weight in ('bold', '600', '700', '800', '900'):
                with self.subTest(family=family, weight=weight):
                    self.assertAlmostEqual(
                        measure_text('AiWé', size=20, family=family, weight=weight,
                                     include_headroom=False),
                        50.0,
                    )
        for weight, advance in (('500', 2.1654), ('600', 2.2778)):
            run = dict(
                text='AiWé', font_size=20, font_family='Times New Roman',
                font_weight=weight, font_style='oblique',
            )
            self.assertAlmostEqual(
                estimate_single_line_text_frame_width([run], include_headroom=False),
                advance * 20,
            )

    def test_mixed_cjk_and_latin_uses_separate_advances(self) -> None:
        for weight, latin in (('normal', 0.667 + 0.2222), ('bold', 0.7222 + 0.2778)):
            with self.subTest(weight=weight):
                self.assertAlmostEqual(
                    measure_text('中A文i', size=20, family='Arial', weight=weight,
                                 include_headroom=False),
                    (2 + latin) * 20,
                )

    def test_missing_glyph_falls_back_for_its_cluster_only(self) -> None:
        for weight, expected in (
            ('400', [0.667, 0.76, 0.2222]),
            ('bold', [0.7222, 0.76 * 1.05, 0.2778]),
        ):
            with self.subTest(weight=weight):
                self.assertEqual(
                    estimate_text_cluster_widths('AΩi', 16, weight, font_family='Arial'),
                    [advance * 16 for advance in expected],
                )
                self.assertAlmostEqual(
                    measure_text('AΩi', size=16, family='Arial', weight=weight,
                                 include_headroom=False),
                    sum(expected) * 16,
                )

    def test_extended_clusters_keep_existing_widths_and_tracking(self) -> None:
        text = '👩🏽‍💻🇨🇳1️⃣Ａｱ'
        for weight in ('400', 'bold'):
            with self.subTest(weight=weight):
                crude = estimate_text_cluster_widths(text, 20, weight)
                self.assertEqual(
                    estimate_text_cluster_widths(text, 20, weight, font_family='Arial'),
                    crude,
                )
                self.assertAlmostEqual(
                    measure_text(text, size=20, family='Arial', weight=weight,
                                 letter_spacing=2, include_headroom=False),
                    sum(crude) + 2 * (len(crude) - 1),
                )

    def test_accented_letters_outside_the_table_advance_like_their_base(self) -> None:
        for family in ('Arial', 'Cambria'):
            with self.subTest(family=family):
                accented = estimate_text_cluster_widths('ỔỊe\u0301ệ', 20, font_family=family)
                plain = estimate_text_cluster_widths('OIee', 20, font_family=family)
                self.assertEqual(accented, plain)

    def test_arial_black_display_figures_match_the_upright_face(self) -> None:
        for text, em in (('24', 1.334), ('95%', 2.334), ('95.4%', 3.334), ('CAPS', 3.0)):
            for weight in ('normal', 'bold'):
                with self.subTest(text=text, weight=weight):
                    raw = measure_text(text, size=96, family='Arial Black', weight=weight,
                                       include_headroom=False)
                    self.assertAlmostEqual(raw, em * 96)
                    self.assertGreater(measure_text(text, size=96, family='Arial Black',
                                                    weight=weight), raw)

    def test_unbundled_arial_black_italic_keeps_wide_family_factor(self) -> None:
        crude = sum(estimate_text_cluster_widths('CAPS', 20, 'bold'))
        self.assertAlmostEqual(
            estimate_single_line_text_frame_width(
                [dict(text='CAPS', font_size=20, font_family='Arial Black',
                      font_weight='bold', font_style='italic')],
                include_headroom=False,
            ),
            crude * 1.25,
        )

    def test_monospace_families_measure_fixed_pitch(self) -> None:
        text = "WHERE table = 'x'"
        consolas = measure_text(
            text, size=20, family='Consolas', include_headroom=False,
        )
        courier = measure_text(
            text, size=20, family='Courier New', include_headroom=False,
        )
        unlisted = measure_text(
            text, size=20, family='Victor Mono', include_headroom=False,
        )
        arial = measure_text(
            text, size=20, family='Arial', include_headroom=False,
        )
        self.assertAlmostEqual(consolas, len(text) * 0.55 * 20)
        self.assertAlmostEqual(courier, len(text) * 0.60 * 20, delta=1.0)
        self.assertAlmostEqual(unlisted, courier, delta=0.01)
        self.assertGreater(consolas, arial)
        # Weight never changes a fixed-pitch advance.
        self.assertAlmostEqual(
            measure_text(
                text, size=20, family='Consolas', weight='bold',
                include_headroom=False,
            ),
            consolas,
            delta=0.01,
        )

    def test_wrap_lines_never_exceed_max_width(self) -> None:
        max_width = 180.0
        lines, widths, oversized = wrap_text(
            'Editable DrawingML text stays measurable',
            size=22,
            max_width=max_width,
        )

        self.assertGreater(len(lines), 1)
        self.assertEqual(oversized, [])
        for line, width in zip(lines, widths):
            direct = measure_text(line, size=22)
            self.assertAlmostEqual(width, direct)
            self.assertLessEqual(direct, max_width)

    def test_wrap_can_request_raw_width_without_headroom(self) -> None:
        with_headroom = measure_text(SAMPLE, size=22)
        raw = measure_text(SAMPLE, size=22, include_headroom=False)

        self.assertGreater(with_headroom, raw)
        result = _run_cli(
            'wrap', SAMPLE, '--size', '22', '--max-width', '900',
            '--x', '96', '--dy', '30', '--no-headroom', '--json',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload['widths'], [raw])

    def test_oversized_token_is_emitted_alone_with_warning(self) -> None:
        token = 'UnbreakableToken'
        lines, widths, oversized = wrap_text(token, size=22, max_width=20)

        self.assertEqual(lines, [token])
        self.assertGreater(widths[0], 20)
        self.assertEqual(oversized, [(token, widths[0])])
        result = _run_cli(
            'wrap', token, '--size', '22', '--max-width', '20',
            '--x', '96', '--dy', '30',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f'{token}\n')
        self.assertIn('Warning: token exceeds max width', result.stderr)

    def test_mixed_cjk_line_keeps_cjk_headroom_beside_an_acronym(self) -> None:
        family = 'Microsoft YaHei, Times New Roman'
        chinese = '本报告整理了当前生成式技术在企业中的应用现状与趋势'
        with_acronym = '本报告整理了当前AI技术在企业中的应用现状与趋势'

        # Two capitals replace three ideographs: the raw advance shrinks and
        # the headroom estimate follows it instead of lifting the whole line
        # to the all-caps serif tier.
        self.assertLess(
            measure_text(with_acronym, size=20, family=family),
            measure_text(chinese, size=20, family=family),
        )
        # CJK glyphs draw with the resolved ``ea`` face (Microsoft YaHei), so
        # the Times New Roman tier of the same stack never applies to them.
        self.assertAlmostEqual(
            measure_text(chinese, size=20, family=family),
            measure_text(chinese, size=20, family='Microsoft YaHei'),
        )
        # The Latin segment alone still takes the serif all-caps ceiling.
        raw = measure_text('AI', size=20, family=family, include_headroom=False)
        self.assertAlmostEqual(measure_text('AI', size=20, family=family), raw * 1.36)

    def test_headroom_never_drops_below_the_raw_advance(self) -> None:
        # A negative tracking gap between the CJK and Latin segments must not
        # be amplified by the Latin segment's larger headroom.
        run = {
            'text': '中I',
            'font_size': 20.0,
            'font_family': 'Microsoft YaHei, Times New Roman',
            'font_weight': '400',
            'letter_spacing': -25.0,
        }
        raw = estimate_single_line_text_frame_width([run], include_headroom=False)

        self.assertGreater(raw, 0)
        self.assertGreaterEqual(estimate_single_line_text_frame_width([run]), raw)

    def test_wide_family_factor_applies_to_latin_clusters_in_both_paths(self) -> None:
        text = '中' * 10 + 'AI'
        raw = measure_text(text, size=20, family='Arial Black', include_headroom=False)
        cjk_raw = measure_text('中' * 10, size=20, family='Arial Black', include_headroom=False)
        latin_raw = measure_text('AI', size=20, family='Arial Black', include_headroom=False)

        # CJK clusters draw with the ``ea`` face, so only ``AI`` widens.
        self.assertAlmostEqual(raw, cjk_raw + latin_raw)
        self.assertAlmostEqual(cjk_raw, measure_text('中' * 10, size=20, family='Arial',
                                                     include_headroom=False))
        self.assertGreaterEqual(measure_text(text, size=20, family='Arial Black'), raw)

    def test_cjk_wrap_skips_a_clause_break_that_leaves_the_line_short(self) -> None:
        # 20px CJK clusters measure 21.2px with headroom, so 16 fit in 340px.
        lines, widths, oversized = wrap_text('甲乙，' + '丙' * 30, size=20, max_width=340)

        self.assertEqual(oversized, [])
        self.assertEqual(lines[0], '甲乙，' + '丙' * 13)
        self.assertGreaterEqual(widths[0], 340 * 0.75)

        # A clause break that keeps most of the greedy line is still preferred,
        # including the three-quarter mark, when both layouts need three lines.
        for clause, tail in (('丙' * 12 + '，', 20), ('甲' * 11 + '，', 21)):
            lines, widths, oversized = wrap_text(clause + '丁' * tail, size=20, max_width=340)

            self.assertEqual(oversized, [])
            self.assertEqual(len(lines), 3)
            self.assertEqual(lines[0], clause)

    def test_cjk_wrap_skips_a_clause_break_that_would_add_a_line(self) -> None:
        # At exactly 75% fill, 12 + 16 + 4 would replace two full lines.
        clause = '甲' * 11 + '，'
        lines, _, oversized = wrap_text(clause + '丁' * 20, size=20, max_width=340)
        self.assertEqual(oversized, [])
        self.assertEqual(lines, [clause + '丁' * 4, '丁' * 16])

    def test_mixed_card_keeps_the_first_clause_without_stranding_the_last_word(self) -> None:
        text = (
            '系统支持 1–60 Hz 自适应刷新与局部更新：静止 3 秒后自动切换低功耗模式（0.05 W）；'
            '内置压缩缓存与按需传输，在 Wi-Fi 与 BLE 链路间平滑降级。'
        )
        style = dict(size=17.5, family='Arial, Microsoft YaHei')
        lines, widths, oversized = wrap_text(text, max_width=490, **style)
        self.assertEqual(oversized, [])
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].endswith('更新：'))
        self.assertTrue(lines[-1].endswith('平滑降级。'))
        self.assertEqual(''.join(lines), text)
        for line, width in zip(lines, widths):
            self.assertAlmostEqual(width, measure_text(line, include_headroom=True, **style))
            self.assertLessEqual(width, 490)

    def test_long_cjk_clause_lookahead_reuses_full_width_advances(self) -> None:
        # Count expensive estimator calls rather than depending on host speed.
        text = ''.join('，' if i % 20 == 19 else chr(0x4E00 + i) for i in range(500))
        style = dict(size=17.5, family='Arial, Microsoft YaHei')
        with patch('text_measure.measure_text', wraps=measure_text) as measure:
            lines, widths, oversized = wrap_text(text, max_width=490, **style)
        self.assertEqual(oversized, [])
        self.assertEqual(len(lines), 20)
        self.assertEqual(''.join(lines), text)
        self.assertLessEqual(measure.call_count, 28)
        self.assertEqual(widths, [measure_text(line, **style) for line in lines])

    def test_automatic_wrap_keeps_han_endings_with_their_context(self) -> None:
        for text in ('自然通风，摆脱对传统空调的依赖。', '文化交流、教育与艺术展演服务社区。',
                     '让整座城市都可以参与的艺术交流活动。'):
            with self.subTest(text=text):
                lines, widths, oversized, joins = wrap_text_with_joins(text, size=18, max_width=296)
                self.assertEqual(''.join(lines), text)
                self.assertEqual(joins, [False])
                self.assertGreaterEqual(len(lines[-1].rstrip('。')), 3)
                self.assertEqual(widths, [measure_text(s, size=18) for s in lines])
                self.assertEqual(oversized, [])

    def test_han_ending_does_not_move_a_sentence_or_protected_unit(self) -> None:
        for line, tail in [('一二三四五六七八九。', '好。'), ('一二三四五六七八', 'YES'),
                           ('一二三四五六七八九\u00a0十', '好。')]:
            with self.subTest(line=line):
                lines, _, _ = wrap_text(line + tail, size=18, max_width=measure_text(line, size=18))
                self.assertEqual(lines, [line, tail])

    def test_cjk_wrap_keeps_closing_punctuation_with_previous_cluster(self) -> None:
        lines, widths, oversized = wrap_text('甲乙，丙丁', size=20, max_width=45)

        self.assertEqual(lines, ['甲', '乙，', '丙丁'])
        self.assertEqual(oversized, [])
        self.assertTrue(all(width <= 45 for width in widths))

    def test_cjk_wrap_fits_checker_module_bounds_and_obeys_line_punctuation(self) -> None:
        groups: list[str] = []
        for index, paragraph in enumerate(CJK_PARAGRAPHS):
            lines, widths, oversized = wrap_text(
                paragraph,
                size=24,
                family='Microsoft YaHei',
                max_width=540,
            )

            self.assertEqual(oversized, [])
            self.assertTrue(all(width <= 540 for width in widths))
            for line in lines:
                self.assertNotIn(line[0], _CLOSING_PUNCTUATION)
                self.assertNotIn(line[-1], _OPENING_PUNCTUATION)

            top = index * 180
            rendered = _render_wrapped_svg(
                lines,
                x=100,
                y=top + 30,
                dy=36,
            )
            groups.append(
                f'<g id="module-{index}" data-pptx-bounds="100 {top} 540 160">'
                f'{rendered}</g>'
            )

        root = ET.fromstring(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            'font-family="Microsoft YaHei" font-size="24">'
            + ''.join(groups)
            + '</svg>'
        )
        result = {'warnings': [], 'errors': [], 'info': {}}
        SVGQualityChecker()._check_text_bounds(root, result)

        self.assertEqual(result['warnings'], [])
        self.assertEqual(result['errors'], [])

    def test_box_arithmetic_and_anchor_adjustment(self) -> None:
        expected_x = {'start': 100.0, 'middle': 60.0, 'end': 20.0}
        for anchor, left in expected_x.items():
            with self.subTest(anchor=anchor):
                bounds = text_box(
                    x=100,
                    baseline_y=50,
                    size=20,
                    lines=2,
                    dy=24,
                    width=80,
                    anchor=anchor,
                )
                self.assertEqual(bounds['x'], left)
                self.assertEqual(bounds['y'], 33.0)
                self.assertEqual(bounds['width'], 80.0)
                self.assertEqual(bounds['height'], 48.0)
                self.assertEqual(bounds['top'], 33.0)
                self.assertEqual(bounds['bottom'], 81.0)

        result = _run_cli(
            'box', '--x', '100', '--y', '50', '--size', '20',
            '--lines', '2', '--dy', '24', '--width', '80', '--anchor', 'middle',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout,
            'data-pptx-bounds="60 33 80 48"\ttop=33\tbottom=81\n',
        )

    def test_wrap_cli_marks_consumed_spaces_only_in_svg(self) -> None:
        args = ('wrap', 'Wi-Fi 与网络的最新版本', '--size', '17.5', '--family', 'Arial, Microsoft YaHei',
                '--max-width', '54', '--x', '14', '--y', '100', '--dy', '26.25')
        result = _run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        root = ET.fromstring(result.stdout)
        self.assertEqual(root.text, 'Wi-Fi')
        self.assertEqual([row.get('data-paragraph-join-space') for row in root], ['1', '0', '0', '0'])
        raw = _run_cli(*args, '--json')
        self.assertEqual(raw.returncode, 0, raw.stderr)
        payload = json.loads(raw.stdout)
        self.assertEqual(set(payload), {'lines', 'widths', 'max_width', 'height'})
        self.assertEqual(payload['lines'], [root.text] + [row.text for row in root])

    def test_wrapped_svg_escapes_xml_text(self) -> None:
        rendered = _render_wrapped_svg(
            ['A & B', '<C>'],
            x=1.234,
            dy=20,
            y=10,
        )

        self.assertEqual(
            rendered,
            '<text x="1.23" y="10">A &amp; B'
            '<tspan x="1.23" dy="20">&lt;C&gt;</tspan></text>',
        )



class Utf8StdinTests(unittest.TestCase):
    def _cp936_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env['PYTHONIOENCODING'] = 'cp936:strict'
        return env

    def test_text_measure_stdin_decodes_utf8_under_cp936_child_locale(self) -> None:
        phrase = '季度营收增长分析'
        positional = _run_cli('measure', phrase, '--size', '24')
        self.assertEqual(positional.returncode, 0, positional.stderr)

        piped_measure = subprocess.run(
            [sys.executable, str(SCRIPT), 'measure', '--stdin', '--size', '24'],
            input=f'{phrase}\n'.encode('utf-8'),
            capture_output=True,
            env=self._cp936_env(),
            check=False,
        )
        self.assertEqual(piped_measure.returncode, 0, piped_measure.stderr.decode('utf-8', 'replace'))
        self.assertEqual(piped_measure.stdout.decode('utf-8').replace(os.linesep, '\n'), positional.stdout)

        long_phrase = '季度营收增长分析与下一阶段的重点工作安排'
        wrap_pos = _run_cli(
            'wrap', long_phrase, '--max-width', '200', '--x', '0', '--dy', '30',
            '--size', '24', '--y', '40',
        )
        self.assertEqual(wrap_pos.returncode, 0, wrap_pos.stderr)

        piped_wrap = subprocess.run(
            [
                sys.executable, str(SCRIPT), 'wrap', '--stdin',
                '--max-width', '200', '--x', '0', '--dy', '30', '--size', '24', '--y', '40',
            ],
            input=f'{long_phrase}\n'.encode('utf-8'),
            capture_output=True,
            env=self._cp936_env(),
            check=False,
        )
        self.assertEqual(piped_wrap.returncode, 0, piped_wrap.stderr.decode('utf-8', 'replace'))
        self.assertEqual(piped_wrap.stdout.decode('utf-8').replace(os.linesep, '\n'), wrap_pos.stdout)

        for sample in ('A & p.\u00a016', 'a\r\n\u0301b'):
            with self.subTest(sample=sample):
                proc = subprocess.run(
                    [
                        sys.executable, str(SCRIPT), 'wrap', '--stdin', '--json',
                        '--max-width', '100', '--x', '0', '--dy', '14', '--size', '14',
                    ],
                    input=f'{sample}\n'.encode('utf-8'),
                    capture_output=True,
                    env=self._cp936_env(),
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr.decode('utf-8', 'replace'))
                payload = json.loads(proc.stdout.decode('utf-8'))
                expected = 'a \u0301b' if '\r\n' in sample else sample
                self.assertEqual(payload['lines'], [expected])

    def test_text_measure_stdin_rejects_invalid_utf8_bytes(self) -> None:
        for subcommand in (
            ['measure', '--stdin', '--size', '14'],
            ['wrap', '--stdin', '--max-width', '100', '--x', '0', '--dy', '14', '--size', '14'],
        ):
            with self.subTest(subcommand=subcommand[0]):
                proc = subprocess.run(
                    [sys.executable, str(SCRIPT), *subcommand],
                    input=b'A\xffB\n',
                    capture_output=True,
                    check=False,
                )
                self.assertNotEqual(proc.returncode, 0)
                self.assertEqual(proc.stdout, b'')
                self.assertIn('--stdin expects UTF-8', proc.stderr.decode('utf-8', 'replace'))

    def test_preset_shape_batch_stdin_decodes_strict_utf8_under_cp936(self) -> None:
        preset_script = SCRIPTS_DIR / 'preset_shape_svg.py'
        payload = json.dumps(
            [{
                'preset': 'rightArrow',
                'id': 'step-1',
                'name': '季度趋势',
                'frame': [160, 210, 320, 112],
                'fill': '#2563EB',
                'stroke': 'none',
            }],
            ensure_ascii=False,
        ).encode('utf-8')
        valid = subprocess.run(
            [sys.executable, str(preset_script), 'render-batch', '--input', '-'],
            input=payload,
            capture_output=True,
            env=self._cp936_env(),
            check=False,
        )
        self.assertEqual(valid.returncode, 0, valid.stderr.decode('utf-8', 'replace'))
        self.assertIn('data-pptx-shape-name="季度趋势"', valid.stdout.decode('utf-8'))

        invalid_payload = payload.replace('季度趋势'.encode('utf-8'), b'A\xffB')
        invalid = subprocess.run(
            [sys.executable, str(preset_script), 'render-batch', '--input', '-'],
            input=invalid_payload,
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(invalid.returncode, 0)
        self.assertEqual(invalid.stdout, b'')

    def test_configure_utf8_stdio_leaves_interactive_stdin_encoding_intact(self) -> None:
        calc_script = SCRIPTS_DIR / 'svg_position_calculator.py'
        gbk_input = '1\n中文:1,甲乙:2\n\n0\n'.encode('cp936')
        proc = subprocess.run(
            [sys.executable, str(calc_script), 'interactive'],
            input=gbk_input,
            capture_output=True,
            env=self._cp936_env(),
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode('utf-8', 'replace'))
        out = proc.stdout.decode('utf-8', 'replace')
        self.assertIn('中文', out)
        self.assertIn('甲乙', out)


class MonospaceFamilyHintTests(unittest.TestCase):
    def test_proportional_families_with_mono_or_code_letters_stay_proportional(self) -> None:
        from svg_to_pptx.drawingml.elements import _monospace_advance_em

        for family in ('Arial Unicode MS', 'Lucida Sans Unicode', 'Monotype Corsiva'):
            with self.subTest(family=family):
                self.assertIsNone(_monospace_advance_em({'font_family': family}))
        for family in ('Victor Mono', 'Source Code Pro'):
            with self.subTest(family=family):
                self.assertIsNotNone(_monospace_advance_em({'font_family': family}))


class CjkMixedWrapRegressionTests(unittest.TestCase):
    def test_cjk_square_unit_uses_fullwidth_and_ea_font_slot(self) -> None:
        from svg_to_pptx.drawingml.utils import (
            is_cjk_char,
            parse_font_family,
            resolve_text_run_fonts,
        )

        self.assertTrue(is_cjk_char('㎡'))
        self.assertTrue(is_cjk_char('㎢'))
        fonts = parse_font_family('Consolas, Microsoft YaHei, monospace')
        resolved = resolve_text_run_fonts('32,293㎡', fonts)
        self.assertEqual(resolved['latin'], 'Consolas')
        self.assertEqual(resolved['ea'], 'Microsoft YaHei')
        widths = estimate_text_cluster_widths(
            '32,293㎡', 34.0, 'bold', font_family='Consolas, Microsoft YaHei, monospace',
        )
        self.assertAlmostEqual(widths[-1], 34.0)

    def test_latin_advance_resolution_matches_drawingml_slot_regardless_of_stack_order(self) -> None:
        w1 = measure_text('OMA/SANAA', size=20, family='Microsoft YaHei, Segoe UI', include_headroom=False)
        w2 = measure_text('OMA/SANAA', size=20, family='Segoe UI, Microsoft YaHei', include_headroom=False)
        self.assertAlmostEqual(w1, w2, places=3)

    def test_contextual_cjk_quotes_and_name_dot_preserve_pure_latin_punctuation(self) -> None:
        cn_quote_widths = estimate_text_cluster_widths('“观展”', 20.0, font_family='Microsoft YaHei, Segoe UI')
        self.assertAlmostEqual(cn_quote_widths[0], 20.0)
        self.assertAlmostEqual(cn_quote_widths[-1], 20.0)

        en_quote_widths = estimate_text_cluster_widths('“Design”', 20.0, font_family='Microsoft YaHei, Segoe UI')
        self.assertLess(en_quote_widths[0], 10.0)

        cn_dot_widths = estimate_text_cluster_widths('大卫·格芬', 36.0, font_family='SimSun, Cambria')
        self.assertGreaterEqual(cn_dot_widths[2], 36.0 * 0.75)

        en_dot_widths = estimate_text_cluster_widths('F011 · F040', 18.0, font_family='Microsoft YaHei, Segoe UI')
        self.assertLess(en_dot_widths[5], 18.0 * 0.4)

    def test_direct_cjk_latin_switch_adds_headroom_only_on_mixed_nonspace_runs(self) -> None:
        pure_en_raw = measure_text('design 2026', size=34, family='Arial', include_headroom=False)
        pure_en = measure_text('design 2026', size=34, family='Arial', include_headroom=True)
        self.assertAlmostEqual(pure_en, pure_en_raw * 1.06, places=2)

        mixed_raw = measure_text('7座', size=34, family='Consolas, Microsoft YaHei', include_headroom=False)
        mixed = measure_text('7座', size=34, family='Consolas, Microsoft YaHei', include_headroom=True)
        self.assertGreater(mixed, mixed_raw * 1.06 + 5.0)

    def test_preserve_multiline_paragraph_gets_headroom_and_end_anchor_stays_aligned(self) -> None:
        import tempfile
        import xml.etree.ElementTree as ET
        from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes
        from svg_to_pptx.drawingml.elements import TEXT_FLOW_PRESERVE

        svg_body = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" font-family="Microsoft YaHei, Segoe UI">
          <g id="p11_col" data-pptx-bounds="56 172 356 200">
            <text x="56" y="278" font-size="20" fill="#2C2A27">安藤忠雄（回游园林）与彼得·卒姆托<tspan x="56" dy="28">（艺术方舟）的静谧秩序。</tspan></text>
          </g>
          <g id="p08_kpi" data-pptx-bounds="900 40 324 100">
            <text x="1224" y="90" font-family="Georgia, SimSun" font-size="34" font-weight="bold" text-anchor="end" fill="#1C1B19">20年 · $7.24亿</text>
          </g>
        </svg>'''
        ns = {'a': 'http://schemas.openxmlformats.org/drawingml/2006/main', 'p': 'http://schemas.openxmlformats.org/presentationml/2006/main'}
        with tempfile.TemporaryDirectory() as tmp:
            svg_path = Path(tmp) / 'slide.svg'
            svg_path.write_text(svg_body, encoding='utf-8')
            preserve_xml, *_ = convert_svg_to_slide_shapes(
                str(svg_path), resource_root=Path(tmp), text_flow=TEXT_FLOW_PRESERVE,
            )
            reflow_xml, *_ = convert_svg_to_slide_shapes(
                str(svg_path), resource_root=Path(tmp), text_flow='reflow',
            )

        p_root = ET.fromstring(preserve_xml)
        r_root = ET.fromstring(reflow_xml)
        p_sps = p_root.findall('.//p:sp', ns)
        r_sps = r_root.findall('.//p:sp', ns)
        # Preserve multi-line paragraph has wider frame than reflow (which keeps exact constraint)
        p_para_cx = int(p_sps[0].find('.//a:ext', ns).attrib['cx']) / 9525.0
        r_para_cx = int(r_sps[0].find('.//a:ext', ns).attrib['cx']) / 9525.0
        self.assertGreater(p_para_cx, 350.0)
        self.assertGreater(p_para_cx, r_para_cx + 15.0)
        # End-anchored text keeps its right edge pinned near x=1224 + padding
        end_off_x = int(p_sps[1].find('.//a:off', ns).attrib['x']) / 9525.0
        end_cx = int(p_sps[1].find('.//a:ext', ns).attrib['cx']) / 9525.0
        self.assertAlmostEqual(end_off_x + end_cx, 1224.0 + 34.0 * 0.04, delta=1.5)

    def test_space_separated_cjk_latin_switches_get_headroom_while_pure_cjk_nbsp_does_not(self) -> None:
        from svg_to_pptx.drawingml.elements import _estimate_run_width_with_headroom

        # Space-separated CJK<->Latin/symbol runs get 0.18em per non-whitespace script switch
        w_dot = _estimate_run_width_with_headroom({
            'text': '感知 · 决策', 'font_size': 14, 'font_family': 'Microsoft YaHei, Segoe UI',
        })
        w_date = _estimate_run_width_with_headroom({
            'text': '2026 年 4 月开幕', 'font_size': 14, 'font_family': 'Microsoft YaHei, Segoe UI',
        })
        w_week = _estimate_run_width_with_headroom({
            'text': '第 1–2 周', 'font_size': 22, 'font_weight': '700', 'font_family': 'SimSun, Cambria',
        })
        self.assertGreater(w_dot, 74.0)
        self.assertGreater(w_date, 116.0)
        self.assertGreater(w_week, 108.0)

        # Pure CJK separated only by NBSP has zero script switches (no false widening)
        w_nbsp = _estimate_run_width_with_headroom({
            'text': '丙\u00a0한', 'font_size': 14, 'font_family': 'Microsoft YaHei, Segoe UI',
        })
        self.assertLess(w_nbsp, 36.0)

    def test_cover_and_chapter_roles_inherit_title_family_from_spec_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / 'spec_lock.md').write_text(
                '<!-- ppt-master-schema: spec-lock/v1 -->\n'
                '# Execution Lock\n\n'
                '## typography\n'
                '- title_family: SimSun, Cambria\n'
                '- body_family: Microsoft YaHei, Arial\n'
                '- cover: 58\n'
                '- chapter: 48\n'
                '- title: 34\n'
                '- subtitle: 24\n'
                '- body: 22\n'
                '- display: 40\n'
                '- annotation: 16\n',
                encoding='utf-8',
            )
            result = _run_cli('calibrate', str(project))
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = {}
            for line in result.stdout.splitlines():
                if ' | ' in line and not line.startswith(('role |', '---')):
                    parts = [p.strip() for p in line.split('|')]
                    rows[parts[0]] = parts[1]
            self.assertEqual(rows['cover'], 'SimSun, Cambria')
            self.assertEqual(rows['chapter'], 'SimSun, Cambria')
            self.assertEqual(rows['title'], 'SimSun, Cambria')
            self.assertEqual(rows['subtitle'], 'SimSun, Cambria')
            self.assertEqual(rows['body'], 'Microsoft YaHei, Arial')
            self.assertEqual(rows['display'], 'Microsoft YaHei, Arial')
            self.assertEqual(rows['annotation'], 'Microsoft YaHei, Arial')

    def test_cyrillic_uppercase_and_wide_glyphs_do_not_underestimate_width(self):
        from svg_to_pptx.drawingml.utils import estimate_text_width

        # Real Arial/Liberation Sans at 18px: "США" ≈ 42.0px, "Женщины" ≈ 83.5px.
        usa_w = estimate_text_width('США', 18.0)
        women_w = estimate_text_width('Женщины', 18.0)
        self.assertGreaterEqual(usa_w, 41.5)
        self.assertLessEqual(usa_w, 46.0)
        self.assertGreaterEqual(women_w, 82.0)
        self.assertLessEqual(women_w, 92.0)
        self.assertGreater(
            estimate_text_width('Ш', 18.0),
            estimate_text_width('І', 18.0),
        )

    def test_greek_letter_widths_distinguish_case_and_shape(self) -> None:
        letters = 'ΙΒΜΩΨΦΘΔΠΣΞιτςβμωψφπηνχ'
        widths = dict(zip(letters, estimate_text_cluster_widths(letters, 20)))
        self.assertLess(widths['Ι'], widths['Β'])
        self.assertGreater(widths['Β'], widths['β'])
        for letter in 'ΜΩΨΦΘΔΠΣΞ':
            self.assertGreater(widths[letter], widths['Β'])
        for letter in 'ιτς':
            self.assertLess(widths[letter], widths['β'])
        for letter in 'μωψφπηνχ':
            self.assertGreater(widths[letter], widths['β'])

    def test_greek_accents_do_not_add_advance(self) -> None:
        accented = 'ΆΈΉΊΌΎΏάέήίόύώϊϋΐΰἎᾧῗὯα\u0313\u0301ω\u0345'
        plain = 'ΑΕΗΙΟΥΩαεηιουωιυιυΑωιΩαω'
        for family in ('Inter', 'Source Serif 4'):
            with self.subTest(family=family):
                self.assertEqual(
                    estimate_text_cluster_widths(accented, 20, '700', font_family=family),
                    estimate_text_cluster_widths(plain, 20, '700', font_family=family),
                )
                self.assertEqual(estimate_text_cluster_widths('\u0313\u0301', 20, font_family=family), [0.0])

    def test_greek_heading_tracks_font_advances_before_headroom(self) -> None:
        heading = 'ΜΗΧΑΝΙΣΜΟΣ ΑΝΤΙΚΥΘΗΡΩΝ'
        # Unkerned advances in em at each variable font's default optical size.
        for family, regular, bold in (
            ('Inter', 14.746, 15.149),
            ('Source Serif 4', 14.281, 14.352),
        ):
            for weight, expected in (('400', regular), ('700', bold)):
                with self.subTest(family=family, weight=weight):
                    raw = measure_text(heading, size=32, family=family, weight=weight, include_headroom=False)
                    self.assertAlmostEqual(raw / 32, expected, delta=expected * 0.09)

    def test_unicode_roman_numerals_do_not_underestimate_multi_glyph_width(self):
        from svg_to_pptx.drawingml.utils import estimate_text_width

        # Real Times/Georgia at 34px: "Ⅶ" ≈ 46.2px (1.36em), "Ⅷ" ≈ 56.8px (1.67em).
        vii = estimate_text_width('Ⅶ', 34.0)
        viii = estimate_text_width('Ⅷ', 34.0)
        code = estimate_text_width('Ⅶ-47', 34.0)
        self.assertGreaterEqual(vii, 46.0)
        self.assertGreater(viii, vii)
        self.assertGreaterEqual(code, 95.0)

    def test_letterlike_math_symbols_do_not_underestimate_width(self):
        from svg_to_pptx.drawingml.utils import estimate_text_width

        # ℱ (U+2131) and ℝ (U+211D) render up to 1.0em in sans/CJK fallback fonts.
        self.assertGreaterEqual(estimate_text_width('ℱ', 24.0), 23.5)
        self.assertGreaterEqual(estimate_text_width('ℝ', 24.0), 23.5)

    def test_curated_ofl_advances_cover_wide_digits_and_synthesized_italic(self):
        from svg_to_pptx.drawingml.utils import get_font_advances

        # Wide Space Grotesk bold digits ('0'=0.648em, '3'=0.606em -> 1.254em at 168px = 210.7px).
        sg_bold = get_font_advances('Space Grotesk', 'bold')
        self.assertIsNotNone(sg_bold)
        self.assertGreater(sg_bold['0'], 0.63)
        self.assertEqual(get_font_advances('Space Grotesk', 'bold', 'italic'), sg_bold)
        self.assertAlmostEqual(
            measure_text('03', size=168, family='Space Grotesk', weight='bold', include_headroom=False),
            (sg_bold['0'] + sg_bold['3']) * 168,
            places=2,
        )
        # Source Serif 4 has tabular digits (0.500em regular, 0.542em bold).
        self.assertEqual(
            sorted({get_font_advances('Source Serif 4', '400')[d] for d in '0123456789'}),
            [0.5],
        )
        self.assertEqual(
            sorted({get_font_advances('Source Serif 4', 'bold')[d] for d in '0123456789'}),
            [0.542],
        )
        # Named standalone Medium and static CJK OFL faces expose bundled advances.
        for family in (
            'Inter', 'Playfair Display', 'IBM Plex Mono', 'Noto Serif SC',
            'Noto Serif SC Medium', 'Noto Sans SC', 'Noto Sans SC Medium', 'LXGW WenKai',
        ):
            with self.subTest(family=family):
                self.assertIsNotNone(get_font_advances(family, 'normal'))

    def test_font_diagnostics_mounts_fontconfig_overlay_and_matches_medium_variant(self):
        from text_measure import _font_diagnostics, _format_font_diagnostic

        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / 'fonts'
            cache.mkdir()
            (cache / 'SpaceGrotesk[wght].ttf').write_bytes(b'stub')
            roles = {
                'display': {'family': 'Space Grotesk, Noto Serif SC Medium', 'weight': 'normal'},
                'missing': {'family': 'Missing Family', 'weight': 'normal'},
            }
            captured_envs = []

            def fake_run(cmd, **kwargs):
                captured_envs.append(kwargs.get('env'))
                pattern = cmd[-1]
                if pattern.startswith('Space Grotesk'):
                    return subprocess.CompletedProcess(cmd, 0, 'Space Grotesk\n20-7e')
                if pattern.startswith('Noto Serif SC Medium'):
                    return subprocess.CompletedProcess(cmd, 0, 'Noto Serif SC\n4e00-9fff')
                return subprocess.CompletedProcess(cmd, 0, 'Verdana\n20-7e')

            with (
                patch.dict(os.environ, {'PPT_MASTER_FONT_CACHE_DIR': str(cache)}),
                patch('text_measure.subprocess.run', side_effect=fake_run),
            ):
                latin, ea, missing_lat, _ = _font_diagnostics(roles, ['03中'])
            self.assertTrue(all(env and 'FONTCONFIG_FILE' in env for env in captured_envs))
            self.assertEqual(latin['preview'], 'Space Grotesk')
            self.assertFalse(latin['substituted'])
            self.assertEqual(latin['advance_source'], 'bundled')
            self.assertEqual(ea['preview'], 'Noto Serif SC')
            self.assertFalse(ea['substituted'])
            self.assertNotIn('local font substitution', _format_font_diagnostic(ea))
            self.assertTrue(missing_lat['substituted'])


if __name__ == '__main__':
    unittest.main()
