#!/usr/bin/env python3
"""
PPT Master - Canvas Format Registry & Margin Contracts

Verify config.CANVAS_FORMATS, LAYOUT_MARGINS, project_utils aliases/parsing,
Confirm UI catalogs, and PPTX slide dimension mapping stay in sync.

Usage:
    python3 -m unittest tests.test_canvas_formats

Examples:
    python3 -m unittest tests.test_canvas_formats.CanvasFormatTests

Dependencies:
    Flask and local PPT Master scripts.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import config  # noqa: E402
import project_utils  # noqa: E402
import svg_position_calculator as positions  # noqa: E402
from batch_validate import BatchValidator  # noqa: E402
from confirm_ui import server  # noqa: E402
from project_management.compile_lock import compile_design  # noqa: E402
from project_management.project_specs import (  # noqa: E402
    scaffold_project_artifact,
    validate_project_artifacts,
)
from svg_quality import cli as quality_cli  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx.pptx_package import cli as export_cli, dimensions  # noqa: E402
from tests.test_unrestricted_design_spec import MINIMAL, PAGE  # noqa: E402


class CanvasFormatTests(unittest.TestCase):
    def test_canvas_formats_and_margins_are_consistent(self) -> None:
        seen_viewboxes: set[str] = set()
        for fmt_id, info in config.CANVAS_FORMATS.items():
            with self.subTest(fmt=fmt_id):
                w, h = info['width'], info['height']
                self.assertGreaterEqual(w, 96)
                self.assertLessEqual(w, 5376)
                self.assertGreaterEqual(h, 96)
                self.assertLessEqual(h, 5376)
                self.assertEqual(info['dimensions'], f'{w}×{h}')
                self.assertEqual(info['viewbox'], f'0 0 {w} {h}')
                parsed = project_utils.parse_project_name(f'study_{fmt_id}_20261231')
                self.assertEqual((parsed['name'], parsed['format']), ('study', fmt_id))
                self.assertNotIn(info['viewbox'], seen_viewboxes)
                seen_viewboxes.add(info['viewbox'])
                self.assertTrue(info['name'].strip())
                self.assertTrue(info['aspect_ratio'].strip())
                self.assertTrue(info['use_case'].strip())

                self.assertIn(fmt_id, config.LAYOUT_MARGINS)
                margin = config.LAYOUT_MARGINS[fmt_id]
                self.assertEqual(margin['content_width'], w - margin['left'] - margin['right'])
                self.assertEqual(margin['content_height'], h - margin['top'] - margin['bottom'])
                self.assertGreater(margin['content_width'], 0)
                self.assertGreater(margin['content_height'], 0)

        self.assertEqual(config.CANVAS_FORMATS['a4']['aspect_ratio'], '1:√2')
        self.assertEqual(config.CANVAS_FORMATS['a4_landscape']['aspect_ratio'], '√2:1')
        self.assertEqual(config.LAYOUT_MARGINS['ppt43']['content_height'], 668)

    def test_aliases_and_compound_directory_names_parse_cleanly(self) -> None:
        topics = {'简历', '名片', '长图', '横幅', '方图', '竖屏', '详情页'}
        self.assertLessEqual(topics, project_utils.CANVAS_FORMAT_ALIASES.keys())
        self.assertNotIn('dl_flyer', project_utils.CANVAS_FORMAT_ALIASES)
        for alias, target in project_utils.CANVAS_FORMAT_ALIASES.items():
            with self.subTest(alias=alias):
                self.assertIn(target, config.CANVAS_FORMATS)
                self.assertEqual(project_utils.normalize_canvas_format(alias), target)
                for ending in ('_20261231', ''):
                    parsed = project_utils.parse_project_name(f'tea_{alias}{ending}')
                    self.assertEqual(parsed['format'], 'unknown' if alias in topics else target)
                    self.assertEqual(parsed['name'], f'tea_{alias}' if alias in topics else 'tea')

        cases = [
            ('tea_linkedin_banner_20261231', 'linkedin_banner', 'tea', '20261231'),
            ('tea_banner_20261231', 'banner', 'tea', '20261231'),
            ('tea_a4_landscape_20261231', 'a4_landscape', 'tea', '20261231'),
            ('tea_a4_20261231', 'a4', 'tea', '20261231'),
            ('tea_ig_portrait_20261231', 'ig_portrait', 'tea', '20261231'),
            ('tea_letter_landscape_20261231', 'letter_landscape', 'tea', '20261231'),
            ('tea_business_card_20261231', 'business_card', 'tea', '20261231'),
            ('tea_youtube_banner_20261231', 'youtube_banner', 'tea', '20261231'),
            ('tea_ecommerce_detail_20261231', 'ecommerce_detail', 'tea', '20261231'),
            ('tea_fb_cover_20261231', 'fb_cover', 'tea', '20261231'),
            ('tea_invitation_20261231', 'invitation', 'tea', '20261231'),
            ('tea_ultrawide_20261231', 'ultrawide', 'tea', '20261231'),
            ('tea_rollup_20261231', 'rollup', 'tea', '20261231'),
            ('tea_wechat_moment_20261231', 'moments', 'tea', '20261231'),
            ('tea_xhs_20261231', 'xiaohongshu', 'tea', '20261231'),
            ('tea_linkedin_banner', 'linkedin_banner', 'tea', 'unknown'),
            ('my_notes_20261231', 'unknown', 'my_notes', '20261231'),
        ]
        for dir_name, expected_fmt, expected_name, expected_date in cases:
            with self.subTest(dir_name=dir_name):
                parsed = project_utils.parse_project_name(dir_name)
                self.assertEqual(parsed['format'], expected_fmt)
                self.assertEqual(parsed['name'], expected_name)
                self.assertEqual(parsed['date'], expected_date)

    def test_legacy_topics_keep_their_canvas_and_export_name(self) -> None:
        cases = (
            ('brand_youtube_banner', 'brand_youtube', 'banner'),
            ('brand_linkedin_banner', 'brand_linkedin', 'banner'),
            ('team_letter', 'team_letter', 'ppt169'),
            ('team_简历', 'team_简历', 'ppt169'),
            ('team_名片', 'team_名片', 'ppt169'),
        )
        for dirname, name, key in cases:
            with self.subTest(dirname=dirname), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp) / f'{dirname}_20261231'
                slides = project / 'svg_output'
                slides.mkdir(parents=True)
                fmt = config.CANVAS_FORMATS[key]
                design = (MINIMAL.replace('PPT 16:9', fmt['name'])
                          .replace('1280 × 720', fmt['dimensions'])
                          .replace('0 0 1280 720', fmt['viewbox']))
                # Validate an unsaved candidate first, with no metadata at all.
                lock = compile_design(design, project)
                (slides / '01_cover.svg').write_text(
                    f'<svg viewBox="{fmt["viewbox"]}"/>', encoding='utf-8',
                )
                info = project_utils.get_project_info(project)
                self.assertEqual((info['name'], info['format']), (name, key))
                (project / 'design_spec.md').write_text(design, encoding='utf-8')
                (project / 'spec_lock.md').write_text(lock, encoding='utf-8')
                self.assertEqual(export_cli._project_name(project), name)
                self.assertEqual(validate_project_artifacts(project)[0], [])
                marker = ('Canvas format: banner' if key == 'banner'
                          else project_utils.DEFERRED_CANVAS_MESSAGE)
                (project / 'README.md').write_text(f'# Project\n\n- {marker}\n', encoding='utf-8')
                self.assertEqual(compile_design(design, project), lock)
                with contextlib.redirect_stdout(io.StringIO()):
                    result = BatchValidator().validate_project(str(project))
                self.assertEqual((result['name'], result['format']), (name, fmt['name']))
                self.assertFalse(result['errors'])
                self.assertFalse([w for w in result['warnings'] if 'viewBox' in w])

    def test_initialization_and_design_precede_directory_guessing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'brand_youtube_banner_20261231'
            project.mkdir()
            readme = project / 'README.md'
            readme.write_text('- Canvas format: banner\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'canvas.format'):
                compile_design(MINIMAL, project)
            scaffold = Path(scaffold_project_artifact(project, 'design_spec'))
            self.assertIn('0 0 1920 1080', scaffold.read_text(encoding='utf-8'))
            scaffold.write_text('', encoding='utf-8')
            for marker in (
                'Canvas is determined during authoring and recorded in spec_lock.md '
                '(Default) or the first SVG (Quick).',
                project_utils.DEFERRED_CANVAS_MESSAGE,
            ):
                readme.write_text(f'- {marker}\n', encoding='utf-8')
                info = project_utils.get_project_info(project)
                self.assertEqual((info['name'], info['format']), ('brand_youtube_banner', 'unknown'))
            scaffold.write_text(MINIMAL, encoding='utf-8')
            info = project_utils.get_project_info(project)
            self.assertEqual((info['name'], info['format']), ('brand_youtube_banner', 'ppt169'))
            self.assertIn('0 0 1280 720', compile_design(MINIMAL, project))

    def test_original_eight_formats_and_display_names_still_compile(self) -> None:
        names = {
            'ppt169': 'PPT 16:9', 'ppt43': 'PPT 4:3', 'xiaohongshu': '小红书',
            'moments': 'Moments/Instagram', 'story': 'Story/Vertical',
            'wechat': 'WeChat Article Header', 'banner': 'Horizontal Banner', 'a4': 'A4 Print',
        }
        with tempfile.TemporaryDirectory() as tmp:
            for key, historical in names.items():
                with self.subTest(key=key):
                    project = Path(tmp) / f'legacy_{key}_20261231'
                    project.mkdir()
                    canvas = config.CANVAS_FORMATS[key]
                    design = (MINIMAL.replace('PPT 16:9', historical)
                              .replace('1280 × 720', canvas['dimensions'])
                              .replace('0 0 1280 720', canvas['viewbox']))
                    lock = compile_design(design, project)
                    (project / 'design_spec.md').write_text(design, encoding='utf-8')
                    (project / 'spec_lock.md').write_text(
                        lock.replace(f'- format: {key}', f'- format: {historical}'), encoding='utf-8',
                    )
                    self.assertEqual(validate_project_artifacts(project)[0], [])
                    self.assertEqual(project_utils.get_project_info(project)['format'], key)

    def test_alias_in_candidate_and_historical_lock_checks_viewbox(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            design = MINIMAL.replace('PPT 16:9', 'yt_banner')
            with self.assertRaisesRegex(ValueError, 'canvas.viewBox'):
                compile_design(design, project)
            design = design.replace('1280 720', '2560 1440').replace('1280 × 720', '2560 × 1440')
            lock = compile_design(design, project)
            self.assertIn('- format: youtube_banner', lock)
            (project / 'design_spec.md').write_text(design, encoding='utf-8')
            old_lock = lock.replace('youtube_banner', 'yt_banner')
            (project / 'spec_lock.md').write_text(old_lock, encoding='utf-8')
            self.assertEqual(validate_project_artifacts(project)[0], [])

    def test_custom_svg_and_spec_block_directory_inference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'team_letter_20261231'
            slides = project / 'svg_output'
            slides.mkdir(parents=True)
            (slides / '01_custom.svg').write_text('<svg viewBox="0 0 815 605"/>', encoding='utf-8')
            info = project_utils.get_project_info(project)
            self.assertEqual((info['name'], info['format']), ('team_letter', 'unknown'))
            design = (MINIMAL.replace('PPT 16:9', 'Custom')
                      .replace('1280 720', '815 605').replace('1280 × 720', '815 × 605'))
            self.assertIn('0 0 815 605', compile_design(design, project))
            (project / 'design_spec.md').write_text(design, encoding='utf-8')
            self.assertEqual(project_utils.get_project_info(project)['format'], 'unknown')

    def test_safe_chart_areas_and_positive_grid_cells(self) -> None:
        for alias, key, area in (
            ('fb_banner', 'fb_cover', positions.ChartArea(133, 32, 687, 280)),
            ('yt_banner', 'youtube_banner', positions.ChartArea(507, 509, 2053, 932)),
        ):
            with self.subTest(alias=alias):
                coord = positions.CoordinateSystem(alias)
                self.assertEqual(coord.canvas_format, key)
                self.assertEqual(coord.chart_area, area)
                for cell in positions.GridLayoutCalculator(coord).calculate(2, 2):
                    self.assertGreater(cell.width, 0)
                    self.assertGreater(cell.height, 0)
                    self.assertTrue(area.x_min <= cell.x < cell.x + cell.width <= area.x_max)
                    self.assertTrue(area.y_min <= cell.y < cell.y + cell.height <= area.y_max)
        args = ['calc', 'grid', '--canvas', 'fb_banner', '--rows', '2', '--cols', '2']
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(positions.main([*args, '--area', '0,0,400,300']), 0)
        self.assertIn('820×312', output.getvalue())
        self.assertIn('(0.0, 0.0) - (400.0, 300.0)', output.getvalue())
        for flags in (['--canvas', 'garbage'], ['--rows', '0'], ['--cols', '-2'],
                      ['--padding', '114'], ['--gap', '560'], ['--area', '0,0,60,180']):
            with self.subTest(flags=flags), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as exc:
                positions.main([*args, *flags])
            self.assertEqual(exc.exception.code, 2)

    def test_alias_checks_directly_and_through_all_projects_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'team_letter_20261231'
            svg = project / 'svg_output' / '01_cover.svg'
            svg.parent.mkdir(parents=True)
            svg.write_text(PAGE.replace('1280 720', '1280 800'), encoding='utf-8')
            checker = SVGQualityChecker(quick_generate=True)
            with contextlib.redirect_stdout(io.StringIO()):
                errors = checker.check_file(str(svg), 'yt_banner')['errors']
            self.assertTrue(any('viewBox mismatch' in e and '2560 1440' in e for e in errors), errors)
            self.assertTrue(project_utils.validate_svg_viewbox([svg], 'yt_banner'))
            with patch.object(sys, 'argv', ['checker', '--all', tmp, '--format', '16x10']), \
                    patch.object(SVGQualityChecker, 'check_directory') as check, \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                quality_cli.main()
            check.assert_called_once_with(str(project), 'ppt1610')
            self.assertEqual(export_cli._project_name(project), 'team_letter')
            check_args = ['checker', str(project), '--quick-generate', '--canonical-authoring',
                          '--stage', 'final', '--receipt', 'json', '--format', '16x10', '--no-animations']
            with patch.object(sys, 'argv', check_args), contextlib.redirect_stdout(io.StringIO()) as out, \
                    self.assertRaises(SystemExit) as checked:
                quality_cli.main()
            self.assertEqual(checked.exception.code, 0, out.getvalue())
            output = project / 'slides.pptx'
            args = [str(project), '--quick-generate', '--no-animations', '--no-notes', '-o', str(output)]
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
                self.assertEqual(export_cli.main([*args, '--format', '16x10']), 0, out.getvalue())
                self.assertNotEqual(export_cli.main([*args, '--format', 'yt_banner']), 0)
            self.assertIn('2560 1440', out.getvalue())
            with zipfile.ZipFile(output) as package:
                size = ET.fromstring(package.read('ppt/presentation.xml')).find('{*}sldSz')
                self.assertEqual((int(size.get('cx')), int(size.get('cy'))), dimensions.get_slide_dimensions('ppt1610'))

    def test_confirm_ui_catalogs_cover_all_registered_formats_in_four_languages(self) -> None:
        static_path = SCRIPTS_DIR / 'confirm_ui' / 'static' / 'catalogs.json'
        static_data = json.loads(static_path.read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as tmp:
            client = server.create_app(tmp, idle_timeout=0).test_client()
            served = client.get('/api/catalogs').get_json()
        self.assertEqual(served['canvas'], static_data['canvas'])
        for source in (static_data, served):
            self.assertEqual(source['canvas_aliases'], project_utils.CANVAS_FORMAT_ALIASES)
            groups = source['canvas_groups']
            self.assertEqual([g['group_en'] for g in groups], [
                'Slides', 'Social', 'Covers & Headers', 'Print & E-Commerce', 'Displays & Signage',
            ])
            self.assertEqual([key for g in groups for key in g['ids']], list(config.CANVAS_FORMATS))
            self.assertEqual([item['id'] for item in source['canvas']], list(config.CANVAS_FORMATS))
            for lang in ('zh', 'zh_tw', 'en', 'ja'):
                self.assertTrue(all(g[f'group_{lang}'].strip() for g in groups))
                self.assertIn('96 px/in', source['canvas_print_scale'][f'desc_{lang}'])
            for item in source['canvas']:
                fmt = config.CANVAS_FORMATS[item['id']]
                self.assertEqual(item['dim'], fmt['dimensions'])
                self.assertEqual(item['viewbox'], fmt['viewbox'])
                for lang in ('zh', 'zh_tw', 'en', 'ja'):
                    self.assertTrue(item[f'label_{lang}'].strip())
                    self.assertTrue(item[f'use_{lang}'].strip())

    def test_catalog_refreshes_dimensions_and_viewbox_together(self) -> None:
        with patch.dict(config.CANVAS_FORMATS['ppt169'], dimensions='999×777', viewbox='0 0 999 777'):
            live = server._build_catalogs()['canvas'][0]
        self.assertEqual((live['dim'], live['viewbox']), ('999×777', '0 0 999 777'))

    def test_canvas_use_descriptions_match_registered_geometry(self) -> None:
        entries = {item['id']: item for item in server._build_catalogs()['canvas']}
        for key, required, obsolete in (
            ('fb_cover', '133..687', '640×312|活动封面|活動封面'),
            ('youtube_banner', '1546×423', 'multi-line'),
            ('linkedin_banner', 'personal profile', 'company|企业|企業'),
            ('business_card', '3.5×2 in', '90×54|badge'),
            ('ecommerce_detail', '1:2', 'DL|rack'),
        ):
            with self.subTest(key=key):
                self.assertIn(required, config.CANVAS_FORMATS[key]['use_case'])
                self.assertIn(required, entries[key]['use_en'])
                self.assertNotRegex(' '.join(entries[key].values()), obsolete)

    def test_pptx_dimensions_and_viewbox_detection_cover_all_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            for fmt_id, info in config.CANVAS_FORMATS.items():
                with self.subTest(fmt=fmt_id):
                    emu_w, emu_h = dimensions.get_slide_dimensions(fmt_id)
                    self.assertEqual(emu_w, int(info['width'] * dimensions.EMU_PER_PIXEL))
                    self.assertEqual(emu_h, int(info['height'] * dimensions.EMU_PER_PIXEL))
                    svg_path = tmp_dir / f'{fmt_id}.svg'
                    svg_path.write_text(
                        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{info["viewbox"]}"></svg>',
                        encoding='utf-8',
                    )
                    self.assertEqual(dimensions.detect_format_from_svg(svg_path), fmt_id)

    def test_canvas_reference_lists_every_registered_format_id(self) -> None:
        ref = (SCRIPTS_DIR.parent / 'references' / 'canvas-formats.md').read_text(encoding='utf-8')
        section = ref.split('## Registered Formats', 1)[1].split('## ', 1)[0]
        ids_in_doc = set(re.findall(r'`([a-z0-9_]+)` \d+x\d+', section))
        self.assertEqual(ids_in_doc, set(config.CANVAS_FORMATS.keys()))

    def test_non_slide_readability_is_advisory_and_canvas_aware(self) -> None:
        body48 = 'A' * 48
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            # 1) a4_landscape at 15px: advisory warning only, never blocking, surface-aware fix hint
            a4l = tmp_dir / 'a4l.svg'
            a4l.write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1754 1240" lang="en-US">'
                f'<text x="80" y="160" font-size="15">{body48}</text></svg>',
                encoding='utf-8',
            )
            res_a4l = SVGQualityChecker(quick_generate=True).check_file(str(a4l))
            rules_a4l = {d['rule']: d for d in res_a4l['diagnostics']}
            self.assertNotIn('readability_body_too_small', rules_a4l)
            self.assertIn('readability_body_small_text', rules_a4l)
            self.assertIn('a4_landscape (1754x1240)', rules_a4l['readability_body_small_text']['fix_hint'])
            self.assertNotIn('1280x720', rules_a4l['readability_body_small_text']['fix_hint'])
            self.assertNotIn('Speaker Notes', rules_a4l['readability_body_small_text']['fix_hint'])

            # 2) Custom small 400x300 at its recommended 12px start: 0 errors, 0 readability warnings
            card = tmp_dir / 'card.svg'
            card.write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300" lang="en-US">'
                f'<text x="20" y="60" font-size="12">{body48}</text></svg>',
                encoding='utf-8',
            )
            res_card = SVGQualityChecker(quick_generate=True).check_file(str(card))
            self.assertEqual(res_card['errors'], [])
            self.assertFalse(
                {'readability_body_too_small', 'readability_body_small_text', 'readability_small_text_ratio'}
                & {d['rule'] for d in res_card['diagnostics']}
            )

            # 3) Story & Rollup at tiny 20px surface an advisory warning (not silent)
            for name, vb in (('story', '0 0 1080 1920'), ('rollup', '0 0 800 2000')):
                p = tmp_dir / f'{name}.svg'
                p.write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" lang="en-US">'
                    f'<text x="80" y="400" font-size="20">{body48}</text></svg>',
                    encoding='utf-8',
                )
                res = SVGQualityChecker(quick_generate=True).check_file(str(p))
                rules = {d['rule'] for d in res['diagnostics']}
                self.assertNotIn('readability_body_too_small', rules)
                self.assertIn('readability_body_small_text', rules)

            # 4) Story bottom 36px body text is NOT swallowed as footer_source
            story_bottom = tmp_dir / 'story_bottom.svg'
            story_bottom.write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 1920" lang="en-US">'
                f'<text x="80" y="1800" font-size="36">{body48}</text></svg>',
                encoding='utf-8',
            )
            chk = SVGQualityChecker(quick_generate=True)
            chk.check_file(str(story_bottom))
            typo = chk._typography[story_bottom.name]
            self.assertEqual(sum(typo['body'].values()), 48)
            self.assertEqual(sum(typo['footer_source'].values()), 0)

    def test_non_slide_landscape_tables_skip_presentation_deck_table_overuse(self) -> None:
        table_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1754 1240" lang="en-US">'
            '<g id="t1" data-pptx-replace-with="table" data-pptx-bounds="80 120 1500 900">'
            '<rect x="80" y="120" width="1500" height="900" fill="#FFFFFF"/>'
            '<text x="120" y="200" font-size="28">Cell</text></g></svg>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'a4l_tables'
            out = project / 'svg_output'
            out.mkdir(parents=True)
            for idx in range(1, 7):
                (out / f'{idx:02d}_page.svg').write_text(table_svg, encoding='utf-8')
            checker = SVGQualityChecker(quick_generate=True)
            with contextlib.redirect_stdout(io.StringIO()):
                checker.check_directory(str(project), 'a4_landscape')
            self.assertFalse(
                any(d['rule'] == 'deck_table_overuse' for d in checker._project_diagnostics())
            )

    def test_frame_density_excludes_ending_role_from_content_pages(self) -> None:
        from svg_quality.frame_density import summarize_deck_framing
        summary = summarize_deck_framing([
            ('01_cover.svg', {'page_role': 'cover'}),
            ('02_body.svg', {'page_role': 'content'}),
            ('03_ending.svg', {'page_role': 'ending'}),
            ('04_closing.svg', {'page_role': 'closing'}),
        ])
        self.assertEqual(summary['content_pages'], 1)

    def test_quick_verify_forwards_pinned_init_format(self) -> None:
        from project_management import quick_verify
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'rollup_demo'
            (project / 'svg_output').mkdir(parents=True)
            (project / 'validation').mkdir(parents=True)
            (project / 'README.md').write_text('- Canvas format: rollup\n', encoding='utf-8')
            (project / 'validation' / 'svg_quality_report.json').write_text(
                json.dumps({
                    'summary': {'passed': 1, 'total': 1, 'errors': 0, 'warnings': 0},
                    'carrier_receipt': {'totals': {}},
                }),
                encoding='utf-8',
            )
            captured = []
            def fake_run(script, *args, **kwargs):
                captured.append((script, args))
                return {'status': 'passed'}
            with patch.object(quick_verify, '_run', side_effect=fake_run):
                quick_verify._check(project, {}, ('--quick-generate',))
            self.assertEqual(captured[0][0], 'svg_quality_checker.py')
            self.assertIn('--format', captured[0][1])
            fmt_idx = captured[0][1].index('--format')
            self.assertEqual(captured[0][1][fmt_idx + 1], 'rollup')


if __name__ == '__main__':
    unittest.main()
