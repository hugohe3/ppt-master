#!/usr/bin/env python3
"""Unit tests for animation_config scaffold, group listing, and trigger_shape guards."""

import io
import json
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
# Resolve the CLI before the same-named module under svg_to_pptx/.
if not sys.path or sys.path[0] != str(SCRIPTS_DIR):
    sys.path.insert(0, str(SCRIPTS_DIR))

from animation_config import main as animation_main  # noqa: E402
from pptx_animations import read_slide_animation_sequence  # noqa: E402
from pptx_transitions import read_slide_transition_xml  # noqa: E402
from svg_to_pptx.animation_config import (  # noqa: E402
    build_group_listing,
    build_scaffold,
    ordered_animation_effects,
    validate_animation_config,
    validate_animation_config_errors,
)
from svg_to_pptx.pptx_package import cli  # noqa: E402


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

    def _run(self, command: str, *args: str, expected: int = 0) -> str:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = animation_main([command, str(self.root), *args])
        self.assertEqual(code, expected, stderr.getvalue())
        return stderr.getvalue() if expected else stdout.getvalue()

    def test_unknown_effect_reports_one_short_suggestion_at_its_source(self) -> None:
        config = {'slides': {'01': {'groups': {'hero': {'effects': [{'effect': 'fadeIn'}]}}}}}
        (self.root / 'animations.json').write_text(json.dumps(config), encoding='utf-8')
        error = self._run('validate', expected=1)
        self.assertEqual(len(error.splitlines()), 1)
        self.assertLess(len(error), 300)
        self.assertIn('slides["01"].groups["hero"].effects[0]', error)
        self.assertIn("unknown animation effect 'fadeIn'", error)
        self.assertIn("'fade'", error)
        self.assertIn("'entrance_fade'", error)
        self.assertIn('pptx_animations.py --list', error)

    def test_inherited_effect_errors_do_not_hide_independent_issues(self) -> None:
        config = {
            'defaults': {'animation': {'effect': 'fadeIn'}},
            'slides': {'01': {
                'animation': {'repeat_count': 2},
                'groups': {'a': {'repeat_duration': 1}, 'b': {'effect': 'fadeIn'}},
            }},
        }
        errors = validate_animation_config_errors(config)
        unknown = [item for item in errors if 'unknown animation effect' in item]
        self.assertEqual(len(unknown), 2)
        self.assertIn('defaults animation', unknown[0])
        self.assertIn('groups["b"]', unknown[1])
        self.assertTrue(any('groups["a"]' in item and 'mutually exclusive' in item for item in errors))

    def test_reference_checks_do_not_repeat_invalid_effects_or_skip_trigger_targets(self) -> None:
        _write_svg(self.root, '01', (
            '<g id="hero"><circle r="20"/></g>'
            '<g id="bg" data-pptx-layer="master"><rect width="1280" height="720"/></g>'
        ))
        for group in ('hero', 'bg'):
            with self.subTest(group=group):
                entry = {'effect': 'fadeIn', 'trigger_shape': 'missing'}
                config = {'slides': {'01': {'groups': {group: entry}}}}
                errors = validate_animation_config_errors(config) + validate_animation_config(self.root, config)
                self.assertEqual(len(errors), 2, errors)
                self.assertIn('fadeIn', errors[0])
                self.assertIn('references missing group', errors[1])

        entry = {'effects': [{'effect_options': {}}]}
        config = {'slides': {'01': {'groups': {'hero': entry}}}}
        errors = validate_animation_config_errors(config) + validate_animation_config(self.root, config)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn('.effects[0].effect is required', errors[0])

    def test_animation_name_checks_keep_type_and_option_errors(self) -> None:
        for animation, message in (
            ({'effect': None}, 'effect must be a string'),
            ({'effect_options': {}}, 'requires an explicit effect'),
            ({'effect': 'fly_left', 'effect_options': {'direction': 'right'}}, 'conflicts'),
            ({'effect': 'entrance_fdae'}, 'entrance_fade'),
            ({'effect': 'zzzzzzzz'}, 'pptx_animations.py --list'),
        ):
            with self.subTest(animation=animation):
                errors = validate_animation_config_errors({'slides': {'01': {'animation': animation}}})
                self.assertEqual(len(errors), 1)
                self.assertIn(message, errors[0])

    def test_unlisted_group_inherits_nearest_order_after_a_decrease(self) -> None:
        groups = {'a': {'order': 3}, 'b': {'order': 1}, 'd': {'order': 2}}
        rows = ordered_animation_effects(['a', 'b', 'c', 'd'], '01', groups, 'entrance_fade')
        self.assertEqual([row.group_id for row in rows], ['b', 'c', 'd', 'a'])

    def test_unlisted_group_inherits_last_explicit_effect_order(self) -> None:
        groups = {
            'a': {'effects': [
                {'effect': 'exit_fade', 'order': 3},
                {'effect': 'entrance_fade', 'order': 1},
            ]},
            'c': {'order': 2},
        }
        rows = ordered_animation_effects(['a', 'b', 'c'], '01', groups, 'entrance_fade')
        self.assertEqual(
            [(row.group_id, row.index) for row in rows],
            [('a', 1), ('b', None), ('c', None), ('a', 0)],
        )

    def _staged_slides(self) -> None:
        _write_svg(
            self.root, '01',
            '<a href="#slide-2"><g id="incoming" data-pptx-morph-staging="true" '
            'data-pptx-bounds="1300 40 40 20"><rect x="1300" y="40" width="40" height="20"/></g></a>'
            '<g id="old"><rect x="80" y="40" width="40" height="20"/></g>',
        )
        _write_svg(
            self.root, '02',
            '<g id="new"><rect x="80" y="40" width="40" height="20"/></g>'
            '<g id="outgoing" data-pptx-morph-staging="true" data-pptx-bounds="-80 40 40 20">'
            '<rect x="-80" y="40" width="40" height="20"/></g>',
        )

    def _pairs(self, rules, *args, expected=0):
        raw = rules if isinstance(rules, str) else json.dumps(rules)
        with patch('sys.stdin', io.StringIO(raw)):
            return self._run('morph-pairs', '--input', '-', *args, expected=expected)

    def test_morph_pairs_expand_overlapping_ranges_in_numeric_export_order(self) -> None:
        modules = [f'mod-{i}' for i in range(8)] + ['focus-ring', 'curtain']
        arcs = ['arc-a', 'arc-b', 'arc-c']
        for number in range(10, 0, -1):
            groups = modules + (arcs if number in (4, 5) else []) + ['unselected']
            _write_svg(self.root, f'p{number}', ''.join(
                f'<g id="{name}"><rect width="30" height="20"/><text x="1" y="18">{name}</text></g>'
                for name in groups
            ))
        rules = [{'range': ['p4', 5], 'ids': arcs}, {'range': [1, 'p10'], 'ids': modules}]
        preview = json.loads(self._pairs(rules, '--json'))
        path = self.root / 'animations.json'
        self.assertFalse(path.exists())
        slides = preview['slides']
        self.assertEqual(list(slides), [f'p{i}' for i in range(2, 11)])
        self.assertEqual(sum(len(slide['morph']['pairs']) for slide in slides.values()), 93)
        for number, slide in enumerate(slides.values(), 2):
            self.assertEqual(slide['transition'], {'effect': 'morph', 'effect_options': {'morph_by': 'object'}})
            self.assertEqual(slide['morph']['from'], f'p{number - 1}')
            expected = modules + (arcs if number == 5 else [])
            self.assertEqual(slide['morph']['pairs'], {name: {'from': name, 'to': name} for name in expected})
        file = self.root / 'rules.json'
        file.write_text(json.dumps(rules), encoding='utf-8')
        self.assertIn('p9 -> p10', self._run('morph-pairs', '--input', str(file), '--apply'))
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {'version': 1, **preview})
        self._run('validate')

    def test_morph_pairs_require_both_offstage_endpoints(self) -> None:
        self._staged_slides()
        ids = [{'from': 'incoming', 'to': 'new'}]
        rules = [{'range': [1, 2], 'ids': ids}]
        self.assertIn('02/outgoing', self._pairs(rules, '--apply', expected=1))
        self.assertFalse((self.root / 'animations.json').exists())
        ids.append({'key': 'leave', 'from': 'old', 'to': 'outgoing'})
        preview = json.loads(self._pairs(rules, '--apply', '--json'))
        self.assertEqual(preview['slides']['02']['morph']['pairs'], {
            'incoming': {'from': 'incoming', 'to': 'new'},
            'leave': {'from': 'old', 'to': 'outgoing'},
        })
        self._run('validate')

    def test_morph_pairs_merge_aliases_keep_effects_and_preserve_unrelated_slides(self) -> None:
        for i in range(1, 5):
            _write_svg(self.root, f'p{i}', ''.join(
                f'<g id="{name}"><circle cx="90" cy="90" r="20"/></g>'
                for name in ('fixed', 'index', f'item-{i}', 'caption')
            ))
        path = self.root / 'animations.json'
        groups = {
            'item-2': {'effect': 'emphasis_grow_shrink'},
            'caption': {'effects': [
                {'effect': 'entrance_fade', 'trigger': 'on-click', 'trigger_shape': 'item-2'},
                {'effect': 'exit_fade', 'trigger': 'after-previous'},
            ]},
        }
        config = {
            'defaults': {'transition': {'duration': 0.45, 'auto_advance': 6}},
            'slides': {
                'p1': {'groups': {'item-1': {'effect': 'fade'}}},
                'p2': {'groups': groups, 'transition': {'effect': 'morph', 'duration': 1.2, 'sound': None},
                       'morph': {'from': 'p1', 'pairs': {'fixed': {'from': 'fixed', 'to': 'fixed'}}}},
                'p3': {'transition': {'effect': 'push', 'effect_options': {'direction': 'left'}, 'auto_advance': 2}},
                'p4': {'animation': {'effect': 'mixed', 'trigger': 'on-click'}},
            },
        }
        raw = json.dumps(config)
        path.write_text(raw, encoding='utf-8')
        rules = [{'range': [1, 3], 'ids': [
            {'id': 'index', 'key': 'pointer'},
            {'key': 'hero', 'endpoints': {'3': 'item-3', 'p1': 'item-1', 'p2': 'item-2'}},
        ]}]
        self.assertIn('Preview only', self._pairs(rules))
        self.assertEqual(path.read_text(encoding='utf-8'), raw)
        self._pairs(rules, '--apply')
        self._run('validate')
        merged = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(merged['defaults'], config['defaults'])
        for name in ('p1', 'p4'):
            self.assertEqual(merged['slides'][name], config['slides'][name])
        slide = merged['slides']['p2']
        self.assertEqual(slide['groups'], groups)
        self.assertEqual(slide['transition']['duration'], 1.2)
        self.assertIsNone(slide['transition']['sound'])
        self.assertEqual(slide['morph']['pairs']['fixed'], {'from': 'fixed', 'to': 'fixed'})
        self.assertEqual(slide['morph']['pairs']['pointer'], {'from': 'index', 'to': 'index'})
        third = merged['slides']['p3']
        self.assertEqual(third['morph']['pairs']['hero'], {'from': 'item-2', 'to': 'item-3'})
        self.assertEqual(third['transition'], {
            'effect': 'morph', 'effect_options': {'morph_by': 'object'}, 'auto_advance': 2,
        })
        repeated = json.loads(self._pairs(rules, '--apply', '--json', '--duration', '0.85'))
        self.assertEqual([s['transition']['duration'] for s in repeated['slides'].values()], [0.85, 0.85])
        self._run('validate')

    def test_morph_pairs_refuse_invalid_rules_before_writing(self) -> None:
        for n in (1, 2, 3):
            _write_svg(self.root, f'p{n}', '<g id="a"><circle r="20"/></g><g id="b"><circle r="10"/></g>')
        for span, ids, diagnostic in (
            ([0, 2], ['a'], 'Unknown slide'),
            ([True, 2], ['a'], 'Unknown slide'),
            ([1, 4], ['a'], 'Unknown slide'),
            ([1, 'missing'], ['a'], 'missing'),
            ([2, 1], ['a'], 'export order'),
            ([1, 1], ['a'], 'export order'),
            ([1, 2], [], 'non-empty'),
            ([1, 2], ['a', 'a'], 'duplicate Morph key'),
            ([1, 2], ['a', {'id': 'b', 'key': 'a'}], 'duplicate Morph key'),
            ([1, 2], [{'id': 'a', 'key': '!!a'}], '!!'),
            ([1, 2], [{'id': 'a', 'bad': 'b'}], 'ids'),
            ([1, 2], ['a', {'id': 'a', 'key': 'b'}], 'assigned to both'),
            ([1, 2], ['a', {'from': 'b', 'to': 'a'}], 'assigned to both'),
            ([1, 3], [{'from': 'a', 'to': 'b'}], 'adjacent'),
            ([1, 3], [{'endpoints': {'p1': 'a', 'p3': 'b'}}], 'exactly'),
            ([1, 2], [{'endpoints': {'1': 'a', 'p1': 'b', 'p2': 'a'}}], 'Duplicate endpoint'),
        ):
            with self.subTest(span=span, ids=ids):
                self.assertIn(diagnostic, self._pairs([{'range': span, 'ids': ids}], '--apply', expected=1))
        chain = [{'range': [1, 2], 'ids': ['a']}, {'range': [2, 3], 'ids': [{'id': 'b', 'key': 'a'}]}]
        self.assertIn('maps to both', self._pairs(chain, '--apply', expected=1))
        for raw in ('[]', '{}', '[{"range":[1,2],"ids":["a"],"ids":["b"]}]', 'invalid'):
            self.assertIn('Error:', self._pairs(raw, '--apply', expected=1))
        for value in ('nan', '0', '-1', 'inf', '1e99'):
            self.assertIn('--duration', self._pairs(chain[:1], '--apply', '--duration', value, expected=1))
        self.assertFalse((self.root / 'animations.json').exists())

    def test_morph_pairs_reject_bad_targets_on_either_side(self) -> None:
        valid = '<g id="a"><circle r="20"/></g>'
        rules = [{'range': [1, 2], 'ids': ['a']}]
        self.assertIn('svg_output', self._pairs(rules, expected=1))
        for bad, diagnostic in (
            ('<g id="b"/>', 'missing'),
            ('<g><g id="a"/></g>', 'missing'),
            ('<rect id="a" width="10" height="10"/>', 'root primitive'),
            (valid + valid, 'duplicate top-level'),
            ('<g id="a" display="none"/>', 'hidden'),
            ('<g id="a" data-pptx-layer="layout"/>', 'structural'),
            ('<g id="a" data-pptx-placeholder="title"/>', 'placeholder'),
            ('<g id="a" data-pptx-replace-with="chart"/>', 'chart'),
            ('<a href="#slide-1"><g id="a" data-pptx-replace-with="table"/></a>', 'table'),
            ('<g id="a" data-pptx-native="table"/>', 'table'),
        ):
            for index in (1, 2):
                with self.subTest(bad=bad, index=index):
                    _write_svg(self.root, 'p1', bad if index == 1 else valid)
                    _write_svg(self.root, 'p2', bad if index == 2 else valid)
                    self.assertIn(diagnostic, self._pairs(rules, '--apply', expected=1))
                    self.assertFalse((self.root / 'animations.json').exists())

    def test_morph_pairs_fail_closed_on_existing_conflicts(self) -> None:
        for n in (1, 2, 3):
            _write_svg(self.root, f'p{n}', '<g id="a"><circle r="20"/></g><g id="b"><circle r="10"/></g>')
        path = self.root / 'animations.json'
        rules = [{'range': [1, 3], 'ids': ['a']}]
        morph = {'effect': 'morph'}
        for slides, diagnostic in (
            ({'p3': {'transition': morph, 'morph': {
                'from': 'p2', 'pairs': {'a': {'from': 'b', 'to': 'b'}},
            }}}, 'Conflicting Morph key'),
            ({'p3': {'transition': morph, 'morph': {
                'from': 'p1', 'pairs': {'a': {'from': 'a', 'to': 'a'}},
            }}}, 'morph.from'),
            ({'p3': {'transition': {**morph, 'effect_options': {'morph_by': 'word'}}}}, 'non-object'),
            ({'p3': {'animation': {'effect': 'auto'}}}, 'entrance'),
            ({'p3': {'groups': {'a': {'effects': [{'effect': 'fade'}]}}}}, 'entrance'),
            ({'p1': {'groups': {'a': {'effect': 'exit_fade'}}}}, 'exit'),
            ({'p1': {'animation': {'effect': 'fade', 'after_effect': {'type': 'hide'}}}}, 'hide'),
            ({'p2': {'groups': {'a': {'effect': 'emphasis_grow_shrink', 'after_effect': 'hide'}}}}, 'hide'),
            ({'p1': {'groups': {'b': {'effect': 'fade', 'trigger_shape': 'missing'}}}}, 'missing'),
            ({'p3': {'transition': []}}, 'must be an object'),
        ):
            with self.subTest(slides=slides):
                raw = json.dumps({'slides': slides})
                path.write_text(raw, encoding='utf-8')
                self.assertIn(diagnostic, self._pairs(rules, '--apply', expected=1))
                self.assertEqual(path.read_text(encoding='utf-8'), raw)

    def test_morph_pairs_respect_inheritance_and_explicit_overrides(self) -> None:
        for n in (1, 2):
            _write_svg(self.root, f'p{n}', (
                '<g id="a"><circle r="30"/></g><g id="footer"><circle r="10"/></g><g><circle r="20"/></g>'
            ))
        config = {
            'defaults': {'animation': {'effect': 'fade', 'after_effect': 'hide'}},
            'slides': {'p2': {'groups': {'a': {'effect': 'none'}}}},
        }
        path = self.root / 'animations.json'
        rules = [{'range': [1, 2], 'ids': ['a', 'footer']}]
        path.write_text(json.dumps(config), encoding='utf-8')
        self.assertIn('hide', self._pairs(rules, expected=1))
        config['slides']['p1'] = {'groups': {'a': {'after_effect': 'none'}}}
        path.write_text(json.dumps(config), encoding='utf-8')
        self._pairs(rules, '--apply')
        self._run('validate')

    def test_morph_pairs_check_inherited_duration_and_disjoint_range_boundaries(self) -> None:
        for n in (1, 2, 3, 4):
            _write_svg(self.root, f'p{n}', '<g id="a"><circle r="20"/></g>')
        rules = [{'range': [1, 2], 'ids': ['a']}, {'range': [3, 4], 'ids': ['a']}]
        path = self.root / 'animations.json'
        for config, message in (
            ({'defaults': {'transition': {'effect': 'morph'}}}, 'undeclared'),
            ({'slides': {'p3': {'transition': {'effect': 'morph'}}}}, 'undeclared'),
            ({'defaults': {'transition': {'effect': 'morph', 'effect_options': {'morph_by': 'word'}}}}, 'non-object'),
            ({'defaults': {'transition': {'effect': 'none', 'duration': 0}}}, '--duration'),
        ):
            with self.subTest(config=config):
                raw = json.dumps(config)
                path.write_text(raw, encoding='utf-8')
                self.assertIn(message, self._pairs(rules, '--apply', expected=1))
                self.assertEqual(path.read_text(encoding='utf-8'), raw)
        self._pairs(rules, '--duration', '0.8', '--apply')
        self._run('validate')

    def test_staging_requires_explicit_pair_on_both_sides_of_morph(self) -> None:
        self._staged_slides()
        destination = {'transition': {'effect': 'morph'}}
        config = {'slides': {'02': destination}}
        messages = validate_animation_config(self.root, config)
        self.assertEqual(len(messages), 2, messages)
        self.assertIn('01/incoming', messages[0])
        self.assertIn('02/outgoing', messages[1])
        self.assertTrue(all('morph.pairs' in message for message in messages))

        pairs = {'in': {'from': 'incoming', 'to': 'new'}}
        destination['morph'] = {'from': '01', 'pairs': pairs}
        self.assertEqual(validate_animation_config(self.root, config), [messages[1]])
        pairs['out'] = {'from': 'old', 'to': 'outgoing'}
        self.assertEqual(validate_animation_config(self.root, config), [])

    def test_staging_on_middle_slide_is_checked_per_active_transition(self) -> None:
        self._staged_slides()
        _write_svg(self.root, '03', '<g id="other"><rect width="40" height="20"/></g>')
        config = {
            'defaults': {'transition': {'effect': 'morph'}},
            'slides': {'02': {
                'transition': {'effect': 'morph'},
                'morph': {'from': '01', 'pairs': {
                    'in': {'from': 'incoming', 'to': 'new'},
                    'out': {'from': 'old', 'to': 'outgoing'},
                }},
            }},
        }
        messages = validate_animation_config(self.root, config)
        self.assertEqual(len(messages), 1, messages)
        self.assertIn('02/outgoing', messages[0])
        self.assertIn('03', messages[0])
        config['slides']['03'] = {'transition': {'effect': 'fade'}}
        self.assertEqual(validate_animation_config(self.root, config), [])

    def test_staging_checks_effective_cli_transition_with_and_without_sidecar(self) -> None:
        self._staged_slides()
        args = [str(self.root), '-s', 'svg_output', '-o', str(self.root / 'motion.pptx')]
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            code = cli.main([*args, '-t', 'morph'])
        self.assertEqual(code, 1, log.getvalue())
        self.assertIn('morph.pairs', log.getvalue())

        config = {'slides': {'02': {'transition': {'effect': 'morph'}}}}
        (self.root / 'animations.json').write_text(json.dumps(config), encoding='utf-8')
        for flags in (['-t', 'none'], ['--no-animations']):
            with self.subTest(flags=flags), redirect_stdout(log), redirect_stderr(log):
                self.assertEqual(cli.main([*args, *flags]), 0, log.getvalue())

    def test_auto_plan_validates_and_uses_only_visible_content_in_svg_order(self) -> None:
        _write_svg(
            self.root, '01',
            '<g id="mast" data-pptx-layer="master"><rect width="90" height="20"/></g>'
            '<g id="z"><g id="nested"><rect width="90" height="40"/></g></g>'
            '<g id="framing" data-pptx-role="decoration"><circle r="20"/></g>'
            '<g id="hidden" display="none"><circle r="10"/></g>'
            '<a href="https://example.com"><g id="link"><circle r="40"/></g></a>'
            '<g id="footer"><path d="M10 20H50"/></g>'
            '<g id="a"><rect width="90" height="40"/></g>',
        )
        _write_svg(self.root, '02', '<rect id="primitive" width="50" height="50"/>')
        _write_svg(self.root, '03', '<g id="solo"><circle r="20"/></g>')
        self._run('scaffold', '--auto-plan')
        self.assertIn('validated successfully', self._run('validate'))
        config = json.loads((self.root / 'animations.json').read_text(encoding='utf-8'))
        self.assertEqual(config['defaults']['transition']['effect'], 'fade')
        self.assertEqual(config['defaults']['animation']['effect'], 'none')
        slides = config['slides']
        groups = slides['01']['groups']
        self.assertEqual(list(groups), ['z', 'link', 'a'])
        self.assertEqual([row['order'] for row in groups.values()], [1, 2, 3])
        self.assertEqual([row['delay'] for row in groups.values()], [0, 0.25, 0.5])
        for row in groups.values():
            self.assertEqual(row['effect'], 'entrance_fade')
            self.assertEqual(row['trigger'], 'with-previous')
        self.assertEqual(slides['02']['groups'], {})
        self.assertEqual(slides['03']['groups']['solo']['delay'], 0)

    def test_auto_plan_exports_staggered_native_entrances(self) -> None:
        _write_svg(self.root, '01', ''.join(
            f'<g id="{name}"><rect x="{x}" y="50" width="40" height="40" fill="#102030"/></g>'
            for name, x in [('first', 20), ('logo', 80), ('second', 140), ('third', 200)]
        ))
        self._run('scaffold', '--auto-plan')
        output = self.root / 'planned.pptx'
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            code = cli.main([str(self.root), '-s', 'svg_output', '-o', str(output)])
        self.assertEqual(code, 0, log.getvalue())
        with zipfile.ZipFile(output) as deck:
            slide = deck.read('ppt/slides/slide1.xml')
        transition = read_slide_transition_xml(slide)
        self.assertEqual((transition.effect, transition.duration_ms), ('fade', 400))
        rows = read_slide_animation_sequence(slide, require_supported_effects=True).rows
        self.assertEqual([row.offset_ms for row in rows], [0, 250, 500])
        self.assertEqual([row.duration_ms for row in rows], [500, 500, 500])

    def test_auto_plan_preserves_neutral_scaffold_and_overwrite_guard(self) -> None:
        _write_svg(self.root, '01', '<g id="solo"><circle r="20"/></g>')
        self._run('scaffold')
        path = self.root / 'animations.json'
        original = path.read_bytes()
        self.assertEqual(json.loads(original)['slides']['01']['groups'], {'solo': {}})
        self.assertIn('--force', self._run('scaffold', '--auto-plan', expected=1))
        self._run('scaffold', '--auto-plan', '-o', 'candidate.json')
        self._run('validate', '-c', 'candidate.json')
        self.assertEqual(path.read_bytes(), original)
        self._run('scaffold', '--auto-plan', '--force')
        self.assertEqual(path.read_bytes(), (self.root / 'candidate.json').read_bytes())

    def test_auto_plan_rejects_absent_slides_and_ambiguous_targets_before_write(self) -> None:
        self.assertIn('svg_output', self._run('scaffold', '--auto-plan', expected=1))
        _write_svg(self.root, '01', '<g id="same"/><g id="same" display="none"/>')
        self.assertIn('duplicate', self._run('scaffold', '--auto-plan', expected=1))
        self.assertFalse((self.root / 'animations.json').exists())

    def test_list_groups_hints_count_visible_content_only(self) -> None:
        for count in (0, 1, 2, 12, 13):
            body = '<g id="footer"/><g id="hidden" visibility="hidden"><circle r="10"/></g>'
            body += ''.join(f'<g id="item-{i}"><circle r="20"/></g>' for i in range(count))
            _write_svg(self.root, f'{count:02d}', body)
        lines = self._run('list-groups').splitlines()
        self.assertEqual(len(lines), 5)
        self.assertIn('[hint: no-groups]', lines[0])
        self.assertIn('[hint: single-group]', lines[1])
        self.assertNotIn('[hint:', lines[2])
        self.assertNotIn('[hint:', lines[3])
        self.assertIn('[hint: fragmented(13)]', lines[4])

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

    def test_discover_morph_candidates_finds_shared_subjects_and_rejects_noise(self) -> None:
        from svg_to_pptx.animation_config import discover_morph_candidates

        _write_svg(
            self.root,
            '01_overview',
            '<g id="logo" data-pptx-role="logo" data-pptx-bounds="40 20 80 40">'
            '<image href="../images/brand.png" x="40" y="20" width="80" height="40"/></g>\n'
            '<g id="static-bg" data-pptx-bounds="0 0 1280 720">'
            '<image href="../images/backdrop.jpg" x="0" y="0" width="1280" height="720"/></g>\n'
            '<g id="hero-wide" data-pptx-bounds="0 0 1280 720">'
            '<image href="../images/pavilion.jpg" x="0" y="0" width="1280" height="720"/></g>\n'
            '<g id="stage-dot" data-pptx-bounds="100 640 24 24"><circle cx="112" cy="652" r="12" fill="#2563EB"/></g>\n'
            '<g id="card" data-pptx-bounds="80 200 300 120"><rect x="80" y="200" width="300" height="120"/></g>\n'
            '<g id="sales-chart" data-pptx-replace-with="chart" data-pptx-bounds="80 350 400 200">'
            '<image href="../images/chart.png" x="80" y="350" width="400" height="200"/></g>',
        )
        _write_svg(
            self.root,
            '02_detail',
            '<g id="logo" data-pptx-role="logo" data-pptx-bounds="1160 20 80 40">'
            '<image href="../images/brand.png" x="1160" y="20" width="80" height="40"/></g>\n'
            '<g id="static-bg" data-pptx-bounds="0 0 1280 720">'
            '<image href="../images/backdrop.jpg" x="0" y="0" width="1280" height="720"/></g>\n'
            '<g id="pavilion-inset" data-pptx-bounds="760 140 440 300">'
            '<image href="../images/pavilion.jpg" x="760" y="140" width="440" height="300"/></g>\n'
            '<g id="stage-dot" data-pptx-bounds="420 640 24 24"><circle cx="432" cy="652" r="12" fill="#2563EB"/></g>\n'
            '<g id="card" data-pptx-bounds="500 200 300 120"><rect x="500" y="200" width="300" height="120"/></g>\n'
            '<g id="sales-chart" data-pptx-replace-with="chart" data-pptx-bounds="600 350 400 200">'
            '<image href="../images/chart.png" x="600" y="350" width="400" height="200"/></g>',
        )
        candidates = discover_morph_candidates(self.root)
        pairs = {(c.source_group_id, c.destination_group_id, c.reason) for c in candidates}
        self.assertEqual(
            pairs,
            {
                ('hero-wide', 'pavilion-inset', 'shared-image'),
                ('stage-dot', 'stage-dot', 'shared-shape-id'),
            },
        )
        # Both list-groups and scaffold --auto-plan surface [morph-candidates] without altering scaffold JSON.
        list_out = self._run('list-groups')
        self.assertIn('[morph-candidates]', list_out)
        self.assertIn('hero-wide -> pavilion-inset', list_out)
        self.assertIn('stage-dot -> stage-dot', list_out)
        scaffold_out = self._run('scaffold', '--auto-plan')
        self.assertIn('[morph-candidates]', scaffold_out)
        cfg = json.loads((self.root / 'animations.json').read_text(encoding='utf-8'))
        self.assertNotIn('morph', cfg['slides']['02_detail'])


if __name__ == '__main__':
    unittest.main()
