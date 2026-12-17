#!/usr/bin/env python3
"""Regression tests for the project image lock parser."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from project_management.project_specs import parse_spec_lock_image_value  # noqa: E402


class ScriptImageLockTests(unittest.TestCase):
    def test_script_source_and_path_are_projected(self) -> None:
        for extension in ('png', 'jpg', 'svg'):
            with self.subTest(extension=extension):
                path = f'images/land.{extension}'
                row = parse_spec_lock_image_value('land', f'{path} | source=Script | crop=no-crop')
                self.assertEqual(row, {
                    'path': path, 'source': 'script', 'crop': 'no-crop',
                    'pattern': '', 'legacy': 'false',
                })

    def test_script_source_keeps_existing_lock_requirements(self) -> None:
        for value, error in (
            ('images/land.svg | source=scripts | crop=adaptive', 'source must be one of'),
            ('../land.svg | source=script | crop=adaptive', 'canonical project path'),
            ('images/land.py | source=script | crop=adaptive', 'invalid image path'),
            ('images/land.png | source=script', 'misses metadata field'),
            ('images/land.png | source=script | crop=stretch', 'crop must be one of'),
        ):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, error):
                parse_spec_lock_image_value('land', value)
