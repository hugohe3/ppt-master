#!/usr/bin/env python3
"""Unit tests for animation_config scaffold, group listing, and trigger_shape guards."""

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_to_pptx.animation_config import (  # noqa: E402
    build_group_listing,
    build_scaffold,
    validate_animation_config,
)


def _write_svg(project: Path, name: str, body: str) -> Path:
    svg_dir = project / 'svg_output'
    svg_dir.mkdir(parents=True, exist_ok=True)
    path = svg_dir / f'{name}.svg'
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">\n'
        f'{body}\n'
        '</svg>\n',
        encoding='utf-8',
    )
    return path


class AnimationConfigToolingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_scaffold_keeps_slides_sparse_so_deck_defaults_inherit(self) -> None:
        _write_svg(
            self.root,
            '01_intro',
            '<g id="bg-layer" data-pptx-layer="master"><rect width="1280" height="720" fill="#FFFFFF"/></g>\n'
            '<g id="hero-card"><rect x="80" y="100" width="400" height="200" fill="#111111"/></g>',
        )
        scaffold = build_scaffold(self.root)
        self.assertIn('defaults', scaffold)
        self.assertEqual(scaffold['defaults']['transition']['effect'], 'fade')
        self.assertEqual(scaffold['defaults']['animation']['effect'], 'none')
        self.assertEqual(scaffold['defaults']['animation']['stagger'], 0.2)
        slide_cfg = scaffold['slides']['01_intro']
        self.assertNotIn('transition', slide_cfg)
        self.assertNotIn('animation', slide_cfg)
        self.assertEqual(slide_cfg['groups'], {'hero-card': {}})

    def test_group_listing_separates_chrome_structural_hyperlink_and_hidden(self) -> None:
        _write_svg(
            self.root,
            '01_mix',
            '<g id="master-bg" data-pptx-layer="master"><rect width="1280" height="720" fill="#FFFFFF"/></g>\n'
            '<g id="page-footer" data-pptx-role="footer"><text x="40" y="700">Footer</text></g>\n'
            '<g id="lead-card"><rect x="80" y="120" width="300" height="160" fill="#2563EB"/></g>\n'
            '<a href="https://example.com"><g id="cta-link"><rect x="420" y="120" width="200" height="80" fill="#10B981"/></g></a>\n'
            '<g id="ghost-box" display="none"><rect x="0" y="0" width="10" height="10" fill="#000000"/></g>',
        )
        lines, anonymous = build_group_listing(self.root)
        self.assertEqual(anonymous, [])
        self.assertEqual(len(lines), 1)
        line = lines[0]
        self.assertTrue(line.startswith('01_mix: lead-card, cta-link'), line)
        self.assertIn('[chrome, animates only when named: page-footer]', line)
        self.assertIn('[structural, never animatable: master-bg]', line)
        self.assertIn('[hyperlink, not valid trigger_shape: cta-link]', line)
        self.assertIn('[hidden, not exported: ghost-box]', line)

    def test_validate_rejects_ancestor_hyperlink_group_as_trigger_shape(self) -> None:
        _write_svg(
            self.root,
            '01_click',
            '<a href="https://example.com"><g id="link-btn"><rect x="80" y="100" width="200" height="60" fill="#2563EB"/></g></a>\n'
            '<g id="answer-card"><rect x="80" y="200" width="300" height="120" fill="#111111"/></g>',
        )
        config = {
            'version': 1,
            'slides': {
                '01_click': {
                    'groups': {
                        'answer-card': {
                            'effect': 'entrance_fade',
                            'trigger': 'on-click',
                            'trigger_shape': 'link-btn',
                        },
                    },
                },
            },
        }
        messages = validate_animation_config(self.root, config)
        self.assertTrue(
            any('hyperlink-bearing group' in m and 'link-btn' in m for m in messages),
            messages,
        )

    def test_validate_rejects_trigger_shape_resolving_to_inherited_none(self) -> None:
        _write_svg(
            self.root,
            '01_trigger',
            '<g id="question-btn"><rect x="80" y="100" width="200" height="60" fill="#2563EB"/></g>\n'
            '<g id="answer-card"><rect x="80" y="200" width="300" height="120" fill="#111111"/></g>',
        )
        bad_config = {
            'version': 1,
            'defaults': {'animation': {'effect': 'none'}},
            'slides': {
                '01_trigger': {
                    'groups': {
                        'answer-card': {
                            'trigger_shape': 'question-btn',
                        },
                    },
                },
            },
        }
        messages = validate_animation_config(self.root, bad_config)
        self.assertTrue(
            any('trigger_shape' in m and 'resolves to "none"' in m for m in messages),
            messages,
        )

        # Inheriting a real slide-level animation effect makes the same row valid.
        good_config = {
            'version': 1,
            'slides': {
                '01_trigger': {
                    'animation': {'effect': 'entrance_fade'},
                    'groups': {
                        'answer-card': {
                            'trigger_shape': 'question-btn',
                        },
                    },
                },
            },
        }
        self.assertEqual(validate_animation_config(self.root, good_config), [])


if __name__ == '__main__':
    unittest.main()
