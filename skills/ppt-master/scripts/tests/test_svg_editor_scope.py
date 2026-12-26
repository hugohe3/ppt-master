#!/usr/bin/env python3
"""
PPT Master - SVG Selection Scope Tests

Exercise the annotation CLI, XML scope guard and live-preview routes on temporary projects.

Usage:
    Run with unittest from the scripts directory.

Examples:
    python3 -m unittest tests.test_svg_editor_scope

Dependencies:
    Standard library and Flask
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_annotations  # noqa: E402
from svg_editor.scope import verify_scope_diff  # noqa: E402
from svg_editor.server import create_app  # noqa: E402


MARK = ' data-edit-target="true" data-edit-annotation="调整标题"'
SHARED = '<linearGradient id="shared"><stop offset="0"/></linearGradient>'
PRIVATE = '<linearGradient id="private"><stop offset="1"/></linearGradient>'
LEFT = '<rect id="left" x="20" fill="url(#shared)"/>'
RIGHT = '<text id="right" y="35">Keep</text>'
SOURCE = (
    f'<svg><defs>{SHARED}{PRIVATE}<path id="outside" d="M0 1"/></defs>\r\n'
    f'<g id="card"{MARK}><g id="inner"><rect fill="url(#shared)"/></g>'
    '<g id="button"><text fill="url(#private)">Old</text></g></g>\r\n'
    f'<g id="row">{LEFT}{RIGHT}</g><use href="#outside"/><circle id="_edit_8" r="3"/></svg>\r\n'
)
EDITED = SOURCE.replace(MARK, '').replace(' id="_edit_8"', '').replace('Old', 'New')


class ScopeProject(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'svg_output' / '01_cover.svg'
        self.path.parent.mkdir()
        self.snapshot = self.root / 'live_preview' / 'scope_snapshot.json'
        self.animations = self.root / 'animations.json'

    def _cli(self, *args: str, path: Path | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = check_annotations.main([str(path or self.root), *args])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def _json(self, *args: str, path: Path | None = None, status: str = 'ok') -> dict:
        code, out, err = self._cli(*args, '--json', path=path)
        self.assertEqual(code == 0, status == 'ok', (out, err))
        result = json.loads(out)
        self.assertEqual(result['status'], status, result)
        return result


class AnnotationCliTests(ScopeProject):
    def test_legacy_output_and_json_for_clean_annotated_and_broken_slides(self) -> None:
        self.path.write_bytes(b'<svg/>')
        self.assertEqual(self._cli(), (0, '[OK] No annotations found.\n', ''))
        self.path.write_text(f'<svg><text id="title"{MARK}>Hello</text></svg>', encoding='utf-8')
        expected = (
            'Found 1 annotation in 1 file:\n\n01_cover.svg\n'
            '  [1] <text id="title"> "Hello"\n      → 调整标题\n\n'
        )
        for path in (self.path, self.root):
            self.assertEqual(self._cli(path=path), (0, expected, ''))
            self.assertEqual(self._json(path=path)['annotations'], {self.path.name: [{
                'element_id': 'title', 'tag': 'text', 'annotation': '调整标题', 'content_preview': 'Hello',
            }]})
        bad = self.path.with_name('02.svg')
        bad.write_bytes(b'<svg>')
        code, out, err = self._cli()
        self.assertEqual((code, out), (1, expected))
        self.assertIn(f'[ERROR] Failed to parse SVG {bad.resolve()}:', err)
        self.assertEqual(self._cli(path=bad), (1, '', err))
        self.assertTrue(self._json(status='error')['errors'])

    def test_help_and_invalid_flag_combinations_do_not_create_state(self) -> None:
        self.path.write_bytes(SOURCE.encode())
        self.assertEqual(self._cli('--snapshot', '--help')[0], 0)
        for args in (('--snapshot', '--rollback'), ('--context', '--verify'),
                     ('--snapshot', '--allow-additions'), ('--allow-additions',)):
            with self.subTest(args=args):
                self.assertEqual(self._cli(*args)[0], 2)
        self.assertFalse(self.snapshot.parent.exists())

    def test_context_uses_disk_bytes_and_compact_selection_metadata(self) -> None:
        image = 'A' * 12000
        text = '说明' * 60
        path_data = 'M1 2 ' * 2000
        source = (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            f'<defs>{SHARED}<path id="symbol"/><path id="mark"/></defs>\r\n'
            '<g id="frame" data-pptx-role="content"><g id="row">'
            f'<g id="_edit_2"{MARK} data-pptx-authoring="preset">'
            '<use xlink:href="#symbol"/><use href="#mark"/>'
            '<rect style="fill:url(\'#shared\')" data-native-kind="label"/>'
            f'<image x="11" href="data:image/png;base64,{image}" width="40"/></g>'
            f'<text id="note" x="10" fill="url(#shared)">{text}</text></g></g>'
            f'<path id="outline" d="{path_data}"/></svg>'
        ).encode()
        self.path.write_bytes(source)
        self.path.with_name('02.svg').write_bytes(b'<svg/>')
        self.animations.write_text(json.dumps({'slides': {
            '01_cover': {'groups': {'frame': {'effect': 'entrance_fade', 'trigger_shape': '_edit_2'}}},
            '02': {'groups': {'row': {'effect': 'entrance_fade'}}},
        }}), encoding='utf-8')
        pages = self._json('--context')['slides']
        self.assertEqual(len(pages), 1)
        page = pages[0]
        self.assertEqual(page, self._json('--context', path=self.path)['slides'][0])
        self.assertEqual(page['slide'], self.path.name)
        self.assertEqual(Path(page['path']).name, self.path.name)
        self.assertEqual(page['source_sha256'], hashlib.sha256(source).hexdigest())
        self.assertEqual(page['shared_defs'], ['shared'])
        target, = page['targets']
        self.assertEqual(target['element_id'], '_edit_2')
        self.assertEqual((target['tag'], target['annotation']), ('g', '调整标题'))
        self.assertIs(target['is_temp_id'], True)
        self.assertEqual([a['id'] for a in target['ancestors']], ['frame', 'row'])
        self.assertEqual(target['ancestors'][0]['data-pptx-role'], 'content')
        self.assertEqual(set(target['referenced_defs']), {'shared', 'symbol', 'mark'})
        self.assertTrue(any(m.get('data-native-kind') == 'label' for m in target['native_markers']))
        ref, = target['animation_refs']
        self.assertEqual((ref['target'], ref['trigger_shape']), ('frame', '_edit_2'))
        self.assertLess(len(target['xml']), len(image) // 2)
        preview = ET.fromstring(target['xml']).find('{*}image')
        self.assertEqual((preview.get('x'), preview.get('width')), ('11', '40'))
        self.assertTrue(preview.get('href').startswith('data:image/png;base64,'))
        siblings = {s['element_id']: s for s in page['siblings_summary']}
        self.assertNotIn('_edit_2', siblings)
        self.assertEqual(siblings['note']['geometry']['x'], '10')
        self.assertTrue(0 < len(siblings['note']['text_preview']) <= 60)
        self.assertNotIn('d', siblings['outline'])
        self.assertNotIn(path_data, json.dumps(page))
        self.assertEqual(self.path.read_bytes(), source)
        self.assertFalse(self.snapshot.exists())

    def test_invalid_animation_file_warns_without_hiding_annotations(self) -> None:
        self.path.write_bytes(SOURCE.encode())
        self.animations.write_bytes(b'{')
        result = self._json('--context')
        self.assertIn('animations.json', json.dumps(result))
        self.assertEqual(result['slides'][0]['targets'][0]['animation_refs'], [])

    def test_animation_entries_are_scoped_to_their_page_and_survive_sidecar_replacement(self) -> None:
        self.path.write_bytes(SOURCE.encode())
        for config in (
            {'animations': [
                {'file': self.path.name, 'target': 'card', 'trigger_shape': 'inner'},
                {'file': '02.svg', 'target': 'card', 'trigger_shape': 'other'},
            ]},
            {'slides': {'01_cover': {'groups': {'card': {'effects': [
                {'effect': 'entrance_fade', 'trigger_shape': 'inner'},
            ]}}}}},
        ):
            self.animations.write_text(json.dumps(config), encoding='utf-8')
            page, = self._json('--context')['slides']
            self.assertEqual(page['targets'][0]['animation_refs'], [{'target': 'card', 'trigger_shape': 'inner'}])
            self._json('--snapshot')
            self._json('--verify')
        self.animations.write_bytes(b'{}')
        self.path.write_bytes(EDITED.replace('id="inner"', 'id="new"').encode())
        page, = self._json('--verify', status='violations')['slides']
        self.assertEqual([(v['kind'], v['element_id']) for v in page['violations']],
                         [('broken-animation-ref', 'inner')])


class ScopeDiffTests(ScopeProject):
    def test_definitions_inside_a_target_and_chained_gradients_can_be_shared(self) -> None:
        for before in (
            '<svg><g id="t"><defs><path id="p" d="M0 1"/></defs><use href="#p"/></g><use href="#p"/></svg>',
            '<svg><defs><linearGradient id="p" x1="0"/><linearGradient id="q" href="#p"/></defs>'
            '<rect id="t" fill="url(#q)"/><rect fill="url(#p)"/></svg>',
        ):
            with self.subTest(before=before):
                changed = before.replace('M0', 'M2').replace('x1="0"', 'x1="1"')
                result = verify_scope_diff(before.encode(), changed.encode(), ['t'])
                issue, = result['violations']
                self.assertEqual((issue['kind'], issue['element_id']), ('shared-def-mutated', 'p'))

    def test_new_defs_do_not_displace_anonymous_ancestors_or_stripped_targets(self) -> None:
        for wrapper in ('{}', '<g>{}</g>'):
            original = wrapper.format(f'<text id="_edit_5"{MARK}>A</text>')
            before = f'<svg>{original}</svg>'.encode()
            for mark in ('', MARK):
                with self.subTest(wrapper=wrapper, mark=mark):
                    changed = wrapper.format(f'<text{mark} fill="url(#new)">B</text>')
                    after = f'<svg><defs><linearGradient id="new"/></defs>{changed}</svg>'.encode()
                    result = verify_scope_diff(before, after, ['_edit_5'])
                    self.assertEqual(result['status'], 'ok', result)
                    self.assertEqual(bool(result['integrity_warnings']), bool(mark))

    def test_added_group_does_not_displace_anonymous_ancestor(self) -> None:
        before = b'<svg><g><text id="t">Old</text><path id="keep"/></g></svg>'
        after = b'<svg><g/><g><text id="t">New</text><path id="keep"/></g></svg>'
        result = verify_scope_diff(before, after, ['t'], allow_additions=True)
        self.assertEqual(result['status'], 'ok', result)
        result = verify_scope_diff(before, after.replace(b'id="keep"', b'id="keep" x="5"'),
                                   ['t'], allow_additions=True)
        self.assertEqual(result['violations'][0]['element_id'], 'keep')

    def test_sibling_with_same_text_after_temp_id_cleanup_is_not_reordered(self) -> None:
        before = f'<svg><text id="_edit_1"{MARK}>Old</text><text id="_edit_2">New</text></svg>'
        after = b'<svg><text>New</text><text>New</text></svg>'
        result = verify_scope_diff(before.encode(), after, ['_edit_1'])
        self.assertEqual(result['status'], 'ok', result)

    def test_duplicate_ids_and_reparented_nodes_cannot_authorize_changes(self) -> None:
        for after in (
            EDITED.replace(LEFT, '').replace('<g id="inner">', '<g id="inner">' + LEFT),
            EDITED.replace(RIGHT, RIGHT + '<text id="card">extra</text>'),
            EDITED.replace('Keep', 'Keep<tspan>more</tspan>'),
        ):
            with self.subTest(after=after):
                result = verify_scope_diff(SOURCE.encode(), after.encode(), ['card'], allow_additions=True)
                self.assertNotEqual(result['status'], 'ok')

    def test_authorized_subtree_private_defs_and_cleanup(self) -> None:
        for preset in ('', ' data-pptx-authoring="preset"'):
            before = SOURCE.replace(MARK, preset + MARK).encode()
            changed = (EDITED.replace('id="card"', f'id="card"{preset}')
                       .replace('<rect fill="url(#shared)"/>', '<path id="new" d="M1 1"/>')
                       .replace(PRIVATE, PRIVATE.replace('offset="1"', 'offset="0"'))
                       .replace('</defs>', '<path id="fresh"/></defs>')).encode()
            self.path.write_bytes(before)
            self._json('--snapshot', '--slide', self.path.name)
            self.path.write_bytes(changed)
            receipt = self._json('--verify', '--slide', self.path.name)['slides'][0]
            for result in (receipt, verify_scope_diff(before, changed, ['card'])):
                self.assertEqual(result['before_sha256'], hashlib.sha256(before).hexdigest())
                self.assertEqual(result['after_sha256'], hashlib.sha256(changed).hexdigest())
                self.assertEqual(result['targets_count'], 1)
                self.assertEqual(result['targets_modified'], 1)
                self.assertEqual(result['targets_unchanged'], 0)
                self.assertEqual(result['out_of_scope_count'], 0)
                self.assertEqual(result['violations'], [])
                self.assertEqual(result['integrity_warnings'], [])

    def test_removed_private_def_requires_removing_all_uses(self) -> None:
        before = SOURCE.encode()
        after = EDITED.replace(PRIVATE, '').replace(' fill="url(#private)"', '')
        self.assertEqual(verify_scope_diff(before, after.encode(), ['card'])['status'], 'ok')
        for attr in ('href', 'xlink:href'):
            with self.subTest(attr=attr):
                invalid = after.replace('<svg>', '<svg xmlns:xlink="http://www.w3.org/1999/xlink">')
                invalid = invalid.replace('<g id="button">', f'<g id="button"><use {attr}="#private"/>')
                result = verify_scope_diff(before, invalid.encode(), ['card'])
                self.assertIn('dangling-ref', {v['kind'] for v in result['violations']})

    def test_scope_and_integrity_violations_through_diff_and_cli(self) -> None:
        refs = [{'target': 'inner', 'trigger_shape': 'button'}]
        self.animations.write_text(json.dumps({'slides': {'01_cover': {'effects': refs}}}), encoding='utf-8')
        self.path.write_bytes(SOURCE.encode())
        self._json('--snapshot')
        cases = (
            ('out-of-scope-modified', 'left', EDITED.replace('x="20"', 'x="21"')),
            ('out-of-scope-modified', 'right', EDITED.replace('Keep', 'Changed')),
            ('out-of-scope-deleted', 'right', EDITED.replace(RIGHT, '')),
            ('out-of-scope-reordered', None, EDITED.replace(LEFT + RIGHT, RIGHT + LEFT)),
            ('out-of-scope-added', 'new', EDITED.replace(LEFT, '<path id="new"/>' + LEFT)),
            ('shared-def-mutated', 'shared', EDITED.replace('offset="0"', 'offset=".5"')),
            ('shared-def-mutated', 'shared', EDITED.replace(SHARED, '')),
            ('out-of-scope-def-mutated', 'outside', EDITED.replace('M0 1', 'M1 2')),
            ('dangling-ref', 'private', EDITED.replace(PRIVATE, '')),
            ('broken-animation-ref', 'inner', EDITED.replace('id="inner"', 'id="changed"')),
            ('broken-animation-ref', 'button', EDITED.replace('id="button"', 'id="other"')),
        )
        for kind, eid, after in cases:
            with self.subTest(kind=kind, element_id=eid):
                self.path.write_bytes(after.encode())
                receipt = self._json('--verify', status='violations')['slides'][0]
                direct = verify_scope_diff(SOURCE.encode(), after.encode(), ['card'], animation_refs=refs)
                for result in (direct, receipt):
                    self.assertEqual(result['status'], 'violations')
                    ids = {v['element_id'] for v in result['violations'] if v['kind'] == kind and v['detail']}
                    self.assertTrue(ids & ({eid} if eid else {'left', 'right'}), result)
                if kind == 'out-of-scope-added':
                    code, out, _ = self._cli('--verify')
                    self.assertNotEqual(code, 0)
                    self.assertIn(kind, out)
                    self.assertIn(eid, out)
                    self._json('--verify', '--allow-additions')
                elif kind.startswith('out-of-scope-'):
                    self._json('--verify', '--allow-additions', status='violations')

    def test_remaining_annotation_warns_and_bad_xml_is_an_error(self) -> None:
        self.path.write_bytes(SOURCE.encode())
        self._json('--snapshot')
        page = self._json('--verify')['slides'][0]
        self.assertEqual(page['targets_unchanged'], 1)
        warning, = page['integrity_warnings']
        self.assertEqual((warning['kind'], warning['element_id']), ('remaining-annotation', 'card'))
        for before, after in ((b'<svg>', SOURCE.encode()), (SOURCE.encode(), b'<svg>')):
            self.assertEqual(verify_scope_diff(before, after, ['card'])['status'], 'error')
        self.path.write_bytes(b'<svg>')
        self._json('--verify', status='error')

    def test_no_anonymous_or_temporary_id_escape_even_with_additions(self) -> None:
        for old, new in (
            ('<rect x="1"/>', '<rect x="2"/>'),
            ('<path id="_edit_0" d="M1 1"/>', '<path d="M1 2"/>'),
            ('<style>#_edit_0{fill:red}</style><g id="_edit_0"/>', '<style>#_edit_0{fill:red}</style><g/>'),
            ('<text><tspan id="t">A</tspan>keep</text>', '<text><tspan id="t">B</tspan>lost</text>'),
            (
                '<text id="body"><tspan>Line 1</tspan></text><rect id="t" data-edit-target="true"/>',
                '<text id="body"><tspan>Line 1</tspan><tspan>Injected</tspan></text><rect id="t"/>',
            ),
        ):
            with self.subTest(before=old):
                before, after = (f'<svg>{fragment}</svg>'.encode() for fragment in (old, new))
                targets = ['t'] if 'id="t"' in old else []
                result = verify_scope_diff(before, after, targets, allow_additions=True)
                self.assertEqual(result['status'], 'violations')
                self.assertGreater(result['out_of_scope_count'], 0)

    def test_target_z_order_move_and_empty_group_addition(self) -> None:
        before = (
            b'<svg xmlns="http://www.w3.org/2000/svg">'
            b'<rect id="bg" width="10" height="10"/>'
            b'<text id="title" data-edit-target="true">Old</text>'
            b'<rect id="footer" y="20" width="10" height="5"/>'
            b'<g id="badges"/>'
            b'</svg>'
        )
        brought_front = (
            b'<svg xmlns="http://www.w3.org/2000/svg">'
            b'<rect id="bg" width="10" height="10"/>'
            b'<rect id="footer" y="20" width="10" height="5"/>'
            b'<g id="badges"/>'
            b'<text id="title">New</text>'
            b'</svg>'
        )
        moved = verify_scope_diff(before, brought_front, ['title'])
        self.assertEqual(moved['status'], 'ok', moved)
        self.assertEqual(moved['out_of_scope_count'], 0)

        added_in_empty_group = (
            b'<svg xmlns="http://www.w3.org/2000/svg">'
            b'<rect id="bg" width="10" height="10"/>'
            b'<text id="title">New</text>'
            b'<rect id="footer" y="20" width="10" height="5"/>'
            b'<g id="badges"><circle id="dot" r="4"/></g>'
            b'</svg>'
        )
        self.assertEqual(verify_scope_diff(before, added_in_empty_group, ['title'])['status'], 'violations')
        allowed = verify_scope_diff(before, added_in_empty_group, ['title'], allow_additions=True)
        self.assertEqual(allowed['status'], 'ok', allowed)

    def test_rollback_restores_exact_bytes_and_records_only_requested_slide(self) -> None:
        original = b'\xef\xbb\xbf' + SOURCE.encode()
        other = self.path.with_name('02.svg')
        self.path.write_bytes(original)
        other.write_bytes(original)
        self._json('--snapshot')
        entry = json.loads(self.snapshot.read_bytes())['slides'][self.path.name]
        self.assertEqual(entry['source_sha256'], hashlib.sha256(original).hexdigest())
        self.assertEqual(entry['target_ids'], ['card'])
        self.assertEqual(entry['annotations'][0]['annotation'], '调整标题')
        self.path.write_bytes(EDITED.encode())
        other.write_bytes(EDITED.encode())
        self._json('--rollback', '--slide', self.path.name)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(other.read_bytes(), EDITED.encode())
        log = json.loads(self.snapshot.with_name('annotations.jsonl').read_bytes())
        self.assertEqual((log['action'], log['file']), ('scope_rollback', self.path.name))

    def test_missing_or_damaged_snapshot_never_overwrites_svg(self) -> None:
        self.path.write_bytes(SOURCE.encode())
        for action in ('--verify', '--rollback'):
            result = self._json(action, status='error')
            self.assertIn('snapshot', json.dumps(result).lower())
        self._json('--snapshot')
        state = json.loads(self.snapshot.read_bytes())
        state['slides'][self.path.name]['source_sha256'] = '0' * 64
        self.snapshot.write_text(json.dumps(state), encoding='utf-8')
        self.path.write_bytes(EDITED.encode())
        self._json('--rollback', status='error')
        self.assertEqual(self.path.read_bytes(), EDITED.encode())

    def test_all_snapshot_paths_are_checked_before_the_first_write(self) -> None:
        self.path.write_bytes(SOURCE.encode())
        self._json('--snapshot')
        state = json.loads(self.snapshot.read_bytes())
        state['slides']['../outside.svg'] = state['slides'][self.path.name]
        self.snapshot.write_text(json.dumps(state), encoding='utf-8')
        outside = self.root / 'outside.svg'
        outside.write_bytes(b'<svg/>')
        self.path.write_bytes(EDITED.encode())
        self._json('--rollback', status='error')
        self.assertEqual(outside.read_bytes(), b'<svg/>')
        self.assertEqual(self.path.read_bytes(), EDITED.encode())


class ScopeServerTests(ScopeProject):
    def setUp(self) -> None:
        super().setUp()
        self.path.write_bytes(b'<svg><text id="title">Old</text></svg>')
        self.url = f'/api/slide/{self.path.name}'
        self.client = create_app(str(self.root), idle_timeout=0).test_client()

    def _annotate_and_save(self) -> None:
        digest = self.client.get(self.url).get_json()['source_digest']
        staged = self.client.post(self.url + '/annotate', json={
            'source_digest': digest, 'element_id': 'title', 'annotation': 'revise',
        })
        self.assertEqual(staged.status_code, 200)
        saved = self.client.post('/api/save-all')
        self.assertEqual(saved.get_json(), {
            'status': 'ok', 'files_modified': [self.path.name], 'draft_saved': True,
        })

    def test_save_context_verify_and_rollback_clear_only_restored_page(self) -> None:
        self._annotate_and_save()
        self.assertTrue(self.snapshot.exists())
        saved = self.path.read_bytes()
        query = {'slide': self.path.name}
        context = self.client.get('/api/scope/context', query_string=query).get_json()
        page, = context['slides']
        self.assertEqual(page['source_sha256'], hashlib.sha256(saved).hexdigest())
        self.assertEqual(page['targets'][0]['annotation'], 'revise')
        self.path.write_bytes(b'<svg><text id="title">New</text><path id="extra"/></svg>')
        verified = self.client.post('/api/scope/verify', json=query)
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(verified.get_json()['status'], 'violations')
        allowed = self.client.post('/api/scope/verify', json={**query, 'allow_additions': True})
        self.assertEqual(allowed.get_json()['status'], 'ok')

        other = self.path.with_name('02.svg')
        other.write_bytes(self.path.read_bytes())
        stale = self.client.get(self.url).get_json()['source_digest']
        for url in (self.url, '/api/slide/02.svg'):
            staged = self.client.post(url + '/edit', json={
                'source_digest': stale, 'element_id': 'title', 'text': 'Draft',
            })
            self.assertEqual(staged.status_code, 200)
        self.assertEqual(self.client.post('/api/scope/rollback', json=query).get_json()['status'], 'ok')
        restored = self.client.get(self.url).get_json()
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(restored['source_digest'], page['source_sha256'])
        self.assertNotEqual(restored['source_digest'], stale)
        self.assertIn('>Old</text>', restored['content'])
        self.assertEqual(restored['annotations'][0]['annotation'], 'revise')
        self.assertEqual(restored['undo_depth'], 0)
        self.assertIsNone(restored['staging_version'])
        self.assertIn('>Draft</text>', self.client.get('/api/slide/02.svg').get_json()['content'])
        draft = json.loads(self.snapshot.with_name('draft.json').read_bytes())
        self.assertEqual(list(draft['pages']), ['02.svg'])

    def test_removing_last_annotation_does_not_replace_snapshot(self) -> None:
        self._annotate_and_save()
        baseline = self.snapshot.read_bytes()
        digest = self.client.get(self.url).get_json()['source_digest']
        self.client.delete(self.url + '/annotate/title', json={'source_digest': digest})
        self.assertEqual(self.client.post('/api/save-all').status_code, 200)
        self.assertNotIn(b'data-edit-target', self.path.read_bytes())
        self.assertEqual(self.snapshot.read_bytes(), baseline)

    def test_snapshot_failure_keeps_original_save_contract(self) -> None:
        self.snapshot.mkdir(parents=True)
        self._annotate_and_save()
        self.assertIn(b'data-edit-annotation="revise"', self.path.read_bytes())

    def test_query_rollback_never_expands_to_all_slides(self) -> None:
        other = self.path.with_name('02.svg')
        self.path.write_bytes(SOURCE.encode())
        other.write_bytes(SOURCE.encode())
        self._json('--snapshot')
        self.path.write_bytes(EDITED.encode())
        other.write_bytes(EDITED.encode())
        url = f'/api/scope/rollback?slide={self.path.name}'
        for opts in ({'json': {'slide': '02.svg'}}, {'data': b'{'}, {'json': []}):
            self.assertEqual(self.client.post(url, **opts).status_code, 400)
        self.assertEqual(self.path.read_bytes(), EDITED.encode())
        self.assertEqual(self.client.post(url).status_code, 200)
        self.assertEqual(self.path.read_bytes(), SOURCE.encode())
        self.assertEqual(other.read_bytes(), EDITED.encode())

    def test_routes_reject_unsafe_names_and_non_boolean_allow_additions(self) -> None:
        unsafe = {'slide': '../outside.svg'}
        for response in (
            self.client.get('/api/scope/context', query_string=unsafe),
            self.client.post('/api/scope/verify', json=unsafe),
            self.client.post('/api/scope/rollback', json=unsafe),
            self.client.post('/api/scope/verify', json={'allow_additions': 'false'}),
        ):
            self.assertEqual(response.status_code, 400)
            self.assertIn('error', response.get_json())
