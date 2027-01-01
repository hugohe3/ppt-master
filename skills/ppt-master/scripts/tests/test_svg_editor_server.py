#!/usr/bin/env python3
"""Regression tests for SVG editor slide-list caching without a running server."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET


SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_editor import server  # noqa: E402


class SlideListCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        svg_dir = self.root / 'svg_output'
        svg_dir.mkdir()
        self.svg_path = svg_dir / '01.svg'
        cache_patch = patch.dict(server._LIST_CACHE, clear=True)
        cache_patch.start()
        self.addCleanup(cache_patch.stop)
        with patch.object(server.threading.Thread, 'start'):
            app = server.create_app(str(self.root), idle_timeout=0)
        app.config['TESTING'] = True
        self.client = app.test_client()

    def _slide(self) -> dict:
        response = self.client.get('/api/slides')
        self.assertEqual(response.status_code, 200)
        slides = response.get_json()['slides']
        self.assertEqual(len(slides), 1)
        return slides[0]

    def test_invalid_svg_keeps_error_on_repeated_requests(self) -> None:
        self.svg_path.write_text('<svg><g>', encoding='utf-8')
        first = self._slide()
        second = self._slide()
        for slide in (first, second):
            self.assertIs(slide['ok'], False)
            self.assertIn('XML parse error:', slide['error'])
            self.assertEqual(slide['annotation_count'], 0)
        self.assertEqual(second, first)

    def test_bad_xml_encodings_are_isolated_to_their_slides(self) -> None:
        svg = '<svg xmlns="http://www.w3.org/2000/svg"/>'
        self.svg_path.write_text(svg, encoding='utf-8')
        for number, encoding in enumerate(('x-foo', 'GBK'), start=2):
            self.svg_path.with_name(f'{number:02d}.svg').write_text(
                f'<?xml version="1.0" encoding="{encoding}"?>{svg}', encoding='utf-8',
            )
        for _ in range(2):
            response = self.client.get('/api/slides')
            self.assertEqual(response.status_code, 200)
            normal, unknown, unsupported = response.get_json()['slides']
            self.assertTrue(normal['ok'])
            self.assertIn('x-foo', unknown['error'])
            for slide in (unknown, unsupported):
                self.assertFalse(slide['ok'])
                self.assertTrue(slide['error'])
                self.assertEqual(slide['annotation_count'], 0)

    def test_changed_mtime_refreshes_parse_status(self) -> None:
        self.svg_path.write_text('<svg><g>', encoding='utf-8')
        first = self._slide()
        self.assertIs(first['ok'], False)
        self.svg_path.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding='utf-8')
        mtime = first['mtime'] + 1
        os.utime(self.svg_path, (mtime, mtime))
        for _ in range(2):
            slide = self._slide()
            self.assertIs(slide['ok'], True)
            self.assertIsNone(slide['error'])
            self.assertEqual(slide['mtime'], mtime)


if __name__ == '__main__':
    unittest.main()


SLIDE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
    '<rect id="box" x="0" y="0" width="10" height="10" fill="#000000"/>'
    '</svg>'
)


class StagingDraftTests(unittest.TestCase):
    """Unapplied staged work survives a server restart (issue #319)."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        svg_dir = self.root / 'svg_output'
        svg_dir.mkdir()
        self.svg_path = svg_dir / '01.svg'
        self.svg_path.write_text(SLIDE_SVG, encoding='utf-8')
        self.draft = self.root / 'live_preview' / 'draft.json'
        for cache in (server._LIST_CACHE, server._SLIDE_CACHE):
            cache_patch = patch.dict(cache, clear=True)
            cache_patch.start()
            self.addCleanup(cache_patch.stop)

    def _client(self):
        with patch.object(server.threading.Thread, 'start'):
            app = server.create_app(str(self.root), idle_timeout=0)
        app.config['TESTING'] = True
        return app.test_client()

    def _stage(self, client) -> None:
        digest = client.get('/api/slide/01.svg').get_json()['source_digest']
        response = client.post('/api/slide/01.svg/annotate', json={
            'source_digest': digest, 'element_id': 'box', 'annotation': 'make it blue',
        })
        self.assertIs(response.get_json()['draft_saved'], True)
        response = client.post('/api/slide/01.svg/edit', json={
            'source_digest': digest, 'element_id': 'box', 'attrs': {'fill': '#ff0000'},
        })
        self.assertIs(response.get_json()['draft_saved'], True)

    def test_restart_restores_staged_annotation_and_edit(self) -> None:
        self._stage(self._client())
        self.assertTrue(self.draft.exists())
        self.assertEqual(self.svg_path.read_text(encoding='utf-8'), SLIDE_SVG)

        client = self._client()
        draft = client.get('/api/config').get_json()['draft']
        restored = {'01.svg': {'annotations': True, 'edits': 1}}
        self.assertEqual(draft['startup']['restored'], restored)
        self.assertEqual(draft['pending'], restored)
        again = client.get('/api/config').get_json()['draft']
        self.assertEqual(again, {'pending': restored, 'startup': None})
        slide = client.get('/api/slide/01.svg').get_json()
        self.assertEqual(slide['undo_depth'], 1)
        self.assertEqual(
            slide['annotations'],
            [{'element_id': 'box', 'tag': 'rect', 'annotation': 'make it blue'}],
        )
        self.assertIn('#ff0000', slide['content'])

        saved = client.post('/api/save-all').get_json()
        self.assertEqual(saved['files_modified'], ['01.svg'])
        self.assertFalse(self.draft.exists())
        self.assertEqual(client.get('/api/config').get_json()['draft']['pending'], {})
        on_disk = self.svg_path.read_text(encoding='utf-8')
        self.assertIn('data-edit-annotation="make it blue"', on_disk)
        self.assertIn('#ff0000', on_disk)

    def test_changed_svg_sets_draft_aside_instead_of_replaying(self) -> None:
        self._stage(self._client())
        self.svg_path.write_text(SLIDE_SVG.replace('width="10"', 'width="20"'), encoding='utf-8')

        client = self._client()
        draft = client.get('/api/config').get_json()['draft']['startup']
        self.assertEqual(draft['restored'], {})
        self.assertEqual(draft['conflicts'], ['01.svg'])
        aside = self.draft.with_name(draft['conflict_file'])
        self.assertIn('make it blue', aside.read_text(encoding='utf-8'))
        self.assertFalse(self.draft.exists())
        self.assertEqual(client.get('/api/slide/01.svg').get_json()['undo_depth'], 0)

    def test_save_refuses_staged_work_when_svg_changed_on_disk(self) -> None:
        client = self._client()
        self._stage(client)
        changed = SLIDE_SVG.replace('width="10"', 'width="20"')
        self.svg_path.write_text(changed, encoding='utf-8')

        response = client.post('/api/save-all')
        self.assertEqual(response.status_code, 409)
        self.assertIn('changed on disk', response.get_json()['error'])
        self.assertEqual(response.get_json()['files_modified'], [])
        self.assertEqual(self.svg_path.read_text(encoding='utf-8'), changed)
        self.assertTrue(self.draft.exists())

    def _restore_old_draft(self, **entry):
        slide = self._client().get('/api/slide/01.svg').get_json()
        entry['digest'] = slide['source_digest']
        self.draft.parent.mkdir(exist_ok=True)
        self.draft.write_text(json.dumps({'version': 1, 'pages': {'01.svg': entry}}), encoding='utf-8')
        client = self._client()
        return client, client.get('/api/config').get_json()['draft']['startup']

    def test_legacy_draft_cleans_unused_root_temp_id_before_numbering(self) -> None:
        self.svg_path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" id="_edit_0">'
            '<text>A</text><text>B</text></svg>', encoding='utf-8',
        )
        client, startup = self._restore_old_draft(
            edits=[{'element_id': '_edit_1', 'text': 'changedB'}],
            annotations={'_edit_1': 'note for B'},
        )
        self.assertEqual(startup['conflicts'], [])
        self.assertEqual(client.post('/api/save-all').get_json()['files_modified'], ['01.svg'])
        root = ET.parse(self.svg_path).getroot()
        self.assertIsNone(root.get('id'))
        self.assertEqual([child.text for child in root], ['A', 'changedB'])
        self.assertEqual(root[1].get('data-edit-annotation'), 'note for B')

    def test_v2_draft_reserving_root_temp_id_cannot_retarget_annotation(self) -> None:
        source = '<svg id="_edit_0"><text>A</text><text>B</text></svg>'
        self.svg_path.write_text(source, encoding='utf-8')
        client, startup = self._restore_old_draft(temp_id_version=2, annotations={'_edit_1': 'note for A'})
        self.assertEqual(startup['conflicts'], ['01.svg'])
        self.assertEqual(client.post('/api/save-all').get_json()['files_modified'], [])
        self.assertEqual(self.svg_path.read_text(encoding='utf-8'), source)

    def test_legacy_target_before_skipped_clip_is_still_safe(self) -> None:
        self.svg_path.write_text('<svg><text>A</text><clipPath id="c"><rect/></clipPath></svg>', encoding='utf-8')
        client, startup = self._restore_old_draft(edits=[{'element_id': '_edit_0', 'text': 'changedA'}])
        self.assertEqual(startup['conflicts'], [])
        url = '/api/slide/01.svg'
        slide = client.get(url).get_json()
        self.assertIn('changedA', slide['content'])
        staged = client.post(url + '/edit', json={
            'source_digest': slide['source_digest'], 'element_id': '_edit_0', 'text': 'new A',
        }).get_json()
        self.assertEqual(staged['undo_depth'], 2)
        self.assertEqual(client.post(url + '/undo', json={
            'source_digest': slide['source_digest'], 'staging_version': staged['staging_version'],
        }).status_code, 200)
        self.assertIn('changedA', client.get(url).get_json()['content'])

    def test_legacy_draft_counting_preset_layers_is_not_retargeted(self) -> None:
        self.svg_path.write_text(
            '<svg><g id="shape" data-pptx-authoring="preset"><path/></g>'
            '<text>A</text><text>B</text></svg>',
            encoding='utf-8',
        )
        url = '/api/slide/01.svg'
        # Before generated layers were skipped, _edit_1 addressed A. The
        # source digest alone cannot tell that this draft predates the change.
        client, startup = self._restore_old_draft(edits=[{'element_id': '_edit_1', 'text': 'wrong'}])
        self.assertEqual(startup['conflicts'], ['01.svg'])
        slide = client.get(url).get_json()
        self.assertNotIn('wrong', slide['content'])

        response = client.post(url + '/edit', json={
            'source_digest': slide['source_digest'], 'element_id': '_edit_1', 'text': 'updated B',
        })
        self.assertEqual(response.status_code, 200)
        restored = self._client().get(url).get_json()
        self.assertIn('>A</text>', restored['content'])
        self.assertIn('>updated B</text>', restored['content'])

    def test_undo_releases_baseline_for_the_next_snapshot(self) -> None:
        client = self._client()
        url = '/api/slide/01.svg'
        first = client.get(url).get_json()
        edit = {'element_id': 'box', 'attrs': {'fill': '#228844'}, 'source_digest': first['source_digest']}
        staged = client.post(url + '/edit', json=edit)
        self.assertEqual(staged.status_code, 200)
        undo = {'source_digest': first['source_digest'], 'staging_version': staged.get_json()['staging_version']}
        self.assertEqual(client.post(url + '/undo', json=undo).get_json()['undo_depth'], 0)
        self.svg_path.write_text(SLIDE_SVG.replace('width="10"', 'width="20"'), encoding='utf-8')
        second = client.get(url).get_json()
        self.assertNotEqual(first['source_digest'], second['source_digest'])
        edit['source_digest'] = second['source_digest']
        self.assertEqual(client.post(url + '/edit', json=edit).status_code, 200)
        self.assertEqual(client.post('/api/save-all').status_code, 200)
        self.assertIn('width="20"', self.svg_path.read_text(encoding='utf-8'))

    def test_stale_undo_preserves_newer_draft_and_checks_disk_baseline(self) -> None:
        client = self._client()
        url = '/api/slide/01.svg'
        self._stage(client)
        old = client.get(url).get_json()
        self.assertEqual(client.post('/api/save-all').status_code, 200)
        self._stage(client)
        new = client.get(url).get_json()
        self.assertNotEqual(old['source_digest'], new['source_digest'])
        draft = self.draft.read_bytes()
        for body in ({}, {'source_digest': old['source_digest'], 'staging_version': new['staging_version']},
                     {'source_digest': new['source_digest']}):
            self.assertEqual(client.post(url + '/undo', json=body).status_code, 409)
        self.assertEqual(client.get(url).get_json()['undo_depth'], 1)
        self.svg_path.write_text(SLIDE_SVG, encoding='utf-8')
        response = client.post(url + '/undo', json={
            'source_digest': old['source_digest'], 'staging_version': new['staging_version'],
        })
        self.assertEqual(response.status_code, 409)
        self.assertIn('changed on disk', response.get_json()['error'])
        self.assertEqual(self.draft.read_bytes(), draft)

    def test_undo_version_changes_on_coalescing_restore_and_pop(self) -> None:
        client = self._client()
        url = '/api/slide/01.svg'
        self._stage(client)
        initial = client.get(url).get_json()
        digest = initial['source_digest']

        def edit(attrs):
            response = client.post(url + '/edit', json={
                'element_id': 'box', 'attrs': attrs, 'source_digest': digest,
            })
            self.assertEqual(response.status_code, 200)
            return response.get_json()

        def undo(state):
            return client.post(url + '/undo', json={
                'source_digest': digest, 'staging_version': state['staging_version'],
            })

        coalesced = edit({'fill': '#123456'})
        self.assertEqual(coalesced['undo_depth'], 1)
        draft = self.draft.read_bytes()
        self.assertEqual(undo(initial).status_code, 409)
        self.assertEqual(self.draft.read_bytes(), draft)
        client = self._client()
        self.assertEqual(undo(coalesced).status_code, 409)
        restored = client.get(url).get_json()
        latest = edit({'transform': 'translate(10 20)'})
        self.assertEqual(latest['undo_depth'], 2)
        popped = undo(latest).get_json()
        self.assertEqual(popped['undo_depth'], 1)
        self.assertEqual(undo(restored).status_code, 409)
        self.assertEqual(undo(popped).get_json()['undo_depth'], 0)
        self.assertIsNone(client.get(url).get_json()['staging_version'])

    def test_partial_save_keeps_only_conflicting_slide_staged(self) -> None:
        other = self.svg_path.with_name('02.svg')
        other.write_bytes(self.svg_path.read_bytes())
        client = self._client()
        self._stage(client)
        url = '/api/slide/01.svg'
        old = client.get(url).get_json()
        edit = {'element_id': 'box', 'attrs': {'fill': '#778899'}, 'source_digest': old['source_digest']}
        self.assertEqual(client.post('/api/slide/02.svg/edit', json=edit).status_code, 200)
        other.write_text(SLIDE_SVG.replace('width="10"', 'width="20"'), encoding='utf-8')
        response = client.post('/api/save-all')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()['files_modified'], ['01.svg'])
        self.assertEqual(list(json.loads(self.draft.read_bytes())['pages']), ['02.svg'])
        self.assertEqual(client.post(url + '/edit', json=edit).status_code, 409)
        edit['source_digest'] = client.get(url).get_json()['source_digest']
        self.assertEqual(client.post(url + '/edit', json=edit).status_code, 200)

    def test_replay_allows_coalesced_add_then_remove(self) -> None:
        client = self._client()
        url = '/api/slide/01.svg'
        digest = client.get(url).get_json()['source_digest']
        for transform in ('translate(10 20)', None):
            response = client.post(url + '/edit', json={
                'source_digest': digest, 'element_id': 'box', 'attrs': {'transform': transform},
            })
            self.assertEqual(response.get_json()['undo_depth'], 1)
        self.assertNotIn('transform', client.get(url).get_json()['content'])
        self.assertEqual(self._client().post('/api/save-all').status_code, 200)
        self.assertNotIn('transform', self.svg_path.read_text(encoding='utf-8'))

    def test_text_edit_replaces_comment_and_pi_tails_but_keeps_markup(self) -> None:
        self.svg_path.write_text('<svg><text id="t">A<!-- unit -->B<?keep note?>D</text></svg>', encoding='utf-8')
        client = self._client()
        url = '/api/slide/01.svg'
        result = client.post(url + '/edit', json={
            'source_digest': client.get(url).get_json()['source_digest'],
            'element_id': 't', 'text': 'C',
        })
        self.assertEqual(result.status_code, 200)
        self.assertEqual(ET.fromstring(client.get(url).get_json()['content'])[0].text, 'C')
        self.assertEqual(self._client().post('/api/save-all').status_code, 200)
        self.assertEqual(ET.parse(self.svg_path).getroot()[0].text, 'C')
        saved = self.svg_path.read_text(encoding='utf-8')
        self.assertIn('<!-- unit -->', saved)
        self.assertIn('<?keep note?>', saved)
        log = self.draft.with_name('edits.jsonl').read_text(encoding='utf-8')
        self.assertEqual(json.loads(log)['old'], 'ABD')

    def test_tspan_promotion_skips_comment_and_pi_siblings(self) -> None:
        self.svg_path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg"><text x="1" y="30">'
            '<tspan x="1" dy="20" id="x">A</tspan><!-- unit --><?keep note?>'
            '<tspan x="1" dy="20" id="z">B</tspan></text>'
            '<text x="2" y="40"><!-- keep --><?i p?><tspan id="only">C</tspan></text>'
            '<text x="3" y="50"><tspan id="last">D</tspan><!-- data -->E</text></svg>',
            encoding='utf-8',
        )
        client = self._client()
        url = '/api/slide/01.svg'
        digest = client.get(url).get_json()['source_digest']
        for eid in ('x', 'only', 'last'):
            result = client.post(url + '/edit', json={
                'source_digest': digest, 'element_id': eid, 'promote_tspan': {'x': '20', 'y': '10'},
            })
            self.assertEqual(result.status_code, 200)
        self.assertEqual(client.post('/api/save-all').status_code, 200)
        root = ET.parse(self.svg_path).getroot()
        self.assertEqual(root[0][0].get('dy'), '40')
        self.assertEqual([''.join(el.itertext()) for el in root], ['B', 'A', 'C', 'E', 'D'])
        saved = self.svg_path.read_text(encoding='utf-8')
        self.assertIn('<!-- keep -->', saved)
        self.assertIn('<?i p?>', saved)

    def test_invalid_xml_characters_are_refused_before_staging(self) -> None:
        client = self._client()
        url = '/api/slide/01.svg'
        digest = client.get(url).get_json()['source_digest']
        for char in ('\x0c', '\x00', '\ud800', '\ufffe'):
            for action, fields in (
                ('annotate', {'annotation': 'note' + char}),
                ('edit', {'text': 'word' + char}),
                ('edit', {'attrs': {'fill': 'red' + char}}),
            ):
                with self.subTest(char=char, action=action, fields=fields):
                    result = client.post(url + '/' + action, json={
                        'source_digest': digest, 'element_id': 'box', **fields,
                    })
                    self.assertEqual(result.status_code, 400)
        self.assertFalse(self.draft.exists())
        self.assertEqual(client.post('/api/save-all').get_json()['files_modified'], [])
        self.assertEqual(client.get(url).status_code, 200)

    def test_invalid_serialized_svg_is_not_published(self) -> None:
        client = self._client()
        self._stage(client)
        with patch.object(server.ET, 'tostring', return_value=b'<svg>\x0c</svg>'):
            response = client.post('/api/save-all')
        self.assertEqual(response.status_code, 500)
        self.assertIn('Invalid serialized SVG', response.get_json()['error'])
        self.assertEqual(response.get_json()['files_modified'], [])
        self.assertEqual(self.svg_path.read_text(encoding='utf-8'), SLIDE_SVG)
        self.assertTrue(self.draft.exists())
        self.assertEqual(client.post('/api/save-all').status_code, 200)

    def test_invalid_xml_annotation_in_old_draft_is_set_aside(self) -> None:
        annotations = {'box': 'invalid\x0c\ud800'}
        client, startup = self._restore_old_draft(annotations=annotations)
        self.assertEqual(startup['conflicts'], ['01.svg'])
        aside = self.draft.with_name(startup['conflict_file'])
        entry = json.loads(aside.read_text(encoding='utf-8'))['pages']['01.svg']
        self.assertEqual(entry['annotations'], annotations)
        self.assertEqual(client.post('/api/save-all').get_json()['files_modified'], [])

    def test_unreadable_draft_is_set_aside(self) -> None:
        self.draft.parent.mkdir()
        self.draft.write_text('{not json', encoding='utf-8')
        draft = self._client().get('/api/config').get_json()['draft']['startup']
        self.assertIs(draft['unreadable'], True)
        self.assertFalse(self.draft.exists())
        aside = self.draft.with_name(draft['conflict_file'])
        self.assertEqual(aside.read_text(encoding='utf-8'), '{not json')

    def test_reverting_all_staged_work_removes_draft(self) -> None:
        client = self._client()
        self._stage(client)
        digest = client.get('/api/slide/01.svg').get_json()['source_digest']
        client.delete('/api/slide/01.svg/annotate/box', json={'source_digest': digest})
        version = client.get('/api/slide/01.svg').get_json()['staging_version']
        response = client.post('/api/slide/01.svg/undo', json={
            'source_digest': digest, 'staging_version': version,
        }).get_json()
        self.assertIs(response['draft_saved'], True)
        self.assertFalse(self.draft.exists())

    def test_missing_annotation_target_keeps_page_staged(self) -> None:
        client = self._client()
        client.post('/api/slide/01.svg/annotate', json={
            'source_digest': client.get('/api/slide/01.svg').get_json()['source_digest'],
            'element_id': 'gone', 'annotation': 'fix this',
        })
        response = client.post('/api/save-all')
        self.assertEqual(response.status_code, 500)
        body = response.get_json()
        self.assertIn('Annotation target not found: gone', body['error'])
        self.assertEqual(body['files_modified'], [])
        self.assertEqual(self.svg_path.read_text(encoding='utf-8'), SLIDE_SVG)
        self.assertIn('fix this', self.draft.read_text(encoding='utf-8'))

    def test_save_with_nothing_staged_writes_nothing(self) -> None:
        body = self._client().post('/api/save-all').get_json()
        self.assertEqual(body, {'status': 'ok', 'files_modified': [], 'draft_saved': True})
        self.assertFalse(self.draft.exists())


class SvgNamespaceTests(unittest.TestCase):
    """Preview and save keep `<svg xmlns=...>` (issue #323)."""

    _client = StagingDraftTests._client
    _stage = StagingDraftTests._stage

    def setUp(self) -> None:
        StagingDraftTests.setUp(self)
        from pptx_ooxml.ooxml import REL_NS
        # The state a running server is in: pptx_ooxml claims the default prefix at import.
        ET.register_namespace('', REL_NS)
        self.addCleanup(ET.register_namespace, '', 'http://www.w3.org/2000/svg')

    def test_slide_content_keeps_default_svg_namespace(self) -> None:
        content = self._client().get('/api/slide/01.svg').get_json()['content']
        self.assertTrue(content.startswith('<svg xmlns="http://www.w3.org/2000/svg"'), content[:80])
        self.assertNotIn('ns0:', content)

    def test_saved_svg_keeps_default_svg_namespace(self) -> None:
        client = self._client()
        self._stage(client)
        self.assertEqual(client.post('/api/save-all').get_json()['files_modified'], ['01.svg'])
        on_disk = self.svg_path.read_text(encoding='utf-8')
        self.assertIn('<svg xmlns="http://www.w3.org/2000/svg"', on_disk)
        self.assertNotIn('ns0:', on_disk)


class AnnotationHelperTests(unittest.TestCase):
    def test_referenced_root_id_survives_style_comments_and_pis(self) -> None:
        root = server._parse_svg(
            b'<svg id="_edit_0"><style><!-- label --><?keep me?>#_edit_0 { opacity:1 }</style><text/></svg>'
        )
        server.assign_temp_ids(root)
        self.assertEqual([el.get('id') for el in (root, *root)], ['_edit_0', '_edit_1', '_edit_2'])
        server.strip_unused_temp_ids(root, set())
        self.assertEqual(root.get('id'), '_edit_0')

    def test_user_ids_with_the_temp_prefix_are_kept(self) -> None:
        from svg_editor.annotations import assign_temp_ids, strip_unused_temp_ids

        root = ET.fromstring(
            '<svg><defs><linearGradient id="_edit_gradient"/></defs>'
            '<rect fill="url(#_edit_gradient)"/><text id="_edit_7">T</text></svg>'
        )
        assign_temp_ids(root)
        strip_unused_temp_ids(root, set())
        ids = {elem.get('id') for elem in root.iter()}
        self.assertIn('_edit_gradient', ids)
        self.assertNotIn('_edit_7', ids)

    def test_leading_dot_numbers_keep_following_line_in_place(self) -> None:
        from svg_editor.annotations import promote_tspan_to_text

        root = ET.fromstring(
            '<svg><text y="100" x="0"><tspan id="a" dy=".5">A</tspan>'
            '<tspan id="b" dy=".5">B</tspan></text></svg>'
        )
        self.assertEqual(promote_tspan_to_text(root, 'a', '20', '30'), (True, None))
        following = next(elem for elem in root.iter() if elem.get('id') == 'b')
        self.assertEqual(float(following.get('dy')), 1.0)
