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

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import config  # noqa: E402
import project_utils  # noqa: E402
from confirm_ui import server  # noqa: E402
from svg_to_pptx.pptx_package import dimensions  # noqa: E402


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
        for alias, target in project_utils.CANVAS_FORMAT_ALIASES.items():
            with self.subTest(alias=alias):
                self.assertIn(target, config.CANVAS_FORMATS)
                self.assertEqual(project_utils.normalize_canvas_format(alias), target)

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

    def test_confirm_ui_catalogs_cover_all_registered_formats_in_four_languages(self) -> None:
        static_path = SCRIPTS_DIR / 'confirm_ui' / 'static' / 'catalogs.json'
        static_data = json.loads(static_path.read_text(encoding='utf-8'))
        static_canvas = {item['id']: item for item in static_data['canvas']}
        self.assertEqual(list(static_canvas.keys()), list(config.CANVAS_FORMATS.keys()))

        with tempfile.TemporaryDirectory() as tmp:
            client = server.create_app(tmp, idle_timeout=0).test_client()
            served = client.get('/api/catalogs').get_json()['canvas']
        self.assertEqual([item['id'] for item in served], list(config.CANVAS_FORMATS.keys()))

        for item in served:
            fmt = config.CANVAS_FORMATS[item['id']]
            with self.subTest(fmt=item['id']):
                self.assertEqual(item['dim'], fmt['dimensions'])
                self.assertEqual(item['viewbox'], fmt['viewbox'])
                for lang in ('zh', 'zh_tw', 'en', 'ja'):
                    self.assertTrue(item[f'label_{lang}'].strip())
                    self.assertTrue(item[f'use_{lang}'].strip())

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


if __name__ == '__main__':
    unittest.main()
