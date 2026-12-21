#!/usr/bin/env python3
"""Exercise Stage 2 visual restrictions, outline controls and Design Spec depth."""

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

    def _prepare_stage2(self, production: dict, *, legacy_grids: bool = True, **stage1_fields: dict) -> dict:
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
            'stage': 'stage2',
            'selection_sha256': json.loads(self.receipt.read_bytes())['selection_sha256'],
            **production,
        }
        if legacy_grids and 'design_directions' not in stage2:
            stage2.update(color={'candidates': [palette] * 3}, typography={'candidates': fonts})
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
        stage2['recommend']['image_ai_path'] = 'api'
        stage2['image_usage'] = {'value': ['ai'], 'locked': True}
        final = self._prepare_stage2(stage2)
        final['image_strategy'] = {'rendering': 'flat'}
        self._assert_rejected({**final, 'image_ai_path': 'invalid'}, 'image_ai_path')
        response = self.client.post('/api/confirm', json=final)
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(json.loads(self.receipt.read_bytes())['image_ai_path'], 'api')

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
        self.assertEqual(result['outline_mode'], 'planned')

    def _submit_from_browser(self, actions: str, *, selected=None, **options) -> dict:
        """Run the shipped UI against the Flask catalogs and post the intercepted request."""
        if not shutil.which('node'):
            self.skipTest('Node.js is required for the Confirm UI VM')
        candidates = []
        for i, font in enumerate(('Arial', 'Georgia', 'Consolas')):
            candidates.append({
                'id': f'choice-{i}', 'name': font,
                'mode': 'custom', 'mode_behavior': f'Tell story {i}',
                'visual_style': 'custom', 'visual_style_behavior': f'Use style {i}',
                'color': {'name': f'Palette {i}', 'palette': {
                    role: f'#{i}23456' for role in server._PALETTE_ROLES
                }},
                'typography': {
                    'name': font, 'body_size': 24,
                    'heading': {'primary': font, 'css': font},
                    'body': {'primary': font, 'css': font},
                },
                'icons': 'tabler-outline',
                'image_strategy': {
                    'rendering': 'custom', 'name': font, 'behavior': f'Draw {i}',
                    'visual': 'Sketch', 'mood': 'Bright',
                },
            })
        if selected is not None:
            options['design_directions'] = {'selected': selected, 'candidates': candidates}
        self._prepare_stage2(options, legacy_grids=False, reference_doc={'value': ' guide.md '})
        script = r"""
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync(process.argv[1], 'utf8');
const data = JSON.parse(fs.readFileSync(0, 'utf8'));
class Element {
    constructor(tag) {
        this.tag = tag;
        this.className = '';
        this.children = [];
        this.style = {};
        this.dataset = {};
        this.events = {};
        this.classList = {add() {}, remove() {}, toggle() {}};
    }
    get firstElementChild() { return this.children[0]; }
    set innerHTML(value) { this.children = []; }
    setAttribute() {}
    focus() {}
    appendChild(child) {
        if (child.parent) child.parent.children.splice(child.parent.children.indexOf(child), 1);
        child.parent = this;
        this.children.push(child);
    }
    matches(selector) {
        return selector.split(', ').some(s => s === this.tag || this.className.split(' ').includes(s.slice(1)));
    }
    closest(s) { return this.matches(s) ? this : this.parent?.closest(s); }
    querySelectorAll(s) {
        return this.children.flatMap(c => [...(c.matches(s) ? [c] : []), ...c.querySelectorAll(s)]);
    }
    querySelector(s) { return this.querySelectorAll(s)[0]; }
    addEventListener(event, fn, capture = false) { this.events[event + capture] = fn; }
    fire(event = 'click') {
        const path = [];
        for (let p = this; p; p = p.parent) path.push(p);
        if (this.disabled || path.some(p => p.inert)) return;
        const e = {target: this, stopPropagation() { this.stopped = true; }};
        for (const p of [...path].reverse()) p.events[event + true]?.(e);
        for (const p of path) {
            p.events[event + false]?.(e);
            if (e.stopped) break;
        }
    }
}
const nodes = {};
const document = {
    createElement: tag => new Element(tag), querySelector() {},
    getElementById: id => nodes[id] ??= new Element('div')
};
const exercise = `
    CAT = data.catalogs;
    REC = data.recommendations;
    initStage1State();
    enterStage(REC, 2);
    const host = document.getElementById('sections');
    const all = selector => host.querySelectorAll(selector);
    const outline = () => host.querySelector('.design-spec-depth-body').querySelectorAll('.chip');
    const control = key => all('.setting').find(row => row.dataset.field === key).querySelectorAll('.chip');
    const toggle = (key, on = true) => control(key)[Number(on)].fire();
    const type = (name, value) => {
        const input = all('input, textarea').find(node => node.name === name);
        input.value = value;
        input.fire('input');
    };
    const expectError = key => {
        confirm();
        if (document.getElementById('confirm-status').textContent !== t(key)) throw Error('Expected ' + key);
    };
    ${data.actions}
    confirm();
})();`;
vm.runInNewContext(app.slice(0, app.indexOf('// ---- boot')) + exercise, {
    data, document, navigator: {language: 'en'}, window: {requestAnimationFrame() {}},
    fetch(url, options) { process.stdout.write(options.body); return new Promise(() => {}); }
});
"""
        run = subprocess.run(
            ['node', '-e', script, str(SCRIPTS_DIR / 'confirm_ui' / 'static' / 'app.js')],
            input=json.dumps({
                'actions': actions, 'catalogs': self.client.get('/api/catalogs').get_json(),
                'recommendations': self.client.get('/api/recommendations').get_json(),
            }),
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(run.stdout, 'The browser did not submit the final payload')
        final = json.loads(run.stdout)
        response = self.client.post('/api/confirm', json=final)
        self.assertEqual(response.status_code, 200, response.get_json())
        saved = json.loads(self.receipt.read_bytes())
        for key, value in final.items():
            self.assertEqual(saved[key], value)
        return final

    def test_browser_keeps_editable_prefills_until_explicit_release(self) -> None:
        palette = {role: '#214364' for role in server._PALETTE_ROLES}
        font = {'primary': 'Arial', 'css': 'Arial'}
        typography = {
            'heading': font, 'body': font, 'body_size': 23,
            'sizes': {'title': 51, 'subtitle': 34, 'annotation': 16},
        }
        prefill = {
            'color': {'value': {'name': 'Original', 'palette': palette}},
            'typography': {'value': typography, 'locked': False},
            'icons': {'value': 'tabler-outline'},
        }
        final = self._submit_from_browser("""
            if (all('.visual-editor').length !== 3) throw Error('Missing editable prefills');
        """, **prefill)
        self.assertCountEqual(final['restricted_fields'], ['color', 'typography', 'icons'])
        self.assertEqual(final['color']['palette'], palette)
        self.assertEqual(final['typography']['sizes'], typography['sizes'])
        self.assertEqual(final['typography']['body_size'], 23)
        self.assertEqual(final['icons'], 'tabler-outline')
        released = self._submit_from_browser("""
            toggle('color', false);
            toggle('typography', false);
        """, **prefill)
        self.assertEqual(released['restricted_fields'], ['icons'])
        self.assertNotIn('typography', released)
        self.assertNotIn('color', released)

    def test_browser_unrestricted_omits_preview_values(self) -> None:
        result = self._submit_from_browser("""
            if (all('.section').length !== 3 || all('.visual-editor').length ||
                    all('.design-direction-card').length || all('.style-preview').length ||
                    all('.drawer').some(node => node.open)) throw Error('Initial screen should be compact');
            if (all('.reference-badge')[0].querySelector('code').textContent !== 'guide.md') throw Error('Path');
        """)
        self.assertEqual(result['design_direction_mode'], 'unrestricted')
        self.assertEqual(result['restricted_fields'], [])
        self.assertCountEqual(result['unrestricted_fields'], server._VISUAL_FIELDS + server._COMMON_FIELDS)
        for key in (*server._VISUAL_FIELDS, 'mode_behavior', 'visual_style_behavior', 'image_strategy_custom'):
            self.assertNotIn(key, result)
        self.assertEqual(result['image_usage'], ['unrestricted'])
        self.assertEqual(result['image_ai_path'], 'auto')
        self.assertEqual(result['reference_doc'], 'guide.md')
        self.assertEqual(result['page_count'], 'unrestricted')
        self.assertEqual(result['delivery_purpose'], 'unrestricted')
        self.assertEqual((result['outline_mode'], result['design_spec_depth']), ('unrestricted', 'brief'))

    def test_browser_manual_color_is_the_only_restriction(self) -> None:
        result = self._submit_from_browser("""
            toggle('color');
            const names = all('.color-name').map(node => node.textContent);
            if (new Set(names).size !== names.length) throw Error('Missing localized palette names');
            all('.color-card')[1].fire();
            const input = all('.hex-input-line')[0].querySelector('input');
            input.value = '#AAF010';
            input.fire('input');
            renderAll();
        """)
        self.assertNotIn('design_directions', result)
        self.assertEqual(result['restricted_fields'], ['color'])
        palette = self.client.get('/api/catalogs').get_json()['palettes'][1]['palette']
        self.assertEqual(result['color']['palette']['primary'], palette['primary'])
        self.assertEqual(result['color']['palette']['background'], '#AAF010')
        fields = server._VISUAL_FIELDS + server._COMMON_FIELDS
        self.assertCountEqual(result['unrestricted_fields'], set(fields) - {'color'})
        self.assertTrue((set(server._VISUAL_FIELDS) - {'color'}).isdisjoint(result))
        self.assertEqual(result['outline_mode'], 'unrestricted')

    def test_browser_localization_and_reading_mode_do_not_lock_the_preview(self) -> None:
        result = self._submit_from_browser("""
            for (const [language, label] of Object.entries({
                zh: '不设限', 'zh-TW': '不設限', en: 'Unrestricted', ja: '制限なし'
            })) {
                LANG = language;
                renderAll();
                if (!outline()[0].querySelector('.chip-text').textContent.startsWith(label) ||
                        !['color', 'icons', 'style', 'typography'].every(key =>
                            control(key)[0].querySelector('.chip-text').textContent === label)) {
                    throw Error('Missing localized option for ' + language);
                }
            }
            control('delivery_purpose')[1].fire();
        """)
        self.assertEqual(result['restricted_fields'], ['delivery_purpose'])
        self.assertEqual(result['delivery_purpose'], 'presentation')
        self.assertNotIn('typography', result)

    def test_browser_component_clicks_survive_other_component_rerenders(self) -> None:
        result = self._submit_from_browser("""
            toggle('typography');
            const font = all('.font-sample-heading-box')[1].closest('.font-card');
            font.fire();
            toggle('icons');
            all('.visual-editor')[1].querySelector('.chip').fire();
            toggle('style');
            all('.scheme-component-card')[1].fire();
            all('.scheme-component-card')[8].fire();
        """, selected='unrestricted')
        self.assertCountEqual(result['restricted_fields'], ['typography', 'icons', 'visual_style', 'image_strategy'])
        self.assertEqual(result['typography']['body']['primary'], 'Georgia')
        self.assertEqual(result['visual_style_behavior'], 'Use style 1')
        self.assertEqual(result['image_strategy']['behavior'], 'Draw 2')
        self.assertCountEqual(result['unrestricted_fields'], ['mode', 'color', *server._COMMON_FIELDS])

    def test_browser_switch_back_to_concrete_direction(self) -> None:
        result = self._submit_from_browser("""
            toggle('color');
            all('.color-card')[2].fire();
            all('.design-direction-card')[2].fire();
        """, selected='unrestricted', image_usage={'value': ['none'], 'locked': True})
        self.assertEqual(result['design_directions'], {'selected': 1})
        self.assertEqual(result['design_direction_mode'], 'direction')
        self.assertCountEqual(result['restricted_fields'], [*server._VISUAL_FIELDS, 'image_usage'])
        self.assertCountEqual(result['unrestricted_fields'], ['page_count', 'delivery_purpose'])
        self.assertEqual(result['color']['palette']['primary'], '#123456')
        self.assertEqual(result['typography']['body']['primary'], 'Georgia')
        self.assertEqual(result['mode_behavior'], 'Tell story 1')
        self.assertEqual(result['image_strategy']['behavior'], 'Draw 1')
        self.assertNotIn('image_ai_path', result)

    def test_browser_releasing_one_edit_preserves_the_others_and_profile_locks(self) -> None:
        result = self._submit_from_browser("""
            all('.design-direction-card')[0].fire();
            toggle('color');
            all('.color-card')[0].fire();
            toggle('style');
            all('.scheme-component-card')[5].fire();
            toggle('color', false);
            all('.visual-editor')[0].querySelector('.chip').fire();
        """, selected=2, icons={'value': 'emoji', 'locked': True})
        self.assertEqual(result['design_directions'], {'selected': 'unrestricted'})
        self.assertEqual(result['restricted_fields'], ['mode', 'icons'])
        self.assertEqual(result['mode_behavior'], 'Tell story 2')
        self.assertEqual(result['icons'], 'emoji')
        self.assertNotIn('color', result)

    def test_browser_outline_controls_and_locks(self) -> None:
        result = self._submit_from_browser("""
            if (all('.setting').some(row => row.dataset.field === 'generation_mode')) {
                throw Error('generation_mode control must be retired');
            }
            outline()[0].fire();
            if (outline().length !== 2) throw Error('Depth must be hidden');
            control('refine_spec')[1].fire();
            outline()[0].fire();
            outline()[2].fire();
        """)
        self.assertEqual((result['outline_mode'], result['design_spec_depth']), ('planned', 'complete'))
        self.assertNotIn('generation_mode', result)
        result = self._submit_from_browser("""
            outline()[0].fire();
            outline()[3].fire();
            all('.design-direction-card')[1].fire();
        """, selected='unrestricted', outline_mode={'value': 'planned', 'locked': True},
            icons={'value': 'emoji', 'locked': True})
        self.assertEqual((result['outline_mode'], result['design_spec_depth']), ('planned', 'complete'))
        self.assertEqual(result['icons'], 'emoji')
        self.assertNotIn('generation_mode', result)

    def test_stage2_recommendations_and_final_omit_retired_generation_mode(self) -> None:
        rec = {'recommend': {}, 'refine_spec': {'value': False}, 'design_spec_depth': {'value': 'brief'}}
        self.assertIsNone(server._stage2_production_recommendations_error(rec))
        self.assertIsNone(server._stage2_production_result_error({
            'refine_spec': False, 'design_spec_depth': 'brief', 'outline_mode': 'unrestricted',
        }))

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

    def test_switches_preserve_independent_proactive_defaults(self) -> None:
        result = self._submit_from_browser("""
            const switches = all('.switch');
            if (!switches[0].checked || !switches[1].checked || switches[2].checked) throw Error('Defaults');
            switches[0].checked = false;
            switches[0].fire('change');
            switches[2].checked = true;
            switches[2].fire('change');
        """)
        self.assertIs(result['proactive_speaker_notes'], False)
        self.assertIs(result['proactive_custom_animations'], True)
        self.assertIs(result['proactive_narration_audio'], True)

    def test_open_empty_then_release_does_not_leak_editor_values(self) -> None:
        result = self._submit_from_browser("""
            for (const [key, message] of Object.entries({
                color: 'color_required', icons: 'icons_required', style: 'custom_behavior_required',
                typography: 'font_required', page_count: 'pages_required'
            })) {
                toggle(key);
                expectError(message);
                toggle(key, false);
                if (document.getElementById('confirm-status').textContent) throw Error('Stale error');
            }
        """, design_directions={'selected': 'unrestricted', 'candidates': []})
        self.assertEqual(result['restricted_fields'], [])
        self.assertTrue(set(server._VISUAL_FIELDS).isdisjoint(result))

    def test_independent_style_prose_and_image_source_switches(self) -> None:
        result = self._submit_from_browser("""
            type('custom_requirements', '  Keep section 3.  ');
            toggle('page_count');
            type('page_count', '12-15');
            for (const value of ['web', 'none', 'provided', 'unrestricted', 'ai', 'web']) {
                control('image_usage').find(button => button.dataset.value === value).fire();
            }
            type('image_notes', 'Use source diagrams.');
            toggle('style');
            type('mode_behavior', 'State the conclusion first.');
            type('visual_style_behavior', 'Remove me');
            type('visual_style_behavior', '');
            renderAll();
        """)
        self.assertEqual(result['custom_requirements'], 'Keep section 3.')
        self.assertEqual(result['image_usage'], ['ai', 'web'])
        self.assertEqual(result['image_ai_path'], 'auto')
        self.assertEqual(result['page_count'], '12-15')
        self.assertEqual(result['mode'], 'custom')
        self.assertEqual(result['mode_behavior'], 'State the conclusion first.')
        self.assertNotIn('visual_style_behavior', result)
        self.assertCountEqual(result['restricted_fields'], ['custom_requirements', 'page_count', 'image_usage', 'mode'])

    def test_typography_edits_survive_reading_mode_and_rerender(self) -> None:
        result = self._submit_from_browser("""
            toggle('typography');
            type('body_size', '26');
            control('delivery_purpose')[2].fire();
            renderAll();
        """)
        self.assertEqual(result['restricted_fields'], ['typography', 'delivery_purpose'])
        self.assertEqual(result['typography']['body_size'], 26)
        self.assertEqual(result['typography']['sizes']['title'], 52)

    def test_custom_color_and_manual_acquisition_do_not_require_a_direction(self) -> None:
        result = self._submit_from_browser("""
            toggle('color');
            all('.color-card-custom')[0].fire();
            expectError('color_required');
            type('color_description', 'White and brass.');
            toggle('style');
            type('image_strategy', 'Use natural light.');
            all('.chip').find(button => button.dataset.value === 'manual').fire();
            renderAll();
        """)
        self.assertEqual(result['restricted_fields'], ['color', 'image_strategy'])
        self.assertEqual(result['color'], {'name': 'custom', 'custom': 'White and brass.'})
        self.assertEqual(result['image_strategy'], {'rendering': 'custom', 'behavior': 'Use natural light.'})
        self.assertEqual(result['image_usage'], ['unrestricted'])
        self.assertEqual(result['image_ai_path'], 'manual')

    def test_releasing_style_preserves_only_the_locked_component(self) -> None:
        result = self._submit_from_browser("""
            toggle('style');
            type('visual_style_behavior', 'Use soft edges.');
            toggle('style', false);
            toggle('icons');
            all('.visual-editor')[0].querySelectorAll('.chip').find(b => b.dataset.value === 'none').fire();
        """, mode={'locked': True, 'value': 'custom'}, mode_behavior={'locked': True, 'value': 'Start with data.'})
        self.assertEqual(result['restricted_fields'], ['mode', 'icons'])
        self.assertEqual(result['icons'], 'none')
        self.assertEqual(result['mode_behavior'], 'Start with data.')
        self.assertNotIn('visual_style_behavior', result)


if __name__ == '__main__':
    unittest.main()
