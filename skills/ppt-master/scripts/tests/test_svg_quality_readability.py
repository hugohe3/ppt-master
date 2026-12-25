#!/usr/bin/env python3
"""PPT Master - Reading-size diagnostics

Check blocking and advisory boundaries through the public CLI and its final JSON receipt.

Usage:
    python3 -m unittest tests.test_svg_quality_readability

Examples:
    python3 -m unittest tests.test_svg_quality_readability.ReadabilityTests

Dependencies:
    Standard library and the local SVG checker.
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_quality_checker import SVGQualityChecker, main  # noqa: E402
from svg_to_pptx.native_objects.fallback_hash import stamp_native_fallback_baseline  # noqa: E402
from svg_to_pptx.pptx_package.cli import main as export_main  # noqa: E402


_RATIO = 'readability_small_text_ratio'
_TABLE = 'native_table_small_font'
_FLOOR = 'readability_body_too_small'
_ADVISORY = 'readability_body_small_text'


def _table(size, marker='data-pptx-replace-with'):
    return (
        f'<g id="grid" {marker}="table" data-pptx-bounds="20 120 300 80">'
        '<metadata type="application/json">{"schema":"ppt-master.semantic-table.v2",'
        '"x":20,"y":120,"width":300,"height":80,"column_widths":[150,150],'
        '"style":{"body_text":"#000000"},"rows":[["A","B"]]}'
        '</metadata>'
        f'<g font-size="{size}"><text x="35" y="160">A</text><text x="185" y="160">B</text></g></g>'
    )


class ReadabilityTests(unittest.TestCase):
    def _check(
        self, body, mode=None, *, canvas='1280 720', quick=False, export=False, typography=False,
        anchor=20, blocking=False,
    ):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            page = project / 'svg_output' / '01.svg'
            page.parent.mkdir()
            reading = f'## communication\n- consumption_mode: {mode}\n' if mode else ''
            (project / 'spec_lock.md').write_text(
                f'## canvas\n- viewBox: 0 0 {canvas}\n{reading}## pptx_structure\n- mode: flat\n'
                f'## typography\n- title: 36\n- body: {anchor}\n- font_family: Arial\n## colors\n- accent: #112233\n',
                encoding='utf-8',
            )
            svg = (
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {canvas}" '
                f'lang="en-US" font-family="Arial" data-pptx-page-role="content">{body}</svg>'
            )
            root = ET.fromstring(svg)
            for group in root.findall(".//*[@id='grid']"):
                digest = stamp_native_fallback_baseline(group, document_root=root)
                svg = svg.replace('id="grid"', f'id="grid" data-pptx-fallback-sha256="{digest}"')
            page.write_text(svg, encoding='utf-8')
            flags = ['--quick-generate'] if quick else []
            args = ['svg_quality_checker.py', str(project), '--json', *flags]
            if export:
                args.append('--canonical-authoring')
            log = io.StringIO()
            with patch.object(sys, 'argv', args), redirect_stdout(log), redirect_stderr(log):
                with self.assertRaises(SystemExit) as status:
                    main()
            self.assertEqual(status.exception.code, int(blocking), log.getvalue())
            data = json.loads((project / 'validation/svg_quality_report.json').read_text(encoding='utf-8'))
            self.assertEqual(data['categories']['blocking']['count'], int(blocking), data['diagnostics'])
            findings = {}
            for item in data['diagnostics']:
                rule = item['rule']
                if rule in {_RATIO, _TABLE, _FLOOR, _ADVISORY}:
                    self.assertEqual(item['severity'], 'error' if rule == _FLOOR else 'warning')
                    self.assertEqual(item['repair_kind'], 'layout_decision')
                    reading = item['metrics']['consumption_mode'] in {'text', 'handout'}
                    self.assertEqual('Ignore' in item['fix_hint'], reading and rule in {_RATIO, _TABLE})
                    if rule in {_FLOOR, _ADVISORY}:
                        self.assertIn(f"[{rule}|layout_decision] {item['fix_hint']}", log.getvalue())
                    self.assertEqual(item['page'], page.name)
                    self.assertNotIn(rule, findings)
                    findings[rule] = item
            self.assertEqual(_FLOOR in findings, blocking)
            if blocking:
                self.assertNotIn(_ADVISORY, findings)
            if export:
                self.assertCountEqual([item['rule'] for item in data['diagnostics']], [_TABLE, _RATIO])
                output = project / 'release.pptx'
                with redirect_stdout(log), redirect_stderr(log):
                    code = export_main([str(project), *flags, '-o', str(output)])
                self.assertEqual(code, 0, log.getvalue())
                self.assertTrue(output.is_file())
            return data['typography'] if typography else findings

    def test_size_categories_use_visible_clusters_and_inherit_markers(self):
        body = (
            '<g id="resources" data-pptx-bounds="20 10 400 100">'
            '<text x="30" y="50" font-size="24">AB<tspan font-size="16">C</tspan>D</text></g>'
            + _table('18') +
            '<g id="source" data-pptx-bounds="20 300 400 60" font-size="12">'
            '<text x="30" y="330">A&#x301; BC<tspan opacity="0">Hidden</tspan> DEF</text></g>'
            '<g id="credit" data-pptx-role="footer" data-pptx-bounds="20 600 400 60">'
            '<text x="30" y="630" font-size="10">G HIJ</text></g>'
        )
        stats = self._check(body, quick=True, typography=True)
        self.assertEqual(stats['total_visible_chars'], 16)
        self.assertEqual(stats['p50_pt'], 9.0)
        self.assertEqual(stats['by_category'], {
            'body': {'pct_chars': 25.0, 'p50_pt': 18.0},
            'table': {'pct_chars': 12.5, 'p50_pt': 13.5},
            'footer_source': {'pct_chars': 62.5, 'p50_pt': 9.0},
        })

    def test_strict_character_and_point_boundaries(self):
        for mode, limit, threshold in (
            ('presentation', 25, 12), ('balanced', 40, 11), (None, 40, 11),
            ('handout', 45, 9), ('text', 45, 9),
        ):
            for extra in (0, 1):
                with self.subTest(mode=mode, extra=extra):
                    small = limit // 5 + extra
                    body = (
                        f'<text x="50" y="60" font-size="{threshold}pt">'
                        f'<tspan font-size="{threshold - 0.1}pt">{"s" * small}</tspan>'
                        f'{"L" * (20 - small)}</text>'
                    )
                    found = self._check(body, mode)
                    if not extra:
                        self.assertEqual(found, {})
                        continue
                    self.assertEqual(found[_RATIO]['metrics'], {
                        'consumption_mode': mode or 'balanced', 'small_threshold_pt': threshold,
                        'small_char_ratio_pct': limit + 5, 'limit_pct': limit,
                        'median_pt': threshold if small < 10 else threshold - 0.05,
                        'min_pt': threshold - 0.1,
                    })

    def test_body_floor_median_and_strict_advisory_shares(self):
        for mode, floor, target, small_pt, limit in (
            ('balanced', 12, 13.5, 12.75, 30),
            ('presentation', 15, 18, 16.5, 25),
            ('text', 10.5, 12, 11.25, 35),
            ('handout', 10.5, 12, 11.25, 35),
        ):
            at_limit = 40 * limit // 100
            for size, count, expected in (
                (floor - 0.1, 20, _FLOOR),  # Exactly half below, even though the median is higher.
                (floor - 0.1, 19, _ADVISORY),
                (floor - 0.01, 40, _ADVISORY),  # Export rounds up to the floor.
                (floor, 40, _ADVISORY),
                (target - 0.1, 40, _ADVISORY),  # Median alone triggers the warning.
                (target - 0.01, 40, None if mode == 'presentation' else _ADVISORY),
                (target, 40, None),
                (small_pt - 0.1, at_limit + 1, _ADVISORY),
                (small_pt - 0.1, at_limit, None),
                (small_pt, at_limit + 1, None),
            ):
                with self.subTest(mode=mode, size=size, count=count):
                    body = (
                        f'<text x="50" y="60" font-size="{target}pt">'
                        f'<tspan font-size="{size}pt">{"s" * count}</tspan>{"L" * (40 - count)}</text>'
                    )
                    found = self._check(body, mode, blocking=expected == _FLOOR)
                    self.assertEqual(set(found), {expected} if expected else set())
                    if expected:
                        metrics = found[expected]['metrics']
                        self.assertEqual(metrics['body_total'], 40)
                        self.assertEqual(metrics['consumption_mode'], mode)
                        self.assertEqual(metrics['median_threshold_pt'], floor if expected == _FLOOR else target)
                        self.assertEqual(metrics['small_threshold_pt'], floor if expected == _FLOOR else small_pt)
                        if mode == 'balanced':
                            self.assertIn('18-22 px (13.5-16.5 pt, start 20 px)', found[expected]['fix_hint'])
                        if expected == _FLOOR:
                            self.assertEqual(metrics['body_below_pct'], 50)
                            self.assertGreater(metrics['body_median_pt'], floor)

    def test_locked_small_body_keeps_advisories_but_quick_mode_ignores_lock(self):
        body = f'<text x="50" y="60" font-size="13">{"a" * 40}</text>'
        for mode, cutoff in (('balanced', 16), ('presentation', 20), ('text', 14)):
            with self.subTest(mode=mode):
                found = self._check(body, mode, anchor=cutoff - 1)
                self.assertIn(_ADVISORY, found)
                self._check(body, mode, anchor=cutoff, blocking=True)
        self.assertEqual(set(self._check(body, anchor=14)), {_ADVISORY, _RATIO})
        found = self._check(body, anchor=14, quick=True, blocking=True)
        self.assertEqual(set(found), {_FLOOR, _RATIO})
        self.assertIn('12 pt (16 px on 1280x720)', found[_FLOOR]['fix_hint'])

    def test_body_minimum_counts_visible_clusters_only(self):
        body = (
            '<text x="50" y="60" font-size="14">'
            f'{"A&#x301; " * 39}<tspan opacity="0">invisible</tspan></text>'
        )
        self.assertEqual(set(self._check(body, quick=True)), {_RATIO})
        found = self._check(body.replace('</text>', 'B</text>'), quick=True, blocking=True)
        self.assertEqual(found[_FLOOR]['metrics']['body_total'], 40)
        self.assertEqual(found[_FLOOR]['metrics']['body_median_pt'], 10.5)

    def test_non_body_runs_still_count_toward_slide_density(self):
        copy = (
            '<g id="body" data-pptx-bounds="40 20 500 60">'
            f'<text x="50" y="50" font-size="14">{"b" * 39}</text></g>'
        )
        labels = (
            'id="credit" data-pptx-role="footer"', 'id="note" role="footer"', 'id="pageFooTer01"',
            'id="sales-chartArea"', 'id="chart-plot-area"', 'id="trim" data-pptx-role="decoration"',
        )
        groups = ''.join(
            f'<g {marker} data-pptx-bounds="40 {y - 20} 60 40">'
            f'<g font-size="12"><text x="50" y="{y}">A</text></g></g>'
            for marker, y in zip(labels, range(250, 550, 50), strict=True)
        )
        plot = (
            '<g id="income" data-pptx-bounds="40 550 500 70">'
            '<!-- chart-plot-area: object=income | 50,550,500,620 -->'
            '<text x="50" y="600" font-size="12">B</text></g>'
        )
        found = self._check(copy + _table('12') + groups + plot, quick=True)
        self.assertEqual(set(found), {_RATIO, _TABLE})
        self.assertEqual(found[_RATIO]['metrics']['small_char_ratio_pct'], 100)

    def test_bottom_strip_uses_canvas_height_and_effective_run_size(self):
        for y, size, blocking in ((480.6, 12, False), (480.5, 12, True), (480.6, 13, True)):
            with self.subTest(y=y, size=size):
                body = (
                    f'<text x="30" y="{y}" font-size="20"><tspan font-size="{size}">{"a" * 40}</tspan></text>'
                )
                self._check(body, canvas='960 540', quick=True, blocking=blocking)

    def test_bottom_strip_follows_positioned_lines_and_group_translation(self):
        body = (
            '<g id="copy" data-pptx-bounds="30 550 600 150" transform="translate(0 30)">'
            '<text x="50" y="580" font-size="14">First'
            '<tspan x="50" dy="20">Second</tspan>'
            f'<tspan x="50" dy="20">{"a" * 40}</tspan></text></g>'
        )
        self.assertEqual(set(self._check(body, quick=True)), {_RATIO})
        self._check(body.replace('translate(0 30)', 'translate(0 10)'), quick=True, blocking=True)

    def test_templates_skip_body_checks_and_invalid_anchors_do_not_exempt_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '01.svg'
            path.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US">'
                f'<text x="50" y="60" font-size="14">{"a" * 40}</text></svg>', encoding='utf-8',
            )
            for anchor in ('- caption: 10', '- body: 0', '- body: 10px'):
                with self.subTest(anchor=anchor):
                    path.with_name('spec_lock.md').write_text(f'## typography\n{anchor}\n', encoding='utf-8')
                    result = SVGQualityChecker().check_file(str(path))
                    self.assertIn(_FLOOR, {d['rule'] for d in result['diagnostics']})
            result = SVGQualityChecker(template_mode=True).check_file(str(path))
            self.assertFalse({_FLOOR, _ADVISORY} & {d['rule'] for d in result['diagnostics']})

    def test_table_minimum_and_run_count(self):
        for mode, threshold in (
            ('presentation', 12), ('balanced', 10.5), (None, 10.5), ('text', 9), ('handout', 9),
        ):
            with self.subTest(mode=mode):
                self.assertNotIn(_TABLE, self._check(_table(f'{threshold}pt'), mode))
                found = self._check(_table(f'{threshold - 0.1}pt'), mode)
                self.assertEqual(set(found), {_RATIO, _TABLE})
                self.assertEqual(found[_TABLE]['group_id'], 'grid')
                self.assertEqual(found[_TABLE]['metrics'], {
                    'consumption_mode': mode or 'balanced', 'min_pt': threshold - 0.1,
                    'threshold_pt': threshold, 'small_runs': 2,
                })

    def test_handout_sizes_and_portrait_defaults(self):
        body = (
            '<text x="50" y="60" font-size="9.5pt">Reading copy</text>'
            + _table('9pt', 'data-pptx-native')
        )
        for mode, canvas in (
            ('handout', '1280 720'), ('text', '1280 720'), (None, '1240 1754'), (None, '1080 3600'),
        ):
            with self.subTest(mode=mode, canvas=canvas):
                self.assertEqual(self._check(body, mode, canvas=canvas), {})
        self.assertEqual(set(self._check(body, 'presentation')), {_RATIO, _TABLE})
        self.assertEqual(set(self._check(body, 'text', quick=True)), {_RATIO, _TABLE})

    def test_hidden_runs_definitions_and_weighted_median(self):
        body = (
            '<defs><g id="unused"><text font-size="5">Ignore me</text></g></defs>'
            '<g id="hidden" data-pptx-bounds="0 200 200 80" opacity="0">'
            '<text x="20" y="250" font-size="6">Hidden</text></g>'
            '<text x="20" y="300" fill="none" font-size="6">Invisible</text>'
            '<text x="20" y="320" fill="#00000000" font-size="7">Transparent</text>'
            '<text x="20" y="340" fill="none" stroke="#11223300" font-size="7">Transparent</text>'
            '<g id="copy" data-pptx-bounds="0 0 200 100" font-size="12"><text x="20" y="60">B C'
            '<tspan fill-opacity="0" font-size="5">Hidden</tspan>D'
            '<tspan font-size="16">A</tspan>E</text></g>'
        )
        metrics = self._check(body)[_RATIO]['metrics']
        self.assertEqual(metrics['small_char_ratio_pct'], 80)
        self.assertEqual((metrics['median_pt'], metrics['min_pt']), (9, 9))

    def test_reused_text_uses_instance_size_and_counts_clusters(self):
        body = (
            '<defs><g id="label"><text x="60" y="80">A&#x301;B</text></g></defs>'
            '<g id="copy" data-pptx-bounds="20 20 200 80" font-size="12"><use href="#label"/></g>'
            '<text x="50" y="120" font-size="16">XY</text>'
        )
        metrics = self._check(body)[_RATIO]['metrics']
        self.assertEqual(metrics['small_char_ratio_pct'], 50)
        self.assertEqual((metrics['median_pt'], metrics['min_pt']), (10.5, 9))

    def test_semantic_container_only_counts_painted_small_runs(self):
        body = (
            '<g id="facts" data-pptx-semantic-object="table" data-pptx-bounds="30 25 200 90" font-size="11">'
            '<text x="60" y="65">A<tspan opacity="0" font-size="6">B</tspan>C</text>'
            '<text x="60" y="100" font-size="12">D</text></g>'
            '<text x="80" y="140" font-size="6">Outside</text>'
        )
        warning = self._check(body)[_TABLE]
        self.assertEqual(warning['group_id'], 'facts')
        self.assertEqual(warning['metrics']['small_runs'], 3)
        self.assertEqual(warning['metrics']['min_pt'], 8.2)

    def test_warning_only_final_report_allows_release_export(self):
        found = self._check(_table('10'), quick=True, export=True)
        self.assertEqual(set(found), {_RATIO, _TABLE})

    def test_geo_map_overlay_labels_are_chart_not_body(self):
        from PIL import Image
        from svg_slide import Slide

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            images = project / 'images'
            svg_dir = project / 'svg_output'
            images.mkdir()
            svg_dir.mkdir()
            Image.new('RGB', (1200, 600), '#E6EEF5').save(images / 'world_map.png')
            (images / 'image_sources.json').write_text(
                '{"items":[{"filename":"world_map.png","provider":"geo_map","generated_by":"geo_map.py"}]}',
                encoding='utf-8',
            )
            page = svg_dir / '03_map.svg'
            page.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US">'
                '<g id="world-map" data-pptx-bounds="60 150 760 400">'
                '<image href="../images/world_map.png" x="60" y="150" width="760" height="400"/>'
                f'<text x="200" y="300" font-size="14">{"MapCityLabel" * 5}</text>'
                '</g>'
                '<g id="world-map-legend" data-pptx-bounds="60 560 760 40">'
                f'<text x="80" y="585" font-size="14">{"LegendItem" * 4}</text>'
                '</g>'
                '<g id="prose" data-pptx-bounds="860 150 360 200">'
                f'<text x="860" y="200" font-size="18">{"Readable prose body copy " * 3}</text>'
                '</g></svg>',
                encoding='utf-8',
            )
            result = SVGQualityChecker().check_file(str(page))
            rules = {d['rule'] for d in result['diagnostics']}
            self.assertNotIn(_ADVISORY, rules)
            self.assertNotIn(_FLOOR, rules)
            self.assertIn(_RATIO, rules)

            # Unregistered roles and unrelated legend groups cannot bypass the body floor.
            for name, snippet in (
                ('role_map', '<g id="body" data-pptx-role="map" data-pptx-bounds="60 160 800 80">'
                             '<text x="80" y="200" font-size="14">' + 'Body text ' * 8 + '</text></g>'),
                ('role_chart', '<g id="body" data-pptx-role="chart" data-pptx-bounds="60 160 800 80">'
                               '<text x="80" y="200" font-size="14">' + 'Body text ' * 8 + '</text></g>'),
                ('unrelated_legend',
                 '<g id="world-map" data-pptx-bounds="60 150 600 300">'
                 '<image href="../images/world_map.png" x="60" y="150" width="600" height="300"/></g>'
                 '<g id="legend-of-lake" data-pptx-bounds="700 150 500 80">'
                 '<text x="700" y="200" font-size="14">' + 'Body text ' * 8 + '</text></g>'),
                ('dx_outside',
                 '<g id="world-map" data-pptx-bounds="60 150 600 300">'
                 '<image href="../images/world_map.png" x="60" y="150" width="600" height="300"/></g>'
                 '<g id="copy" data-pptx-bounds="655 150 500 80">'
                 '<text x="655" dx="20" y="200" font-size="14">' + 'Body text ' * 8 + '</text></g>'),
            ):
                with self.subTest(case=name):
                    p = svg_dir / f'{name}.svg'
                    p.write_text(
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
                        f'data-pptx-page-role="content">{snippet}</svg>',
                        encoding='utf-8',
                    )
                    res = SVGQualityChecker().check_file(str(p))
                    self.assertIn(_FLOOR, {d['rule'] for d in res['diagnostics']})

            # Painted map bounds honor fit="contain" letterboxing, nested crop viewports, and rx clips.
            s_contain = Slide(project_path=project, lang='en-US')
            s_contain.group('m').photo(60, 150, 600, 500, 'world_map.png', fit='contain')
            s_contain.group('p').text(80, 180, 500, 'Body text ' * 8, size=14)
            p_contain = svg_dir / 'contain.svg'
            s_contain.save(p_contain, force=True)
            self.assertIn(_FLOOR, {d['rule'] for d in SVGQualityChecker().check_file(str(p_contain))['diagnostics']})

            for mode, kwargs in (('crop', {'crop': (0.25, 0.25, 0.5, 0.5)}), ('rx', {'rx': 8})):
                with self.subTest(mode=mode):
                    s = Slide(project_path=project, lang='en-US')
                    with s.group('m') as g:
                        g.photo(60, 150, 600, 300, 'world_map.png', **kwargs)
                        g.text(100, 260, 400, 'MapLabel ' * 8, size=14)
                    p = svg_dir / f'{mode}.svg'
                    s.save(p, force=True)
                    self.assertNotIn(_FLOOR, {d['rule'] for d in SVGQualityChecker().check_file(str(p))['diagnostics']})
