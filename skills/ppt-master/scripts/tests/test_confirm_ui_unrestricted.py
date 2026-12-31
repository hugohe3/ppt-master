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
        for path in ('auto', 'api', 'host-native', 'manual'):
            self.assertIsNone(self._error({**payload, 'image_ai_path': path}))
        for path in ('A', 'host_native', 'none', 'API', ''):
            self.assertIn('image_ai_path', self._error({**payload, 'image_ai_path': path}) or '')
            rec = _recommendations()
            rec['recommend'].update(image_ai_path=path, image_usage=['ai'])
            self.assertIn('image_ai_path', server._stage2_production_recommendations_error(rec) or '')
        self.assertIsNone(self._error(_result(image_usage=['provided'], image_ai_path='none')))
        self.assertIn('image_ai_path', self._error(_result(image_ai_path='none')) or '')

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

    def _start_stage1(self, fields: dict | None = None):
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
            **(fields or {}),
        }
        (confirm / 'recommendations.stage1.json').write_text(json.dumps(stage1), encoding='utf-8')
        client = server.create_app(tmp, idle_timeout=0).test_client()
        return client, confirm, stage1

    def _prepare_stage2(self, *, fields: dict | None = None, **submitted: object):
        client, confirm, stage1 = self._start_stage1(fields)
        served = client.get('/api/recommendations').get_json()
        self.assertEqual(served['reference_doc'], stage1.get('reference_doc', {'value': ''}))
        options = served['template_options']
        response = client.post('/api/confirm', json={
            'stage': 'stage1', 'options_sha256': options['options_sha256'],
            'template_selection': {'mode': 'free_design', 'selection_keys': []},
            **submitted,
        })
        self.assertEqual(response.status_code, 200, response.get_json())
        receipt = confirm / 'result.json'
        return client, confirm, receipt

    def _lean_session(self, options: dict, **stage1: object):
        client, confirm, receipt = self._prepare_stage2(**stage1)
        first = json.loads(receipt.read_bytes())
        data = {'stage': 'stage2', 'selection_sha256': first['selection_sha256'], **options}
        path = confirm / 'recommendations.stage2.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        response = client.get('/api/recommendations')
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(json.loads(path.read_bytes()), data)
        return client, receipt, response.get_json()

    def test_invalid_canvas_never_replaces_a_receipt(self) -> None:
        invalid = ('50x700', '9000x500', '95x5376', '96x5377', '1280x720px', 'abc',
                   'a1280x720', '123.5x400', '700*300', 'dl_flyer', None, 1, [], {'id': 'ppt169'})
        client, confirm, source = self._start_stage1()
        options = client.get('/api/recommendations').get_json()['template_options']
        payload = {'stage': 'stage1', 'options_sha256': options['options_sha256'],
                   'template_selection': {'mode': 'free_design', 'selection_keys': []}}
        for value in invalid:
            with self.subTest(value=value):
                response = client.post('/api/confirm', json={**payload, 'canvas': value})
                self.assertEqual(response.status_code, 400)
                self.assertIn('canvas', response.get_json()['error'])
                self.assertFalse((confirm / 'result.json').exists())
                self.assertFalse((confirm / 'template_selection.json').exists())
        for fields in ({'recommend': {'canvas': '9000x500'}}, {'canvas': {'locked': True}},
                       {'canvas': {'value': 'abc', 'locked': True}}, {'canvas': {'id': 'ppt169'}},
                       {'recommend': {'canvas': False}}):
            with self.subTest(fields=fields):
                (confirm / 'recommendations.stage1.json').write_text(json.dumps({**source, **fields}), encoding='utf-8')
                self.assertEqual(client.get('/api/recommendations').status_code, 400)
                self.assertEqual(client.post('/api/confirm', json=payload).status_code, 409)
        client, receipt, _ = self._lean_session({}, canvas='16x10')
        previous = receipt.read_bytes()
        for value in invalid:
            with self.subTest(final=value):
                response = client.post('/api/confirm', json={'stage': 'final', 'canvas': value})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(receipt.read_bytes(), previous)

    def test_canvas_aliases_locks_and_custom_dimensions_survive_both_stages(self) -> None:
        cases = (
            ({'recommend': {'canvas': '16x10'}}, {}, 'ppt1610'),
            ({'canvas': {'locked': True, 'value': 'yt_banner'}}, {'canvas': 'ppt169'}, 'youtube_banner'),
            ({}, {'canvas': ' Li_Banner '}, 'linkedin_banner'),
            ({}, {'canvas': '96 × 5376'}, '96x5376'),
            ({}, {'canvas': '5376X96'}, '5376x96'),
            ({'recommend': {'canvas': '16x9'}}, {'canvas': ''}, ''),
        )
        for fields, answer, expected in cases:
            with self.subTest(expected=expected):
                stale = {'canvas': {'value': 'ppt169', 'locked': True}, 'recommend': {'canvas': 'ppt43'}}
                client, receipt, served = self._lean_session(stale, fields=fields, **answer)
                first = json.loads(receipt.read_bytes())
                self.assertEqual(first['canvas'], expected)
                self.assertEqual(first['stage1_sha256'], server._stage1_sha256(receipt.parent))
                self.assertEqual(served['recommend']['canvas'], expected)
                self.assertNotIn('canvas', served)
                response = client.post('/api/confirm', json={'stage': 'final', 'canvas': 'ppt43'})
                self.assertEqual(response.status_code, 200, response.get_json())
                self.assertEqual(json.loads(receipt.read_bytes())['canvas'], expected)

    def test_legacy_canvas_receipts_remain_readable_without_rewriting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'result.json'
            for legacy in ('custom 640*480', '16x10', {'id': 'ppt169'}):
                text = json.dumps({'stage': 'final', 'canvas': legacy})
                path.write_text(text, encoding='utf-8')
                self.assertEqual(server._read_result_object(path)['canvas'], legacy)
                self.assertEqual(path.read_text(encoding='utf-8'), text)

    def test_stored_alias_is_canonicalized_only_on_new_confirmation(self) -> None:
        client, receipt, _ = self._lean_session({}, canvas='ppt1610')
        legacy = {**json.loads(receipt.read_bytes()), 'canvas': '16x10'}
        receipt.write_text(json.dumps(legacy), encoding='utf-8')
        self.assertEqual(client.get('/api/recommendations').status_code, 200)
        self.assertEqual(json.loads(receipt.read_bytes()), legacy)
        response = client.post('/api/confirm', json={'stage': 'final'})
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(json.loads(receipt.read_bytes())['canvas'], 'ppt1610')

    def test_minimal_stage2_keeps_reference_and_cleared_stage1_choices(self) -> None:
        for directions in ({}, {'design_directions': {}},
                           {'design_directions': {'selected': 'unrestricted', 'candidates': []}}):
            with self.subTest(directions=directions):
                client, receipt, served = self._lean_session(
                    {**directions, 'reference_doc': {'value': 'not-the-reference'}},
                    fields={'reference_doc': {'value': 'old.md'}, 'audience': {'value': 'Executives'}},
                    reference_doc='  docs/my brand.md  ', audience='', canvas='', primary_language='',
                )
                stage1 = json.loads(receipt.read_bytes())
                self.assertEqual(stage1['reference_doc'], 'docs/my brand.md')
                self.assertEqual(served['reference_doc'], {'value': 'docs/my brand.md'})
                self.assertEqual(served['custom_requirements'], {'value': ''})
                self.assertEqual(served['design_direction_mode'], 'unrestricted')
                self.assertEqual(served['recommend']['image_usage'], ['unrestricted'])
                self.assertEqual(served['recommend']['image_ai_path'], 'auto')
                self.assertEqual(served['recommend']['delivery_purpose'], 'unrestricted')
                self.assertEqual(served['recommend']['canvas'], '')
                self.assertEqual(served['primary_language'], '')
                self.assertEqual(served['audience'], {'value': ''})
                self.assertEqual(served['outline_mode'], {'value': 'unrestricted'})
                self.assertEqual(served['design_spec_depth'], {'value': 'brief'})
                response = client.post('/api/confirm', json={
                    'stage': 'final', 'reference_doc': 'replace.md', 'audience': 'overwrite', 'page_count': '',
                })
                self.assertEqual(response.status_code, 200, response.get_json())
                final = json.loads(receipt.read_bytes())
                for key in ('stage1_sha256', 'selection_sha256', 'reference_doc', 'audience', 'primary_language'):
                    self.assertEqual(final[key], stage1[key])
                self.assertEqual(final['design_direction_mode'], 'unrestricted')
                self.assertEqual(final['restricted_fields'], [])
                self.assertCountEqual(final['unrestricted_fields'], [*FIELDS, *server._COMMON_FIELDS])
                self.assertTrue(set(FIELDS).isdisjoint(final))
                self.assertEqual(final['page_count'], 'unrestricted')
                self.assertEqual(final['image_usage'], ['unrestricted'])
                self.assertEqual(final['image_ai_path'], 'auto')
                self.assertEqual(final['custom_requirements'], '')
                self.assertEqual(client.get('/api/session').get_json()['status'], 'done')

    def test_common_constraints_are_canonical_and_independent_of_production(self) -> None:
        for sources in (['provided'], ['ai', 'web'], ['none'], ['placeholder']):
            with self.subTest(sources=sources):
                client, receipt, served = self._lean_session({
                    'recommend': {'generation_mode': 'split', 'image_usage': sources},
                    'custom_requirements': {'value': 'Keep the examples.'},
                })
                self.assertEqual(served['reference_doc'], {'value': ''})
                self.assertEqual(served['outline_mode']['value'], 'planned')
                self.assertEqual(served['design_spec_depth']['value'], 'complete')
                response = client.post('/api/confirm', json={
                    'stage': 'final', 'delivery_purpose': 'text', 'page_count': ' 16 ',
                    'image_usage': sources, 'image_ai_path': 'auto', 'custom_requirements': '  Keep section 3.  ',
                })
                self.assertEqual(response.status_code, 200, response.get_json())
                final = json.loads(receipt.read_bytes())
                self.assertEqual(final['restricted_fields'], [*server._COMMON_FIELDS, 'custom_requirements'])
                self.assertEqual(final['unrestricted_fields'], FIELDS)
                self.assertEqual(final['custom_requirements'], 'Keep section 3.')
                self.assertEqual(final['image_usage'], sources)
                self.assertEqual('image_ai_path' in final, 'ai' in sources)
                self.assertEqual(final['page_count'], '16')
                self.assertEqual(final['outline_mode'], 'planned')

    def test_invalid_common_choices_and_stale_digest_never_replace_stage1(self) -> None:
        client, receipt, served = self._lean_session({})
        original = receipt.read_bytes()
        path = receipt.parent / 'recommendations.stage2.json'
        stage2 = json.loads(path.read_bytes())
        for value in (['unrestricted', 'web'], ['none', 'provided'], ['ai', 'ai'], [], ['other'], [{}]):
            with self.subTest(sources=value):
                invalid = {**stage2, 'recommend': {'image_usage': value}}
                path.write_text(json.dumps(invalid), encoding='utf-8')
                self.assertEqual(client.get('/api/recommendations').status_code, 400)
                path.write_text(json.dumps(stage2), encoding='utf-8')
                response = client.post('/api/confirm', json={'stage': 'final', 'image_usage': value})
                self.assertEqual(response.status_code, 400)
                self.assertIn('image_usage', response.get_json()['error'])
        free = [*FIELDS, *server._COMMON_FIELDS]
        for change in (
            {'page_count': '15-12'}, {'page_count': '0'}, {'delivery_purpose': 'video'},
            {'custom_requirements': {}}, {'color': _candidate(0)['color']},
            {'design_direction_mode': 'unrestricted', 'restricted_fields': [], 'unrestricted_fields': free,
             'image_usage': ['none']},
            {'design_direction_mode': 'unrestricted', 'restricted_fields': ['color'], 'unrestricted_fields': free},
            {'design_directions': {'selected': 0}}, {'selection_sha256': '0' * 64},
        ):
            with self.subTest(change=change):
                response = client.post('/api/confirm', json={'stage': 'final', **change})
                self.assertIn(response.status_code, (400, 409), response.get_json())
        self.assertEqual(receipt.read_bytes(), original)
        self.assertEqual(served['selection_sha256'], stage2['selection_sha256'])

    def test_prefill_survives_a_minimal_submission_without_partition_metadata(self) -> None:
        original = _candidate(0)['color']
        client, receipt, _ = self._lean_session({'color': {'value': original, 'locked': False}})
        response = client.post('/api/confirm', json={'stage': 'final'})
        self.assertEqual(response.status_code, 200, response.get_json())
        result = json.loads(receipt.read_bytes())
        self.assertEqual(result['color'], original)
        self.assertEqual(result['restricted_fields'], ['color'])

    def test_omission_preserves_common_choices_and_explicit_clears_win(self) -> None:
        options = {
            'page_count': {'value': '9'},
            'recommend': {'image_usage': ['provided'], 'delivery_purpose': 'text'},
            'custom_requirements': {'value': 'Keep the captions.'},
            'color': {'value': _candidate(0)['color']},
        }
        for clear in (False, True):
            client, receipt, _ = self._lean_session(options)
            payload = {'stage': 'final'}
            if clear:
                payload.update(page_count='', image_usage='unrestricted', delivery_purpose='unrestricted',
                               custom_requirements='  ', color='unrestricted')
            response = client.post('/api/confirm', json=payload)
            self.assertEqual(response.status_code, 200, response.get_json())
            saved = json.loads(receipt.read_bytes())
            self.assertEqual(saved['page_count'], 'unrestricted' if clear else '9')
            self.assertEqual(saved['delivery_purpose'], 'unrestricted' if clear else 'text')
            self.assertEqual(saved['image_usage'], ['unrestricted'] if clear else ['provided'])
            self.assertEqual(saved['custom_requirements'], '' if clear else 'Keep the captions.')
            restricted = ['color', *server._COMMON_FIELDS, 'custom_requirements']
            self.assertEqual(saved['restricted_fields'], [] if clear else restricted)

    def test_manual_path_survives_only_while_active_and_not_cleared(self) -> None:
        for sources in (['unrestricted'], ['ai', 'web']):
            for change, expected in (({}, 'manual'), ({'image_ai_path': 'auto'}, 'auto'),
                                     ({'image_usage': ['none']}, None)):
                with self.subTest(sources=sources, change=change):
                    client, receipt, _ = self._lean_session({
                        'recommend': {'image_usage': sources, 'image_ai_path': 'manual'},
                    })
                    response = client.post('/api/confirm', json={'stage': 'final', **change})
                    self.assertEqual(response.status_code, 200, response.get_json())
                    self.assertEqual(json.loads(receipt.read_bytes()).get('image_ai_path'), expected)

    def test_no_candidate_profile_locks_and_reference_clear(self) -> None:
        client, receipt, served = self._lean_session({
            'color': {'value': _candidate(0)['color'], 'locked': True},
            'delivery_purpose': {'value': 'balanced', 'locked': True},
            'image_usage': {'value': ['provided'], 'locked': True},
            'proactive_custom_animations': {'value': False, 'locked': True},
        }, fields={'reference_doc': {'value': 'guide.md'}}, reference_doc=' ')
        self.assertEqual(served['reference_doc'], {'value': ''})
        self.assertEqual(served['recommend']['image_usage'], ['provided'])
        response = client.post('/api/confirm', json={
            'stage': 'final', 'delivery_purpose': 'text', 'image_usage': ['web'],
            'proactive_custom_animations': True,
        })
        self.assertEqual(response.status_code, 200, response.get_json())
        final = json.loads(receipt.read_bytes())
        self.assertEqual(final['reference_doc'], '')
        self.assertEqual(final['restricted_fields'], ['color', 'image_usage', 'delivery_purpose'])
        self.assertEqual(final['color'], _candidate(0)['color'])
        self.assertIs(final['proactive_custom_animations'], False)
        self.assertEqual(final['delivery_purpose'], 'balanced')
        self.assertEqual(final['image_usage'], ['provided'])

    def test_revised_reference_doc_invalidates_the_original_round(self) -> None:
        client, receipt, _ = self._lean_session({}, fields={'reference_doc': {'value': 'first.md'}})
        original = receipt.read_bytes()
        stage1 = receipt.parent / 'recommendations.stage1.json'
        rec = json.loads(stage1.read_bytes())
        rec['reference_doc']['value'] = 'second.md'
        stage1.write_text(json.dumps(rec), encoding='utf-8')
        self.assertTrue(server._fresh_template_restart(receipt.parent))
        self.assertEqual(client.get('/api/recommendations').get_json()['stage'], 'stage1')
        self.assertNotEqual(client.post('/api/confirm', json={'stage': 'final'}).status_code, 200)
        self.assertEqual(receipt.read_bytes(), original)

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
