#!/usr/bin/env python3
"""PPT Master - Reading-size diagnostics

Check warning boundaries through the public CLI and its final JSON receipt.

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

from svg_quality_checker import main  # noqa: E402
from svg_to_pptx.native_objects.fallback_hash import stamp_native_fallback_baseline  # noqa: E402
from svg_to_pptx.pptx_package.cli import main as export_main  # noqa: E402


_RATIO = 'readability_small_text_ratio'
_TABLE = 'native_table_small_font'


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
    def _check(self, body, mode=None, *, canvas='1280 720', quick=False, export=False, typography=False):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            page = project / 'svg_output' / '01.svg'
            page.parent.mkdir()
            reading = f'## communication\n- consumption_mode: {mode}\n' if mode else ''
            (project / 'spec_lock.md').write_text(
                f'## canvas\n- viewBox: 0 0 {canvas}\n{reading}## pptx_structure\n- mode: flat\n'
                '## typography\n- title: 36\n- body: 20\n- font_family: Arial\n## colors\n- accent: #112233\n',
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
            self.assertEqual(status.exception.code, 0, log.getvalue())
            data = json.loads((project / 'validation/svg_quality_report.json').read_text(encoding='utf-8'))
            self.assertEqual(data['categories']['blocking']['count'], 0)
            findings = {}
            for item in data['diagnostics']:
                if item['rule'] in {_RATIO, _TABLE}:
                    self.assertEqual(item['severity'], 'warning')
                    self.assertEqual(item['repair_kind'], 'layout_decision')
                    self.assertIn('Ignore', item['fix_hint'])
                    self.assertEqual(item['page'], page.name)
                    self.assertNotIn(item['rule'], findings)
                    findings[item['rule']] = item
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
            ('presentation', 25, 10), ('balanced', 45, 10), (None, 45, 10),
            ('handout', 45, 8), ('text', 45, 8),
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

    def test_table_minimum_and_run_count(self):
        for mode, threshold in (
            ('presentation', 10), ('balanced', 9), (None, 9), ('text', 7.5), ('handout', 7.5),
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
            + _table('8.5pt', 'data-pptx-native')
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
        self.assertEqual(warning['metrics']['small_runs'], 2)
        self.assertEqual(warning['metrics']['min_pt'], 8.2)

    def test_warning_only_final_report_allows_release_export(self):
        found = self._check(_table('10'), quick=True, export=True)
        self.assertEqual(set(found), {_RATIO, _TABLE})
