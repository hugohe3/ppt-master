#!/usr/bin/env python3
"""PPT Master - Confirm UI catalog contracts

Check the shipped selectors, language variants and preview URLs through Flask.

Usage:
    python3 -m unittest tests.test_confirm_ui_catalogs

Examples:
    python3 -m unittest tests.test_confirm_ui_catalogs.CatalogTests

Dependencies:
    Flask, Pillow and local Confirm UI helpers.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from confirm_ui import server  # noqa: E402

STATIC = SCRIPTS_DIR / 'confirm_ui' / 'static'


class CatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        project = tempfile.TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.client = server.create_app(project.name, idle_timeout=0).test_client()
        self.catalogs = self.client.get('/api/catalogs').get_json()

    def _assert_localized(self, entry: dict, field: str) -> None:
        for language in ('zh', 'zh_tw', 'en', 'ja'):
            self.assertTrue(entry[f'{field}_{language}'].strip())

    def test_selector_ids_and_localizations_match_the_shipped_catalog(self) -> None:
        fallback = json.loads((STATIC / 'catalogs.json').read_text(encoding='utf-8'))
        for key, count, groups in (('modes', 5, 0), ('visual_styles', 18, 5), ('image_renderings', 20, 4)):
            with self.subTest(key=key):
                entries = self.catalogs[key]
                self.assertEqual(entries, fallback[key])
                if groups:
                    self.assertEqual(len(entries), groups)
                    for group in entries:
                        self._assert_localized(group, 'group')
                        self.assertTrue(group['items'])
                    entries = [item for group in entries for item in group['items']]
                directory = SCRIPTS_DIR.parent / 'references' / key.replace('_', '-')
                ids = [path.stem for path in directory.glob('*.md') if path.stem != '_index']
                self.assertEqual(len(entries), count)
                self.assertCountEqual([entry['id'] for entry in entries], ids)
                for entry in entries:
                    self._assert_localized(entry, 'label')
                    self._assert_localized(entry, 'desc')

    def test_previews_match_their_own_field_and_are_served_intact(self) -> None:
        for key, folder, extension, mime in (
            ('visual_styles', 'style_previews', 'svg', 'image/svg+xml'),
            ('image_renderings', 'rendering_previews', 'webp', 'image/webp'),
        ):
            entries = [item for group in self.catalogs[key] for item in group['items']]
            names = [f"{item['id']}.{extension}" for item in entries]
            self.assertCountEqual(names, [p.name for p in (STATIC / folder).iterdir()])
            for item, name in zip(entries, names):
                with self.subTest(key=key, name=name):
                    self.assertEqual(item['preview'], f'/static/{folder}/{name}')
                    with self.client.get(item['preview']) as response:
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.mimetype, mime)
                        data = response.get_data()
                    self.assertEqual(data, (STATIC / folder / name).read_bytes())
                    if extension == 'svg':
                        self.assertEqual(ET.fromstring(data).get('viewBox'), '0 0 1280 720')
                    else:
                        with Image.open(io.BytesIO(data)) as image:
                            self.assertEqual((image.format, image.size), ('WEBP', (1280, 720)))
