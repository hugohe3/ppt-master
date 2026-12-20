#!/usr/bin/env python3
"""Focused tests for Confirm UI Design Spec depth validation."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from confirm_ui import server  # noqa: E402


def _recommendations(
    depth: object = 'brief',
    *,
    generation_mode: str = 'continuous',
    refine_spec: bool = False,
) -> dict:
    data = {
        'recommend': {'generation_mode': generation_mode},
        'refine_spec': {'value': refine_spec},
    }
    if depth is not None:
        data['design_spec_depth'] = {'value': depth}
    return data


def _result(
    *,
    generation_mode: str = 'continuous',
    refine_spec: bool = False,
    depth: str = 'brief',
) -> dict:
    return {
        'generation_mode': generation_mode,
        'refine_spec': refine_spec,
        'design_spec_depth': depth,
    }


class ConfirmUiDesignSpecDepthTests(unittest.TestCase):
    def test_missing_recommendation_field_is_rejected(self) -> None:
        error = server._stage2_production_recommendations_error(
            _recommendations(None)
        )

        self.assertIn('design_spec_depth.value', error or '')

    def test_invalid_recommendation_value_is_rejected(self) -> None:
        error = server._stage2_production_recommendations_error(
            _recommendations(['brief'])
        )

        self.assertIn('"brief" or "complete"', error or '')

    def test_brief_is_accepted_without_coupling_conditions(self) -> None:
        self.assertIsNone(
            server._stage2_production_recommendations_error(_recommendations())
        )
        self.assertIsNone(server._stage2_production_result_error(_result()))

    def _prepare_stage2(self, production: dict, **stage1_fields: dict) -> dict:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        confirm = Path(temporary.name) / 'confirm_ui'
        confirm.mkdir()
        stage1 = {
            'stage': 'stage1', 'primary_language': 'en',
            'content_divergence': {'value': 'Keep wording', 'locked': True},
            'template_options': {
                'schema_version': 1, 'phase': 'template', 'default_mode': 'free_design',
                'explicit_workspace_roots': [],
            },
            **stage1_fields,
        }
        (confirm / 'recommendations.stage1.json').write_text(json.dumps(stage1), encoding='utf-8')
        self.client = server.create_app(temporary.name, idle_timeout=0).test_client()
        options = self.client.get('/api/recommendations').get_json()['template_options']
        response = self.client.post('/api/confirm', json={
            'stage': 'stage1', 'options_sha256': options['options_sha256'],
            'template_selection': {'mode': 'free_design', 'selection_keys': []},
        })
        self.assertEqual(response.status_code, 200, response.get_json())
        self.receipt = confirm / 'result.json'
        palette = {role: '#123456' for role in server._PALETTE_ROLES}
        fonts = [{
            'heading': {'primary': face, 'css': face},
            'body': {'primary': face, 'css': face}, 'body_size': 24,
            'sizes': {'title': 40, 'subtitle': 30, 'annotation': 18},
        } for face in ('Arial', 'Georgia', 'Consolas')]
        stage2 = {
            **production, 'stage': 'stage2',
            'selection_sha256': json.loads(self.receipt.read_bytes())['selection_sha256'],
            'color': {'candidates': [palette] * 3}, 'typography': {'candidates': fonts},
        }
        (confirm / 'recommendations.stage2.json').write_text(json.dumps(stage2), encoding='utf-8')
        response = self.client.get('/api/recommendations')
        self.assertEqual(response.status_code, 200, response.get_json())
        for field in ('page_count', 'design_spec_depth'):
            if field in production:
                self.assertEqual(response.get_json()[field], production[field])
        return {
            **_result(depth='complete'), 'stage': 'final', 'page_count': '12',
            'color': palette, 'typography': fonts[0],
        }

    def _assert_rejected(self, final: dict, field: str) -> None:
        previous = self.receipt.read_bytes()
        response = self.client.post('/api/confirm', json=final)
        self.assertEqual(response.status_code, 400, response.get_json())
        self.assertIn(field, response.get_json()['error'])
        self.assertEqual(self.receipt.read_bytes(), previous)

    def test_final_confirmation_checks_locks_before_writing(self) -> None:
        stage2 = _recommendations('complete')
        stage2['page_count'] = {'value': '12', 'locked': True}
        stage2['design_spec_depth']['locked'] = True
        final = self._prepare_stage2(stage2)
        for key, changed in (('page_count', '10'), ('design_spec_depth', 'brief')):
            with self.subTest(key=key):
                self._assert_rejected({**final, key: changed}, key)

        response = self.client.post('/api/confirm', json=final)
        self.assertEqual(response.status_code, 200, response.get_json())
        saved = json.loads(self.receipt.read_bytes())
        self.assertEqual(saved['page_count'], '12')
        self.assertEqual(saved['design_spec_depth'], 'complete')
        self.assertEqual(saved['content_divergence'], 'Keep wording')

    def test_stage1_production_locks_cannot_override_stage2(self) -> None:
        stale = {**_result(), 'page_count': '9'}
        stage2 = _recommendations('complete', generation_mode='split')
        final = self._prepare_stage2(
            stage2,
            canvas={'value': 'ppt169', 'locked': True},
            **{key: {'value': value, 'locked': True} for key, value in stale.items()},
        )
        # Simulate a receipt written before Stage 1 filtered production locks.
        previous = json.loads(self.receipt.read_bytes())
        self.assertTrue(stale.keys().isdisjoint(previous['_locked_recommendations']))
        previous['_locked_recommendations'].update(stale)
        self.receipt.write_text(json.dumps(previous), encoding='utf-8')

        final['generation_mode'] = 'split'
        response = self.client.post('/api/confirm', json=final)
        self.assertEqual(response.status_code, 200, response.get_json())
        saved = json.loads(self.receipt.read_bytes())
        for key in stale:
            self.assertEqual(saved[key], final[key])
        self.assertEqual(saved['content_divergence'], 'Keep wording')
        self.assertEqual(saved['canvas'], 'ppt169')
        self.assertIsNone(server._stage2_production_result_error(saved, stage2))

    def test_locked_refinement_cannot_be_disabled_to_submit_brief(self) -> None:
        stage2 = _recommendations('complete', refine_spec=True)
        stage2['refine_spec']['locked'] = True
        final = self._prepare_stage2(stage2)
        self._assert_rejected({**final, 'design_spec_depth': 'brief'}, 'refine_spec')
        self._assert_rejected(final, 'refine_spec')

    def test_locked_generation_mode_cannot_be_changed_even_with_complete_depth(self) -> None:
        stage2 = _recommendations('complete', generation_mode='split')
        stage2['generation_mode'] = {'value': 'split', 'locked': True}
        final = self._prepare_stage2(stage2)
        self._assert_rejected(final, 'generation_mode')

    def test_production_is_validated_after_restoring_other_locks(self) -> None:
        stage2 = _recommendations('complete')
        stage2['recommend']['image_ai_path'] = 'A'
        stage2['image_usage'] = {'value': ['ai'], 'locked': True}
        final = self._prepare_stage2(stage2)
        self._assert_rejected(final, 'image_ai_path')

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the Confirm UI VM')
    def test_explicit_false_overrides_legacy_refinement_with_locked_brief(self) -> None:
        stage2 = _recommendations()
        stage2['recommend']['refine_spec'] = True
        stage2['design_spec_depth']['locked'] = True
        final = self._prepare_stage2(stage2)
        script = """
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync(process.argv[1], 'utf8');
const exercise = `
    CAT = {};
    REC = recommendations;
    initProductionState();
    const explicit = {...STATE};
    delete REC.refine_spec;
    initProductionState();
    return [explicit, STATE];
})();`;
const states = vm.runInNewContext(app.slice(0, app.indexOf('// ---- boot')) + exercise, {
    navigator: {language: 'en'}, recommendations: JSON.parse(fs.readFileSync(0, 'utf8'))
});
process.stdout.write(JSON.stringify(states));
"""
        run = subprocess.run(
            ['node', '-e', script, str(SCRIPTS_DIR / 'confirm_ui' / 'static' / 'app.js')],
            input=self.client.get('/api/recommendations').get_data(as_text=True),
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        explicit, legacy = json.loads(run.stdout)
        self.assertIs(explicit['refine_spec'], False)
        self.assertEqual(explicit['design_spec_depth'], 'brief')
        self.assertIs(legacy['refine_spec'], True)
        self.assertEqual(legacy['design_spec_depth'], 'complete')
        response = self.client.post('/api/confirm', json={**final, **explicit})
        self.assertEqual(response.status_code, 200, response.get_json())

    def test_unlocked_recommendations_allow_independent_edits(self) -> None:
        recommendations = _recommendations('complete')
        recommendations['page_count'] = {'value': '12'}
        edited = {**_result(), 'page_count': '10'}
        for lock in ({}, {'locked': False}):
            with self.subTest(lock=lock):
                recommendations['page_count'].update(lock)
                recommendations['design_spec_depth'].update(lock)
                self.assertIsNone(server._stage2_production_recommendations_error(recommendations))
                self.assertIsNone(server._stage2_production_result_error(edited, recommendations))

    def test_locked_page_count_requires_a_value(self) -> None:
        recommendations = _recommendations()
        recommendations['page_count'] = {'locked': True}
        error = server._stage2_production_recommendations_error(recommendations)
        self.assertIn('page_count.value', error or '')

    def test_locked_brief_allows_page_edits_but_still_conflicts_with_split_or_refine(self) -> None:
        recommendations = _recommendations()
        recommendations['design_spec_depth']['locked'] = True
        recommendations['page_count'] = {'value': '12'}
        self.assertIsNone(server._stage2_production_recommendations_error(recommendations))
        edited = {**_result(), 'page_count': '10'}
        self.assertIsNone(server._stage2_production_result_error(edited, recommendations))
        for change in (
            {'design_spec_depth': 'complete'},
            {'generation_mode': 'split'},
            {'refine_spec': True},
        ):
            with self.subTest(change=change):
                error = server._stage2_production_result_error({**edited, **change}, recommendations)
                self.assertIn('design_spec_depth', error or '')

    def test_split_mode_rejects_brief(self) -> None:
        recommendation_error = server._stage2_production_recommendations_error(
            _recommendations(generation_mode='split')
        )
        error = server._stage2_production_result_error(
            _result(generation_mode='split')
        )

        self.assertIn('design_spec_depth.value to "complete"', recommendation_error or '')
        self.assertIn('design_spec_depth to "complete"', error or '')

    def test_refinement_rejects_brief(self) -> None:
        recommendation_error = server._stage2_production_recommendations_error(
            _recommendations(refine_spec=True)
        )
        error = server._stage2_production_result_error(
            _result(refine_spec=True)
        )

        self.assertIn('design_spec_depth.value to "complete"', recommendation_error or '')
        self.assertIn('design_spec_depth to "complete"', error or '')

    def test_legacy_result_defaults_to_complete(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            result_path = Path(temp_dir) / 'result.json'
            result_path.write_text(
                json.dumps({'stage': 'final', 'status': 'confirmed'}),
                encoding='utf-8',
            )

            result = server._read_result_object(result_path)

        self.assertEqual(result['design_spec_depth'], 'complete')

    def test_proactive_execution_defaults_and_explicit_opt_out(self) -> None:
        resolved, error = server._resolve_proactive_execution_values({})
        self.assertIsNone(error)
        self.assertEqual(
            resolved,
            {
                'proactive_speaker_notes': True,
                'proactive_custom_animations': True,
                'proactive_narration_audio': False,
            },
        )

        normalized: dict = {}
        self.assertIsNone(
            server._normalize_proactive_execution_result(
                normalized, server._PROACTIVE_EXECUTION_DEFAULTS
            )
        )
        self.assertIs(normalized['proactive_speaker_notes'], True)
        self.assertIs(normalized['proactive_custom_animations'], True)
        self.assertIs(normalized['proactive_narration_audio'], False)

        explicit_off, error = server._resolve_proactive_execution_values(
            {'proactive_custom_animations': {'value': False}}
        )
        self.assertIsNone(error)
        self.assertIs(explicit_off['proactive_custom_animations'], False)

    def test_frontend_app_js_uses_true_default_for_both_state_and_recommendation(self) -> None:
        app_js = (SCRIPTS_DIR / 'confirm_ui' / 'static' / 'app.js').read_text(encoding='utf-8')
        self.assertIn(
            'STATE.proactive_custom_animations = booleanRecommendation("proactive_custom_animations", true);',
            app_js,
        )
        self.assertIn(
            'addToggle(\n'
            '            "proactive_custom_animations",\n'
            '            "proactive_custom_animations_desc",\n'
            '            "proactive_custom_animations",\n'
            '            true\n'
            '        );',
            app_js,
        )


if __name__ == '__main__':
    unittest.main()
