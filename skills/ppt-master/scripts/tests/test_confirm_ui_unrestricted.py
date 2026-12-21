#!/usr/bin/env python3
"""Exercise Stage 2 recommendation validation and final visual and outline locks."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from confirm_ui import server  # noqa: E402


FIELDS = ['mode', 'visual_style', 'color', 'typography', 'icons', 'image_strategy']


def _candidate(index: int) -> dict:
    face = ('Arial', 'Georgia', 'Consolas')[index]
    return {
        'id': str(index), 'name': face,
        'mode': 'custom', 'mode_behavior': 'Lead with outcomes.',
        'visual_style': 'custom', 'visual_style_behavior': 'Use sharp edges.',
        'icons': 'tabler-outline',
        'color': {'palette': {role: '#123456' for role in server._PALETTE_ROLES}},
        'typography': {
            'heading': {'primary': face, 'css': face},
            'body': {'primary': face, 'css': face}, 'body_size': 24,
            'sizes': {'title': 40, 'subtitle': 30, 'annotation': 18},
        },
        'image_strategy': {
            'rendering': 'custom', 'name': 'Studio', 'visual': 'Portraits',
            'mood': 'Calm', 'behavior': 'Use soft shadows.',
        },
    }


def _recommendations(selected: object = 'unrestricted') -> dict:
    return {
        'stage': 'stage2', 'primary_language': 'en',
        'recommend': {'generation_mode': 'continuous'},
        'refine_spec': {'value': False}, 'design_spec_depth': {'value': 'brief'},
        'outline_mode': {'value': 'unrestricted'},
        'design_directions': {'selected': selected, 'candidates': [_candidate(i) for i in range(3)]},
    }


def _result(**choices: object) -> dict:
    return {
        'stage': 'final', 'generation_mode': 'continuous', 'refine_spec': False,
        'design_spec_depth': 'brief', 'outline_mode': 'unrestricted',
        'design_directions': {'selected': 'unrestricted'}, 'design_direction_mode': 'unrestricted',
        'restricted_fields': [key for key in FIELDS if key in choices],
        'unrestricted_fields': [key for key in FIELDS if key not in choices],
        **choices,
    }


class ConfirmUiUnrestrictedTests(unittest.TestCase):
    def _error(self, payload: dict, recommendations: dict | None = None) -> str | None:
        return server._stage2_solution_error(
            payload, recommendations=recommendations or _recommendations(), main_language='en',
        )

    def test_selected_is_a_strict_union_on_both_sides(self) -> None:
        for selected in (0, 1, 2, 'unrestricted'):
            self.assertIsNone(server._stage2_design_directions_error(_recommendations(selected)))
        for selected in (True, False, 1.0, '0', -1, 3, None, 'direction', [], {}):
            with self.subTest(selected=selected):
                error = server._stage2_design_directions_error(_recommendations(selected))
                self.assertIn('selected', error or '')
                payload = _result(design_directions={'selected': selected})
                self.assertIn('selected', self._error(payload) or '')
        rec = _recommendations()
        rec['design_directions']['candidates'].pop()
        self.assertIn('3 candidates', server._stage2_design_directions_error(rec) or '')

    def test_partition_is_exhaustive_disjoint_and_matches_the_selection(self) -> None:
        for patch in (
            {'design_direction_mode': 'direction'}, {'design_direction_mode': 0},
            {'restricted_fields': None}, {'unrestricted_fields': 'all'},
            {'unrestricted_fields': FIELDS[1:]}, {'restricted_fields': ['color']},
            {'unrestricted_fields': [*FIELDS[1:], 'color']},
            {'unrestricted_fields': [*FIELDS[1:], 'other']},
            {'unrestricted_fields': [*FIELDS[1:], {}]},
        ):
            with self.subTest(patch=patch):
                self.assertIsNotNone(self._error({**_result(), **patch}))
                rec = {**_recommendations(), 'design_direction_mode': 'unrestricted',
                       'restricted_fields': [], 'unrestricted_fields': FIELDS, **patch}
                self.assertIsNotNone(server._stage2_design_directions_error(rec))
        payload = _result()
        del payload['design_directions']
        self.assertIsNone(self._error(payload))
        del payload['restricted_fields']
        self.assertIn('restricted_fields', self._error(payload) or '')

    def test_only_explicit_restrictions_require_complete_values(self) -> None:
        self.assertIsNone(self._error(_result()))
        self.assertIsNone(self._error({**_result(), 'mode': 'unrestricted', 'icons': '', 'color': None}))
        candidate = _candidate(0)
        for key in FIELDS:
            with self.subTest(key=key):
                choice = {key: candidate[key]}
                behavior = f'{key}_behavior'
                if behavior in candidate:
                    self.assertIn(behavior, self._error(_result(**choice)) or '')
                    choice[behavior] = candidate[behavior]
                self.assertIsNone(self._error(_result(**choice)))
                self.assertIsNotNone(self._error({**_result(), **choice}))
                self.assertIsNotNone(self._error(_result(**{key: ''})))
        payload = _result(image_usage=['ai'])
        self.assertIn('image_ai_path', self._error(payload) or '')
        self.assertIsNone(self._error({**payload, 'image_ai_path': 'A'}))

    def test_custom_profile_locks_require_both_value_and_behavior(self) -> None:
        for key in ('mode', 'visual_style'):
            behavior = f'{key}_behavior'
            rec = _recommendations()
            rec[key] = {'value': 'custom', 'locked': True}
            self.assertIn(behavior, server._stage2_design_directions_error(rec) or '')
            rec[behavior] = {'value': 'Preserve the source.', 'locked': True}
            self.assertIsNone(server._stage2_design_directions_error(rec))
            payload = _result(**{key: 'custom', behavior: 'Changed'})
            self.assertIn(behavior, self._error(payload, rec) or '')
            del rec[key]
            self.assertIn(behavior, server._stage2_design_directions_error(rec) or '')

    def test_concrete_directions_preserve_all_components_and_legacy_clients(self) -> None:
        candidate = _candidate(1)
        payload = _result(**candidate, design_direction_mode='direction', design_directions={'selected': 1})
        self.assertIsNone(self._error(payload))
        for key in FIELDS:
            incomplete = dict(payload)
            del incomplete[key]
            self.assertIsNotNone(self._error(incomplete))
        legacy = {key: payload[key] for key in (
            'stage', 'generation_mode', 'refine_spec', 'design_spec_depth', 'color', 'typography',
        )}
        self.assertIsNone(self._error(legacy, _recommendations(0)))
        self.assertIn('design_direction_mode', self._error(legacy) or '')

    def test_outline_depth_matrix_and_coupled_controls(self) -> None:
        for mode, depth, valid in (
            ('unrestricted', 'brief', True), ('unrestricted', 'complete', False),
            ('planned', 'brief', True), ('planned', 'complete', True),
            ('other', 'brief', False), (None, 'brief', False), ([], 'brief', False),
        ):
            with self.subTest(mode=mode, depth=depth):
                rec = _recommendations()
                rec.update(outline_mode={'value': mode}, design_spec_depth={'value': depth})
                self.assertEqual(server._stage2_production_recommendations_error(rec) is None, valid)
                self.assertEqual(self._error(_result(outline_mode=mode, design_spec_depth=depth)) is None, valid)
        for change in ({'generation_mode': 'split'}, {'refine_spec': True}):
            payload = _result(**change, design_spec_depth='complete')
            self.assertIn('outline_mode', self._error(payload) or '')
            self.assertIsNone(self._error({**payload, 'outline_mode': 'planned'}))
        rec = _recommendations()
        rec['outline_mode']['locked'] = True
        self.assertIn('locked outline_mode', self._error(_result(outline_mode='planned'), rec) or '')

    def _prepare_stage2(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        tmp = temporary.name
        confirm = Path(tmp) / 'confirm_ui'
        confirm.mkdir()
        stage1 = {
            'stage': 'stage1', 'primary_language': 'en',
            'template_options': {
                'schema_version': 1, 'phase': 'template', 'default_mode': 'free_design',
                'explicit_workspace_roots': [],
            },
        }
        (confirm / 'recommendations.stage1.json').write_text(json.dumps(stage1), encoding='utf-8')
        client = server.create_app(tmp, idle_timeout=0).test_client()
        options = client.get('/api/recommendations').get_json()['template_options']
        response = client.post('/api/confirm', json={
            'stage': 'stage1', 'options_sha256': options['options_sha256'],
            'template_selection': {'mode': 'free_design', 'selection_keys': []},
        })
        self.assertEqual(response.status_code, 200, response.get_json())
        receipt = confirm / 'result.json'
        return client, confirm, receipt

    def test_legacy_staged_file_uses_planned_complete_without_rewriting(self) -> None:
        client, confirm, receipt = self._prepare_stage2()
        rec = _recommendations(0)
        rec['selection_sha256'] = json.loads(receipt.read_bytes())['selection_sha256']
        del rec['outline_mode'], rec['design_spec_depth']
        path = confirm / 'recommendations.stage2.json'
        path.write_text(json.dumps(rec), encoding='utf-8')
        served = client.get('/api/recommendations').get_json()
        self.assertEqual(served['outline_mode'], {'value': 'planned'})
        self.assertEqual(served['design_spec_depth'], {'value': 'complete'})
        self.assertEqual(json.loads(path.read_bytes()), rec)

    def test_locks_cannot_be_removed_or_replaced_before_persisting(self) -> None:
        client, confirm, receipt = self._prepare_stage2()
        original = receipt.read_bytes()
        rec = _recommendations()
        rec['selection_sha256'] = json.loads(original)['selection_sha256']
        rec['outline_mode'] = {'value': 'planned', 'locked': True}
        rec['design_directions']['locked'] = True
        rec['icons'] = {'value': 'tabler-outline', 'locked': True}
        (confirm / 'recommendations.stage2.json').write_text(json.dumps(rec), encoding='utf-8')
        self.assertEqual(client.get('/api/recommendations').status_code, 200)
        valid = _result(icons='tabler-outline', outline_mode='planned')
        for payload, key in (
            (_result(outline_mode='planned'), 'icons'),
            ({**valid, 'icons': 'none'}, 'icons'),
            ({**valid, 'outline_mode': 'unrestricted'}, 'outline_mode'),
            ({**valid, 'design_directions': {'selected': 2}}, 'selected'),
        ):
            response = client.post('/api/confirm', json=payload)
            self.assertEqual(response.status_code, 400, response.get_json())
            self.assertIn(key, response.get_json()['error'])
            self.assertEqual(receipt.read_bytes(), original)
        response = client.post('/api/confirm', json={**valid, 'mode_behavior': 'stale'})
        self.assertEqual(response.status_code, 200, response.get_json())
        saved = json.loads(receipt.read_bytes())
        self.assertEqual(saved['restricted_fields'], ['icons'])
        self.assertEqual(saved['icons'], 'tabler-outline')
        self.assertNotIn('mode_behavior', saved)
