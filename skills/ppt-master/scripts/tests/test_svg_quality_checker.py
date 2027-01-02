#!/usr/bin/env python3
"""Focused regression tests for SVG text and module-bound checks."""

from __future__ import annotations

import io
import json
import shlex
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import get_type_hints
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import image_treat  # noqa: E402
from pptx_to_svg.preset_authoring import render_preset_shape_fragment  # noqa: E402
from svg_quality import checker as checker_module  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_quality.cli import main as check_main  # noqa: E402
from svg_slide import Slide  # noqa: E402
from svg_to_pptx.pptx_package.cli import main as export_main  # noqa: E402


SVG_NS = 'http://www.w3.org/2000/svg'


def _parse_svg(
    body: str,
    root_attributes: str = '',
    view_box: str = '0 0 1000 1000',
) -> ET.Element:
    return ET.fromstring(
        f'<svg xmlns="{SVG_NS}" viewBox="{view_box}" '
        f'{root_attributes}>{body}</svg>'
    )


def _empty_result() -> dict:
    return {'errors': [], 'warnings': []}


class SlideJumpReviewTests(unittest.TestCase):
    def test_checker_annotations_resolve(self) -> None:
        for function, parameter in (
            (checker_module._canvas_surface_profile, 'canvas'),
            (checker_module._non_slide_advisory_min_px, 'canvas_id'),
            (SVGQualityChecker._check_body_readability, 'canvas'),
            (SVGQualityChecker._check_hyperlinks, 'root'),
        ):
            with self.subTest(function=function.__name__):
                hints = get_type_hints(function)
                self.assertIn(parameter, hints)
                self.assertIn('return', hints)

    def test_only_a_shared_numbered_group_needs_destination_review(self) -> None:
        def check(href, labels):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / '01_links.svg'
                rows = ''.join(f'<text x="72" y="{130 + 48 * n}" font-size="20">{s}</text>'
                               for n, s in enumerate(labels))
                path.write_text(
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en" data-pptx-page-role="content">'
                    f'<a href="{href}"><g id="items" data-pptx-bounds="64 96 600 180">{rows}</g></a></svg>',
                    encoding='utf-8',
                )
                result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(path))
                self.assertTrue(result['passed'], result['errors'])
                return [row for row in result['diagnostics'] if row['rule'] == 'shared_slide_jump']

        labels = ['01 North', '02 South']
        warning, = check('#slide-2', labels)
        self.assertEqual(warning['metrics']['samples'], labels)
        self.assertEqual(warning['metrics']['target'], '#slide-2')
        self.assertEqual(check('https://example.org', labels), [])
        self.assertEqual(check('#slide-2', ['01 South', '02.15', '2026 Annual Report']), [])

    def test_self_slide_jump_warns_and_records_link_telemetry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '02_agenda.svg'
            path.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en" data-pptx-page-role="toc">'
                f'<a href="#slide-2"><g id="self-link" data-pptx-bounds="64 96 240 48">'
                f'<text x="72" y="130" font-size="20">Back here</text></g></a>'
                f'<a href="#slide-4"><g id="next-link" data-pptx-bounds="64 160 240 48">'
                f'<text x="72" y="194" font-size="20">Jump to 4</text></g></a>'
                f'<a href="https://example.org"><g id="ext-link" data-pptx-bounds="64 224 240 48">'
                f'<text x="72" y="258" font-size="20">Source</text></g></a></svg>',
                encoding='utf-8',
            )
            result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(path))
            self.assertTrue(result['passed'], result['errors'])
            self_warnings = [row for row in result['diagnostics'] if row['rule'] == 'self_slide_jump']
            self.assertEqual(len(self_warnings), 1)
            self.assertEqual(self_warnings[0]['metrics'], {'target': '#slide-2', 'slide': 2})
            self.assertEqual(result['info']['internal_links'], 2)
            self.assertEqual(result['info']['external_links'], 1)


class DecorativeBackdropTests(unittest.TestCase):
    def test_contrast_uses_paint_and_holes_in_a_translated_ticket(self) -> None:
        root = _parse_svg(
            '<rect width="1000" height="1000" fill="#FFFFFF"/>'
            '<g data-pptx-role="decoration" transform="translate(200 100)">'
            '<path fill="#111A46" fill-rule="evenodd" '
            'd="M0 0H400V200H0V0Z M100 70H200V140H100Z"/>'
            '<text x="35" y="30" fill="#111A46">Decorative</text></g>'
            '<text x="212" y="136" fill="#FFFFFF">Light on dark</text>'
            '<text x="215" y="165" fill="#111A46">Dark on dark</text>'
            '<text x="314" y="208" fill="#FFFFFF">In hole</text>'
            '<text x="120" y="234" fill="#111A46">Outside</text>'
        )
        result = _empty_result()
        SVGQualityChecker()._check_solid_background_contrast(root, result)
        self.assertEqual(len(result['warnings']), 2, result)
        self.assertIn('Dark on dark', result['warnings'][0])
        self.assertIn('In hole', result['warnings'][1])

    def test_contrast_ignores_unused_parent_fill_when_all_tspans_override_fill(self) -> None:
        root = _parse_svg(
            '<rect width="1000" height="1000" fill="#131A22"/>'
            '<text x="80" y="160" font-size="68" fill="#1A1917">'
            '<tspan fill="#7CFF4F">1:59:40</tspan><tspan fill="#94A3B8">.2</tspan></text>'
        )
        result = _empty_result()
        SVGQualityChecker()._check_solid_background_contrast(root, result)
        self.assertEqual(result['warnings'], [])
        # Direct text still uses the parent fill and must still be flagged.
        mixed = _parse_svg(
            '<rect width="1000" height="1000" fill="#131A22"/>'
            '<text x="80" y="160" font-size="68" fill="#1A1917">'
            'Time <tspan fill="#7CFF4F">1:59:40</tspan></text>'
        )
        mixed_res = _empty_result()
        SVGQualityChecker()._check_solid_background_contrast(mixed, mixed_res)
        self.assertEqual(len(mixed_res['warnings']), 1)

    def test_uncertain_path_paint_does_not_assume_a_solid_fill(self) -> None:
        for props in ('fill-opacity=".4"', 'clip-path="url(#cut)"', 'mask="url(#cut)"', 'filter="url(#fx)"'):
            with self.subTest(props=props):
                root = _parse_svg(
                    '<rect width="1000" height="1000" fill="#FFFFFF"/>'
                    f'<path {props} fill="#000000" d="M0 0H400V300H0Z"/>'
                    '<text x="50" y="100" fill="#000000">Dark</text>'
                    '<text x="50" y="200" fill="#FFFFFF">Light</text>'
                )
                result = _empty_result()
                SVGQualityChecker()._check_solid_background_contrast(root, result)
                self.assertEqual(result['warnings'], [])


class ImageOcclusionTests(unittest.TestCase):
    def setUp(self) -> None:
        from PIL import Image

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / 'images').mkdir()
        (root / 'svg_output').mkdir()
        self.page = root / 'svg_output' / '01.svg'
        picture = Image.new('RGBA', (200, 100), (0, 0, 0, 0))
        picture.paste((12, 45, 67, 255), (100, 0, 200, 100))
        picture.save(root / 'images' / 'half.png')
        self.picture = (
            '<image id="shed" x="100" y="100" width="200" height="200" '
            'href="../images/half.png" preserveAspectRatio="xMidYMid meet"/>'
        )
        self.label = '<g id="route"><text x="230" y="205" font-size="20">03</text></g>'

    def _warnings(self, body: str) -> list[dict]:
        self.page.write_text(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{body}</svg>', encoding='utf-8')
        result = SVGQualityChecker().check_file(str(self.page))
        self.assertFalse(any('Failed to read file' in e for e in result['errors']), result['errors'])
        return [d for d in result.get('diagnostics', []) if d['rule'] == 'image_over_text']

    def test_only_visible_foreground_pixels_obscure_text(self) -> None:
        hit, = self._warnings(self.label + self.picture)
        self.assertEqual((hit['group_id'], hit['element_id'], hit['severity']), ('route', 'shed', 'warning'))
        self.assertEqual(hit['metrics']['text'], '03')
        self.assertEqual(self._warnings(self.picture + self.label), [])
        self.assertEqual(self._warnings(self.label.replace('230', '125') + self.picture), [])
        self.assertEqual(self._warnings(self.label.replace('205', '140') + self.picture), [])
        for props in ('opacity=".7"', 'style="display:none"', 'filter="url(#blur)"',
                      'clip-path="url(#cut)"', 'data-pptx-morph-staging="true"'):
            with self.subTest(props=props):
                self.assertEqual(self._warnings(self.label + f'<g {props}>{self.picture}</g>'), [])

    def test_foreground_crop_samples_the_visible_source_inside_its_viewport(self) -> None:
        label = self.label.replace('230', '650').replace('205', '350')
        view = (
            '<svg id="detail" x="600" y="300" width="400" height="300" viewBox=".5 .1 .4 .6" '
            'preserveAspectRatio="none" overflow="hidden"><image x="0" y="0" width="1" height="1" '
            'href="../images/half.png" preserveAspectRatio="none"/></svg>'
        )
        hit, = self._warnings(label + view)
        self.assertEqual((hit['group_id'], hit['element_id']), ('route', 'detail'))
        self.assertEqual(self._warnings(view + label), [])
        self.assertEqual(self._warnings(label + view.replace('.5 .1', '.1 .1')), [])
        self.assertEqual(self._warnings(label + view.replace('.5 .1', '.5 -.3')), [])
        shifted = f'<g transform="translate(200 0)">{view}</g>'
        self.assertEqual(self._warnings(label + shifted), [])
        self.assertEqual(len(self._warnings(label.replace('650', '850') + shifted)), 1)

    def test_clipped_panorama_checks_the_painted_part_of_each_window(self) -> None:
        from svg_slide import Slide

        slide = Slide(project_path=self.page.parents[1])
        labels = slide.group("labels")
        labels.text(650, 340, 100, "Gap", size=16)
        labels.text(800, 475, 100, "Inside", size=16)
        slide.group("scene").photos(200, 300, 800, 400, "half.png", count=2, layout="slant", gap=50, bend=.4)
        slide.save(self.page)
        result = SVGQualityChecker().check_file(str(self.page))
        self.assertFalse(result['errors'])
        hits = [d["metrics"]["text"] for d in result["diagnostics"] if d["rule"] == "image_over_text"]
        self.assertEqual(hits, ["Inside"])

    def test_crop_stretch_compares_the_selected_region_after_scaling(self) -> None:
        def warnings(markup: str, *, canonical: bool = True):
            self.page.write_text(f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{markup}</svg>', encoding="utf-8")
            result = SVGQualityChecker(canonical_authoring=canonical).check_file(str(self.page))
            return [d for d in result.get("diagnostics", []) if d["rule"] == "image_stretch"]

        plain = self.picture.replace("xMidYMid meet", "none")
        self.assertEqual(warnings(self.picture), [])
        self.assertEqual(warnings(self.picture.replace("meet", "slice")), [])
        self.assertEqual(warnings(plain, canonical=False), [])
        self.assertEqual(warnings(f'<g opacity="0">{plain}</g>'), [])
        hit, = warnings(plain)
        self.assertAlmostEqual(hit["metrics"]["aspect_deviation"], .5)
        view = ('<svg id="detail" x="100" y="100" width="100" height="100" viewBox=".2 0 .5 1" '
                'preserveAspectRatio="none" overflow="hidden"><image x="0" y="0" width="1" height="1" '
                'href="../images/half.png" preserveAspectRatio="none"/></svg>')
        self.assertEqual(warnings(view), [])
        self.assertEqual(warnings(view.replace('width="100"', 'width="102"')), [])
        self.assertEqual(warnings(f'<g transform="rotate(20 150 150)">{view}</g>'), [])
        hit, = warnings(view.replace('width="100"', 'width="130"'))
        self.assertEqual(hit["element_id"], "detail")
        self.assertEqual(hit["metrics"]["visible_width"], 100)
        self.assertAlmostEqual(hit["metrics"]["aspect_deviation"], .3)

    def test_depth_foreground_cutout_exempts_partial_display_type_only(self) -> None:
        from PIL import Image

        # Build a transparent cutout whose opaque subject covers only the center band (x=40..60%).
        cutout = self.page.parents[1] / 'images' / 'subject_cutout.png'
        img = Image.new('RGBA', (200, 100), (0, 0, 0, 0))
        img.paste((30, 80, 140, 255), (85, 0, 120, 100))
        img.save(cutout)
        fg_pic = (
            '<image id="subject" data-pptx-depth-layer="foreground" x="100" y="100" width="400" height="200" '
            'href="../images/subject_cutout.png" preserveAspectRatio="xMidYMid meet"/>'
        )
        # Giant 80px display title partially crossed by cutout (~25% width) -> exempted cleanly.
        display = '<g id="hero"><text x="120" y="230" font-size="80" font-weight="bold">ALPINE</text></g>'
        self.assertEqual(self._warnings(display + fg_pic), [])
        # Also works when data-pptx-depth-layer="foreground" sits on the inner <image> inside a nested <svg> crop.
        nested_fg = (
            '<svg id="subject_crop" x="100" y="100" width="400" height="200" viewBox="0 0 400 200" overflow="hidden">'
            '<image data-pptx-depth-layer="foreground" x="0" y="0" width="400" height="200" '
            'href="../images/subject_cutout.png" preserveAspectRatio="xMidYMid meet"/></svg>'
        )
        self.assertEqual(self._warnings(display + nested_fg), [])
        # Without explicit data-pptx-depth-layer="foreground", still warns.
        self.assertEqual(len(self._warnings(display + fg_pic.replace(' data-pptx-depth-layer="foreground"', ''))), 1)
        # Small 20px body text crossed by the exact same cutout -> STILL warns (body copy protected!).
        body = '<g id="body"><text x="275" y="205" font-size="20">Caption</text></g>'
        self.assertEqual(len(self._warnings(body + fg_pic)), 1)
        # Opaque full-frame image with data-pptx-depth-layer="foreground" -> STILL warns (must have transparent cutout!).
        opaque = self.page.parents[1] / 'images' / 'opaque_box.png'
        Image.new('RGB', (200, 100), (30, 80, 140)).save(opaque)
        opaque_pic = (
            '<image id="box" data-pptx-depth-layer="foreground" x="100" y="100" width="400" height="200" '
            'href="../images/opaque_box.png" preserveAspectRatio="xMidYMid meet"/>'
        )
        self.assertEqual(len(self._warnings(display + opaque_pic)), 1)
        # Short display text almost completely buried (>=55% width covered) -> STILL warns.
        short_display = '<g id="num"><text x="280" y="230" font-size="80" font-weight="bold">I</text></g>'
        self.assertEqual(len(self._warnings(short_display + fg_pic)), 1)

    def test_inverse_transform_and_slice_use_the_displayed_region(self) -> None:
        rotated = f'<g transform="rotate(180 200 200)">{self.picture}</g>'
        self.assertEqual(self._warnings(self.label + rotated), [])
        self.assertEqual(len(self._warnings(self.label.replace('230', '125') + rotated)), 1)
        for anchor, expected in (('xMin', 0), ('xMax', 1)):
            picture = self.picture.replace('xMidYMid meet', f'{anchor}YMid slice')
            self.assertEqual(len(self._warnings(self.label + picture)), expected)


class MissingGlyphRiskTests(unittest.TestCase):
    def _check(self, body: str, family: str = 'Arial') -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / '01.svg'
            page.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="zh-CN" data-pptx-page-role="content" '
                f'font-family="{family}" font-size="20"><g id="copy" data-pptx-bounds="20 30 1100 200">'
                f'{body}</g></svg>', encoding='utf-8',
            )
            result = SVGQualityChecker(quick_generate=True).check_file(str(page))
            self.assertTrue(result['passed'], result['errors'])
            return result

    def test_risky_symbols_warn_once_per_page_for_common_fonts(self) -> None:
        symbols = '↗↘↖↙➔➜➝➞➡➢➣➤▸▹◂◃▪▫'
        for face in ('Microsoft YaHei', 'Calibri', 'Arial', 'Consolas'):
            with self.subTest(face=face):
                result = self._check(
                    f'<text x="50" y="100">{symbols}</text><text x="50" y="150">↗↗</text>', face,
                )
                warning, = result['diagnostics']
                self.assertEqual((warning['severity'], warning['rule']), ('warning', 'missing_glyph_risk'))
                self.assertEqual(warning['metrics']['symbols_by_font'], {face: sorted(symbols)})
                self.assertEqual(warning['message'].count('U+2197'), 1)
                self.assertIn('→ ← ↑ ↓', warning['fix_hint'])
                self.assertIn('g.icon(...)', warning['fix_hint'])

    def test_inherited_stack_inline_override_and_tail_use_exported_face(self) -> None:
        result = self._check(
            '<text x="50" y="100" font-family="微软雅黑">&#x2197;'
            '<tspan style="font-family:Consolas">↖</tspan>↘</text>'
            '<text x="50" y="150">▸</text>', 'Calibri, Microsoft YaHei',
        )
        warning, = result['diagnostics']
        self.assertEqual(warning['metrics']['symbols_by_font'], {
            'Microsoft YaHei': ['↗', '↘'], 'Consolas': ['↖'], 'Calibri': ['▸'],
        })

    def test_covered_style_and_unmeasured_specialist_face_are_exempt(self) -> None:
        from svg_to_pptx.drawingml.utils import get_font_advances

        with patch.dict(get_font_advances('Calibri', '700', 'italic'), {'↗': 1.0}):
            result = self._check(
                '<text x="50" y="100" font-weight="700">'
                '<tspan font-style="italic">↗</tspan><tspan font-family="Cambria Math">↖</tspan></text>',
                'Calibri',
            )
            self.assertEqual(result['warnings'], [])

    def test_common_copy_and_unpainted_symbols_are_quiet(self) -> None:
        result = self._check(
            '<metadata>↗</metadata><title>↘</title><desc>➢</desc>'
            '<defs><g id="unused"><text x="50" y="100">➔</text></g></defs>'
            '<text x="50" y="100">ABC 123 +-*/[] 中文，。、「日本語」한국어 · • … → ← ↑ ↓'
            '<tspan fill-opacity="0">↗</tspan><tspan fill="none">➤</tspan><tspan opacity="0">↘</tspan></text>',
        )
        self.assertEqual(result['warnings'], [])


class ReleaseQualityReceiptTests(unittest.TestCase):
    def _run_checker(self, project: Path | str, *flags: str, expected_exit: int = 0) -> str:
        argv = ['svg_quality_checker.py', str(project), *flags]
        log = io.StringIO()
        with patch.object(sys, 'argv', argv), redirect_stdout(log), self.assertRaises(SystemExit) as result:
            check_main()
        self.assertEqual(result.exception.code, expected_exit, log.getvalue())
        return log.getvalue()

    def _check(self, project: Path, *flags: str, expected_exit: int = 0) -> dict:
        log = self._run_checker(project, *flags, '--stage', 'final', '--json', expected_exit=expected_exit)
        self.assertIn('[SUMMARY]', log)
        self.assertIn('[REPORT]', log)
        report = project / 'validation' / 'svg_quality_report.json'
        return json.loads(report.read_text(encoding='utf-8'))

    def test_reflow_hints_pass_canonical_final_without_expanding_measured_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            page = project / 'svg_output' / '01.svg'
            slide = Slide(project_path=project)
            slide.group('copy').text(100, 100, 60, 'Wi-Fi 与网络的最新版本\n第二段', size=18)
            root = ET.parse(slide.save(page))
            text = root.find('.//{*}text')
            self.assertEqual(text.get('data-pptx-reflow-width'), '60')
            self.assertLess(float(root.find('{*}g').get('data-pptx-bounds').split()[2]), 60)
            self.assertIsNotNone(text.find("{*}tspan[@data-paragraph-join-space='1']"))
            self.assertIsNotNone(text.find("{*}tspan[@data-paragraph-soft-break='0']"))
            receipt = json.loads(self._run_checker(
                project, '--quick-generate', '--canonical-authoring', '--stage', 'final', '--receipt', 'json',
            ))
            self.assertEqual((receipt['blocking_count'], receipt['warning_count']), (0, 0), receipt)

    def test_typography_weighs_visible_characters_and_ranks_pages_with_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            pages = project / 'svg_output'
            pages.mkdir()
            for index, (size, content) in enumerate((
                ('14.67', '<tspan font-size="14.53">A&#x301;</tspan>B CDE'),
                ('14.67', '<tspan font-size="14.53">ABC</tspan>DEFG'),
                ('14', 'XYZ<tspan fill-opacity="0" font-size="5">Hidden</tspan>'),
                ('16', 'X' * 21),
                ('20', ' '),
            ), 1):
                (pages / f'{index:02}.svg').write_text(
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en-US" '
                    f'data-pptx-page-role="content" font-family="Arial" font-size="{size}">'
                    '<g id="copy" data-pptx-bounds="0 0 500 120">'
                    f'<text x="50" y="60">{content}</text></g></svg>',
                    encoding='utf-8',
                )
            receipt = json.loads(self._run_checker(project, '--quick-generate', '--receipt', 'json'))
            report = json.loads(Path(receipt['report_path']).read_text(encoding='utf-8'))
            self.assertEqual(receipt['warning_count'], 2, receipt['warning_summary'])
            warning, = receipt['warning_summary']
            self.assertEqual(warning['rule'], 'readability_small_text_ratio')
            self.assertEqual(warning['files'], ['02.svg', '03.svg'])
            self.assertEqual(receipt['typography'], report['typography'])
            self.assertEqual(receipt['typography'], {
                'total_visible_chars': 36, 'p10_pt': 10.9, 'p50_pt': 12.0, 'p90_pt': 12.0,
                'pct_below_11pt': 19.4, 'pct_below_12pt': 41.7,
                'by_category': {'body': {'pct_chars': 100.0, 'p50_pt': 12.0}},
                'smallest_slides': [
                    {'slide': '03.svg', 'p50_pt': 10.5, 'pct_below_11pt': 100.0, 'visible_chars': 3},
                    {'slide': '02.svg', 'p50_pt': 11.0, 'pct_below_11pt': 42.9, 'visible_chars': 7},
                    {'slide': '01.svg', 'p50_pt': 11.0, 'pct_below_11pt': 20.0, 'visible_chars': 5},
                ],
                'densest_slides': [
                    {'slide': '04.svg', 'visible_chars': 21, 'p50_pt': 12.0},
                    {'slide': '02.svg', 'visible_chars': 7, 'p50_pt': 11.0},
                    {'slide': '01.svg', 'visible_chars': 5, 'p50_pt': 11.0},
                ],
            })
            log = self._run_checker(project, '--quick-generate')
            self.assertEqual(log.count('Typography (pt):'), 1)
            self.assertIn('P10=10.9 P50=12.0 P90=12.0 | <11pt=19.4% <12pt=41.7%', log)

    def test_native_and_unexpanded_chart_labels_do_not_mask_small_body_copy(self) -> None:
        for marker in ('data-pptx-replace-with="chart"', 'data-pptx-visual-spec="1"'):
            with self.subTest(marker=marker):
                root = _parse_svg(
                    f'<g id="sales" {marker}><g font-size="24"><text x="50" y="70">{"x" * 60}</text></g></g>'
                    f'<text x="50" y="200" font-size="15">{"a" * 40}</text>',
                    view_box='0 0 1280 720',
                )
                # Isolate size classification from native payload validation and stub expansion.
                counts, body, authored_body, _ = SVGQualityChecker()._record_typography(root, Path('01.svg'))
                self.assertEqual(counts, {18.0: 60, 11.2: 40})
                self.assertEqual(body, {11.2: 40})
                self.assertEqual(authored_body, {11.25: 40})

    def test_unexpanded_diagram_is_a_blocking_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / '01.svg'
            page.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" data-pptx-page-role="content">'
                '<g id="flow" data-pptx-bounds="80 120 960 360" data-pptx-diagram="1">'
                '<metadata type="application/json">{"kind":"sequence"}</metadata></g></svg>',
                encoding='utf-8',
            )
            result = SVGQualityChecker(quick_generate=True).check_file(str(page))
            self.assertFalse(result['passed'])
            issue, = [d for d in result['diagnostics'] if d['rule'] == 'unexpanded_diagram']
            self.assertEqual((issue['severity'], issue['element_id']), ('error', 'flow'))
            self.assertIn('data-pptx-diagram', issue['message'])
            self.assertIn('diagram_fragment_svg.py expand', issue['fix_hint'])

    def test_flat_swiss_deck_has_no_visual_craft_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            pages = project / 'svg_output'
            pages.mkdir()
            for index in range(1, 9):
                (pages / f'{index:02}.svg').write_text(
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en-US" '
                    'data-pptx-page-role="content" font-family="Arial">'
                    '<rect width="1280" height="720" fill="#FFFFFF"/>'
                    '<g id="title" data-pptx-bounds="72 90 1000 160">'
                    '<rect x="72" y="90" width="1000" height="8" fill="#E32119"/>'
                    f'<text x="72" y="210" font-size="88" fill="#111111">Solar / {index:02}</text>'
                    '</g></svg>',
                    encoding='utf-8',
                )
            report = self._check(project, '--quick-generate')
            self.assertNotIn('deck_flat_visual_craft', {d['rule'] for d in report['diagnostics']})
            self.assertEqual(report['summary']['warnings'], 0, report['diagnostics'])
            carriers = report['carrier_receipt']
            self.assertEqual(carriers['pages'], 8)
            self.assertEqual(carriers['totals']['text_elements'], 8)
            self.assertEqual(carriers['framing']['content_pages'], 8)
            self.assertEqual(carriers['framing']['shared_top_header_pages'], 0)
            self.assertEqual(carriers['framing']['non_rect_visual_pages'], 0)
            for key in ('image_placements', 'gradient_uses', 'filter_uses'):
                self.assertEqual(carriers['totals'][key], 0, key)

    def test_repeated_top_headers_are_reported_without_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            pages = project / 'svg_output'
            pages.mkdir()
            for i in range(1, 9):
                (pages / f'{i:02}.svg').write_text(
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en-US" '
                    'data-pptx-page-role="content" font-family="Arial">'
                    '<g id="title" data-pptx-bounds="72 40 1000 90">'
                    f'<text x="80" y="95" font-size="32">Solar {i}</text></g></svg>',
                    encoding='utf-8',
                )
            log = self._run_checker(project, '--quick-generate', '--stage', 'final')
            self.assertIn('Files with warnings: 0', log)
            self.assertIn('shared top header 8/8 content pages', log)
            self.assertIn('non-rectangular visual pages 0', log)

    def test_help_distinguishes_compact_receipt_from_full_diagnostics(self) -> None:
        help_text = self._run_checker('--help')
        self.assertIn('--receipt json prints only a compact receipt with report_path', help_text)
        self.assertIn('diagnostics from the full JSON report at report_path', help_text)

    def test_compact_receipt_writes_exportable_report_and_keeps_early_separate(self) -> None:
        with tempfile.TemporaryDirectory(prefix="deck's receipt ") as tmp:
            project = Path(tmp)
            page = project / 'svg_output' / '01.svg'
            page.parent.mkdir()
            page.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
                'lang="en-US" data-pptx-page-role="cover" font-family="Arial">'
                '<g id="heading" data-pptx-bounds="0 0 300 100" fill="#123456">'
                '<text x="10" y="60" font-size="24" fill="#123456">Text</text></g></svg>',
                encoding='utf-8',
            )
            flags = ('--quick-generate', '--canonical-authoring', '--receipt', 'json')
            log = self._run_checker(project, *flags)
            self.assertEqual(len(log.splitlines()), 1)
            receipt = json.loads(log)
            report = project / 'validation' / 'svg_quality_report.json'
            self.assertEqual(Path(receipt['report_path']), report.resolve())
            payload = json.loads(report.read_text(encoding='utf-8'))
            self.assertTrue(payload['source_fingerprint'])
            self.assertEqual(receipt['stage'], 'final')
            self.assertEqual(receipt['status'], 'passed')
            self.assertIs(receipt['ok'], True)
            self.assertEqual(receipt['files_checked'], 1)
            self.assertEqual(receipt['blocking_count'], 0)
            self.assertEqual(receipt['blocking'], [])
            self.assertNotIn('files', receipt)
            self.assertNotIn('diagnostics', receipt)
            self.assertEqual(receipt['carriers']['pages'], 1)
            self.assertEqual(receipt['carriers']['pages_with']['studies'], 0)
            self.assertEqual(receipt['carriers']['studies'], {'pages': 0, 'handles': []})
            for name in ('icons', 'preset_shapes'):
                self.assertEqual(receipt['carriers']['totals'][name], 0)
            for name in ('chart', 'table'):
                self.assertEqual(receipt['carriers']['native_objects'][name], 0)
            self.assertNotIn('filter_uses', receipt['carriers']['totals'])
            self.assertNotIn('formula_block', receipt['carriers']['native_objects'])
            framing = receipt['carriers']['framing']
            for name in ('content_pages', 'shared_top_header_pages', 'non_rect_visual_pages'):
                self.assertEqual(framing[name], 0)
            self.assertEqual(receipt['warning_count'], payload['categories']['introduced']['count'])
            self.assertIsInstance(receipt['warning_summary'], list)
            self.assertEqual(
                sum(item['count'] for item in receipt['warning_summary']),
                receipt['warning_count'],
            )
            self.assertTrue(
                all(
                    {'rule', 'repair_kind', 'count', 'files', 'sample'} <= set(item)
                    for item in receipt['warning_summary']
                )
            )
            self.assertGreater(receipt['mechanical_auto_count'], 0)
            command = shlex.split(receipt['mechanical_fix_cmd'])
            self.assertEqual(command[2:], [str(project), *flags, '--fix-mechanical'])
            code, log = self._export(project, project / 'deck.pptx', '--quick-generate')
            self.assertEqual(code, 0, log)
            self.assertIn('quality_gate=passed', log)

            page.write_text('<svg>', encoding='utf-8')
            failed = json.loads(self._run_checker(project, *flags, '--json', '--stage', 'early', expected_exit=1))
            self.assertEqual(failed['stage'], 'early')
            self.assertIs(failed['ok'], False)
            self.assertEqual(failed['status'], 'failed')
            early = report.with_name('svg_quality_early_report.json')
            self.assertEqual(Path(failed['report_path']), early.resolve())
            self.assertEqual(json.loads(report.read_text(encoding='utf-8')), payload)
            self.assertEqual(failed['mechanical_auto_count'], 0)
            self.assertIsNone(failed['mechanical_fix_cmd'])
            self.assertGreater(failed['blocking_count'], 0)
            self.assertEqual(sum(item['count'] for item in failed['blocking']), failed['blocking_count'])
            self.assertEqual(failed['blocking'][0]['file'], '01.svg')
            self.assertTrue(all(failed['blocking'][0][key] for key in ('rule', 'message', 'fix_hint')))
            self.assertEqual(json.loads(early.read_text(encoding='utf-8'))['stage'], 'early')

    @staticmethod
    def _warning_project(project: Path, *, declare_mode: bool, label: str = '') -> None:
        page = project / 'svg_output' / '01.svg'
        page.parent.mkdir(parents=True)
        page.write_text(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en-US">'
            '<g id="module" data-pptx-bounds="10 10 120 100">'
            '<rect x="10" y="10" width="120" height="100" fill="#112233"/>'
            f'<text x="20" y="70" fill="#ffffff" font-size="20">{label}</text></g></svg>',
            encoding='utf-8',
        )
        structure = '## pptx_structure\n- mode: flat\n' if declare_mode else ''
        (project / 'spec_lock.md').write_text(
            '<!-- ppt-master-schema: spec-lock/v1 -->\n## canvas\n- viewBox: 0 0 1280 720\n'
            f'{structure}## typography\n- title: 36\n- body: 20\n- font_family: Arial\n'
            '## colors\n- accent: #112233\n',
            encoding='utf-8',
        )

    def test_compact_receipt_counts_project_and_page_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self._warning_project(project, declare_mode=False)
            receipt = json.loads(self._run_checker(project, '--receipt', 'json'))
            report = json.loads(Path(receipt['report_path']).read_text(encoding='utf-8'))
            introduced = report['categories']['introduced']
            issue = next(item for item in introduced['issues'] if item.get('scope') == 'pptx_structure')
            self.assertIn('pptx_structure.mode', issue['message'])
            self.assertTrue(receipt['ok'])
            self.assertEqual(receipt['typography'], {
                'total_visible_chars': 0, 'p10_pt': None, 'p50_pt': None, 'p90_pt': None,
                'pct_below_11pt': 0.0, 'pct_below_12pt': 0.0,
                'smallest_slides': [], 'densest_slides': [],
            })
            summary = receipt['warning_summary']
            self.assertEqual(receipt['warning_count'], introduced['count'])
            self.assertEqual(sum(item['count'] for item in summary), receipt['warning_count'])
            structure = next(item for item in summary if item['rule'] == 'pptx_structure')
            self.assertEqual(structure['count'], 1)
            self.assertEqual(structure['files'], [])
            self.assertEqual(structure['sample'], issue['message'])
            role = next(item for item in summary if item['rule'] == 'page_role')
            self.assertEqual(role['files'], ['01.svg'])

    def test_compact_receipt_all_distinguishes_same_named_pages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('alpha', 'bravo'):
                self._warning_project(root / name, declare_mode=True, label=name)
            with patch('svg_quality.cli._default_json_report_path', return_value=root / 'report.json'):
                receipt = json.loads(self._run_checker('--all', tmp, '--receipt', 'json'))
            summary = receipt['warning_summary']
            self.assertEqual(sum(item['count'] for item in summary), receipt['warning_count'])
            role = next(item for item in summary if item['rule'] == 'page_role')
            self.assertEqual(role['count'], 2)
            self.assertEqual(role['files'], ['alpha/01.svg', 'bravo/01.svg'])
            self.assertEqual(receipt['typography']['total_visible_chars'], 10)
            self.assertEqual([row['slide'] for row in receipt['typography']['densest_slides']], role['files'])

    def test_compact_receipt_reports_input_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / 'svg_output').mkdir()
            for stage in ('early', 'final'):
                log = self._run_checker(project, '--stage', stage, '--receipt=json', expected_exit=1)
                receipt = json.loads(log)
                self.assertEqual(receipt['files_checked'], 0)
                self.assertEqual(receipt['blocking'][0]['rule'], 'input')
                self.assertTrue(Path(receipt['report_path']).is_file())

    def test_json_output_overrides_text_mode_but_keeps_the_machine_gate_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self._script_assets(project, quick=True)
            gate = project / 'validation' / 'svg_quality_report.json'
            custom = project / 'other' / 'report.json'
            flags = ('--quick-generate', '--canonical-authoring', '--json-output', str(custom))
            legacy = self._run_checker(project, *flags, '--receipt', 'text', '--json')
            self.assertIn('[SUMMARY]', legacy)
            self.assertTrue(custom.is_file())
            self.assertFalse(gate.exists())
            receipt = json.loads(self._run_checker(project, *flags, '--receipt', 'json'))
            self.assertEqual(Path(receipt['report_path']), gate.resolve())
            self.assertEqual(custom.read_bytes(), gate.read_bytes())

    @staticmethod
    def _export(project: Path, output: Path, *flags: str) -> tuple[int, str]:
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            code = export_main([str(project), *flags, '-o', str(output)])
        return code, log.getvalue()

    @staticmethod
    def _script_assets(project: Path, *, quick: bool = False) -> None:
        from PIL import Image

        images = project / 'images'
        images.mkdir()
        for name in ('map.png', 'detail.jpg'):
            Image.new('RGB', (100, 100)).save(images / name)
        (images / 'land.svg').write_text(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 100 100"><path d="M0 0L100 100L0 100Z"/></svg>',
            encoding='utf-8',
        )
        page = project / 'svg_output' / '01.svg'
        page.parent.mkdir()
        page.write_text(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en-US" '
            'data-pptx-page-role="cover">'
            '<g id="maps" data-pptx-bounds="50 50 700 100">'
            '<image x="50" y="50" width="100" height="100" href="../images/map.png" '
            'preserveAspectRatio="xMidYMid slice"/>'
            '<image x="250" y="50" width="100" height="100" href="../images/detail.jpg"/>'
            '<image x="450" y="50" width="100" height="100" href="../images/land.svg"/>'
            '<svg x="650" y="50" width="100" height="100" viewBox="0.25 0.25 0.5 0.5" '
            'preserveAspectRatio="none" overflow="hidden">'
            '<image x="0" y="0" width="1" height="1" href="../images/land.svg" '
            'preserveAspectRatio="none"/></svg></g></svg>',
            encoding='utf-8',
        )
        if quick:
            return
        (project / 'design_spec.md').write_text(
            '<!-- ppt-master-schema: design-spec/v1 -->\n## VIII. Image Resource List\n'
            '| Filename | Type | Acquire Via | Status | Crop Policy |\n|---|---|---|---|---|\n'
            '| map.png | Map | script | Rendered | adaptive |\n'
            '| detail.jpg | Map | script | Rendered | adaptive |\n'
            '| land.svg | Map | script | Rendered | no-crop |\n'
            '| pending.svg | Map | placeholder | Placeholder | no-crop |\n'
            '## IX. Content Outline\n### Slide 01\n'
            '- Audience move: Locate sites\n- Relationships: none\n',
            encoding='utf-8',
        )
        (project / 'spec_lock.md').write_text(
            '<!-- ppt-master-schema: spec-lock/v1 -->\n## canvas\n- viewBox: 0 0 1280 720\n'
            '## communication\n- audience: Readers\n- objective: Locate sites\n'
            '- core_message: Locations\n## pptx_structure\n- mode: flat\n'
            '## typography\n- title: 36\n- body: 20\n- font_family: Arial\n'
            '## colors\n- accent: #112233\n## images\n'
            '- map: images/map.png | source=script | crop=adaptive\n'
            '- detail: images/detail.jpg | source=script | crop=adaptive\n'
            '- land: images/land.svg | source=script | crop=no-crop\n'
            '- pending: images/pending.svg | source=placeholder | crop=no-crop\n',
            encoding='utf-8',
        )

    def test_script_images_export_without_ai_or_web_manifests(self) -> None:
        for flags in ([], ['--quick-generate']):
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                self._script_assets(project, quick=bool(flags))
                self._check(project, *flags, '--canonical-authoring')
                output = project / 'release.pptx'
                code, log = self._export(project, output, *flags)
                self.assertEqual(code, 0, log)
                with ZipFile(output) as package:
                    media = {
                        Path(f).suffix for f in package.namelist() if f.startswith('ppt/media/')
                    }
                    self.assertEqual(media, {'.png', '.jpg', '.svg'})

    def test_script_images_reject_nonterminal_and_wrong_terminal_statuses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self._script_assets(project)
            spec = project / 'design_spec.md'
            original = spec.read_text(encoding='utf-8')
            for status, expected in (
                ('Pending', 'planned_image_not_terminal'),
                ('Failed', 'planned_image_not_terminal'),
                ('Generated', 'planned_image_status_mismatch'),
                ('Sourced', 'planned_image_status_mismatch'),
                ('Existing', 'planned_image_status_mismatch'),
                ('Placeholder', 'planned_image_status_mismatch'),
                ('Other', 'planned_image_invalid_status'),
            ):
                with self.subTest(status=status):
                    spec.write_text(original.replace('Rendered', status, 1), encoding='utf-8')
                    report = self._check(project, expected_exit=1)
                    issues = report['project_issues']['illustration']
                    self.assertEqual([issue['kind'] for issue in issues], [expected])

    def test_script_images_require_matching_lock_files_and_unstretched_details(self) -> None:
        for name, before, after, expected in (
            ('spec_lock.md', 'source=script', 'source=user', 'locked_image_source_mismatch'),
            ('spec_lock.md', 'crop=adaptive', 'crop=no-crop', 'locked_image_crop_mismatch'),
            ('spec_lock.md', '- pending:', 'pending:', 'planned_image_missing_lock'),
            ('design_spec.md', 'placeholder | Placeholder', 'script | Rendered', 'locked_image_file_missing'),
            ('svg_output/01.svg', '0.5 0.5', '0.4 0.5', 'no_crop_image_fit_mismatch'),
        ):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                self._script_assets(project)
                path = project / name
                original = path.read_text(encoding='utf-8')
                path.write_text(original.replace(before, after, 1), encoding='utf-8')
                report = self._check(project, expected_exit=1)
                issues = report['project_issues']['illustration']
                self.assertIn(expected, [issue['kind'] for issue in issues])

    def test_script_images_keep_explicit_web_attribution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self._script_assets(project)
            item = {
                'filename': 'map.png', 'license_tier': 'attribution-required',
                'author': 'Atlas', 'license_name': 'CC BY 4.0',
                'attribution_text': 'Atlas CC BY 4.0',
            }
            manifest = project / 'images' / 'image_sources.json'
            manifest.write_text(json.dumps({'items': [item]}), encoding='utf-8')
            report = self._check(project, expected_exit=1)
            errors = report['files'][0]['errors']
            self.assertTrue(any('Missing image-specific inline attribution' in e for e in errors))
            page = project / 'svg_output' / '01.svg'
            credit = '<text x="50" y="220" font-size="20">Atlas CC BY 4.0</text>'
            original = page.read_text(encoding='utf-8')
            page.write_text(original.replace('</g>', f'</g>{credit}'), encoding='utf-8')
            self._check(project)

    def _derivative_project(
        self,
        project: Path,
        *,
        acquire: str = 'user',
        status: str = 'Existing',
        kind: str = 'Photo',
        crop: str = 'adaptive',
        alongside: bool = False,
        treatment: tuple[str, ...] = ('--brightness', '0.8'),
    ) -> None:
        """Plan only the original, then treat it at authoring time."""
        from PIL import Image

        images = project / 'images'
        images.mkdir()
        with Image.new('RGB', (320, 200), 'orange') as photo:
            photo.save(images / 'photo.png')
        if acquire == 'web':
            original = {
                'filename': 'photo.png', 'author': 'Atlas', 'license_name': 'CC BY 4.0',
                'license_tier': 'attribution-required', 'attribution_required': True,
                'attribution_text': 'photo.png — Atlas CC BY 4.0',
            }
            (images / 'image_sources.json').write_text(json.dumps({'items': [original]}), encoding='utf-8')
        (project / 'design_spec.md').write_text(
            '<!-- ppt-master-schema: design-spec/v1 -->\n## VIII. Image Resource List\n'
            '| Filename | Type | Acquire Via | Status | Crop Policy | Reference |\n'
            '|---|---|---|---|---|---|\n'
            f'| photo.png | {kind} | {acquire} | {status} | {crop} | Original |\n'
            '## IX. Content Outline\n### Slide 01\n- Audience move: Look\n- Relationships: none\n',
            encoding='utf-8',
        )
        lock_image = '' if kind == 'Source' else (
            f'## images\n- photo: images/photo.png | source={acquire} | crop={crop}\n'
        )
        (project / 'spec_lock.md').write_text(
            '<!-- ppt-master-schema: spec-lock/v1 -->\n## canvas\n- viewBox: 0 0 1280 720\n'
            '## communication\n- audience: Readers\n- objective: Look\n- core_message: Photo\n'
            '## pptx_structure\n- mode: flat\n## typography\n- title: 36\n- body: 20\n'
            '- font_family: Arial\n## colors\n- accent: #112233\n' + lock_image,
            encoding='utf-8',
        )
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            code = image_treat.main([str(project), 'photo.png', '--output', 'treated.png', *treatment])
        self.assertEqual(code, 0, log.getvalue())
        page = project / 'svg_output' / '01.svg'
        page.parent.mkdir()
        extra = (
            '<image x="250" y="50" width="160" height="100" href="../images/photo.png"/>'
            if alongside else ''
        )
        page.write_text(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en-US" data-pptx-page-role="cover">'
            '<g id="photos" data-pptx-bounds="50 50 360 100">'
            '<image x="50" y="50" width="160" height="100" href="../images/treated.png" '
            f'preserveAspectRatio="xMidYMid meet"/>{extra}</g></svg>',
            encoding='utf-8',
        )

    def _image_errors(self, project: Path) -> dict[str, str]:
        report = self._check(project, expected_exit=1)
        return {issue['kind']: issue['message'] for issue in report['project_issues']['illustration']}

    def test_default_derivative_replaces_or_accompanies_its_original(self) -> None:
        for acquire, status, kind, alongside in (
            ('user', 'Existing', 'Photo', False),
            ('user', 'Existing', 'Photo', True),
            ('ai', 'Generated', 'Source', False),
            ('script', 'Rendered', 'Map', False),
            ('slice', 'Generated', 'Illustration', False),
        ):
            with self.subTest(acquire=acquire, alongside=alongside), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                self._derivative_project(project, acquire=acquire, status=status, kind=kind, alongside=alongside)
                self._check(project, '--canonical-authoring')

    def test_default_export_embeds_the_unlisted_focal_crop_and_preserves_planning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self._derivative_project(project, treatment=('--crop-aspect', '1:1', '--focal', '1,0'))
            planning = [project / name for name in ('design_spec.md', 'spec_lock.md')]
            before = [path.read_bytes() for path in planning]
            self.assertTrue(all(b'treated.png' not in data for data in before))
            self._check(project, '--canonical-authoring')
            output = project / 'release.pptx'
            code, log = self._export(project, output)
            self.assertEqual(code, 0, log)
            with ZipFile(output) as package:
                media = [package.read(f) for f in package.namelist() if f.startswith('ppt/media/')]
            self.assertEqual(media, [(project / 'images' / 'treated.png').read_bytes()])
            self.assertEqual([path.read_bytes() for path in planning], before)

    def test_no_crop_derivatives_allow_tone_blur_and_fit_but_block_focal_crop(self) -> None:
        for kind in ('Photo', 'Source'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                self._derivative_project(
                    project, kind=kind, crop='no-crop',
                    treatment=('--blur', '2', '--brightness', '0.7', '--contrast', '1.1',
                               '--duotone', '#112233', '#FFFFFF', '--fit', '160x100'),
                )
                self._check(project)
            with self.subTest(kind=kind, crop=True), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                self._derivative_project(
                    project, kind=kind, crop='no-crop', treatment=('--blur', '1', '--crop-aspect', '1:1'),
                )
                errors = self._image_errors(project)
                self.assertEqual(set(errors), {'planned_image_no_crop_violation'})
                for token in ('treated.png', 'photo.png', '--crop-aspect', 'no-crop'):
                    self.assertIn(token, errors['planned_image_no_crop_violation'])

    def test_no_crop_derivative_needs_its_own_complete_placement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self._derivative_project(project, crop='no-crop', alongside=True)
            page = project / 'svg_output' / '01.svg'
            svg = page.read_text(encoding='utf-8')
            page.write_text(svg.replace('xMidYMid meet', 'xMidYMid slice'), encoding='utf-8')
            self.assertIn('no_crop_image_fit_mismatch', self._image_errors(project))
            page.write_text(svg.replace('xMidYMid meet"', 'xMidYMid meet" overflow="hidden"'), encoding='utf-8')
            self.assertIn('no_crop_image_clipped', self._image_errors(project))

    def test_either_crop_policy_blocks_a_treated_crop_even_when_the_two_disagree(self) -> None:
        for name in ('design_spec.md', 'spec_lock.md'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                self._derivative_project(project, treatment=('--crop-aspect', '3:4'))
                path = project / name
                path.write_text(path.read_text(encoding='utf-8').replace('adaptive', 'no-crop'), encoding='utf-8')
                errors = self._image_errors(project)
                self.assertIn('locked_image_crop_mismatch', errors)
                self.assertIn('planned_image_no_crop_violation', errors)

    def test_web_derivatives_require_visible_author_and_license_on_the_placing_slide(self) -> None:
        for kind, alongside in (('Photo', False), ('Photo', True), ('Source', False)):
            with self.subTest(kind=kind, alongside=alongside), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                self._derivative_project(project, acquire='web', status='Sourced', kind=kind, alongside=alongside)
                report = self._check(project, expected_exit=1)
                self.assertEqual(report['project_issues']['illustration'], [])
                errors = report['files'][0]['errors']
                self.assertTrue(any('inline attribution' in e and 'treated.png' in e for e in errors), errors)
                page = project / 'svg_output' / '01.svg'
                svg = page.read_text(encoding='utf-8')
                credit = '<text x="50" y="220" font-size="20">Atlas CC BY 4.0</text>'
                page.write_text(svg.replace('</svg>', f'{credit}</svg>'), encoding='utf-8')
                self._check(project)
                manifest = project / 'images' / 'image_sources.json'
                data = json.loads(manifest.read_text(encoding='utf-8'))
                data['items'][1].update(license_tier='no-attribution', attribution_required=False)
                manifest.write_text(json.dumps(data), encoding='utf-8')
                self.assertIn('svg_image_missing_spec', self._image_errors(project))

    def test_unapproved_or_invalid_lineage_never_consumes_a_planned_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self._derivative_project(project)
            manifest = project / 'images' / 'image_sources.json'
            original, = json.loads(manifest.read_text(encoding='utf-8'))['items']
            manifest.rename(project / 'saved.json')
            self.assertIn('svg_image_missing_spec', self._image_errors(project))
            for items in (
                [],
                [{'filename': 'treated.png'}],
                [dict(original, derived_from='other.png')],
                [dict(original, derived_from='../photo.png')],
                [dict(original, derived_from='treated.png')],
                [dict(original, derived_from=['photo.png'])],
                [dict(original, treatments=[])],
                [dict(original, treatments='blur')],
                [dict(original, treatments=[{}])],
                [dict(original, treatments=[{'operation': 'unknown'}])],
                [original, dict(original, filename='TREATED.PNG')],
                [original, {'filename': 'photo.png', 'derived_from': 'treated.png'}],
                [original, {'filename': 'photo.png', 'derived_from': 'unapproved.png'}],
            ):
                with self.subTest(items=items):
                    manifest.write_text(json.dumps({'items': items}), encoding='utf-8')
                    errors = self._image_errors(project)
                    self.assertIn('svg_image_missing_spec', errors)

    def test_derivative_requires_a_terminal_original_and_lock_for_placed_parents(self) -> None:
        for name, before, after, expected in (
            ('design_spec.md', 'Existing', 'Pending', 'planned_image_not_terminal'),
            ('design_spec.md', 'Existing', 'Generated', 'planned_image_status_mismatch'),
            ('design_spec.md', 'Original', 'Derived from base.png; treatment=fit', 'svg_image_missing_spec'),
            ('design_spec.md', 'Photo', 'Illustration Sheet', 'sheet_in_lock'),
            ('spec_lock.md', '- photo:', 'photo:', 'planned_image_missing_lock'),
        ):
            with self.subTest(after=after), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                self._derivative_project(project)
                path = project / name
                path.write_text(path.read_text(encoding='utf-8').replace(before, after), encoding='utf-8')
                errors = self._image_errors(project)
                self.assertIn('svg_image_missing_spec', errors)
                self.assertIn(expected, errors)

    def test_user_image_pool_allows_unused_assets_and_on_the_fly_geo_map(self) -> None:
        import geo_map

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self._derivative_project(project)
            # Replace treated.png with a second pool photo unused + on-the-fly geo_map SVG
            map_path = project / 'images' / 'world_map.svg'
            rc = geo_map.main([
                '--source', 'natural-earth',
                '--size', '640x320',
                '--svg-out', str(map_path),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(map_path.is_file())
            page = project / 'svg_output' / '01.svg'
            page.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
                'data-pptx-page-role="content" font-family="Arial">'
                '<rect width="1280" height="720" fill="#FFFFFF"/>'
                '<g id="map" data-pptx-bounds="80 80 640 320">'
                '<image href="../images/world_map.svg" x="80" y="80" width="640" height="320" '
                'preserveAspectRatio="xMidYMid meet"/></g></svg>',
                encoding='utf-8',
            )
            # Both unused user/Existing photo.png and on-the-fly geo_map world_map.png pass cleanly.
            self._check(project)

            # A user/Existing photo marked Images (binding) in §IX IS still enforced.
            spec = project / 'design_spec.md'
            original_spec = spec.read_text(encoding='utf-8')
            spec.write_text(
                original_spec + "- **Images (binding)**: images/photo.png\n",
                encoding='utf-8',
            )
            self.assertIn('locked_image_unreferenced', self._image_errors(project))
            spec.write_text(original_spec, encoding='utf-8')

            # Acquired ai/Generated rows still enforce locked_image_unreferenced if unused.
            lock = project / 'spec_lock.md'
            spec.write_text(
                spec.read_text(encoding='utf-8').replace('| user | Existing |', '| ai | Generated |'),
                encoding='utf-8',
            )
            lock.write_text(
                lock.read_text(encoding='utf-8').replace('source=user', 'source=ai'),
                encoding='utf-8',
            )
            self.assertIn('locked_image_unreferenced', self._image_errors(project))

    def test_source_still_requires_a_declared_or_used_child_and_cannot_be_placed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self._derivative_project(project, kind='Source')
            page = project / 'svg_output' / '01.svg'
            svg = page.read_text(encoding='utf-8')
            page.write_text(svg.replace('treated.png', 'photo.png'), encoding='utf-8')
            errors = self._image_errors(project)
            self.assertIn('source_referenced', errors)
            self.assertIn('source_without_derivative', errors)
            self.assertIn('svg_image_missing_spec', errors)

    def test_legacy_explicit_derivative_still_closes_without_a_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            self._derivative_project(project, kind='Source')
            (project / 'images' / 'image_sources.json').rename(project / 'saved.json')
            spec = project / 'design_spec.md'
            row = '| treated.png | Photo | user | Existing | adaptive | Derived from photo.png; treatment=blur |\n'
            spec.write_text(spec.read_text(encoding='utf-8').replace('## IX.', row + '## IX.'), encoding='utf-8')
            with (project / 'spec_lock.md').open('a', encoding='utf-8') as handle:
                handle.write('## images\n- child: images/treated.png | source=user | crop=adaptive\n')
            self._check(project)

    def test_derivative_must_resolve_exclusively_to_a_regular_file_under_project_images(self) -> None:
        for case in ('missing', 'wrong-directory', 'mixed', 'linked-file', 'linked-manifest', 'linked-images'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                self._derivative_project(project)
                images = project / 'images'
                output = images / 'treated.png'
                if case == 'missing':
                    output.rename(project / 'saved.png')
                elif case == 'wrong-directory':
                    (project / 'treated.png').write_bytes(output.read_bytes())
                    page = project / 'svg_output' / '01.svg'
                    svg = page.read_text(encoding='utf-8').replace('../images/treated.png', '../treated.png')
                    page.write_text(svg, encoding='utf-8')
                elif case == 'mixed':
                    page = project / 'svg_output' / '01.svg'
                    extra = '<image href="../missing/treated.png" x="250" y="50" width="160" height="100"/>'
                    svg = page.read_text(encoding='utf-8').replace('</g>', extra + '</g>')
                    page.write_text(svg, encoding='utf-8')
                else:
                    path = {
                        'linked-file': output,
                        'linked-manifest': images / 'image_sources.json',
                        'linked-images': images,
                    }[case]
                    target = path.rename(project / 'relocated')
                    path.symlink_to(target, target_is_directory=target.is_dir())
                self.assertIn('svg_image_missing_spec', self._image_errors(project))

    def test_default_and_quick_exports_require_a_canonical_final_receipt(self) -> None:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US"{role}>'
            '<g id="module"{bounds}><rect x="50" y="50" width="100" height="100" fill="#112233"/></g>'
            '</svg>'
        )
        for flags in ([], ['--quick-generate']):
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                page = project / 'svg_output' / '01.svg'
                page.parent.mkdir()
                page.write_text(svg.format(role='', bounds=''), encoding='utf-8')
                if not flags:
                    (project / 'spec_lock.md').write_text(
                        '<!-- ppt-master-schema: spec-lock/v1 -->\n# Execution Lock\n'
                        '\n## canvas\n- viewBox: 0 0 1280 720\n'
                        '\n## pptx_structure\n- mode: flat\n'
                        '\n## typography\n- title: 36\n- body: 20\n- font_family: Arial\n'
                        '\n## colors\n- accent: #112233\n', encoding='utf-8',
                    )
                report = project / 'validation' / 'svg_quality_report.json'
                output = project / 'release.pptx'
                receipt = self._check(project, *flags)
                self.assertIs(receipt['canonical_authoring'], False)
                self.assertEqual(receipt['categories']['blocking']['count'], 0)
                legacy = receipt.copy()
                del legacy['canonical_authoring']
                for case, replacement in (
                    ('checker', None),
                    ('legacy', legacy),
                    ('non-boolean', {**receipt, 'canonical_authoring': 1}),
                ):
                    with self.subTest(receipt=case):
                        if replacement is not None:
                            report.write_text(json.dumps(replacement), encoding='utf-8')
                        code, log = self._export(project, output, *flags)
                        self.assertNotEqual(code, 0)
                        self.assertIn('non-canonical', log)
                        recheck = ' '.join([*flags, '--canonical-authoring', '--stage', 'final', '--receipt', 'json'])
                        self.assertIn(recheck, log)
                        self.assertFalse(output.exists())

                page.write_text(svg.format(
                    role=' data-pptx-page-role="cover"', bounds=' data-pptx-bounds="50 50 100 100"',
                ), encoding='utf-8')
                receipt = self._check(project, *flags, '--canonical-authoring')
                self.assertIs(receipt['canonical_authoring'], True)
                code, log = self._export(project, output, *flags)
                self.assertEqual(code, 0, log)
                self.assertIn('quality_gate=passed', log)
                self.assertTrue(output.is_file())


class LeadingInlineRunParagraphTests(unittest.TestCase):
    def test_first_line_opening_with_an_inline_run_is_a_paragraph(self) -> None:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            '<text x="460" y="318" font-size="18">'
            '<tspan font-weight="bold">Trigger</tspan> — already chronically absent'
            '<tspan x="460" dy="26"><tspan font-weight="bold">Action</tspan> — case review</tspan>'
            '<tspan x="460" dy="26"><tspan font-weight="bold">Owner</tspan> — coordinator</tspan>'
            '</text></svg>'
        )
        root = ET.fromstring(svg)
        text_el = next(iter(root))
        classified = checker_module._classify_paragraph_block(text_el, preserve_line_breaks=True)
        self.assertIsNotNone(classified)
        _base, _extras, _breaks, line_groups, synthetic_first = classified
        self.assertEqual(len(line_groups), 3)
        self.assertIsNotNone(synthetic_first)


class TextPictureFillReferenceTests(unittest.TestCase):
    def test_text_picture_fill_pattern_image_counts_as_a_rendered_reference(self) -> None:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            '<defs>'
            '<pattern id="titleTexture" data-pptx-text-image-fill="stretch" '
            'patternUnits="objectBoundingBox" patternContentUnits="objectBoundingBox" '
            'width="1" height="1">'
            '<image href="../images/title_fill.png" x="0" y="0" width="1" height="1" '
            'preserveAspectRatio="none"/></pattern>'
            '<pattern id="unused" data-pptx-text-image-fill="stretch" '
            'patternUnits="objectBoundingBox" width="1" height="1">'
            '<image href="../images/unused.png" width="1" height="1"/></pattern>'
            '</defs>'
            '<text x="80" y="200" font-size="96" fill="url(#titleTexture)">Title</text>'
            '</svg>'
        )
        root = ET.fromstring(svg)
        images = SVGQualityChecker._text_image_fill_images(root)
        self.assertEqual(
            [image.get('href') for image in images],
            ['../images/title_fill.png'],
        )
        # The generic visible-image scan still ignores <defs>, so the
        # pattern image is a placement only through the text fill path.
        _root, _parents, visible = SVGQualityChecker._visible_image_elements(root)
        self.assertEqual(visible, [])


class VerticalAlignmentTests(unittest.TestCase):
    bar = '<rect id="accent" x="100" y="100" width="8" height="158" fill="#C8231C"/>'
    label = '<text x="128" y="119" font-size="20">Label</text>'
    card = '<rect x="100" y="100" width="250" height="118" fill="#FFFFFF"/>'

    def _chamfer_warning(self, svg: str) -> bool:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '01_card.svg'
            path.write_text(svg, encoding='utf-8')
            result = SVGQualityChecker(quick_generate=True).check_file(str(path))
        self.assertEqual(result['errors'], [])
        return any(d['rule'] == 'chamfered_top_rect_band' for d in result['diagnostics'])

    def test_top_band_uses_preset_guides_independently_of_box_classification(self) -> None:
        for preset in (
            'snip1Rect', 'snip2SameRect', 'snip2DiagRect', 'snipRoundRect', 'plaque', 'bevel', 'octagon',
        ):
            with self.subTest(preset=preset):
                slide = Slide()
                slide.group('card').preset(preset, 80, 120, 400, 220, fill='#FFAABB')
                slide.group('band').rect(80, 120, 400, 8, fill='#123456')
                self.assertTrue(self._chamfer_warning(slide.render()))

        for preset, adjust, x, expected in (
            ('snip2DiagRect', None, 280, True),
            ('snip2DiagRect', None, 80, False),
            ('snip2DiagRect', {'adj1': 20000, 'adj2': 0}, 280, False),
            ('snip2DiagRect', {'adj1': 20000, 'adj2': 0}, 80, True),
            ('snip1Rect', {'adj': 0}, 280, False),
            ('snipRoundRect', {'adj2': 0}, 280, False),
            ('snip2SameRect', {'adj1': 0, 'adj2': 18000}, 80, False),
        ):
            with self.subTest(preset=preset, adjust=adjust, x=x):
                slide = Slide()
                g = slide.group('card')
                g.preset(preset, 80, 120, 400, 220, fill='#FFAABB', adjust=adjust)
                g.rect(x, 120, 200, 8, fill='#123456')
                self.assertEqual(self._chamfer_warning(slide.render()), expected)

    def test_top_band_requires_visible_sharp_fill_over_a_cut(self) -> None:
        for paint in (
            {'rx': 18, 'fill': '#123456'}, {'fill': 'none', 'stroke': '#123456'},
            {'rx': 18, 'fill': 'none', 'stroke': '#123456'}, {'fill': '#123456', 'fill_opacity': 0},
        ):
            with self.subTest(paint=paint):
                slide = Slide()
                g = slide.group('card')
                g.preset('snip1Rect', 80, 120, 400, 220, fill='#FFAABB')
                g.rect(150, 126, 260, 36, **paint)
                g.rect(80, 120, 400, 8, **paint)
                self.assertFalse(self._chamfer_warning(slide.render()))
        slide = Slide()
        g = slide.group('card')
        g.path('M80,120 H456 L480,144 V340 H80 Z', fill='#FFAABB')
        g.preset('rect', 80, 120, 400, 8, fill='#123456')
        self.assertTrue(self._chamfer_warning(slide.render()))

    def test_top_band_gradient_requires_transparency_for_scrim_exemption(self) -> None:
        for opacity in (0, 1):
            with self.subTest(opacity=opacity):
                svg = (
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en-US" '
                    'data-pptx-page-role="content" font-family="Arial">'
                    '<defs><linearGradient id="fade"><stop offset="0" stop-color="#12161D"/>'
                    f'<stop offset="1" stop-color="#345678" stop-opacity="{opacity}"/></linearGradient></defs>'
                    '<g id="card" data-pptx-bounds="80 120 400 220">'
                    '<path d="M80,120 H456 L480,144 V340 H80 Z" fill="#FFAABB"/>'
                    '<rect id="overlay" data-pptx-role="decoration" x="80" y="120" width="400" height="8" '
                    'fill="url(#fade)"/></g></svg>'
                )
                self.assertEqual(self._chamfer_warning(svg), opacity == 1)

    def _check(self, body: str, attrs: str = '', *, valid: bool = True, rule: str = '') -> list[dict]:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / '01.svg'
            page.write_text(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" font-family="Arial" '
                'lang="en-US" data-pptx-page-role="content">'
                f'<g id="unit" data-pptx-bounds="0 0 1280 720" {attrs}>{body}</g></svg>',
                encoding='utf-8',
            )
            result = SVGQualityChecker().check_file(str(page))
        if valid:
            self.assertEqual(result['errors'], [])
            self.assertTrue(result['passed'])
        else:
            self.assertFalse(any('Failed to read file' in e for e in result['errors']))
        rules = {rule} if rule else {'dangling_accent_bar', 'top_heavy_box_content'}
        hits = [d for d in result['diagnostics'] if d['rule'] in rules]
        for hit in hits:
            self.assertEqual(hit['severity'], 'warning')
            self.assertEqual(hit['repair_kind'], 'layout_decision')
            self.assertIn(hit['fix_hint'], hit['message'])
        return hits

    def test_accent_center_tracks_ink_in_short_rect_and_thin_line(self) -> None:
        rule = 'misaligned_accent_bar'
        bar = '<rect x="72" y="606" width="3" height="30" fill="#31D5D0"/>'
        text = '<text x="88" y="617.725" font-size="18.5">Training and inference</text>'
        hit, = self._check(bar + text, rule=rule)
        self.assertAlmostEqual(hit['metrics']['offset_px'], 10.2125)
        self.assertEqual(self._check(bar + text.replace('617.725', '627.94'), rule=rule), [])
        line = '<line x1="64" x2="64" y1="602" y2="664" stroke="#B84224" stroke-width="3"/>'
        copy = ('<text x="86" y="606.875" font-size="17.5">First line'
                '<tspan x="86" dy="26.25">Second line</tspan></text>')
        hit, = self._check(line + copy, rule=rule)
        self.assertAlmostEqual(hit['metrics']['offset_px'], 19.5625)
        self.assertEqual(self._check(line + copy.replace('606.875', '626.4375'), rule=rule), [])

    def test_accent_distinguishes_shorter_copy_from_dividers_and_panel_borders(self) -> None:
        rule = 'misaligned_accent_bar'
        bar = '<rect x="828" y="493" width="5" height="78" fill="#806136"/>'
        pair = ('<text x="846" y="508.7" font-size="22">White</text>'
                '<text x="846" y="539.3" font-size="18">Pigment</text>')
        self.assertEqual(len(self._check(bar + pair, rule=rule)), 1)
        for extra in (
            '<text x="810" text-anchor="end" y="513" font-size="18">Left</text>',
            '<rect x="828" y="493" width="300" height="78" fill="#eeeeee"/>',
            '<text x="846" y="565.4" font-size="18">Another line</text>',
        ):
            with self.subTest(extra=extra):
                self.assertEqual(self._check(bar + pair + extra, rule=rule), [])

    def test_picture_in_another_group_does_not_hide_an_accent(self) -> None:
        body = (
            '<g id="photo"><image x="404" y="178" width="500" height="334" href="missing.jpg"/></g>'
            '<g id="copy"><line x1="936" x2="936" y1="180" y2="256" stroke="#945229" stroke-width="2"/>'
            '<text x="956" y="197" font-size="20">Materials</text>'
            '<text x="956" y="227.3" font-size="18">Earth blocks</text></g>'
        )
        hit, = self._check(body, rule='misaligned_accent_bar', valid=False)
        self.assertEqual(hit['group_id'], 'copy')
        self.assertAlmostEqual(hit['metrics']['offset_px'], 13.45)

    def test_tight_prose_after_fact_row_and_between_paragraphs(self) -> None:
        rule = 'crowded_text_blocks'
        fact = '<text x="72" y="224" font-size="16">347,600 sq ft</text>'
        prose = ('<text x="72" y="241.7" font-size="18">Introduction to the design'
                 '<tspan x="72" dy="28.8">and the public space.</tspan></text>')
        hit, = self._check(fact + prose, rule=rule)
        self.assertAlmostEqual(hit['metrics']['gap_px'], 0.8)
        self.assertEqual(self._check(fact + prose.replace('241.7', '258.9'), rule=rule), [])
        self.assertEqual(self._check(prose + prose.replace('241.7', '312.1'), rule=rule), [])
        hit, = self._check(prose + prose.replace('241.7', '302.1'), rule=rule)
        self.assertAlmostEqual(hit['metrics']['extra_leading_px'], 2.8)
        self.assertEqual(self._check(prose + prose.replace('x="72"', 'x="500"'), rule=rule), [])
        self.assertEqual(self._check(fact + fact.replace('224', '241'), rule=rule), [])
        rule_line = '<line x1="65" x2="310" y1="281" y2="281" stroke="#777777"/>'
        self.assertEqual(self._check(prose + rule_line + prose.replace('241.7', '302.1'), rule=rule), [])
        hit, = self._check(fact + prose.replace('241.7', '240.7'), rule=rule)
        self.assertAlmostEqual(hit['metrics']['gap_px'], -0.2)

    def test_bar_follows_last_ink_and_ignores_the_opposite_column(self) -> None:
        hit, = self._check(
            '<rect x="0" y="20" width="68" height="300"/>' + self.bar + self.label
            + '<text x="128" y="150" font-size="16">Source<tspan x="128" dy="26">Credit</tspan></text>'
        )
        self.assertEqual(hit['rule'], 'dangling_accent_bar')
        self.assertEqual((hit['group_id'], hit['element_id']), ('unit', 'accent'))
        self.assertEqual(hit['metrics']['bar_bounds'], [100, 100, 8, 158])
        self.assertAlmostEqual(hit['metrics']['content_bottom'], 177.6)
        self.assertAlmostEqual(hit['metrics']['dangling_px'], 80.4)
        self.assertIn('text_bottom', hit['fix_hint'])

    def test_thick_line_with_copy_on_left_and_transformed_ink(self) -> None:
        hit, = self._check(
            '<g transform="translate(20 40) scale(2)" stroke="#DD3311" stroke-width="2">'
            '<line x1="202" y1="50" x2="201" y2="130"/></g>'
            '<g transform="translate(20 40)"><text x="380" y="120" text-anchor="end" font-size="20">Quote</text></g>'
        )
        self.assertEqual(hit['metrics']['bar_bounds'], [420, 140, 6, 160])
        self.assertAlmostEqual(hit['metrics']['content_bottom'], 162)

    def test_decorative_rule_and_separate_copy_group(self) -> None:
        hit, = self._check(
            '<line x1="104" y1="100" x2="104" y2="258" stroke="#C8231C" stroke-width="8" '
            'id="rule-1" data-pptx-role="decoration"/><g id="copy">' + self.label + '</g>'
        )
        self.assertEqual(hit['rule'], 'dangling_accent_bar')
        self.assertAlmostEqual(hit['metrics']['dangling_px'], 137)

    def test_bar_requires_both_absolute_and_proportional_tail(self) -> None:
        for height, delta, count in ((100, 49, 1), (100, 49.1, 0), (200, 137, 1), (200, 137.1, 0)):
            with self.subTest(height=height, delta=delta):
                body = (self.bar.replace('158', str(height)) + '<text x="126" y="117" font-size="20">Top</text>'
                        + f'<text x="126" y="{117 + delta}" font-size="20">Last</text>')
                self.assertEqual(len(self._check(body)), count)

    def test_bar_excludes_dividers_chrome_unrelated_and_occupied_space(self) -> None:
        line = '<line x1="104" y1="100" x2="104" y2="258" stroke="{}" stroke-width="{}"/>'
        for shape in (
            line.format('#FF0000', 2), line.format('#CCCCCC', 5),
            self.bar.replace('width="8"', 'width="2.5"'), self.bar.replace('158', '468'),
            self.bar.replace('158', '59'), self.bar.replace('158', '72').replace('width="8"', 'width="14"'),
            self.bar.replace('fill="#C8231C"', 'fill="none" stroke="#C8231C"'),
        ):
            with self.subTest(shape=shape):
                self.assertEqual(self._check(shape + self.label), [])
        for x, y in ((111, 119), (165, 119), (128, 146), (128, 104)):
            with self.subTest(x=x, y=y):
                self.assertEqual(self._check(self.bar + f'<text x="{x}" y="{y}" font-size="20">A</text>'), [])
        for extra in (
            '<circle cx="170" cy="195" r="8"/>',
            '<text x="128" y="240" font-size="20">Last</text>',
            '<text x="80" y="119" text-anchor="end" font-size="20">Left</text>',
        ):
            with self.subTest(extra=extra):
                self.assertEqual(self._check(extra + self.bar + self.label), [])

    def test_side_border_is_part_of_the_card(self) -> None:
        frame = '<rect x="100" y="100" width="260" height="158" fill="#EEEEEE"/>'
        hit, = self._check(frame + self.bar + self.label)
        self.assertEqual(hit['rule'], 'top_heavy_box_content')

    def test_bordered_and_preset_labels_use_ink_padding(self) -> None:
        shapes = [
            '<rect x="100" y="100" width="250" height="56" fill="none" stroke="#222222"/>',
            '<polygon points="100,100 330,100 350,128 330,156 100,156"/>',
            '<path d="M100 100h230l20 20v36H100Z"/>',
            *(render_preset_shape_fragment(name, (100, 100, 250, 56), element_id='plate',
                                           style={'fill': '#FFFFFF', 'stroke': 'none'})
              for name in ('homePlate', 'roundRect', 'snip1Rect')),
        ]
        for shape in shapes:
            with self.subTest(shape=shape[:70]):
                hit, = self._check(shape + '<text x="225" y="130.7" text-anchor="middle" font-size="22">City</text>')
                self.assertEqual(hit['rule'], 'top_heavy_box_content')
                self.assertEqual(hit['metrics']['box_bounds'], [100, 100, 250, 56])
                self.assertAlmostEqual(hit['metrics']['top_pad'], 12)
                self.assertAlmostEqual(hit['metrics']['bottom_pad'], 23.1)
                self.assertIn('valign="middle"', hit['fix_hint'])

    def test_stack_uses_all_lines_and_excludes_flush_stripe_and_duplicate_border(self) -> None:
        hit, = self._check(
            self.card + self.card.replace('fill="#FFFFFF"', 'fill="none" stroke="#222222"')
            + '<rect x="100" y="100" width="250" height="8" fill="#AA4411"/>'
            '<text x="120" y="136.7" font-size="22">Title</text>'
            '<text x="120" y="160" font-size="16">One<tspan x="120" dy="20">Two</tspan></text>'
            '<circle cx="170" cy="200" r="12" opacity="0"/>'
        )
        self.assertEqual(hit['metrics']['line_count'], 3)
        self.assertAlmostEqual(hit['metrics']['top_pad'], 18)
        self.assertAlmostEqual(hit['metrics']['bottom_pad'], 36.4)
        self.assertIn('s.measure_text()', hit['fix_hint'])

    def test_box_thresholds_use_unrounded_padding_and_line_count(self) -> None:
        for top, bottom, lines, count in (
            (9, 17, 1, 1), (9, 16.99, 1, 0), (19.5, 30, 1, 1), (19.51, 30, 1, 0),
            (14, 32, 2, 1), (14.01, 32, 2, 0), (10, 31.99, 2, 0), (30, 50, 2, 1), (30.01, 50, 2, 0),
        ):
            with self.subTest(top=top, bottom=bottom, lines=lines):
                height = top + 19 + (lines - 1) * 24 + bottom
                more = '<tspan x="120" dy="24">Next</tspan>' if lines == 2 else ''
                body = (self.card.replace('118', str(height))
                        + f'<text x="120" y="{117 + top}" font-size="20">Label{more}</text>')
                self.assertEqual(len(self._check(body)), count)

    def test_complex_occupied_and_nonrectangular_boxes_are_excluded(self) -> None:
        for shape in (
            '<circle cx="200" cy="202" r="10"/>',
            '<line x1="120" y1="204" x2="320" y2="204" stroke="#777777"/>',
            '<path d="M120 204H320" stroke="#333333" stroke-width="2" fill="none"/>',
            '<polyline points="120,204 320,204" stroke="#333333"/>',
            '<rect x="120" y="145" width="180" height="38"/>',
            '<path d="M120 140 Q200 230 310 140" fill="none" stroke="#777777"/>',
            '<image href="missing.png" x="130" y="148" width="50" height="50" transform="rotate(10 155 173)"/>',
            '<use data-icon="custom/marker" x="122" y="186" size="24"/>',
            '<g data-pptx-replace-with="chart"><rect x="120" y="145" width="40" height="40"/></g>',
        ):
            with self.subTest(shape=shape):
                self.assertEqual(self._check(self.card + self.label + shape, valid=False), [])
        for shape in (
            '<path d="M100 100H350L200 218Z"/>', '<polygon points="100,100 350,100 200,218"/>',
            self.card.replace('118', '361'), self.card.replace('250', '79'), self.card.replace('118', '35'),
            self.card.replace('width="250"', 'width="1179"'), self.card.replace('#FFFFFF', 'none'),
        ):
            with self.subTest(shape=shape):
                self.assertEqual(self._check(shape + self.label), [])

    def test_text_ownership_requires_eighty_percent_overlap(self) -> None:
        for anchor, expected in ((260, 1), (335, 0), (350, 0)):
            with self.subTest(anchor=anchor):
                label = f'<text x="{anchor}" y="119" text-anchor="middle" font-size="20">Placement</text>'
                self.assertEqual(len(self._check(self.card + label)), expected)

    def test_structural_hidden_and_native_content_never_warns(self) -> None:
        for attrs in ('data-pptx-role="footer"', 'data-pptx-replace-with="table"', 'data-pptx-diagram="steps"',
                      'opacity="0"', 'visibility="hidden"', 'transform="rotate(3)"'):
            with self.subTest(attrs=attrs):
                content = self.bar + self.card.replace('x="100"', 'x="120"') + self.label
                self.assertEqual(self._check(content, attrs, valid=False), [])
        self.assertEqual(self._check('<g id="page-footer">' + self.card + self.label + '</g>'), [])
        for attrs in ('fill="none"', 'fill-opacity="0"', 'opacity="0"'):
            with self.subTest(attrs=attrs):
                self.assertEqual(self._check(self.card + self.label.replace('<text', '<text ' + attrs)), [])


class SVGQualityCheckerBoundsTests(unittest.TestCase):
    def test_roleless_root_group_bounds_follow_the_authoring_context(self) -> None:
        atom = render_preset_shape_fragment(
            'rect', (50, 50, 20, 20), element_id='atom',
            style={'fill': '#000000', 'stroke': 'none'},
        )
        root = _parse_svg(
            '<g id="module"><rect width="20" height="20"/></g>'
            '<g id="hidden" display="none"><rect width="20" height="20"/></g>' + atom,
            view_box='0 0 1280 720',
        )
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / '01.svg'
            ET.ElementTree(root).write(page, encoding='utf-8')
            for canonical, quick in ((False, False), (False, True), (True, False), (True, True)):
                with self.subTest(canonical=canonical, quick=quick):
                    checker = SVGQualityChecker(canonical_authoring=canonical, quick_generate=quick)
                    result = checker.check_file(str(page))
                    bucket = 'errors' if canonical else 'warnings'
                    findings = [msg for msg in result[bucket] if 'without explicit data-pptx-bounds' in msg]
                    self.assertEqual(len(findings), 1, result)
                    self.assertIn('1 visible root-level <g>', findings[0])
                    self.assertIn('<g id="module">', findings[0])
                    self.assertEqual(findings[0].startswith('Reference SVG:'), not canonical)
                    other = 'warnings' if canonical else 'errors'
                    self.assertFalse(any('without explicit data-pptx-bounds' in msg for msg in result[other]))

    @staticmethod
    def _text_bounds(root: ET.Element, *, include_headroom: bool = False) -> tuple:
        text = root.find(f'.//{{{SVG_NS}}}text')
        parents = {id(child): parent for parent in root.iter() for child in parent}
        sizes = checker_module._resolve_project_font_sizes(root)
        spacings = checker_module._resolve_project_letter_spacings(root, sizes)
        return SVGQualityChecker._estimated_text_bounds(
            text, parents, sizes, spacings, include_headroom=include_headroom,
        )

    def test_inline_dx_triggers_module_and_canvas_overflow_for_each_anchor(self) -> None:
        for anchor, x in (('start', 1200), ('middle', 1200), ('end', 100)):
            with self.subTest(anchor=anchor):
                root = _parse_svg(
                    '<g id="title" data-pptx-bounds="80 70 1190 80">'
                    f'<text x="{x}" y="110" text-anchor="{anchor}" font-size="24">'
                    'A<tspan dx="400">B</tspan></text></g>',
                    'font-family="Arial"', view_box='0 0 1280 720',
                )
                result = _empty_result()
                SVGQualityChecker()._check_text_bounds(root, result)
                self.assertTrue(any('root viewBox on the horizontal axis' in error
                                    for error in result['errors']), result)
                self.assertFalse(any('Cannot verify' in warning for warning in result['warnings']), result)
                root.find(f'.//{{{SVG_NS}}}text').set('x', '600')
                root.find(f'{{{SVG_NS}}}g').set('data-pptx-bounds', '580 70 90 80')
                module_result = _empty_result()
                SVGQualityChecker()._check_text_bounds(root, module_result)
                self.assertTrue(any('data-pptx-bounds on the horizontal axis' in error
                                    for error in module_result['errors']), module_result)

    def test_inline_dx_uses_signed_advances_and_preserves_anchor(self) -> None:
        for anchor in ('start', 'middle', 'end'):
            for headroom in (False, True):
                with self.subTest(anchor=anchor, headroom=headroom):
                    template = (
                        f'<text x="600" y="110" text-anchor="{anchor}" font-size="24">'
                        'A<tspan dx="{dx}">B</tspan></text>'
                    )
                    bounds = {}
                    for dx in (0, 400, -400):
                        root = _parse_svg(template.format(dx=dx), 'font-family="Arial"')
                        bounds[dx] = self._text_bounds(root, include_headroom=headroom)
                        self.assertIsNotNone(bounds[dx])
                    left0, _top, right0, _bottom = bounds[0]
                    left, _top, right, _bottom = bounds[400]
                    self.assertAlmostEqual((right - left) - (right0 - left0), 400)
                    if anchor == 'start':
                        self.assertAlmostEqual(left, 600)
                    elif anchor == 'middle':
                        self.assertAlmostEqual((left + right) / 2, 600)
                    else:
                        self.assertAlmostEqual(right, 600)
                    single = _parse_svg(
                        f'<text x="600" y="110" text-anchor="{anchor}" font-size="24">A</text>',
                        'font-family="Arial"',
                    )
                    self.assertEqual(bounds[-400], self._text_bounds(single, include_headroom=headroom))

    def test_end_anchor_negative_dx_has_no_false_overflow(self) -> None:
        root = _parse_svg(
            '<g id="title" data-pptx-bounds="1100 70 180 80">'
            '<text x="1270" y="110" text-anchor="end" font-size="24">'
            'ABCD<tspan dx="-20">EFGH</tspan></text></g>',
            'font-family="Arial"', view_box='0 0 1280 720',
        )
        result = _empty_result()
        SVGQualityChecker()._check_text_bounds(root, result)
        self.assertEqual(result, _empty_result())

    def test_inline_dx_measures_cjk_links_empty_spans_and_line_start(self) -> None:
        for content in (
            '中<tspan dx="400">文</tspan>',
            'A<a href="https://example.com"><tspan dx="400">B</tspan></a>',
            '<tspan dx="400">B</tspan>',
            '<tspan dx="400"/><tspan>B</tspan>',
            '<tspan dx="250">A<tspan dx="150">B</tspan>C</tspan>D',
        ):
            with self.subTest(content=content):
                root = _parse_svg(
                    f'<text x="1200" y="110" font-size="24">{content}</text>',
                    'font-family="Arial"', view_box='0 0 1280 720',
                )
                bounds = self._text_bounds(root)
                self.assertIsNotNone(bounds)
                self.assertGreater(bounds[2], 1600)
                result = _empty_result()
                SVGQualityChecker()._check_text_bounds(root, result)
                self.assertTrue(any('root viewBox' in error for error in result['errors']), result)

    def test_non_scalar_and_percentage_dx_remain_unmeasurable(self) -> None:
        for dx in ('20%', '10 20', '10,20', 'calc(20 + 30)'):
            with self.subTest(dx=dx):
                root = _parse_svg(
                    f'<text x="1200" y="110" font-size="24">A<tspan dx="{dx}">B</tspan></text>',
                    'font-family="Arial"', view_box='0 0 1280 720',
                )
                self.assertIsNone(self._text_bounds(root))
                result = _empty_result()
                SVGQualityChecker()._check_text_bounds(root, result)
                self.assertTrue(any('Cannot verify root viewBox bounds' in warning
                                    for warning in result['warnings']), result)

    def test_positioned_lines_count_starter_and_inline_dx_once(self) -> None:
        root = _parse_svg(
            '<text x="100" y="110" font-size="24">'
            '<tspan x="100" dx="10">A</tspan><tspan dx="400">B</tspan>'
            '<tspan x="100" dx="-5" dy="30">C</tspan><tspan dx="-20">D</tspan></text>',
            'font-family="Arial"',
        )
        parents = {id(child): parent for parent in root.iter() for child in parent}
        sizes = checker_module._resolve_project_font_sizes(root)
        spacings = checker_module._resolve_project_letter_spacings(root, sizes)
        lines = SVGQualityChecker._resolved_text_lines(root[0], parents, sizes, spacings)
        self.assertIsNotNone(lines)
        self.assertEqual([(line[1], line[2]) for line in lines], [(110, 110), (95, 140)])
        self.assertEqual([
            [run['_inline_dx'] for run in line[3] if '_inline_dx' in run] for line in lines
        ], [[400], [-20]])

    def test_leading_direct_text_and_positioned_tspans_are_estimable(self) -> None:
        root = _parse_svg(
            '<g id="module" data-pptx-bounds="0 0 1000 1000">'
            '<text id="mixed" x="10" y="30" font-size="20">'
            'Leading <tspan font-weight="700">bold</tspan>'
            '<tspan x="10" dy="28">Second line</tspan>'
            '</text></g>'
        )
        text_element = root.find(f'.//{{{SVG_NS}}}text')
        self.assertIsNotNone(text_element)
        parent_by_id = {
            id(child): parent
            for parent in root.iter()
            for child in list(parent)
        }
        font_sizes = checker_module._resolve_project_font_sizes(root)
        letter_spacings = checker_module._resolve_project_letter_spacings(
            root,
            font_sizes,
        )

        lines = SVGQualityChecker._positioned_text_lines(
            text_element,
            parent_by_id,
            font_sizes,
            letter_spacings,
        )

        self.assertIsNotNone(lines)
        self.assertEqual(len(lines), 2)
        self.assertEqual(
            [''.join(run['text'] for run in line[3]) for line in lines],
            ['Leading bold', 'Second line'],
        )
        result = _empty_result()
        SVGQualityChecker()._check_text_bounds(root, result)
        self.assertFalse(
            any('Cannot verify' in warning for warning in result['warnings'])
        )

    def test_preserved_and_unicode_leading_whitespace_match_exporter_lines(self) -> None:
        def resolve_lines(svg_fragment: str):
            root = _parse_svg(svg_fragment)
            text_el = root.find(f'.//{{{SVG_NS}}}text')
            self.assertIsNotNone(text_el)
            parent_by_id = {id(child): parent for parent in root.iter() for child in list(parent)}
            font_sizes = checker_module._resolve_project_font_sizes(root)
            letter_spacings = checker_module._resolve_project_letter_spacings(root, font_sizes)
            return root, SVGQualityChecker._positioned_text_lines(
                text_el, parent_by_id, font_sizes, letter_spacings,
            )

        # Preserved first-line indent is counted in checker line text & overflow bounds.
        root_overflow, lines_indent = resolve_lines(
            '<g id="module" data-pptx-bounds="0 0 1280 720">'
            '<text x="1190" y="30" font-size="20" xml:space="preserve">'
            '\u3000\u3000\u3000\u3000\u3000\u3000\u3000\u3000'
            '<tspan x="1190" dy="28">Second</tspan>'
            '</text></g>'
        )
        self.assertIsNotNone(lines_indent)
        self.assertEqual(
            [''.join(run['text'] for run in line[3]) for line in lines_indent],
            ['\u3000' * 8, 'Second'],
        )
        res = _empty_result()
        SVGQualityChecker()._check_text_bounds(root_overflow, res)
        self.assertTrue(any('canvas' in err or 'overflow' in err or 'exceeds' in err for err in res['errors']), res)

        # Unicode whitespace before an explicit dy="0" row must keep normal two-line resolution.
        _, lines_dy0 = resolve_lines(
            '<g id="module" data-pptx-bounds="0 0 1000 1000">'
            '<text x="10" y="30" font-size="20" xml:space="preserve">'
            '\u3000<tspan x="10" dy="0">First</tspan>'
            '<tspan x="10" dy="28">Second</tspan>'
            '</text></g>'
        )
        self.assertIsNotNone(lines_dy0)
        self.assertEqual(
            [''.join(run['text'] for run in line[3]) for line in lines_dy0],
            ['First', 'Second'],
        )

    def test_existing_all_tspan_and_inline_single_line_forms_still_resolve(self) -> None:
        cases = {
            'all_tspan': (
                '<text x="10" y="30" font-size="20">'
                '<tspan x="10">First</tspan>'
                '<tspan x="10" dy="28">Second</tspan>'
                '</text>',
                2,
            ),
            'single_inline': (
                '<text x="10" y="30" font-size="20">'
                'First <tspan font-weight="700">line</tspan>'
                '</text>',
                1,
            ),
        }
        for name, (text_svg, expected_lines) in cases.items():
            with self.subTest(name=name):
                root = _parse_svg(
                    '<g id="module" data-pptx-bounds="0 0 1000 1000">'
                    f'{text_svg}</g>'
                )
                text_element = root.find(f'.//{{{SVG_NS}}}text')
                parent_by_id = {
                    id(child): parent
                    for parent in root.iter()
                    for child in list(parent)
                }
                font_sizes = checker_module._resolve_project_font_sizes(root)
                letter_spacings = checker_module._resolve_project_letter_spacings(
                    root,
                    font_sizes,
                )
                bounds = SVGQualityChecker._estimated_text_bounds(
                    text_element,
                    parent_by_id,
                    font_sizes,
                    letter_spacings,
                )
                self.assertIsNotNone(bounds)
                if expected_lines == 2:
                    lines = SVGQualityChecker._positioned_text_lines(
                        text_element,
                        parent_by_id,
                        font_sizes,
                        letter_spacings,
                    )
                    self.assertEqual(len(lines), expected_lines)
                else:
                    runs = SVGQualityChecker._resolved_single_line_text_runs(
                        text_element,
                        parent_by_id,
                        font_sizes,
                        letter_spacings,
                    )
                    self.assertIsNotNone(runs)

    def test_module_bounds_use_headroom_but_page_bounds_do_not(self) -> None:
        root = _parse_svg(
            '<g id="module" data-pptx-bounds="0 0 100 100">'
            '<text id="text" x="0" y="20" font-size="12">Text</text>'
            '</g>'
        )
        include_headroom_calls = []

        def estimated_bounds(*_args, include_headroom=True, **_kwargs):
            include_headroom_calls.append(include_headroom)
            right = 106.0 if include_headroom else 100.0
            return (0.0, 0.0, right, 20.0)

        result = _empty_result()
        checker = SVGQualityChecker()
        with patch.object(
            checker,
            '_estimated_text_bounds',
            side_effect=estimated_bounds,
        ):
            checker._check_text_bounds(root, result)

        self.assertEqual(include_headroom_calls, [True, False])
        self.assertTrue(
            any('data-pptx-bounds' in error for error in result['errors'])
        )
        self.assertFalse(
            any('root viewBox' in error for error in result['errors'])
        )

    def test_horizontal_overflow_reports_per_cluster_width_and_capacity(
        self,
    ) -> None:
        cjk_text = '天地玄黄宇宙洪荒日月盈昃辰宿列张寒来暑往秋收冬藏'
        module_root = _parse_svg(
            '<g id="module" data-pptx-bounds="0 0 540 100">'
            f'<text x="0" y="30" font-size="24">{cjk_text}</text>'
            '</g>'
        )
        module_result = _empty_result()
        SVGQualityChecker()._check_text_bounds(module_root, module_result)
        module_error = next(
            error
            for error in module_result['errors']
            if 'data-pptx-bounds on the horizontal axis' in error
        )
        self.assertTrue(
            module_error.endswith(
                '≈25.4 px per CJK char at 24px incl. headroom; '
                '≈21 chars fit in 540 px'
            ),
            module_error,
        )

        page_root = _parse_svg(
            '<g id="module" data-pptx-bounds="0 0 1000 100">'
            f'<text x="0" y="30" font-size="24">{cjk_text}</text>'
            '</g>',
            view_box='0 0 540 100',
        )
        page_result = _empty_result()
        SVGQualityChecker()._check_text_bounds(page_root, page_result)
        page_error = next(
            error
            for error in page_result['errors']
            if 'exceeds the root viewBox on the horizontal axis' in error
        )
        self.assertTrue(
            page_error.endswith(
                '≈24.0 px per CJK char at 24px without headroom; '
                '≈22 chars fit in 540 px'
            ),
            page_error,
        )

    def test_root_module_overlap_allows_layered_graphics_and_blocks_text_collisions(self) -> None:
        graphic_cases = (
            (
                'separated_circles_overlapping_bounds',
                _parse_svg(
                    '<g id="circle-a" data-pptx-bounds="100 100 200 200">'
                    '<circle cx="200" cy="200" r="100" fill="#2563EB"/>'
                    '<text x="200" y="206" text-anchor="middle" font-size="18">A</text>'
                    '</g>'
                    '<g id="circle-b" data-pptx-bounds="250 250 200 200">'
                    '<circle cx="350" cy="350" r="100" fill="#10B981"/>'
                    '<text x="350" y="356" text-anchor="middle" font-size="18">B</text>'
                    '</g>'
                ),
                True,
            ),
            (
                'multiline_staggered_magazine_no_false_collision',
                _parse_svg(
                    '<g id="lead" data-pptx-bounds="90 70 300 90">'
                    '<text x="100" y="100" font-size="20">ABCDEFGHIJKLMN'
                    '<tspan x="100" dy="30">A</tspan></text>'
                    '</g>'
                    '<g id="note" data-pptx-bounds="180 105 180 40">'
                    '<text x="185" y="130" font-size="20">ABCDEFG</text>'
                    '</g>'
                ),
                True,
            ),
            (
                'rotated_text_empty_aabb_corner_no_false_collision',
                _parse_svg(
                    '<g id="diag" data-pptx-bounds="100 100 220 220">'
                    '<text x="120" y="140" font-size="20" '
                    'transform="rotate(45 120 140)">DIAGONAL TITLE TEXT</text>'
                    '</g>'
                    '<g id="corner" data-pptx-bounds="220 105 140 40">'
                    '<text x="230" y="130" font-size="18">SAFE CORNER</text>'
                    '</g>'
                ),
                True,
            ),
            (
                'invisible_fill_opacity_zero_skipped',
                _parse_svg(
                    '<g id="ghost" data-pptx-bounds="100 100 300 80">'
                    '<text x="120" y="150" font-size="24" fill-opacity="0">Ghost</text>'
                    '</g>'
                    '<g id="real" data-pptx-bounds="100 100 300 80">'
                    '<text x="120" y="150" font-size="24">Visible</text>'
                    '</g>'
                ),
                True,
            ),
            (
                'overlap_at_tolerance',
                _parse_svg(
                    '<g id="first" data-pptx-bounds="0 0 100 100"/>'
                    '<g id="second" data-pptx-bounds="99 0 100 100"/>'
                ),
                False,
            ),
            (
                'static_page_frame',
                _parse_svg(
                    '<g id="background" data-pptx-role="background" '
                    'data-pptx-bounds="0 0 1000 1000"/>'
                    '<g id="content" data-pptx-bounds="100 100 200 200"/>'
                ),
                False,
            ),
            (
                'off_canvas_morph_staging',
                _parse_svg(
                    '<g id="morph-a" data-pptx-morph-staging="true" '
                    'data-pptx-bounds="1100 0 100 100"/>'
                    '<g id="morph-b" data-pptx-morph-staging="true" '
                    'data-pptx-bounds="1100 0 100 100"/>'
                ),
                False,
            ),
        )
        checker = SVGQualityChecker()
        for name, root, expects_info_note in graphic_cases:
            with self.subTest(name=name):
                result = _empty_result()
                checker._check_module_bounds_contract(root, result)
                checker._check_text_bounds(root, result)
                self.assertEqual(result['errors'], [])
                self.assertEqual(result['warnings'], [])
                self.assertEqual(
                    bool(result.get('info', {}).get('overlapping_root_bounds')),
                    expects_info_note,
                )

        text_collision_cases = (
            (
                'footer_page_number_overlaps_caption',
                _parse_svg(
                    '<g id="material" data-pptx-bounds="828 646 152 74">'
                    '<text x="904" y="689.75" text-anchor="middle" font-size="18">夯土</text>'
                    '</g>'
                    '<g id="folio" data-pptx-role="footer" data-pptx-bounds="708 668 202 32">'
                    '<text x="908" y="691.05" text-anchor="end" font-size="13">21 / 21</text>'
                    '</g>'
                ),
                True,
            ),
            (
                'ordinary_modules_text_collision',
                _parse_svg(
                    '<g id="first" data-pptx-bounds="100 100 300 120">'
                    '<text x="120" y="150" font-size="24">Primary Headline</text>'
                    '</g>'
                    '<g id="second" data-pptx-bounds="120 110 300 120">'
                    '<text x="140" y="152" font-size="24">Colliding Copy</text>'
                    '</g>'
                ),
                True,
            ),
            (
                'background_watermark_text_exempt',
                _parse_svg(
                    '<g id="bg" data-pptx-role="background" data-pptx-bounds="0 0 1000 1000">'
                    '<text x="120" y="180" font-size="96">01</text>'
                    '</g>'
                    '<g id="title" data-pptx-bounds="100 100 400 120">'
                    '<text x="120" y="150" font-size="28">Foreground Title</text>'
                    '</g>'
                ),
                False,
            ),
            (
                'structured_slots_exempt',
                _parse_svg(
                    '<g id="picture" data-pptx-placeholder="picture" '
                    'data-pptx-bounds="0 0 500 500">'
                    '<text x="120" y="150" font-size="24">Caption</text>'
                    '</g>'
                    '<g id="title" data-pptx-placeholder="title" '
                    'data-pptx-bounds="100 100 300 100">'
                    '<text x="120" y="150" font-size="24">Title</text>'
                    '</g>',
                    'data-pptx-master="master" '
                    'data-pptx-master-name="Master" '
                    'data-pptx-layout="layout" '
                    'data-pptx-layout-name="Layout"',
                ),
                False,
            ),
            (
                'same_group_severe_text_collision',
                _parse_svg(
                    '<g id="card" data-pptx-bounds="100 100 400 140">'
                    '<text x="120" y="150" font-size="24">Primary Headline</text>'
                    '<text x="140" y="154" font-size="24">Crashing Subtitle</text>'
                    '</g>'
                ),
                True,
            ),
            (
                'root_level_text_collision',
                _parse_svg(
                    '<text x="120" y="150" font-size="24">Root One</text>'
                    '<text x="130" y="152" font-size="24">Root Two</text>'
                ),
                True,
            ),
            (
                'structured_ordinary_modules_text_collision',
                _parse_svg(
                    '<g id="first" data-pptx-bounds="100 100 300 120">'
                    '<text x="120" y="150" font-size="24">Primary Headline</text>'
                    '</g>'
                    '<g id="second" data-pptx-bounds="120 110 300 120">'
                    '<text x="140" y="152" font-size="24">Colliding Copy</text>'
                    '</g>',
                    'data-pptx-master="master" '
                    'data-pptx-master-name="Master" '
                    'data-pptx-layout="layout" '
                    'data-pptx-layout-name="Layout"',
                ),
                True,
            ),
        )
        for name, root, expects_collision_error in text_collision_cases:
            with self.subTest(name=name):
                result = _empty_result()
                checker._check_module_bounds_contract(root, result)
                checker._check_text_bounds(root, result)
                collision_errors = [
                    error
                    for error in result['errors']
                    if 'separate colliding text' in error
                ]
                self.assertEqual(bool(collision_errors), expects_collision_error)

        # Roundtrip: editing one text onto an untouched text must report collision,
        # while two untouched colliding texts must stay quiet.
        rt_root = _parse_svg(
            '<g id="a" data-pptx-bounds="100 100 300 120">'
            '<text id="t1" x="120" y="150" font-size="24">Edited Title</text>'
            '</g>'
            '<g id="b" data-pptx-bounds="100 100 300 120">'
            '<text id="t2" x="130" y="152" font-size="24">Untouched Copy</text>'
            '</g>'
        )
        t1 = next(el for el in rt_root.iter() if el.get('id') == 't1')
        res_one_edited = _empty_result()
        checker._check_text_bounds(rt_root, res_one_edited, included_text_ids={id(t1)})
        self.assertTrue(
            any('separate colliding text' in err for err in res_one_edited['errors']),
            res_one_edited,
        )
        res_none_edited = _empty_result()
        checker._check_text_bounds(rt_root, res_none_edited, included_text_ids=set())
        self.assertFalse(
            any('separate colliding text' in err for err in res_none_edited['errors']),
            res_none_edited,
        )


if __name__ == '__main__':
    unittest.main()


class NoCropStretchMeasurementTests(unittest.TestCase):
    def test_no_crop_requires_complete_transformed_meet(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'images').mkdir()
            (root / 'svg_output').mkdir()
            Image.new('RGB', (200, 100)).save(root / 'images' / 'hero.png')
            page = root / 'svg_output' / '01.svg'
            rows = [{'Filename': 'hero.png', 'Pages': 'P01', 'Crop Policy': 'no-crop',
                     'Acquire Via': 'user', 'Status': 'Existing'}]
            lock = {'hero.png': [{'path': 'images/hero.png', 'source': 'user', 'crop': 'no-crop'}]}
            for transform, y, valid in (
                ('translate(1500 0)', 0, False), ('scale(2 1)', 0, False),
                ('translate(20 0)', -26, False), ('translate(20 0)', -25, True),
                ('translate(200 50) rotate(90)', 0, True),
            ):
                with self.subTest(transform=transform, y=y):
                    page.write_text(
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
                        f'<g transform="{transform}"><image href="../images/hero.png" x="0" y="{y}" '
                        'width="100" height="100" preserveAspectRatio="xMidYMid meet"/></g>'
                        '<image x="500" y="300" href="../images/hero.png" width="100" height="100" '
                        'preserveAspectRatio="xMidYMid slice"/></svg>', encoding='utf-8',
                    )
                    checker = SVGQualityChecker()
                    checker._illustration_issues = []
                    checker._check_planned_image_closure(
                        rows, root, lock, None, *checker._load_project_svg_image_references(root),
                    )
                    codes = [code for _, code, _ in checker._illustration_issues]
                    self.assertEqual('no_crop_image_fit_mismatch' in codes, not valid, codes)

    def test_nested_crop_frame_geometry_and_measured_deviation(self) -> None:
        root = ET.fromstring(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            '<svg x="140" y="60" width="180" height="180" '
            'viewBox="0.6 0.3 0.24 0.16" preserveAspectRatio="none" '
            'overflow="hidden">'
            '<image href="../images/tree.jpg" x="0" y="0" width="1" height="1" '
            'preserveAspectRatio="none"/></svg>'
            '<image href="../images/tree.jpg" x="0" y="0" width="405" '
            'height="720" preserveAspectRatio="none"/>'
            '</svg>'
        )
        parent_by_id = {
            id(child): parent for parent in root.iter() for child in list(parent)
        }
        images = list(root.iter('{http://www.w3.org/2000/svg}image'))
        nested = SVGQualityChecker._image_frame_geometry(images[0], root, parent_by_id)
        plain = SVGQualityChecker._image_frame_geometry(images[1], root, parent_by_id)
        self.assertEqual(nested, (180.0, 180.0, 0.24, 0.16))
        self.assertEqual(plain, (405.0, 720.0, 1.0, 1.0))
        # A 900x1600 source: the 0.24x0.16 crop is 216x256 px, so a square
        # frame distorts it, while the plain 405x720 frame keeps 9:16 exactly.
        self.assertGreater(
            SVGQualityChecker._stretch_deviation(nested, (900, 1600)), 0.1
        )
        self.assertAlmostEqual(
            SVGQualityChecker._stretch_deviation(plain, (900, 1600)), 0.0
        )
        self.assertIsNone(SVGQualityChecker._stretch_deviation(nested, None))


class ForbiddenAttributeTests(unittest.TestCase):
    def _errors(self, body: str) -> list[str]:
        from svg_quality.svg_contracts import check_forbidden_elements

        svg = f'<svg xmlns="http://www.w3.org/2000/svg">{body}</svg>'
        result = {"errors": [], "warnings": []}
        check_forbidden_elements(svg, ET.fromstring(svg), result)
        return result["errors"]

    def test_text_and_data_attributes_are_not_forbidden_attributes(self) -> None:
        for body in ('<g data-class="content"/>', "<text>class=Customer</text>",
                     "<text>onload=initialize</text>", "<text>@import url(theme.css);</text>"):
            with self.subTest(body=body):
                self.assertEqual(self._errors(body), [])

    def test_real_class_and_event_attributes_still_fail(self) -> None:
        self.assertTrue(self._errors('<g class="a"/>'))
        self.assertTrue(self._errors('<rect onclick="x()"/>'))
        self.assertTrue(self._errors("<style>@import url(theme.css);</style>"))


class ImagePatternSuggestionContractTests(unittest.TestCase):
    def test_empty_image_pattern_is_allowed_while_crop_policy_remains_required(self) -> None:
        checker = SVGQualityChecker()
        checker._illustration_issues = []
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / 'images').mkdir()
            (root / 'images' / 'hero.png').write_bytes(b'\x89PNG\r\n\x1a\n')
            rows = [
                {
                    'Filename': 'hero.png',
                    'Pages': 'P01',
                    'Image pattern': '',
                    'Crop Policy': 'adaptive',
                    'Acquire Via': 'user',
                    'Status': 'Existing',
                },
            ]
            lock = {
                'hero.png': [{
                    'path': 'images/hero.png',
                    'source': 'user',
                    'crop': 'adaptive',
                    'legacy': 'false',
                }],
            }
            svg_file = root / 'svg_output' / '01.svg'
            hero_resolved = (root / 'images' / 'hero.png').resolve()
            checker._check_planned_image_closure(
                rows,
                root,
                lock,
                None,
                {svg_file: {'hero.png': {hero_resolved}}},
                {},
                {'hero.png': [(svg_file, 'xMidYMid slice', ())]},
            )
            codes = [code for _sev, code, _msg in checker._illustration_issues]
            self.assertEqual(codes, [], checker._illustration_issues)

            checker._illustration_issues = []
            bad_rows = [{**rows[0], 'Crop Policy': ''}]
            checker._check_planned_image_closure(
                bad_rows,
                root,
                lock,
                None,
                {svg_file: {'hero.png': {hero_resolved}}},
                {},
                {'hero.png': [(svg_file, 'xMidYMid slice', ())]},
            )
            bad_codes = [code for _sev, code, _msg in checker._illustration_issues]
            self.assertIn('planned_image_invalid_crop_policy', bad_codes)


class FramingTelemetryTests(unittest.TestCase):
    @staticmethod
    def _receipt(body):
        root = _parse_svg(body, view_box='0 0 1280 720')
        result = {'info': {}}
        SVGQualityChecker()._record_carrier_receipt(root, result)
        return result['info']['carrier_receipt']

    def test_nested_crop_measures_visible_pixels_in_slide_coordinates(self) -> None:
        for x, view_box, dx, expected in (
            (650, '0.25 0.25 0.5 0.5', 0, 0),
            (0, '0.25 0.25 0.5 0.5', 0, 1),
            (650, '0.25 0.25 0.5 0.5', 530, 1),
            # The left part of this viewport lies outside the image.
            (0, '-0.25 0.25 0.5 0.5', 0, 0),
        ):
            with self.subTest(x=x, view_box=view_box, dx=dx):
                receipt = self._receipt(
                    f'<g transform="translate({dx} 0)"><svg x="{x}" y="50" width="100" height="100" '
                    f'viewBox="{view_box}" preserveAspectRatio="none" overflow="hidden">'
                    '<image href="../images/a.jpg" x="0" y="0" width="1" height="1" '
                    'preserveAspectRatio="none"/></svg></g>'
                )
                self.assertEqual(receipt['images']['nested_crops'], 1)
                self.assertEqual(receipt['framing']['edge_bleed_photos'], expected)
                self.assertEqual(receipt['framing']['non_rect_visual'], bool(expected))

    def test_nested_crop_uses_inner_or_outer_clip_coordinates(self) -> None:
        clip = 'clip-path="url(#cut)"'
        for inner, cx, cy, r in ((True, 0.5, 0.5, 0.2), (False, 50, 100, 40)):
            with self.subTest(inner=inner):
                receipt = self._receipt(
                    f'<defs><clipPath id="cut"><circle cx="{cx}" cy="{cy}" r="{r}"/></clipPath></defs>'
                    '<svg x="0" y="50" width="100" height="100" viewBox="0.25 0.25 0.5 0.5" '
                    'preserveAspectRatio="none" data-pptx-crop="1" overflow="hidden" '
                    f'{"" if inner else clip}>'
                    '<image href="a.jpg" x="0" y="0" width="1" height="1" '
                    f'preserveAspectRatio="none" {clip if inner else ""}/></svg>'
                )
                self.assertEqual(receipt['framing']['edge_bleed_photos'], 0)
                self.assertTrue(receipt['framing']['non_rect_visual'])

    def test_static_uses_measure_transformed_instances_only(self) -> None:
        receipt = self._receipt(
            '<defs><g id="item"><circle cx="160" cy="160" r="50"/>'
            '<rect x="50" y="220" width="300" height="130"/>'
            '<text x="90" y="270" font-size="18">Item</text>'
            '<image x="0" y="380" width="200" height="100" href="a.jpg"/></g></defs>'
            '<use href="#item" x="90"/><use href="#item" x="500"/><use href="#item" opacity="0"/>'
        )
        framing = receipt['framing']
        self.assertTrue(framing['non_rect_visual'])
        self.assertEqual(framing['content_panels'], 2)
        self.assertEqual(framing['ordinary_text_count'], 2)
        self.assertEqual(framing['edge_bleed_photos'], 0)
        self.assertEqual(receipt['images']['placements'], 2)
        edge = self._receipt(
            '<defs><image id="photo" x="200" y="380" width="200" height="100" href="a.jpg"/></defs>'
            '<use href="#photo" x="-200"/>'
        )
        self.assertEqual(edge['framing']['edge_bleed_photos'], 1)

    def test_only_painted_runs_make_a_text_anchor(self) -> None:
        for paint, content, visible in (
            ('fill-opacity="0"', 'Hidden', False),
            ('fill="none"', '<tspan>Hidden</tspan>', False),
            ('', '<tspan style="fill-opacity:0%">Hidden</tspan>', False),
            ('', '<tspan fill="#11223300">Hidden</tspan>', False),
            ('', '<tspan opacity="0"><tspan>Hidden</tspan></tspan>', False),
            ('fill-opacity="0"', '<tspan fill-opacity="1">Visible</tspan>', True),
            ('fill="none" stroke="#112233"', 'Outline', True),
            ('', '<tspan fill="none">Hidden</tspan>Visible', True),
        ):
            with self.subTest(paint=paint, content=content):
                framing = self._receipt(
                    '<rect width="400" height="300"/>'
                    f'<text x="40" y="80" font-size="26" {paint}>{content}</text>'
                )['framing']
                self.assertEqual(framing['content_panels'], int(visible))
                self.assertEqual(framing['ordinary_text_count'], int(visible))
                self.assertEqual(framing['enclosed_text_pct'], 100.0 if visible else 0.0)
                self.assertEqual(framing['top_header_y'], 80 if visible else None)

    def test_only_wholly_off_canvas_morph_states_are_excluded(self) -> None:
        for x in (1300, 1000):
            with self.subTest(x=x):
                framing = self._receipt(
                    f'<g id="next" data-pptx-morph-staging="true" data-pptx-bounds="{x} 60 400 420" '
                    f'transform="translate({x} 60)"><g><rect width="400" height="300" stroke="#112233"/>'
                    '<text x="40" y="80" font-size="26">Next</text></g>'
                    '<line x1="20" y1="350" x2="220" y2="350" stroke="#112233"/></g>'
                )['framing']
                for key in ('content_panels', 'stroked_panels', 'ordinary_text_count', 'shared_rules'):
                    self.assertEqual(framing[key], int(x < 1280), key)

    def test_connector_ids_keep_colons_except_legacy_site_suffix(self) -> None:
        for start, end in (
            ('start-shape-id="flow:root:2"', 'end-shape-id="flow:end"'),
            ('start-target="flow:root:2:3"', 'end-target="flow:end"'),
        ):
            with self.subTest(start=start):
                framing = self._receipt(
                    '<rect id="flow:root:2" x="60" y="120" width="240" height="140" stroke="#222"/>'
                    '<text x="80" y="150">Start</text>'
                    '<rect id="flow:end" x="540" y="120" width="240" height="140" stroke="#222"/>'
                    '<text x="560" y="150">End</text>'
                    f'<line data-pptx-object="connector" data-pptx-{start} data-pptx-{end} '
                    'data-pptx-start-site="3" data-pptx-end-site="1" x1="300" y1="190" x2="540" y2="190"/>'
                )['framing']
                self.assertEqual(framing['functional_frames'], 2)
                self.assertEqual(framing['stroked_panels'], 0)
                self.assertEqual(framing['enclosed_text_pct'], 0.0)


class AggregatedProjectErrorSummaryTests(unittest.TestCase):
    def test_project_level_errors_do_not_inflate_files_with_errors(self) -> None:
        import io
        from contextlib import redirect_stdout

        checker = SVGQualityChecker()
        checker.summary['total'] = 12
        checker.summary['passed'] = 10
        checker.summary['warnings'] = 2
        checker.summary['errors'] = 0
        checker._animation_issues = [('error', f'anim err {i}') for i in range(24)]

        buf = io.StringIO()
        with redirect_stdout(buf):
            checker.print_summary()
        output = buf.getvalue()

        self.assertEqual(checker.summary['errors'], 24)
        self.assertEqual(checker.summary['file_errors'], 0)
        self.assertEqual(checker.summary['project_errors'], 24)
        self.assertIn('Files with errors: 0 (0%) | Project-level errors: 24', output)
        self.assertNotIn('With errors: 24 (100', output)

    def test_redundant_and_non_ppt_safe_font_stack_warnings(self) -> None:
        from svg_to_pptx.drawingml.utils import redundant_font_stack_faces

        self.assertEqual(
            redundant_font_stack_faces('Microsoft YaHei, Segoe UI'),
            {},
        )
        self.assertEqual(
            redundant_font_stack_faces('PingFang SC, Inter, Microsoft YaHei, Source Han Sans CN, sans-serif'),
            {'ea': ['PingFang SC', 'Microsoft YaHei', 'Source Han Sans CN']},
        )
        self.assertEqual(
            redundant_font_stack_faces('Inter, Arial, sans-serif'),
            {'latin': ['Inter', 'Arial']},
        )

        with tempfile.TemporaryDirectory() as tmp:
            bad_svg = Path(tmp) / '01_bad_font.svg'
            bad_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
                'data-pptx-page-role="content" '
                'font-family="PingFang SC, Inter, Microsoft YaHei, Source Han Sans CN, sans-serif">'
                '<g id="title" data-pptx-bounds="60 60 300 40">'
                '<text x="60" y="90" font-size="24" fill="#1E293B">测试标题</text>'
                '</g></svg>',
                encoding='utf-8',
            )
            res = SVGQualityChecker().check_file(str(bad_svg))
            self.assertEqual(res['errors'], [], res)
            self.assertTrue(
                any('non-PPT-safe typeface' in w and 'unexpected line wraps' in w for w in res['warnings']),
                res['warnings'],
            )
            self.assertTrue(
                any('redundant same-script fallback' in w for w in res['warnings']),
                res['warnings'],
            )

            good_svg = Path(tmp) / '02_good_font.svg'
            good_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
                'data-pptx-page-role="content" '
                'font-family="Microsoft YaHei, Segoe UI">'
                '<g id="title" data-pptx-bounds="60 60 300 40">'
                '<text x="60" y="90" font-size="24" fill="#1E293B">测试标题</text>'
                '</g></svg>',
                encoding='utf-8',
            )
            good_res = SVGQualityChecker().check_file(str(good_svg))
            self.assertEqual(good_res['errors'], [], good_res)
            self.assertFalse(
                any('Font stack' in w for w in good_res['warnings']),
                good_res['warnings'],
            )

    def test_short_cover_title_stranding_a_single_character(self) -> None:
        for role, size, first, last, count in (
            ('cover', 111, '风有四种笔', '迹', 1),
            ('cover', 48, '山河入画', '来', 1),
            ('cover', 111, '山河', '春', 0),
            ('cover', 111, '风有四种', '笔迹', 0),
            ('cover', 111, '风有四种。', '来', 0),
            ('cover', 20, '风有四种笔', '迹', 0),
            ('content', 111, '风有四种笔', '迹', 0),
        ):
            with self.subTest(role=role, size=size, first=first):
                root = _parse_svg(
                    f'<g font-size="{size}"><text x="73" y="126">{first}'
                    f'<tspan x="73" dy="138.75">{last}</tspan></text></g>',
                    f'data-pptx-page-role="{role}"', '0 0 1280 720',
                )
                result = _empty_result()
                SVGQualityChecker()._check_cjk_orphan_wraps(root, result)
                self.assertEqual(len(result['warnings']), count, result)

    def test_production_copy_advisory_is_specific_and_ignores_invisible_text(self) -> None:
        for content, count in (
            ('<text>方案示意 · 路牌文字和箭头均可编辑</text>', 1),
            ('<text>牌上文字<tspan>与箭头以后可改</tspan></text>', 1),
            ('<text>顺序不限，横竖保持原样。</text>', 1),
            ('<text>Leave the arrows and labels editable.</text>', 1),
            ('<text>不要把云雾讲成湖面。</text>', 1),
            ('<text>Do not describe this as a photograph.</text>', 1),
            ('<text>Show in any order, do not crop.</text>', 1),
            ('<text>先看三张图。创作示意，未经实地验证。</text>', 0),
            ('<text>座位顺序不限</text><text>请保留原图比例</text>', 0),
            ('<text>别急着说答案，先看十秒。</text>', 0),
            ('<text>售出的纸质车票可改签。</text>', 0),
            ('<defs><text>文字和箭头可编辑</text></defs>', 0),
            ('<g opacity="0"><text>Keep text editable</text></g>', 0),
            ('<text display="none">文字可修改</text>', 0),
        ):
            with self.subTest(content=content):
                root = _parse_svg(content, 'data-pptx-page-role="content"', '0 0 1280 720')
                result = _empty_result()
                SVGQualityChecker()._check_production_copy(root, result)
                self.assertEqual(len(result['warnings']), count, result)
                self.assertEqual(result['errors'], [])

    def test_cjk_orphan_wrap_warning_and_exemptions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / '01_orphan.svg'
            bad.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" '
                'data-pptx-page-role="cover" font-family="Arial, Microsoft YaHei">'
                '<rect width="1280" height="720" fill="#0A1D2A"/>'
                '<g id="copy" data-pptx-bounds="72 150 560 160">'
                '<text x="72" y="180" font-size="30" fill="#FFFFFF">'
                '数据中心能源革命与“算电协同”投资图<tspan x="72" dy="40">景</tspan></text>'
                '<text x="72" y="250" font-size="22" fill="#FFFFFF">'
                '备用电源在多座数据中心同时切换时带来新压<tspan x="72" dy="30">力。</tspan></text>'
                '</g>'
                '<g id="foot" data-pptx-role="footer" data-pptx-bounds="72 668 500 40">'
                '<text x="72" y="680" font-size="14" fill="#BFD3DC">'
                '来源：国际能源署数据中心用电研究报告附表<tspan x="72" dy="18">一。</tspan></text>'
                '</g></svg>',
                encoding='utf-8',
            )
            res = SVGQualityChecker(quick_generate=True).check_file(str(bad))
            orphan_diags = [d for d in res['diagnostics'] if d['rule'] == 'cjk_orphan_wrap']
            self.assertEqual(len(orphan_diags), 1, res['diagnostics'])
            self.assertEqual(orphan_diags[0]['metrics']['orphan_count'], 2)
            self.assertEqual(orphan_diags[0]['metrics']['samples'], ['景', '力。'])

            good = Path(tmp) / '02_balanced.svg'
            good.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" '
                'data-pptx-page-role="content" font-family="Arial, Microsoft YaHei">'
                '<rect width="1280" height="720" fill="#FFFFFF"/>'
                '<g id="title" data-pptx-bounds="72 60 600 160">'
                '<text x="72" y="100" font-size="48" fill="#12202A">'
                '2026 全球 AI 算力<tspan x="72" dy="58">与电力瓶颈</tspan></text>'
                '</g></svg>',
                encoding='utf-8',
            )
            good_res = SVGQualityChecker(quick_generate=True).check_file(str(good))
            self.assertFalse(
                any(d['rule'] == 'cjk_orphan_wrap' for d in good_res['diagnostics']),
                good_res['diagnostics'],
            )

    def test_deck_visual_craft_warns_for_dominant_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            svg_dir = Path(tmp) / 'svg_output'
            svg_dir.mkdir()
            for idx in range(1, 9):
                table_block = (
                    '<g id="tbl" data-pptx-replace-with="table" data-pptx-bounds="72 150 1136 420">'
                    '<metadata type="application/json">{"schema":"ppt-master.semantic-table.v2",'
                    '"x":72,"y":150,"width":1136,"height":420,"columns":["A","B"],"rows":[["1","2"]]}</metadata>'
                    '<rect x="72" y="150" width="1136" height="420" fill="#FFFFFF" stroke="#CCCCCC"/>'
                    '<text x="90" y="190" font-size="18" fill="#111111">A</text></g>'
                ) if idx <= 3 else (
                    '<g id="body" data-pptx-bounds="72 150 600 100">'
                    '<text x="72" y="190" font-size="24" fill="#111111">内容摘要</text></g>'
                )
                (svg_dir / f'{idx:02d}_slide.svg').write_text(
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" '
                    f'data-pptx-page-role="{"cover" if idx == 1 else "content"}" '
                    f'font-family="Arial, Microsoft YaHei">'
                    f'<rect width="1280" height="720" fill="#FFFFFF"/>{table_block}</svg>',
                    encoding='utf-8',
                )
            checker = SVGQualityChecker(quick_generate=True)
            checker.check_directory(str(svg_dir))
            self.assertEqual(
                [(severity, kind) for severity, kind, _ in checker._visual_craft_issues],
                [('warning', 'deck_table_overuse')],
            )

    def test_deck_visual_craft_scales_dominant_table_budget_for_long_decks(self) -> None:
        def _run_case(total_slides: int, table_slides: int) -> list[dict]:
            with tempfile.TemporaryDirectory() as tmp:
                svg_dir = Path(tmp) / 'svg_output'
                svg_dir.mkdir()
                for idx in range(1, total_slides + 1):
                    table_block = (
                        '<g id="tbl" data-pptx-replace-with="table" data-pptx-bounds="72 150 1136 420">'
                        '<metadata type="application/json">{"schema":"ppt-master.semantic-table.v2",'
                        '"x":72,"y":150,"width":1136,"height":420,"columns":["A","B"],"rows":[["1","2"]]}</metadata>'
                        '<rect x="72" y="150" width="1136" height="420" fill="#FFFFFF" stroke="#CCCCCC"/>'
                        '<text x="90" y="190" font-size="18" fill="#111111">A</text></g>'
                    ) if idx <= table_slides else (
                        '<g id="body" data-pptx-bounds="72 150 600 100">'
                        '<text x="72" y="190" font-size="24" fill="#111111">内容摘要</text></g>'
                    )
                    (svg_dir / f'{idx:02d}_slide.svg').write_text(
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" '
                        f'data-pptx-page-role="{"cover" if idx == 1 else "content"}" '
                        f'font-family="Arial, Microsoft YaHei">'
                        f'<rect width="1280" height="720" fill="#FFFFFF"/>{table_block}</svg>',
                        encoding='utf-8',
                    )
                checker = SVGQualityChecker(quick_generate=True)
                checker.check_directory(str(svg_dir))
                return [d for d in checker._project_diagnostics() if d['rule'] == 'deck_table_overuse']

        self.assertEqual(_run_case(28, 5), [])
        issue, = _run_case(28, 6)
        self.assertEqual(issue['severity'], 'warning')
        self.assertIn('at most 5 slides', issue['message'])
        self.assertIn('reported limit', issue['fix_hint'])
        self.assertNotIn('1-2 slides', issue['fix_hint'])

    def test_effective_text_size_counts_exempts_native_formula_blocks(self) -> None:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 768" lang="zh-CN">'
            '<g id="body"><text x="64" y="120" font-size="18" fill="#1B2027">正文</text></g>'
            '<g id="eq1" data-pptx-replace-with="formula">'
            '<text x="64" y="220" font-size="24" fill="#123B63">F(ω) = ∫ f(t) dt</text>'
            '</g></svg>'
        )
        root = ET.fromstring(svg)
        counts = SVGQualityChecker()._effective_text_size_counts(root)
        self.assertEqual(dict(counts), {'18': 1})

    def test_chamfered_top_rect_band_warns_and_scrim_is_exempt_from_top_heavy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / '01_chamfer_band.svg'
            bad.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
                'data-pptx-page-role="content" font-family="Arial, sans-serif">'
                '<rect width="1280" height="720" fill="#F7F9FC"/>'
                '<g id="card" data-pptx-bounds="80 120 400 220">'
                '<path data-pptx-prst="snip1Rect" d="M80,120 L456,120 L480,144 L480,340 L80,340 Z" '
                'fill="#FFFFFF" stroke="#102845"/>'
                '<rect x="80" y="120" width="400" height="8" fill="#D9622B"/>'
                '<text x="104" y="176" font-size="22" fill="#102845">Card Heading</text>'
                '</g></svg>',
                encoding='utf-8',
            )
            bad_res = SVGQualityChecker(quick_generate=True).check_file(str(bad))
            self.assertTrue(
                any(d['rule'] == 'chamfered_top_rect_band' for d in bad_res['diagnostics']),
                bad_res['diagnostics'],
            )

            scrim_ok = Path(tmp) / '02_scrim_ok.svg'
            scrim_ok.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
                'data-pptx-page-role="content" font-family="Arial, sans-serif">'
                '<defs><linearGradient id="g_scrim"><stop offset="0%" stop-color="#12161D" stop-opacity="0.7"/>'
                '<stop offset="100%" stop-color="#12161D" stop-opacity="0"/></linearGradient></defs>'
                '<rect width="1280" height="720" fill="#12161D"/>'
                '<rect id="scrim" data-pptx-role="decoration" x="0" y="0" width="740" height="336" fill="url(#g_scrim)"/>'
                '<g id="copy" data-pptx-bounds="64 40 500 100">'
                '<text x="64" y="80" font-size="32" fill="#F4EFE4">Closing Reflection</text>'
                '</g></svg>',
                encoding='utf-8',
            )
            scrim_res = SVGQualityChecker(quick_generate=True).check_file(str(scrim_ok))
            self.assertFalse(
                any(d['rule'] == 'top_heavy_box_content' for d in scrim_res['diagnostics']),
                scrim_res['diagnostics'],
            )

    def test_multiline_native_table_cells_do_not_trigger_split_paragraph_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            svg_path = Path(tmp) / '01_table_multiline.svg'
            svg_path.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" '
                'data-pptx-page-role="content" font-family="Arial, Microsoft YaHei">'
                '<rect width="1280" height="720" fill="#081120"/>'
                '<g id="worlds" data-pptx-replace-with="table" data-pptx-semantic-object="table" '
                'data-pptx-bounds="72 160 1136 240">'
                '<metadata type="application/json">{"schema":"ppt-master.semantic-table.v2",'
                '"x":72,"y":160,"width":1136,"height":240,"columns":["名称","说明"],'
                '"rows":[["木卫二\\nEuropa","冰下全球咸海与岩石海底直接接触"]]}</metadata>'
                '<rect x="72" y="160" width="1136" height="240" fill="#0F1D34"/>'
                '<text x="90" y="210" font-size="18" fill="#F2F8FC">木卫二冰下海洋概况</text>'
                '<text x="90" y="236" font-size="18" fill="#F2F8FC">Europa Subsurface Ocean</text>'
                '</g></svg>',
                encoding='utf-8',
            )
            res = SVGQualityChecker(quick_generate=True).check_file(str(svg_path))
            self.assertFalse(
                any('paragraph-like line run' in w for w in res['warnings']),
                res['warnings'],
            )

    def test_opaque_pattern_overlay_blocks_occluded_gradient_background(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / '01_cover_bad.svg'
            bad.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" '
                'data-pptx-page-role="cover" font-family="Arial, Microsoft YaHei">'
                '<defs>'
                '<linearGradient id="g1"><stop offset="0%" stop-color="#06172E"/>'
                '<stop offset="100%" stop-color="#14407A"/></linearGradient>'
                '<pattern id="p1" data-pptx-pattern="smGrid" patternUnits="userSpaceOnUse" width="12" height="12">'
                '<rect width="12" height="12" fill="#FFFFFF" fill-opacity="1"/>'
                '<path fill="none" stroke="#0B2545" stroke-width="0.5" stroke-opacity="0.05" d="M3 0V12"/>'
                '</pattern></defs>'
                '<rect width="1280" height="720" fill="url(#g1)"/>'
                '<g id="bg" data-pptx-role="decoration" data-pptx-bounds="0 0 1280 720">'
                '<rect x="0" y="0" width="1280" height="720" fill="url(#p1)"/></g>'
                '<g id="title" data-pptx-bounds="72 150 500 80">'
                '<text x="72" y="200" font-size="48" fill="#FFFFFF">封面标题</text></g></svg>',
                encoding='utf-8',
            )
            res = SVGQualityChecker(quick_generate=True).check_file(str(bad))
            self.assertTrue(
                any(d['rule'] == 'opaque_pattern_occludes_background' and d['severity'] == 'error'
                    for d in res['diagnostics']),
                res['diagnostics'],
            )

            good = Path(tmp) / '01_cover_good.svg'
            good.write_text(
                bad.read_text(encoding='utf-8').replace('fill-opacity="1"', 'fill-opacity="0"'),
                encoding='utf-8',
            )
            good_res = SVGQualityChecker(quick_generate=True).check_file(str(good))
            self.assertFalse(
                any(d['rule'] == 'opaque_pattern_occludes_background' for d in good_res['diagnostics']),
                good_res['diagnostics'],
            )

    def test_leaked_facts_json_ids_and_filenames_are_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / 'sources').mkdir()
            (project / 'svg_output').mkdir()
            (project / 'sources' / 'topic_research.md').write_text('# Notes\n', encoding='utf-8')
            (project / 'sources' / 'topic_research.facts.json').write_text(
                json.dumps({
                    'schema': 'ppt-master.fact-provenance.v1',
                    'facts': [{'fact_id': 'F001'}, {'fact_id': 'F039'}],
                }),
                encoding='utf-8',
            )
            template = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" '
                'data-pptx-page-role="content" font-family="Arial, Microsoft YaHei">'
                '<rect width="1280" height="720" fill="#FFFFFF"/>'
                '<g id="copy" data-pptx-bounds="72 100 900 80">'
                '<text x="72" y="140" font-size="20" fill="#111827">{body}</text></g></svg>'
            )
            bad_id = project / 'svg_output' / '01_bad_id.svg'
            bad_id.write_text(template.format(body='赛报明确不认证为世界纪录（F039）。'), encoding='utf-8')
            res_id = SVGQualityChecker(quick_generate=True).check_file(str(bad_id))
            self.assertTrue(
                any(d['rule'] == 'internal_fact_id_leak' and d['severity'] == 'error'
                    for d in res_id['diagnostics']),
                res_id['diagnostics'],
            )

            bad_file = project / 'svg_output' / '02_bad_file.svg'
            bad_file.write_text(template.format(body='来源：topic_research.md'), encoding='utf-8')
            res_file = SVGQualityChecker(quick_generate=True).check_file(str(bad_file))
            self.assertTrue(
                any(d['rule'] == 'internal_fact_id_leak' and d['severity'] == 'error'
                    for d in res_file['diagnostics']),
                res_file['diagnostics'],
            )

            clean = project / 'svg_output' / '03_clean.svg'
            clean.write_text(template.format(body='来源：World Athletics 官方赛报（2019）'), encoding='utf-8')
            res_clean = SVGQualityChecker(quick_generate=True).check_file(str(clean))
            self.assertFalse(
                any(d['rule'] == 'internal_fact_id_leak' for d in res_clean['diagnostics']),
                res_clean['diagnostics'],
            )

    def test_only_labels_fully_inside_a_visible_map_escape_the_body_floor(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            images = project / 'images'
            images.mkdir()
            (project / 'svg_output').mkdir()
            Image.new('RGB', (400, 400), '#DBEAF0').save(images / 'map.png')
            (images / 'image_sources.json').write_text(
                '{"items":[{"filename":"map.png","provider":"geo_map","generated_by":"geo_map.py"}]}',
                encoding='utf-8',
            )
            page = project / 'svg_output' / '01_map.svg'
            circle = '<circle cx="600" cy="300" r="200"/>'
            ellipse = '<ellipse cx="600" cy="300" rx="200" ry="155"/>'
            rounded = '<rect x="400" y="100" width="400" height="400" rx="150"/>'
            square = '<rect x="400" y="100" width="400" height="400"/>'
            for shape, x, y, anchor, blocked in (
                (circle, 405, 125, 'end', True),
                (circle, 405, 125, 'start', True),
                (circle, 600, 125, 'middle', True),  # Anchor inside, line extends past the curve.
                (ellipse, 405, 175, 'start', True),
                (rounded, 405, 125, 'start', True),
                (square, 405, 125, 'end', True),
                (square, 405, 125, 'start', False),
                (circle, 600, 300, 'middle', False),
                (ellipse, 600, 300, 'middle', False),
                (rounded, 600, 300, 'middle', False),
                ('<path d="M400 100 H800 V500 L600 350 L400 500 Z"/>', 600, 300, 'middle', True),
            ):
                with self.subTest(shape=shape, x=x, y=y, anchor=anchor):
                    page.write_text(
                        f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en-US" '
                        'data-pptx-page-role="content" font-family="Arial">'
                        f'<defs><clipPath id="region">{shape}</clipPath></defs>'
                        '<g id="map" data-pptx-bounds="400 100 400 400">'
                        '<image href="../images/map.png" x="400" y="100" width="400" height="400" '
                        'clip-path="url(#region)"/></g>'
                        '<g id="copy" data-pptx-bounds="20 100 840 400">'
                        f'<text x="{x}" y="{y}" font-size="14" text-anchor="{anchor}">'
                        'Brief text for this office in this city is still small.</text></g></svg>',
                        encoding='utf-8',
                    )
                    result = SVGQualityChecker(quick_generate=True).check_file(str(page))
                    self.assertFalse(any('Failed to read file' in e for e in result['errors']))
                    hits = [d for d in result['diagnostics'] if d['rule'] == 'readability_body_too_small']
                    self.assertEqual([d['severity'] for d in hits], ['error'] if blocked else [], result['errors'])

    def test_source_leaks_use_visible_instances_and_complete_tokens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            sources = project / 'sources'
            sources.mkdir()
            (sources / 'search.md').write_text('# Research\n', encoding='utf-8')
            (sources / 'search.facts.json').write_text(json.dumps({
                'schema': 'ppt-master.fact-provenance.v1',
                'facts': [{'fact_id': fid} for fid in ('F001', 'F002', 'H100')],
            }), encoding='utf-8')
            page = project / '01_copy.svg'
            for body, ids, names in (
                ('<text>F001-F002</text>', ['F001', 'F002'], []),
                ('<text>F<tspan>001</tspan></text>', ['F001'], []),
                ('<defs><g id="label"><text>F002</text></g></defs><use href="#label"/>', ['F002'], []),
                ('<text>sources/search.md</text>', [], ['search.md']),
                ('<text>See search.facts.json.</text>', [], ['search.facts.json']),
                ('<defs><g id="label"><text>F001</text></g></defs>', [], []),
                ('<text opacity="0">F001</text><g opacity="0"><text>search.md</text></g>', [], []),
                ('<text>Valid <tspan fill="none">F001</tspan><tspan opacity="0">F002</tspan></text>', [], []),
                ('<text x="72" y="80">F<tspan x="72" dy="24">001</tspan></text>', [], []),
                ('<text>NVIDIA H100</text>', [], []),
                ('<text>research.md new-search.md search.md.bak</text>', [], []),
            ):
                with self.subTest(body=body):
                    page.write_text(
                        f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720" lang="en-US" '
                        f'data-pptx-page-role="content" font-family="Arial">{body}</svg>',
                        encoding='utf-8',
                    )
                    result = SVGQualityChecker(quick_generate=True).check_file(str(page))
                    self.assertFalse(any('Failed to read file' in e for e in result['errors']))
                    leaks = [d for d in result['diagnostics'] if d['rule'] == 'internal_fact_id_leak']
                    self.assertEqual(len(leaks), int(bool(ids or names)), result['diagnostics'])
                    if leaks:
                        self.assertEqual(leaks[0]['severity'], 'error')
                        self.assertEqual(leaks[0]['metrics'], {'fact_ids': ids, 'filenames': names})

    def test_quick_mode_warns_when_installed_layout_roster_exports_flat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'demo_moments'
            (project / 'svg_output').mkdir(parents=True)
            (project / 'template_install.json').write_text(
                json.dumps({
                    'schema_version': 1,
                    'active_roster': {
                        'kind': 'layout',
                        'files': ['templates/01_cover.svg'],
                    },
                }),
                encoding='utf-8',
            )
            page = project / 'svg_output' / '01_cover.svg'
            page.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" lang="zh-CN" width="1080" height="1080" '
                'viewBox="0 0 1080 1080" data-pptx-page-role="cover" font-family="Arial">'
                '<rect width="1080" height="1080" fill="#0B1026"/>'
                '<g id="title" data-pptx-bounds="80 200 600 80">'
                '<text x="80" y="250" font-size="48" fill="#FFFFFF">十五的月亮</text></g></svg>',
                encoding='utf-8',
            )
            checker = SVGQualityChecker(quick_generate=True)
            checker.check_directory(str(project / 'svg_output'))
            self.assertTrue(
                any(sev == 'warning' and 'structured layout template roster' in msg and 'visual-only' in msg[:140]
                    for sev, msg in checker._pptx_structure_issues),
                checker._pptx_structure_issues,
            )
            for receipt in (
                b'\xff\xfe',
                b'{"active_roster": {"kind": [], "files": ["layout.svg"]}}',
                b'{"active_roster": {"kind": "deck", "files": "deck.svg"}}',
                b'{"active_roster": {"kind": "layout", "files": []}}',
            ):
                with self.subTest(receipt=receipt):
                    (project / 'template_install.json').write_bytes(receipt)
                    checker = SVGQualityChecker(quick_generate=True)
                    checker.check_directory(str(project / 'svg_output'))
                    self.assertEqual(checker._pptx_structure_issues, [])

    def test_carrier_receipt_framing_distinguishes_open_rules_from_repeated_boxes_without_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            svg_dir = Path(tmp) / 'svg_output'
            svg_dir.mkdir()
            # Slide 1: open frameless 3-column layout with shared hairlines and an edge-bleed image
            (svg_dir / '01_open.svg').write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" '
                'data-pptx-page-role="content" font-family="Arial, Microsoft YaHei">'
                '<rect width="1280" height="720" fill="#FAF6EE"/>'
                '<g id="hero" data-pptx-bounds="840 0 440 720">'
                '<image href="hero.jpg" x="840" y="0" width="440" height="720" preserveAspectRatio="xMidYMid slice"/></g>'
                '<g id="cols" data-pptx-bounds="72 160 720 420">'
                '<line x1="312" y1="160" x2="312" y2="520" stroke="#D5CEC1" stroke-width="1"/>'
                '<line x1="552" y1="160" x2="552" y2="520" stroke="#D5CEC1" stroke-width="1"/>'
                '<text x="72" y="210" font-size="20" fill="#1E1C1A">第一栏正文</text>'
                '<text x="336" y="210" font-size="20" fill="#1E1C1A">第二栏正文</text>'
                '<text x="576" y="210" font-size="20" fill="#1E1C1A">第三栏正文</text></g></svg>',
                encoding='utf-8',
            )
            # Slide 2: 3 identical stroked content cards + 1 native chart fallback + 1 linked functional box
            (svg_dir / '02_boxed.svg').write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" '
                'data-pptx-page-role="content" font-family="Arial, Microsoft YaHei">'
                '<rect width="1280" height="720" fill="#FAF6EE"/>'
                '<g id="cards" data-pptx-bounds="72 140 1136 220">'
                '<rect x="72" y="140" width="360" height="200" fill="#FFFFFF" stroke="#C8C0B4" stroke-width="1.2"/>'
                '<text x="96" y="200" font-size="20" fill="#1E1C1A">卡片一正文</text>'
                '<rect x="460" y="140" width="360" height="200" fill="#FFFFFF" stroke="#C8C0B4" stroke-width="1.2"/>'
                '<text x="484" y="200" font-size="20" fill="#1E1C1A">卡片二正文</text>'
                '<rect x="848" y="140" width="360" height="200" fill="#FFFFFF" stroke="#C8C0B4" stroke-width="1.2"/>'
                '<text x="872" y="200" font-size="20" fill="#1E1C1A">卡片三正文</text></g>'
                '<g id="chart-box" data-pptx-replace-with="chart" data-pptx-bounds="72 400 500 240">'
                '<rect x="72" y="400" width="500" height="240" fill="#FFFFFF" stroke="#CCCCCC"/>'
                '<text x="90" y="440" font-size="18" fill="#1E1C1A">图表占位</text></g>'
                '<a href="#slide-1"><g id="nav-btn" data-pptx-bounds="900 420 260 120">'
                '<rect x="900" y="420" width="260" height="120" fill="#FFFFFF" stroke="#A63429"/>'
                '<text x="920" y="480" font-size="18" fill="#1E1C1A">返回首页</text></g></a></svg>',
                encoding='utf-8',
            )
            checker = SVGQualityChecker(quick_generate=True)
            checker.check_directory(str(svg_dir))
            receipt = checker._carrier_receipt_summary()
            framing = receipt['framing']
            # Informational only: framing telemetry never emits errors or warnings.
            self.assertEqual(checker._visual_craft_issues, [])
            self.assertEqual(framing['pages'], 2)
            self.assertEqual(framing['content_panels'], 3)
            self.assertEqual(framing['stroked_panels'], 3)
            self.assertEqual(framing['functional_frames'], 1)
            self.assertEqual(framing['repeated_panel_pages'], ['02_boxed.svg'])
            self.assertEqual(framing['shared_rules'], 2)
            self.assertEqual(framing['edge_bleed_photos'], 1)
            self.assertEqual(framing['non_rect_visual_pages'], 1)
            self.assertGreater(framing['enclosed_text_pct'], 40.0)
            self.assertLess(framing['enclosed_text_pct'], 60.0)

    def test_top_header_uses_transformed_anchors_and_ignores_invisible_and_native_text(self) -> None:
        candidates = (
            '<text x="60" y="20" font-size="24">Smaller</text>',
            '<g transform="translate(0 40)" style="font-size:32px">'
            '<text x="80" y="40" transform="scale(2)">Primary</text></g>',
            '<text x="20" y="125" font-size="32">Later</text>',
            '<text x="10" y="251" font-size="80">Below</text>',
            '<text x="10" y="60" font-size="80" fill="none">Invisible</text>',
            '<g data-pptx-replace-with="chart"><text x="10" y="50" font-size="80">Chart</text></g>',
            '<defs><text x="10" y="50" font-size="80">Definition</text></defs>',
        )
        for order in (candidates, reversed(candidates)):
            root = _parse_svg(''.join(order), 'data-pptx-page-role="toc"')
            result = {'info': {}}
            SVGQualityChecker()._record_carrier_receipt(root, result)
            framing = result['info']['carrier_receipt']['framing']
            self.assertEqual(framing['page_role'], 'toc')
            self.assertEqual(framing['top_header_y'], 120)

    def test_shared_headers_use_exact_common_center_window_only_on_content_pages(self) -> None:
        from svg_quality.frame_density import summarize_deck_framing

        entries = [
            (str(i), {'page_role': role, 'top_header_y': y, 'non_rect_visual': i < 2})
            for i, (role, y) in enumerate((
                ('cover', 60), ('content', 24), ('section', 60), ('closing', 60),
                ('content', 55), ('toc', 62), ('content', 81), ('content', 83),
                ('content', 115), ('', None),
            ))
        ]
        # [55, 83] has four headlines although no headline is at its center, 69.
        for order in (entries, entries[::-1], entries[::2] + entries[1::2]):
            summary = summarize_deck_framing(order)
            self.assertEqual(summary['content_pages'], 7)
            self.assertEqual(summary['shared_top_header_pages'], 4)
            self.assertEqual(summary['non_rect_visual_pages'], 2)
        self.assertEqual(summarize_deck_framing(entries[:4])['shared_top_header_pages'], 0)
        self.assertEqual(summarize_deck_framing([entries[1], entries[6]])['shared_top_header_pages'], 0)

    def test_non_rect_visual_counts_used_clips_and_visible_sufficiently_large_shapes(self) -> None:
        from svg_quality.frame_density import analyze_page_framing

        def measured(body: str) -> bool:
            root = _parse_svg(body)
            parents = {id(c): p for p in root.iter() for c in p}
            return analyze_page_framing(root, parents, (0, 0, 1000, 1000))['non_rect_visual']

        photo = '<image x="100" y="100" width="100" height="100" href="a.jpg"/>'
        window = f'<g clip-path="url(#crop)">{photo}</g>'
        self.assertTrue(measured(
            '<defs><clipPath id="crop" clipPathUnits="objectBoundingBox">'
            '<circle cx="0.5" cy="0.5" r="0.5"/></clipPath></defs>'
            '<image x="100" y="100" width="100" height="100" href="a.jpg" clip-path="url(#crop)"/>'
        ))
        for contour in (
            '<circle cx="150" cy="150" r="20"/>',
            '<ellipse cx="150" cy="150" rx="20" ry="30"/>',
            '<polygon points="100,100 160,180 100,160"/>',
            '<path d="M100 100h70v70Z"/>',
            '<rect x="100" y="100" width="80" height="80" rx="4"/>',
        ):
            with self.subTest(contour=contour):
                defs = f'<defs><clipPath id="crop">{contour}</clipPath></defs>'
                self.assertTrue(measured(window + defs))
                self.assertFalse(measured(defs + photo))
                self.assertFalse(measured(defs + f'<g display="none">{window}</g>'))

        circle = '<circle cx="200" cy="200" r="40"/>'
        for body in (
            circle,
            '<ellipse cx="200" cy="200" rx="45" ry="20"/>',
            '<polygon points="100,100 190,120 120,140"/>',
            '<path transform="scale(2)" d="M100 100h40v20Z"/>',
            '<g data-pptx-boolean="{}"/>',
            '<g data-pptx-boolean-expanded="subtract"><path d="M100 100h10v10Z"/></g>',
        ):
            with self.subTest(body=body):
                self.assertTrue(measured(body))
        for body in (
            f'<g transform="scale(0.99)">{circle}</g>',
            f'<g style="opacity:0">{circle}</g>',
            f'<g transform="translate(-300 0)">{circle}</g>',
            f'<g fill="none" stroke="#ABC" stroke-opacity="0">{circle}</g>',
            f'<g fill-opacity="0">{circle}</g>',
            f'<g data-pptx-role="decoration">{circle}</g>',
            f'<g data-pptx-native="table">{circle}</g>',
            f'<g data-pptx-prst="ellipse">{circle}</g>',
            # Controls span 100 px but the visible curve spans only 75 px.
            '<path d="M100 100C200 100 200 120 100 120Z"/>',
            '<path d="bad data"/>',
            '<defs><clipPath id="crop"><rect x="100" y="100" width="80" height="80"/></clipPath></defs>' + window,
        ):
            with self.subTest(body=body):
                self.assertFalse(measured(body))

    def test_frame_density_respects_real_attrs_transforms_clips_and_order_invariance(self) -> None:
        import xml.etree.ElementTree as ET
        from svg_quality.frame_density import analyze_page_framing

        def run(svg_text: str) -> dict:
            root = ET.fromstring(svg_text)
            parents = {id(c): p for p in root.iter() for c in p}
            return analyze_page_framing(root, parents, (0.0, 0.0, 1280.0, 720.0))

        # 1. Preset shape using real data-pptx-frame + connector using real data-pptx-start/end-shape-id
        preset_and_conn = run(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            '<g id="card1" data-pptx-prst="roundRect" data-pptx-frame="80 120 300 180">'
            '<path d="M 80 120 H 380 V 300 H 80 Z" fill="#FFFFFF" stroke="#CCCCCC"/>'
            '<text x="100" y="180" font-size="18">Card 1</text></g>'
            '<rect id="nodeA" x="500" y="120" width="240" height="140" fill="#FFFFFF" stroke="#CCCCCC"/>'
            '<text x="520" y="180" font-size="18">Node A</text>'
            '<g data-pptx-object="connector" data-pptx-start-shape-id="nodeA" data-pptx-end-shape-id="nodeB"/>'
            '</svg>'
        )
        self.assertEqual(preset_and_conn['content_panels'], 1)
        self.assertEqual(preset_and_conn['stroked_panels'], 1)
        self.assertEqual(preset_and_conn['functional_frames'], 1)

        # 2. Transforms, stroke-opacity=0 lines, legacy data-pptx-native, and clipped images
        edge_cases = run(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            '<defs><clipPath id="win"><rect x="200" y="100" width="400" height="300"/></clipPath></defs>'
            '<g clip-path="url(#win)"><image href="../images/a.jpg" x="0" y="0" width="1" height="1"/></g>'
            '<g transform="translate(600, 0)"><rect x="80" y="120" width="260" height="160" fill="#FFFFFF" stroke="#CCCCCC"/></g>'
            '<text x="100" y="180" font-size="18">Outside translated rect</text>'
            '<line x1="60" y1="500" x2="1220" y2="500" stroke="#999999" stroke-opacity="0"/>'
            '<g data-pptx-native="table"><rect x="80" y="400" width="300" height="180" fill="#FFF" stroke="#CCC"/>'
            '<text x="100" y="450" font-size="18">Native cell</text></g>'
            '</svg>'
        )
        self.assertEqual(edge_cases['edge_bleed_photos'], 0)
        self.assertEqual(edge_cases['enclosed_text_pct'], 0.0)
        self.assertEqual(edge_cases['shared_rules'], 0)
        self.assertEqual(edge_cases['content_panels'], 0)

        # 3. Repeated panel clustering is independent of XML ordering (200/220/240 vs 220/200/240)
        def make_order(widths: tuple[int, int, int]) -> int:
            rects = []
            x = 60
            for w in widths:
                rects.append(
                    f'<rect x="{x}" y="140" width="{w}" height="130" fill="#FFF" stroke="#CCC"/>'
                    f'<text x="{x + 20}" y="200" font-size="18">Item</text>'
                )
                x += w + 30
            return run('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">' + ''.join(rects) + '</svg>')[
                'repeated_panel_groups'
            ]

        self.assertEqual(make_order((200, 220, 240)), 1)
        self.assertEqual(make_order((220, 200, 240)), 1)
        self.assertEqual(make_order((240, 200, 220)), 1)
