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


def _browser_suggestions() -> dict:
    return {
        'color': [{
            'name': name, 'note': 'Survey highlights',
            'palette': {role: f'#{i}{index}ABCD' for index, role in enumerate(server._PALETTE_ROLES)},
        } for i, name in enumerate(('Watershed', 'Forest', 'Coast'))],
        'typography': [
            {'title_font': 'Georgia, Microsoft YaHei', 'body_font': 'Verdana'},
            {'name': 'Survey', 'note': 'Dense text', 'title_font': 'Aptos Display', 'body_font': 'Calibri',
             'body_size': 22, 'sizes': {'title': 48}},
            {'title_font': 'STZhongsong', 'body_font': 'Microsoft YaHei'},
        ],
        'visual_style': [{'id': 'blueprint', 'note': 'Grid layout'}, 'swiss-minimal', 'data-journalism'],
        'image_strategy': ['vector-illustration', 'blueprint', 'editorial'],
        'mode': ['briefing', 'pyramid', 'narrative'],
        'icons': ['emoji', 'tabler-outline', 'chunk-filled'],
        'page_count': '10-12', 'delivery_purpose': 'balanced', 'image_usage': ['provided', 'web'],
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

    def _prepare_stage1(self, **stage1_fields: object) -> None:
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
        self.receipt = confirm / 'result.json'

    def _prepare_stage2(self, production: dict, *, legacy_grids: bool = True, **stage1_fields: object) -> dict:
        self._prepare_stage1(**stage1_fields)
        confirm = self.receipt.parent
        options = self.client.get('/api/recommendations').get_json()['template_options']
        response = self.client.post('/api/confirm', json={
            'stage': 'stage1', 'options_sha256': options['options_sha256'],
            'template_selection': {'mode': 'free_design', 'selection_keys': []},
        })
        self.assertEqual(response.status_code, 200, response.get_json())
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

    def _submit_from_browser(
        self, actions: str, *, selected: int | str | None = None, language: str = 'en',
        stage: int = 2, **options: object,
    ) -> dict:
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
        if stage == 1:
            self._prepare_stage1(primary_language=language, **options)
        else:
            self._prepare_stage2(
                options, legacy_grids=False, primary_language=language, reference_doc={'value': ' guide.md '},
            )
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
        this.attributes = {};
        this.events = {};
        this.classList = {
            add: name => this.classList.toggle(name, true),
            remove: name => this.classList.toggle(name, false),
            toggle: (name, enabled) => {
                const names = new Set(this.className.split(' ').filter(Boolean));
                if (enabled ?? !names.has(name)) names.add(name);
                else names.delete(name);
                this.className = [...names].join(' ');
            }
        };
    }
    get firstElementChild() { return this.children[0]; }
    set innerHTML(value) { this.children = []; }
    setAttribute(name, value) { this.attributes[name] = value; }
    removeAttribute(name) { delete this.attributes[name]; }
    showModal() { this.open = true; }
    close() { this.open = false; }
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
    click() { this.fire(); }
    fire(event = 'click', key) {
        const path = [];
        for (let p = this; p; p = p.parent) path.push(p);
        if (this.disabled || path.some(p => p.inert)) return;
        const e = {target: this, key, preventDefault() {}, stopPropagation() { this.stopped = true; }};
        for (const p of [...path].reverse()) p.events[event + true]?.(e);
        for (const p of path) {
            p.events[event + false]?.(e);
            if (e.stopped) break;
        }
    }
}
const nodes = {};
const document = {
    createElement: tag => new Element(tag), querySelector() {}, querySelectorAll() { return []; },
    getElementById: id => nodes[id] ??= new Element('div')
};
const exercise = `
    CAT = data.catalogs;
    REC = data.recommendations;
    if (data.stage === 1) initTemplateOptions(REC.template_options);
    enterStage(REC, data.stage);
    const host = document.getElementById('sections');
    const all = selector => host.querySelectorAll(selector);
    const outline = () => host.querySelector('.design-spec-depth-body').querySelectorAll('.chip');
    const row = key => all('.setting').find(node => node.dataset.field === key);
    const editor = key => all('.visual-editor').find(node => node.dataset.field === key);
    const control = key => row(key).querySelectorAll('.chip');
    const toggle = (key, on = true) => control(key)[Number(on)].fire();
    const select = (key, value) => control(key).find(chip => chip.dataset.value === value).fire();
    const pick = (key, id) => {
        if (!editor(key)) toggle(key);
        editor(key).querySelectorAll('.preset-card').find(card => card.dataset.value === id).fire();
    };
    const type = (name, value) => {
        const input = all('input, textarea').find(node => node.name === name);
        input.value = value;
        input.fire('input');
    };
    const expectError = key => {
        confirm();
        if (document.getElementById('confirm-status').textContent !== t(key)) throw Error('Expected ' + key);
    };
    return (async () => {
        ${data.actions}
        confirm();
    })();
})();`;
vm.runInNewContext(app.slice(0, app.indexOf('function boot()')) + exercise, {
    data, document, navigator: {language: 'en'}, window: {requestAnimationFrame() {}},
    fetch(url, options) {
        if (url === '/api/icon-previews') {
            return Promise.resolve({ok: true, text: async () => JSON.stringify(data.icons)});
        }
        if (url !== '/api/confirm') throw Error(url);
        process.stdout.write(options.body);
        return new Promise(() => {});
    }
});
"""
        run = subprocess.run(
            ['node', '-e', script, str(SCRIPTS_DIR / 'confirm_ui' / 'static' / 'app.js')],
            input=json.dumps({
                'actions': actions, 'stage': stage, 'catalogs': self.client.get('/api/catalogs').get_json(),
                'icons': self.client.get('/api/icon-previews').get_json(),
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
            if stage == 1 and key in ('template_selection', 'options_sha256'):
                continue
            self.assertEqual(saved[key], value)
        return final

    def test_canvas_groups_hints_and_custom_editing_in_four_languages(self) -> None:
        payload = self._submit_from_browser("""
            const picker = () => all('select').find(n => n.name === 'canvas');
            const custom = () => picker().parent.querySelector('input');
            const choose = id => { picker().value = id; picker().fire('change'); };
            if (picker().value !== 'ppt1610') throw Error('alias was not selected');
            for (const lang of ['en', 'zh', 'zh-TW', 'ja']) {
                LANG = lang;
                renderAll();
                const groups = picker().querySelectorAll('optgroup');
                if (groups.length !== 5 || groups.some((g,i) =>
                    g.label !== CAT.canvas_groups[i]['group_' + langField(lang)])) throw Error('groups');
                const ids = groups.flatMap(g => g.children.map(o => o.value));
                if (ids.join() !== CAT.canvas.map(o => o.id).join()) throw Error('missing or duplicate preset');
                const hint = host.querySelector('.canvas-use');
                if (hint.textContent !== canvasPreset(picker().value)['use_' + langField(lang)]) throw Error(lang);
                for (const item of CAT.canvas) {
                    choose(item.id);
                    if (hint.hidden || hint.textContent !== item['use_' + langField(lang)]) throw Error(item.id);
                    const scale = host.querySelector('.canvas-print-scale');
                    if (scale.hidden === CAT.canvas_print_scale.ids.includes(item.id)) throw Error('print scale');
                }
            }
            choose('');
            if (!host.querySelector('.canvas-use').hidden || stage1Payload().canvas !== '') throw Error('clear');
            choose('custom');
            LANG = 'en';
            renderAll();
            if (picker().value !== 'custom' || custom().hidden || custom().value) throw Error('custom state');
            for (const value of ['abc', 'abc 800x600', '50x700', '9000x500', '96.5x200', '200x300px', '200*300']) {
                custom().value = value;
                custom().fire('input');
                expectError('canvas_invalid');
            }
            for (const value of [null, false, {id: 'ppt169'}, ['ppt169']]) {
                STATE.canvas = value;
                expectError('canvas_invalid');
            }
            for (const [alias, key] of Object.entries(CAT.canvas_aliases)) {
                if (normalizeCanvas(alias) !== key) throw Error(alias);
            }
            if (normalizeCanvas('96 × 5376') !== '96x5376') throw Error('inclusive range');
            if (defaultBodySizeForCanvas('16x10', 'balanced') !== 20) throw Error('size');
            if (defaultBodySizeForCanvas('yt_banner', 'balanced') !== 74) throw Error('safe-area canvas');
            custom().value = '16x10';
            custom().fire('input');
        """, stage=1, recommend={'canvas': '16x10'})
        self.assertEqual(payload['canvas'], 'ppt1610')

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
                    all('.design-direction-card').length || all('.preset-thumbnail').length ||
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

    def test_suggestion_shelves_localize_and_browsing_keeps_the_receipt_free(self) -> None:
        result = self._submit_from_browser("""
            const baseline = JSON.stringify(finalPayload());
            for (const key of VISUAL_FIELDS) toggle(key);
            for (const [lang, badge] of Object.entries({en: 'Suggested', zh: '推荐', 'zh-TW': '推薦', ja: 'おすすめ'})) {
                LANG = lang;
                renderAll();
                await iconPreviews;
                const shelves = all('.suggestion-shelf');
                if (shelves.length !== 5 || shelves.some(s => s.children.length !== 3 ||
                        s.querySelectorAll('.suggestion-badge').length !== 3) ||
                        all('.suggestion-badge').some(b => b.textContent !== badge) ||
                        all('.suggestion-heading').some(h => h.textContent !== t('suggestion_heading')) ||
                        all('.palette-heading')[0].textContent !== t('general_palettes')) throw Error(lang);
                if (all('.color-card').length !== 3 + CAT.palettes.length + 1 ||
                        shelves[0].querySelectorAll('.swatch').length !== 18 ||
                        all('.hex-input-line').length !== 6) throw Error('Palettes');
                if (!all('.font-specimen-heading')[0].style.fontFamily.startsWith('Georgia, Microsoft YaHei,') ||
                        !all('.font-specimen-heading')[1].style.fontFamily.includes('Aptos Display') ||
                        !all('.font-specimen-body')[1].style.fontFamily.includes('Calibri') ||
                        !all('.font-select').length || all('.font-size-input').length !== 4) throw Error('Fonts');
                if (editor('icons').querySelectorAll('.suggestion-badge').length !== 3 ||
                        !editor('icons').querySelector('img').src.startsWith('data:image/svg+xml')) {
                    throw Error('Icons');
                }
                for (const [key, count] of [['mode', 5], ['visual_style', 18], ['image_strategy', 20]]) {
                    const view = editor(key);
                    const shelf = view.querySelector('.suggestion-shelf');
                    const cards = shelf.querySelectorAll('.preset-card');
                    if (view.querySelectorAll('.preset-card').length !== count + 3 ||
                            view.querySelectorAll('.suggestion-badge').length !== 6 ||
                            cards.some((c, i) => c.dataset.value !== REC.suggestions[key][i].id ||
                                !c.querySelector('.preset-thumbnail').src)) throw Error(key);
                    shelf.querySelector('.preset-zoom').fire();
                    document.getElementById('preset-preview').close();
                }
                if (all('.suggestion-hint').length !== 2 || JSON.stringify(finalPayload()) !== baseline) {
                    throw Error('Browsing changed choices');
                }
            }
            for (const key of VISUAL_FIELDS) toggle(key);
        """, suggestions=_browser_suggestions())
        self.assertEqual(result['restricted_fields'], [])
        self.assertCountEqual(result['unrestricted_fields'], server._VISUAL_FIELDS + server._COMMON_FIELDS)
        self.assertNotIn('suggestions', result)

    def test_clicks_share_preset_state_and_save_the_suggested_values(self) -> None:
        hints = _browser_suggestions()
        result = self._submit_from_browser("""
            const shelf = key => editor(key).querySelector('.suggestion-shelf');
            for (const key of ['visual_style', 'mode', 'image_strategy']) {
                toggle(key);
                editor(key).querySelector('.preset-filters')?.children.at(-1).fire();
                shelf(key).querySelectorAll('.preset-card')[1].fire();
                toggle(key);
                const active = () => editor(key).querySelectorAll('.preset-card')
                    .filter(c => c.attributes['aria-pressed'] === 'true').map(c => c.dataset.value);
                const id = REC.suggestions[key][1].id;
                if (active().join() !== [id, id].join()) throw Error('Shelf to grid ' + key);
                const other = REC.suggestions[key][0].id;
                editor(key).querySelectorAll('.preset-card').filter(c => c.dataset.value === other).at(-1).fire();
                toggle(key);
                if (active().join() !== [other, other].join()) throw Error('Grid to shelf ' + key);
            }
            toggle('color');
            shelf('color').children[2].fire();
            toggle('typography');
            shelf('typography').children[1].fire();
            toggle('icons');
            editor('icons').querySelectorAll('.chip').find(b => b.dataset.value === 'tabler-outline').fire();
            row('page_count').querySelector('.suggestion-hint').fire();
            row('image_usage').querySelector('.suggestion-hint').fire();
            row('delivery_purpose').querySelector('.suggestion-badge').closest('.chip').fire();
            LANG = 'ja';
            renderAll();
        """, suggestions=hints)
        self.assertCountEqual(result['restricted_fields'], server._VISUAL_FIELDS + server._COMMON_FIELDS)
        self.assertEqual(result['color'], {'name': 'Coast', 'palette': hints['color'][2]['palette']})
        fonts = result['typography']
        self.assertEqual((fonts['heading']['primary'], fonts['body']['primary']), ('Aptos Display', 'Calibri'))
        self.assertEqual((fonts['body_size'], fonts['sizes']['title'], fonts['sizes']['subtitle']), (22, 48, 30))
        self.assertEqual(result['visual_style'], 'blueprint')
        self.assertEqual(result['image_strategy'], {'rendering': 'vector-illustration'})
        self.assertEqual(result['mode'], 'briefing')
        self.assertEqual(result['icons'], 'tabler-outline')
        self.assertEqual(result['page_count'], '10-12')
        self.assertEqual(result['image_usage'], ['provided', 'web'])
        self.assertEqual(result['delivery_purpose'], 'balanced')

    def test_suggestions_respect_locks_and_fill_language_specific_fonts(self) -> None:
        result = self._submit_from_browser("""
            if (all('.suggestion-hint').length || row('delivery_purpose').querySelector('.suggestion-badge') ||
                    editor('icons').querySelector('.suggestion-badge')) throw Error('Locked suggestions');
            toggle('typography');
            const english = all('.font-select')[1];
            english.value = 'Georgia';
            english.fire('change');
            all('.font-card')[2].fire();
        """, suggestions=_browser_suggestions(), language='zh-CN', icons={'locked': True, 'value': 'none'},
            page_count={'locked': True, 'value': '15'}, image_usage={'locked': True, 'value': ['ai']},
            delivery_purpose={'locked': True, 'value': 'presentation'})
        self.assertEqual(result['icons'], 'none')
        self.assertEqual(result['page_count'], '15')
        self.assertEqual(result['image_usage'], ['ai'])
        self.assertEqual(result['delivery_purpose'], 'presentation')
        self.assertEqual(result['typography']['body_size'], 26)
        self.assertEqual(result['typography']['heading']['english'], 'Georgia')
        self.assertEqual(result['typography']['body']['english'], 'Arial')
        for role, face in (('heading', 'STZhongsong'), ('body', 'Microsoft YaHei')):
            self.assertEqual(result['typography'][role]['primary'], face)

    def test_font_suggestions_split_stacks_in_either_order_and_keep_the_card_selected(self) -> None:
        result = self._submit_from_browser("""
            toggle('typography');
            all('.font-card')[0].fire();
            renderAll();
            if (all('.font-card')[0].attributes['aria-pressed'] !== 'true') throw Error('Lost selection');
            const selected = all('.font-select').map(node => node.value);
            if (selected.join() !== 'Microsoft YaHei,Cambria,Microsoft YaHei,Calibri') throw Error(selected);
        """, language='zh-CN', suggestions={'typography': [{
            'title_font': 'Cambria, Microsoft YaHei', 'body_font': '"Microsoft YaHei", Calibri, sans-serif',
        }]})
        for role, english in (('heading', 'Cambria'), ('body', 'Calibri')):
            self.assertEqual(result['typography'][role]['primary'], 'Microsoft YaHei')
            self.assertEqual(result['typography'][role]['english'], english)

    def test_separate_english_faces_override_stack_and_chinese_editor_defaults(self) -> None:
        result = self._submit_from_browser("""
            toggle('typography');
            const selected = all('.font-select').map(node => node.value);
            if (selected.join() !== 'Microsoft JhengHei,Arial,Microsoft JhengHei,Arial') throw Error(selected);
            if (!all('.font-specimen-heading')[0].style.fontFamily.startsWith('Georgia, PMingLiU,')) {
                throw Error('Preview omits the explicit English face');
            }
            all('.font-card')[0].fire();
        """, language='zh-TW', suggestions={'typography': [{
            'title_font': 'Calibri, PMingLiU', 'title_english': ' Georgia ',
            'body_font': 'Microsoft JhengHei', 'body_english': 'Cambria',
        }]})
        fonts = result['typography']
        self.assertEqual((fonts['heading']['primary'], fonts['heading']['english']), ('PMingLiU', 'Georgia'))
        self.assertEqual((fonts['body']['primary'], fonts['body']['english']), ('Microsoft JhengHei', 'Cambria'))

    def test_english_decks_keep_only_the_english_face_of_a_bilingual_suggestion(self) -> None:
        result = self._submit_from_browser("""
            toggle('typography');
            all('.font-card')[0].fire();
        """, suggestions={'typography': [{
            'title_font': 'Microsoft YaHei, Cambria', 'body_font': 'Arial, Microsoft YaHei',
        }]})
        for role, face in (('heading', 'Cambria'), ('body', 'Arial')):
            self.assertEqual(result['typography'][role]['primary'], face)
            self.assertNotIn('english', result['typography'][role])

    def test_releasing_suggestions_restores_the_original_receipt(self) -> None:
        result = self._submit_from_browser("""
            const original = JSON.stringify(finalPayload());
            for (const key of ['color', 'typography']) {
                toggle(key);
                editor(key).querySelector('.suggestion-shelf').children[1].fire();
                if (finalPayload().restricted_fields.join() !== key) throw Error(key);
                toggle(key, false);
            }
            pick('visual_style', 'blueprint');
            toggle('visual_style', false);
            row('page_count').querySelector('.suggestion-hint').fire();
            if (finalPayload().page_count !== '14') throw Error('Integer page count');
            select('page_count', 'unrestricted');
            row('image_usage').querySelector('.suggestion-hint').fire();
            select('image_usage', 'unrestricted');
            renderAll();
            if (JSON.stringify(finalPayload()) !== original) throw Error('Stale suggestions');
        """, suggestions={**_browser_suggestions(), 'page_count': 14})
        self.assertEqual(result['restricted_fields'], [])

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

    def test_browsing_filtering_and_zoom_keep_every_field_unrestricted(self) -> None:
        result = self._submit_from_browser("""
            const baseline = JSON.stringify(finalPayload());
            for (const key of VISUAL_FIELDS) toggle(key);
            await iconPreviews;
            const samples = editor('icons').querySelectorAll('img');
            if (!samples.length || samples.some(img => !img.src.startsWith('data:image/svg+xml'))) {
                throw Error('Missing live icons');
            }
            for (const [key, count] of [['mode', 5], ['visual_style', 18], ['image_strategy', 20]]) {
                const cards = editor(key).querySelectorAll('.preset-card');
                if (cards.length !== count || control(key)[0].attributes['aria-pressed'] !== 'true' ||
                        !control(key)[1].querySelector('.chip-text').textContent.includes(count)) {
                    throw Error('Incorrect options for ' + key);
                }
            }
            const catalogs = {image_strategy: CAT.image_renderings, visual_style: CAT.visual_styles};
            for (const [key, groups] of Object.entries(catalogs)) {
                const tabs = editor(key).querySelector('.preset-filters').querySelectorAll('.chip');
                if (tabs.length !== groups.length + 1) throw Error('Missing filters');
                tabs[0].fire('keydown', 'ArrowLeft');
                if (tabs.at(-1).attributes['aria-pressed'] !== 'true') throw Error('Keyboard navigation');
                tabs.at(-1).fire('keydown', 'ArrowRight');
                if (tabs[0].attributes['aria-pressed'] !== 'true') throw Error('Keyboard wrap');
                groups.forEach((group, i) => {
                    tabs[i + 1].fire();
                    const thumbnails = editor(key).querySelectorAll('.preset-thumbnail');
                    if (thumbnails.length !== group.items.length ||
                            thumbnails.some((img, j) => img.src !== group.items[j].preview)) throw Error('Filter');
                    editor(key).querySelector('.preset-zoom').fire();
                    const dialog = document.getElementById('preset-preview');
                    if (!dialog.open || document.getElementById('preset-image').src !== thumbnails[0].src) {
                        throw Error('Wrong preview');
                    }
                    dialog.close();
                });
                tabs[0].fire();
            }
            if (JSON.stringify(finalPayload()) !== baseline || validationMessage(finalPayload())) {
                throw Error('Browsing changed the receipt');
            }
            for (const key of VISUAL_FIELDS) toggle(key);
            if (all('.visual-editor').length || JSON.stringify(finalPayload()) !== baseline) throw Error('Closing');
            toggle('image_strategy');
        """)
        self.assertEqual(result['restricted_fields'], [])
        self.assertNotIn('image_strategy', result)

    def test_all_presets_can_be_selected_individually_and_cleared(self) -> None:
        result = self._submit_from_browser("""
            const catalogs = {
                mode: CAT.modes, visual_style: CAT.visual_styles.flatMap(group => group.items),
                image_strategy: CAT.image_renderings.flatMap(group => group.items)
            };
            for (const [key, entries] of Object.entries(catalogs)) {
                for (const {id} of entries) {
                    pick(key, id);
                    const payload = finalPayload();
                    const value = key === 'image_strategy' ? payload[key].rendering : payload[key];
                    if (value !== id || payload.restricted_fields.join() !== key || validationMessage(payload)) {
                        throw Error(key + ' ' + id);
                    }
                    toggle(key, false);
                    if (finalPayload().restricted_fields.length) throw Error('Stale selection ' + key);
                }
            }
            pick('image_strategy', 'sketch-notes');
        """)
        self.assertEqual(result['restricted_fields'], ['image_strategy'])
        self.assertEqual(result['image_strategy'], {'rendering': 'sketch-notes'})
        self.assertEqual(result['image_usage'], ['unrestricted'])

    def test_preset_ids_survive_language_switches_and_custom_replacement(self) -> None:
        result = self._submit_from_browser("""
            const choices = {
                mode: CAT.modes[0],
                visual_style: CAT.visual_styles.flatMap(g => g.items).find(item => item.id === 'swiss-minimal'),
                image_strategy: CAT.image_renderings.flatMap(g => g.items).find(item => item.id === 'minimalist-swiss')
            };
            for (const [key, item] of Object.entries(choices)) {
                pick(key, item.id);
                select(key, 'custom');
                expectError('custom_behavior_required');
                type(key === 'image_strategy' ? key : key + '_behavior', 'Keep this draft');
                pick(key, item.id);
                toggle(key);
            }
            for (const lang of ['zh', 'zh-TW', 'en', 'ja']) {
                LANG = lang;
                renderAll();
                const payload = finalPayload();
                for (const [key, item] of Object.entries(choices)) {
                    const suffix = lang === 'zh-TW' ? 'zh_tw' : lang;
                    const cards = editor(key).querySelectorAll('.preset-card');
                    const selected = cards.filter(card => card.attributes['aria-pressed'] === 'true');
                    if (selected.length !== 1 || selected[0].dataset.value !== item.id ||
                            row(key).querySelector('.visual-choice').textContent !== item['label_' + suffix] ||
                            selected[0].querySelector('.preset-desc').textContent !== item['desc_' + suffix]) {
                        throw Error('Localized selection ' + key + ' in ' + lang);
                    }
                    const value = key === 'image_strategy' ? payload[key].rendering : payload[key];
                    if (value !== item.id || JSON.stringify(payload).includes('Keep this draft')) throw Error(key);
                }
            }
        """)
        self.assertCountEqual(result['restricted_fields'], ['mode', 'visual_style', 'image_strategy'])
        self.assertEqual(result['mode'], 'pyramid')
        self.assertEqual(result['visual_style'], 'swiss-minimal')
        self.assertEqual(result['image_strategy'], {'rendering': 'minimalist-swiss'})

    def test_shared_ids_and_image_source_changes_preserve_independent_choices(self) -> None:
        result = self._submit_from_browser("""
            const note = () => row('image_strategy').querySelector('.toggle-desc')?.textContent;
            if (note() !== t('rendering_optional')) throw Error('Missing AI-only note');
            const styles = CAT.visual_styles.flatMap(group => group.items.map(item => item.id));
            const common = CAT.image_renderings.flatMap(group => group.items).filter(item => styles.includes(item.id));
            if (common.length !== 9) throw Error('Missing shared IDs');
            pick('mode', 'pyramid');
            for (const {id} of common) {
                pick('visual_style', id);
                pick('image_strategy', id);
                toggle('visual_style', false);
                if (finalPayload().image_strategy.rendering !== id) throw Error('Lost image style ' + id);
                pick('visual_style', id);
                toggle('image_strategy', false);
                if (finalPayload().visual_style !== id) throw Error('Lost visual style ' + id);
            }
            pick('image_strategy', 'sketch-notes');
            pick('visual_style', 'sketch-notes');
            toggle('mode', false);
            for (const source of ['web', 'provided']) {
                select('image_usage', source);
                if (note() !== t('rendering_inactive')) throw Error('Missing source hint');
            }
            select('image_usage', 'ai');
            if (note() || control('image_strategy')[1].disabled) throw Error('Inactive AI picker');
            toggle('image_strategy');
            select('image_usage', 'none');
            toggle('image_strategy');
            if (note() !== t('rendering_disabled') || !control('image_strategy')[1].disabled ||
                    !control('image_strategy')[2].disabled || editor('image_strategy')) throw Error('No images');
            select('image_usage', 'unrestricted');
            if (control('image_strategy')[1].disabled) throw Error('Picker still disabled');
        """)
        self.assertCountEqual(result['restricted_fields'], ['visual_style', 'image_strategy'])
        self.assertEqual(result['visual_style'], 'sketch-notes')
        self.assertEqual(result['image_strategy'], {'rendering': 'sketch-notes'})

    def test_locked_presets_cannot_be_edited_or_cleared(self) -> None:
        result = self._submit_from_browser("""
            for (const key of ['mode', 'visual_style', 'image_strategy']) {
                if (control(key).some(chip => !chip.disabled)) throw Error('Unlocked control ' + key);
                toggle(key, false);
                select(key, 'custom');
            }
        """, mode={'locked': True, 'value': 'pyramid'}, visual_style={'locked': True, 'value': 'blueprint'},
            image_strategy={'locked': True, 'value': {'rendering': 'watercolor'}})
        self.assertEqual(result['mode'], 'pyramid')
        self.assertEqual(result['visual_style'], 'blueprint')
        self.assertEqual(result['image_strategy'], {'rendering': 'watercolor'})

    def test_browser_localization_and_reading_mode_do_not_lock_the_preview(self) -> None:
        result = self._submit_from_browser("""
            for (const [language, label] of Object.entries({
                zh: '不设限', 'zh-TW': '不設限', en: 'Unrestricted', ja: '制限なし'
            })) {
                LANG = language;
                renderAll();
                if (!outline()[0].querySelector('.chip-text').textContent.startsWith(label) ||
                        !['color', 'icons', 'visual_style', 'mode', 'image_strategy', 'typography'].every(key =>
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
            toggle('visual_style');
            editor('visual_style').querySelectorAll('.scheme-component-card')[1].fire();
            toggle('image_strategy');
            editor('image_strategy').querySelectorAll('.scheme-component-card')[2].fire();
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
            toggle('mode');
            editor('mode').querySelectorAll('.scheme-component-card')[2].fire();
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

    def test_empty_custom_then_release_does_not_leak_editor_values(self) -> None:
        result = self._submit_from_browser("""
            toggle('page_count');
            expectError('pages_required');
            toggle('page_count', false);
            toggle('typography');
            type('body_size', '0');
            expectError('font_required');
            toggle('typography', false);
            for (const key of ['visual_style', 'mode', 'image_strategy']) {
                select(key, 'custom');
                expectError('custom_behavior_required');
                type(key === 'image_strategy' ? key : key + '_behavior', '  ');
                expectError('custom_behavior_required');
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
            select('mode', 'custom');
            type('mode_behavior', '  State the conclusion first.  ');
            select('visual_style', 'custom');
            type('visual_style_behavior', 'Remove me');
            type('visual_style_behavior', '');
            expectError('custom_behavior_required');
            toggle('visual_style', false);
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

    def test_reading_mode_ladders_are_visible_without_pinning_typography(self) -> None:
        result = self._submit_from_browser("""
            toggle('typography');
            for (const [mode, sizes, band] of [
                ['unrestricted', [20, 36, 28, 16], '18–22'],
                ['text', [18, 32, 24, 14], '16–20'],
                ['balanced', [20, 36, 28, 16], '18–22'],
                ['presentation', [26, 46, 36, 20], '24–28']
            ]) {
                const {low, start, high} = bodySizeBandForCanvas('ppt43', mode);
                if (start !== sizes[0] || low + '–' + high !== band) throw Error('ppt43 ' + mode);
                select('delivery_purpose', mode);
                const inputs = all('.font-size-input');
                if (inputs.map(input => input.value).join() !== sizes.join()) throw Error(mode);
                const hint = inputs[0].closest('label').querySelector('.toggle-desc');
                if (!hint.textContent.includes(band + ' px') || !hint.textContent.includes('pt') ||
                        all('.outside-range').length) throw Error(hint.textContent);
            }
            const banner = bodySizeBandForCanvas('3000x400', 'text');
            if ([banner.low, banner.start, banner.high].join() !== '30,35,40') throw Error('Canvas span');
        """)
        self.assertEqual(result['restricted_fields'], ['delivery_purpose'])
        self.assertNotIn('typography', result)

    def test_body_size_reminder_is_advisory_and_tracks_the_current_mode(self) -> None:
        result = self._submit_from_browser("""
            toggle('typography');
            type('title', '56');
            for (const [size, expected] of [[17, 1], [18, 0], [22, 0], [23, 1], [27, 1]]) {
                type('body_size', String(size));
                if (all('.outside-range').length !== expected) throw Error(size);
            }
            select('delivery_purpose', 'presentation');
            if (all('.outside-range').length) throw Error('Stale reminder');
            select('delivery_purpose', 'text');
            for (const lang of ['zh', 'zh-TW', 'ja', 'en']) {
                LANG = lang;
                renderAll();
                if (!all('.outside-range')[0].textContent.includes('16–20 px')) throw Error(lang);
            }
        """)
        self.assertEqual(result['typography']['body_size'], 27)
        self.assertEqual(result['typography']['sizes']['title'], 56)
        self.assertEqual(result['delivery_purpose'], 'text')

    def test_typography_edits_survive_reading_mode_and_rerender(self) -> None:
        result = self._submit_from_browser("""
            toggle('typography');
            type('body_size', '26');
            control('delivery_purpose')[2].fire();
            renderAll();
        """)
        self.assertEqual(result['restricted_fields'], ['typography', 'delivery_purpose'])
        self.assertEqual(result['typography']['body_size'], 26)
        self.assertEqual(result['typography']['sizes']['title'], 46)

    def test_custom_color_and_manual_acquisition_do_not_require_a_direction(self) -> None:
        result = self._submit_from_browser("""
            toggle('color');
            all('.color-card-custom')[0].fire();
            expectError('color_required');
            type('color_description', 'White and brass.');
            select('image_strategy', 'custom');
            type('image_strategy', '  Use natural light.  ');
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
            select('visual_style', 'custom');
            type('visual_style_behavior', 'Use soft edges.');
            toggle('visual_style', false);
            toggle('icons');
            all('.visual-editor')[0].querySelectorAll('.chip').find(b => b.dataset.value === 'none').fire();
        """, mode={'locked': True, 'value': 'custom'}, mode_behavior={'locked': True, 'value': 'Start with data.'})
        self.assertEqual(result['restricted_fields'], ['mode', 'icons'])
        self.assertEqual(result['icons'], 'none')
        self.assertEqual(result['mode_behavior'], 'Start with data.')
        self.assertNotIn('visual_style_behavior', result)


if __name__ == '__main__':
    unittest.main()
