#!/usr/bin/env python3
"""
PPT Master - Confirm UI Preset Contracts

Exercise free-design submissions through Flask and compile a confirmed rendering.

Usage:
    python3 -m unittest tests.test_confirm_ui_presets

Examples:
    python3 -m unittest tests.test_confirm_ui_presets.PresetTests

Dependencies:
    Flask and local PPT Master modules.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import project_manager  # noqa: E402
from confirm_ui import server  # noqa: E402
from project_management.project_specs import parse_spec_lock  # noqa: E402

FIELDS = (
    'mode', 'visual_style', 'color', 'typography', 'icons', 'image_strategy',
    'page_count', 'image_usage', 'delivery_purpose',
)


def _suggestions() -> dict:
    return {
        'color': [
            {
                'name': name, 'note': 'Regional survey',
                'palette': {
                    'background': '#FFFFFF', 'secondary_bg': '#EBEFF0', 'primary': primary,
                    'accent': '#B23C17', 'secondary_accent': '#74A89A', 'body_text': '#142532',
                },
            }
            for name, primary in (('Lake', '#123456'), ('Coast', '#145C69'), ('Forest', '#346034'))
        ],
        'typography': [
            {'name': 'Data', 'title_font': 'Aptos Display', 'body_font': 'Aptos', 'body_size': 20},
            {'title_font': 'Georgia', 'body_font': 'Arial', 'sizes': {'title': 42}},
            {'title_font': ' Calibri ', 'body_font': 'Verdana', 'note': 'Compact labels'},
        ],
        'visual_style': ['swiss-minimal', {'id': ' data-journalism ', 'note': 'Survey data'}, 'blueprint'],
        'image_strategy': ['vector-illustration', 'blueprint', 'editorial'],
        'mode': ['pyramid', 'briefing', 'narrative'],
        'icons': ['tabler-outline', 'phosphor-duotone', {'id': 'chunk-filled'}],
        'page_count': '10-12', 'delivery_purpose': 'balanced', 'image_usage': ['provided', 'web'],
    }


def _final(**choices: object) -> dict:
    return {
        'stage': 'final', 'design_direction_mode': 'unrestricted',
        'restricted_fields': [key for key in FIELDS if key in choices],
        'unrestricted_fields': [key for key in FIELDS if key not in choices],
        **choices,
    }


class PresetTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name) / 'survey_ppt169_20261222'
        self.confirm = self.project / 'confirm_ui'
        self.confirm.mkdir(parents=True)
        self.receipt = self.confirm / 'result.json'
        self.client = server.create_app(str(self.project), idle_timeout=0).test_client()
        stage1 = {
            'stage': 'stage1', 'primary_language': 'en',
            'template_options': {
                'schema_version': 1, 'phase': 'template', 'default_mode': 'free_design',
                'explicit_workspace_roots': [],
            },
        }
        (self.confirm / 'recommendations.stage1.json').write_text(json.dumps(stage1), encoding='utf-8')
        options = self.client.get('/api/recommendations').get_json()['template_options']
        response = self.client.post('/api/confirm', json={
            'stage': 'stage1', 'options_sha256': options['options_sha256'],
            'template_selection': {'mode': 'free_design', 'selection_keys': []},
        })
        self.assertEqual(response.status_code, 200, response.get_json())
        self.original = self.receipt.read_bytes()
        self._stage2()

    def _stage2(self, **options: object) -> None:
        data = {
            'stage': 'stage2', 'selection_sha256': json.loads(self.original)['selection_sha256'],
            **options,
        }
        (self.confirm / 'recommendations.stage2.json').write_text(json.dumps(data), encoding='utf-8')

    def _submit(self, payload: dict) -> dict:
        # Replay the same confirmed Stage 1 for each independent subtest.
        self.receipt.write_bytes(self.original)
        response = self.client.post('/api/confirm', json=payload)
        self.assertEqual(response.status_code, 200, response.get_json())
        saved = json.loads(self.receipt.read_bytes())
        self.assertEqual(saved['status'], 'confirmed')
        return saved

    def _reject(self, payload: dict, field: str) -> str:
        response = self.client.post('/api/confirm', json=payload)
        self.assertEqual(response.status_code, 400, response.get_json())
        error = response.get_json()['error']
        self.assertIn(field, error)
        self.assertEqual(self.receipt.read_bytes(), self.original)
        return error

    def test_defaults_leave_all_dimensions_unrestricted(self) -> None:
        for payload in ({'stage': 'final'}, _final()):
            with self.subTest(payload=payload):
                saved = self._submit(payload)
                self.assertEqual(saved['restricted_fields'], [])
                self.assertCountEqual(saved['unrestricted_fields'], FIELDS)
                self.assertTrue(set(server._VISUAL_FIELDS).isdisjoint(saved))

    def test_suggestions_are_served_without_prefilling_or_persisting(self) -> None:
        hints = _suggestions()
        self._stage2(suggestions=hints)
        path = self.confirm / 'recommendations.stage2.json'
        original = path.read_bytes()
        response = self.client.get('/api/recommendations')
        self.assertEqual(response.status_code, 200, response.get_json())
        served = response.get_json()
        options = served['suggestions']
        self.assertEqual(set(options), set(FIELDS))
        for field in server._VISUAL_FIELDS:
            self.assertEqual(len(options[field]), 3)
            self.assertNotIn(field, served['recommend'])
            self.assertNotIn(field, served)
        self.assertEqual(options['color'], hints['color'])
        self.assertEqual(options['typography'][2]['title_font'], 'Calibri')
        self.assertEqual(options['visual_style'][1], {'id': 'data-journalism', 'note': 'Survey data'})
        self.assertEqual(options['icons'][0]['id'], 'tabler-outline')
        self.assertEqual(served['page_count']['value'], 'unrestricted')
        self.assertEqual(served['recommend']['delivery_purpose'], 'unrestricted')
        self.assertEqual(served['recommend']['image_usage'], ['unrestricted'])
        for payload in ({'stage': 'final'}, _final(), {**_final(), 'suggestions': hints}):
            saved = self._submit(payload)
            self.assertEqual(saved['restricted_fields'], [])
            self.assertCountEqual(saved['unrestricted_fields'], FIELDS)
            self.assertTrue(set(server._VISUAL_FIELDS).isdisjoint(saved))
            self.assertNotIn('suggestions', saved)
            self.assertEqual(saved['page_count'], 'unrestricted')
            self.assertEqual(saved['image_usage'], ['unrestricted'])
            self.assertEqual(saved['delivery_purpose'], 'unrestricted')
        self.assertEqual(path.read_bytes(), original)

    def test_adopted_suggestions_use_the_existing_final_shapes(self) -> None:
        self._stage2(suggestions=_suggestions())
        options = self.client.get('/api/recommendations').get_json()['suggestions']
        pair = options['typography'][0]
        color = options['color'][1]
        choices = {
            'color': {'name': color['name'], 'palette': color['palette']},
            'typography': {
                'heading': {'primary': pair['title_font'], 'css': pair['title_font']},
                'body': {'primary': pair['body_font'], 'css': pair['body_font']},
                'body_size': pair['body_size'], 'sizes': {'title': 40, 'subtitle': 28, 'annotation': 16},
            },
            'mode': options['mode'][1]['id'], 'icons': options['icons'][2]['id'],
            'visual_style': options['visual_style'][1]['id'],
            'image_strategy': {'rendering': options['image_strategy'][0]['id']},
            **{key: options[key] for key in server._COMMON_FIELDS},
        }
        for field, choice in choices.items():
            with self.subTest(field=field):
                saved = self._submit(_final(**{field: choice}))
                self.assertEqual(saved[field], choice)
                self.assertEqual(saved['restricted_fields'], [field])
                self.assertNotIn('suggestions', saved)

    def test_suggestions_respect_explicit_locks_and_common_vocabulary(self) -> None:
        self._stage2(
            mode={'value': 'showcase', 'locked': True}, page_count={'value': '7', 'locked': True},
            suggestions={'mode': ['pyramid'], 'page_count': 12, 'image_usage': 'search',
                         'icons': ['emoji', 'none', 'tabler-filled']},
        )
        options = self.client.get('/api/recommendations').get_json()['suggestions']
        self.assertEqual(options['page_count'], '12')
        self.assertEqual(options['image_usage'], ['web'])
        self._reject(_final(mode='pyramid', page_count='7'), 'mode')
        saved = self._submit({'stage': 'final'})
        self.assertEqual(saved['restricted_fields'], ['mode', 'page_count'])
        self.assertEqual((saved['mode'], saved['page_count']), ('showcase', '7'))

    def test_invalid_suggestions_block_serving_and_stale_submission(self) -> None:
        pair = _suggestions()['typography'][0]
        palette = _suggestions()['color'][0]['palette']
        invalid = [
            None, [], {'unknown': []}, {'mode': 'pyramid'}, {'mode': ['pyramid'] * 4},
            {'mode': ['swiss-minimal']}, {'visual_style': [{'id': 'minimalist-swiss'}]},
            {'image_strategy': ['swiss-minimal']}, {'image_strategy': [{'id': []}]},
            {'icons': ['simple-icons']}, {'icons': [{'id': 'none', 'note': 5}]},
            {'color': [{'palette': {'background': '#FFF'}}]}, {'color': ['lake']},
            {'typography': [{**pair, 'body_font': '  '}]}, {'typography': [{'body_font': 'Arial'}]},
            {'typography': [{**pair, 'title_english': '  '}]}, {'typography': [{**pair, 'body_english': 3}]},
            {'typography': [{**pair, 'body_english': 'Arial, Calibri'}]},
            {'typography': [{**pair, 'sizes': []}]}, {'typography': [{**pair, 'sizes': {'typo': 40}}]},
            {'typography': [{**pair, 'sizes': {'subtitle': -1}}]},
            {'page_count': 0}, {'page_count': True}, {'page_count': ''}, {'page_count': '12-10'},
            {'delivery_purpose': 'video'}, {'image_usage': ['none', 'web']}, {'image_usage': ['photo']},
        ]
        invalid.extend({'color': [{'palette': {**palette, role: '#GGG'}}]} for role in palette)
        invalid.extend({'typography': [{**pair, 'body_size': bad}]} for bad in (0, True, 'xx', None))
        for hints in invalid:
            with self.subTest(hints=hints):
                self._stage2(suggestions=hints)
                response = self.client.get('/api/recommendations')
                self.assertEqual(response.status_code, 400, response.get_json())
                self.assertIn('suggestions', response.get_json()['error'])
                self.assertEqual(self.client.post('/api/confirm', json=_final()).status_code, 409)
                self.assertEqual(self.receipt.read_bytes(), self.original)

    def test_every_served_preset_is_independently_selectable(self) -> None:
        catalogs = self.client.get('/api/catalogs').get_json()
        for field, name, count in (
            ('mode', 'modes', 5), ('visual_style', 'visual_styles', 18),
            ('image_strategy', 'image_renderings', 20),
        ):
            items = catalogs[name]
            if field != 'mode':
                items = [item for group in items for item in group['items']]
            self.assertEqual(len(items), count)
            for item in items:
                with self.subTest(field=field, preset=item['id']):
                    value = {'rendering': item['id']} if field == 'image_strategy' else item['id']
                    saved = self._submit(_final(**{field: value}))
                    self.assertEqual(saved[field], value)
                    self.assertEqual(saved['restricted_fields'], [field])
                    self.assertCountEqual(saved['unrestricted_fields'], set(FIELDS) - {field})
                    self.assertEqual(saved['image_usage'], ['unrestricted'])
                    self.assertFalse((set(server._VISUAL_FIELDS) - {field}).intersection(saved))

    def test_shared_ids_and_similar_names_keep_their_own_fields(self) -> None:
        for style, rendering in (
            ('sketch-notes', 'sketch-notes'), ('swiss-minimal', 'minimalist-swiss'),
        ):
            with self.subTest(style=style, rendering=rendering):
                saved = self._submit(_final(
                    mode=' pyramid ', mode_behavior='stale', visual_style=f' {style} ',
                    visual_style_behavior='stale',
                    image_strategy={'rendering': f' {rendering} ', 'behavior': 'stale'},
                ))
                self.assertEqual(saved['restricted_fields'], ['mode', 'visual_style', 'image_strategy'])
                self.assertEqual(saved['mode'], 'pyramid')
                self.assertEqual(saved['visual_style'], style)
                self.assertEqual(saved['image_strategy'], {'rendering': rendering})
                self.assertNotIn('mode_behavior', saved)
                self.assertNotIn('visual_style_behavior', saved)

    def test_wrong_catalog_and_misplaced_rendering_never_replace_stage1(self) -> None:
        for field, value in (
            ('mode', 'sketch-notes'), ('visual_style', 'minimalist-swiss'),
            ('image_strategy', 'swiss-minimal'),
        ):
            label = 'image_strategy.rendering' if field == 'image_strategy' else field
            for invalid in (value, '_index', 'unknown'):
                with self.subTest(field=field, invalid=invalid):
                    choice = {'rendering': invalid} if field == 'image_strategy' else invalid
                    error = self._reject(_final(**{field: choice}), label)
                    self.assertIn(invalid, error)
                    self.assertIn('/api/catalogs', error)
        for payload in ({'stage': 'final'}, _final(), _final(image_strategy={'rendering': 'flat'})):
            self._reject({**payload, 'image_rendering': 'sketch-notes'}, 'image_strategy.rendering')

    def test_missing_and_malformed_values_are_rejected(self) -> None:
        for value in (None, 42, [], {}, '   ', 'unrestricted'):
            with self.subTest(value=value):
                self._reject(_final(mode=value), 'mode')
                self._reject(_final(visual_style=value), 'visual_style')
                self._reject(_final(image_strategy={'rendering': value}), 'image_strategy.rendering')
        self._reject(_final(image_strategy='flat'), 'image_strategy.rendering')

    def test_custom_requires_its_own_nonempty_behavior(self) -> None:
        self._reject(_final(mode='custom'), 'mode_behavior')
        self._reject(_final(visual_style='custom'), 'visual_style_behavior')
        self._reject(_final(image_strategy={'rendering': 'custom'}), 'behavior')
        self._reject(_final(image_strategy={'rendering': 'custom', 'behavior': '', 'custom': 'old'}), 'behavior')
        for behavior in (None, '', ' \t ', 42):
            with self.subTest(behavior=behavior):
                self._reject(_final(mode=' custom ', mode_behavior=behavior), 'mode_behavior')
                self._reject(_final(visual_style=' custom ', visual_style_behavior=behavior), 'visual_style_behavior')
                self._reject(_final(image_strategy={'rendering': ' custom ', 'behavior': behavior}), 'behavior')
        saved = self._submit(_final(
            mode=' custom ', mode_behavior=' Lead with data. ',
            visual_style=' custom ', visual_style_behavior=' Thin lines. ',
            image_strategy={'rendering': ' custom ', 'behavior': ' Warm light. '},
        ))
        self.assertEqual((saved['mode'], saved['mode_behavior']), ('custom', 'Lead with data.'))
        self.assertEqual((saved['visual_style'], saved['visual_style_behavior']), ('custom', 'Thin lines.'))
        self.assertEqual(saved['image_strategy'], {'rendering': 'custom', 'behavior': 'Warm light.'})

    def test_locked_presets_survive_normalization_and_reject_changes(self) -> None:
        self._stage2(
            mode={'locked': True, 'value': ' pyramid '},
            image_strategy={'locked': True, 'value': {'rendering': ' flat '}},
        )
        self._reject(_final(mode='briefing', image_strategy={'rendering': 'flat'}), 'mode')
        self._reject(_final(mode='pyramid', image_strategy={'rendering': 'nature'}), 'image_strategy')
        self._reject({'stage': 'final', 'mode': 'unknown'}, 'mode')
        self._reject({'stage': 'final', 'image_strategy': {'rendering': 'bad'}}, 'image_strategy')
        saved = self._submit(_final(mode='pyramid', image_strategy={'rendering': 'flat'}))
        self.assertEqual(saved['restricted_fields'], ['mode', 'image_strategy'])

    def test_compact_release_clears_only_the_padded_choice(self) -> None:
        self._stage2(mode={'value': ' custom '}, mode_behavior={'value': 'Story'}, visual_style={'value': ' zine '})
        saved = self._submit({'stage': 'final', 'mode': ' unrestricted '})
        self.assertEqual(saved['restricted_fields'], ['visual_style'])
        self.assertEqual(saved['visual_style'], 'zine')
        self.assertNotIn('mode_behavior', saved)

    def test_rendering_never_overrides_image_sources(self) -> None:
        for sources in (['web'], ['provided'], ['none'], ['ai', 'provided']):
            with self.subTest(sources=sources):
                payload = _final(image_strategy={'rendering': 'flat'}, image_usage=sources)
                if 'ai' in sources:
                    payload['image_ai_path'] = 'auto'
                saved = self._submit(payload)
                self.assertEqual(saved['image_strategy'], {'rendering': 'flat'})
                self.assertEqual(saved['image_usage'], sources)
                self.assertEqual('image_ai_path' in saved, 'ai' in sources)

    def test_rendering_only_receipt_compiles_and_validates(self) -> None:
        saved = self._submit(_final(image_strategy={'rendering': 'sketch-notes'}))
        self.assertEqual(saved['restricted_fields'], ['image_strategy'])
        # Author the equivalent Design Spec from the actual receipt, as the Strategist does.
        design = f"""<!-- ppt-master-schema: design-spec/v1 -->
# Survey - Design Spec

## I. Project Information

| Item | Value |
| --- | --- |
| Project Name | Survey |
| Outline Mode | {saved['outline_mode']} |
| Page Count | {saved['page_count']} |
| Primary Language | {saved['primary_language']} |
| Target Audience | |
| Communication Intent | |
| Desired Audience Outcome | |
| Core Message / Ask / Action | |
| Delivery Context | |
| Artifact Afterlife | |
| Reading Mode | {saved['delivery_purpose']} |
| Content Strategy | |
| Design Style | unrestricted |
| AI Image Acquisition Path | {saved['image_ai_path']} |
| Generation Mode | continuous |
| Spec Refinement | disabled |
| Speaker Notes | enabled |
| Custom Animations | enabled |
| Narration Audio | disabled |
| Required Coverage | Report the survey results. |

## II. Canvas Specification

| Property | Value |
| --- | --- |
| Format | PPT 16:9 |
| Dimensions | 1280 × 720 |
| viewBox | 0 0 1280 720 |

## III. Visual Theme

### AI Image Strategy

- **Image Rendering**: {saved['image_strategy']['rendering']}
"""
        (self.project / 'design_spec.md').write_text(design, encoding='utf-8')
        (self.project / 'README.md').write_text('# Survey\n', encoding='utf-8')
        slide = self.project / 'svg_output' / '01_cover.svg'
        slide.parent.mkdir()
        slide.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720"/>', encoding='utf-8')
        for command in ('compile-lock', 'validate'):
            with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
                status = project_manager.main([command, str(self.project)])
            self.assertEqual(status, 0, stdout.getvalue() + stderr.getvalue())
        lock = parse_spec_lock(self.project / 'spec_lock.md')
        self.assertEqual(lock['colors'], {'image_rendering': 'sketch-notes'})
        self.assertNotIn('mode', lock)
        self.assertNotIn('visual_style', lock)
