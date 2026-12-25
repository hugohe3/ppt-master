#!/usr/bin/env python3
"""PPT Master - Independent panel spacing regressions

Exercise the public SVG checker with painted panels and native frames.

Usage:
    python3 -m unittest tests.test_panel_spacing

Examples:
    python3 -m unittest tests.test_panel_spacing.PanelSpacingTests

Dependencies:
    Standard library and the local SVG checker.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from svg_quality_checker import SVGQualityChecker  # noqa: E402


def _rect(x: float, y: float, width: float = 200, height: float = 100, attrs: str = '') -> str:
    return f'<rect x="{x}" y="{y}" width="{width}" height="{height}" {attrs}/>'


class PanelSpacingTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.page = Path(temporary.name) / 'svg_output' / '03.svg'
        self.page.parent.mkdir()

    def _check(
        self, body: str, *, canvas: str = '1280 720', wrap: bool = True, valid: bool = True,
    ) -> list[dict]:
        if wrap:
            body = f'<g id="cards" data-pptx-bounds="0 0 {canvas}">{body}</g>'
        self.page.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {canvas}" '
            'lang="en-US" font-family="Arial" data-pptx-page-role="content">'
            f'{body}</svg>', encoding='utf-8',
        )
        result = SVGQualityChecker().check_file(str(self.page))
        if valid:
            self.assertEqual(result['errors'], [])
            self.assertTrue(result['passed'])
        else:
            self.assertFalse(any('Failed to read file' in e for e in result['errors']))
        return [d for d in result['diagnostics'] if d['rule'] == 'crowded_sibling_panels']

    def test_table_frame_to_banner_is_advisory_even_without_visible_table_rects(self) -> None:
        table = (
            '<g id="grid" data-pptx-replace-with="table" data-pptx-bounds="0 100 500 80">'
            '<metadata type="application/json">{"schema":"ppt-master.semantic-table.v2",'
            '"x":0,"y":100,"width":500,"height":80,"header_rows":0,'
            '"style":{"body_text":"#1A1917"},"rows":[["A","B"]]}</metadata>'
            '<text x="10" y="140" fill="#1A1917">A</text>'
            '<text x="310" y="140" fill="#1A1917">B</text></g>'
        )
        note = '<g id="note" data-pptx-bounds="0 186 500 80">' + _rect(0, 186, 500, 80) + '</g>'
        for placement in ('root', 'nested', 'nested-stale-bounds'):
            with self.subTest(placement=placement):
                body = table + note
                if placement != 'root':
                    nested_bounds = ' data-pptx-bounds="0 0 100 50"' if placement == 'nested-stale-bounds' else ''
                    body = body.replace(' data-pptx-bounds="0 100 500 80"', nested_bounds)
                    body = body.replace(' data-pptx-bounds="0 186 500 80"', '')
                finding, = self._check(body, wrap=placement != 'root')
                self.assertEqual(finding['severity'], 'warning')
                self.assertEqual(finding['repair_kind'], 'layout_decision')
                self.assertEqual(finding['group_id'], 'grid')
                self.assertEqual(finding['metrics'], {'gap_px': 6, 'axis': 'y', 'panels': ['grid', 'note']})
                self.assertIn('6.0px (grid -> note)', finding['message'])
                self.assertIn('16-20px', finding['fix_hint'])

    def test_one_warning_reports_tightest_in_geometric_order(self) -> None:
        body = (
            _rect(518, 100, attrs='id="east"') + _rect(100, 100, attrs='id="west"')
            + _rect(310, 100, attrs='id="center" fill="none" stroke="#000000"')
        )
        finding, = self._check(body)
        self.assertEqual(finding['metrics'], {'gap_px': 8, 'axis': 'x', 'panels': ['center', 'east']})
        self.assertEqual(finding['group_id'], 'cards')
        self.assertEqual(finding['element_id'], 'center')

    def test_unframed_groups_use_painted_extents_instead_of_declared_slack(self) -> None:
        def group(name, x, y):
            return (f'<g id="{name}" data-pptx-bounds="{x} {y-18} 320 66">'
                    f'<text x="{x}" y="{y}" font-size="20">First row of copy'
                    f'<tspan x="{x}" dy="28">Second row of copy</tspan></text></g>')

        upper = group("intro", 100, 118)
        close = group("summary", 100, 171)
        hit, = self._check(upper + close, wrap=False)
        self.assertEqual(hit["metrics"]["panels"], ["intro", "summary"])
        self.assertAlmostEqual(hit["metrics"]["gap_px"], 6)
        self.assertEqual(self._check(upper + group("summary", 100, 197), wrap=False), [])
        self.assertEqual(self._check(upper + group("summary", 430, 171), wrap=False), [])
        footer = close.replace('<g ', '<g data-pptx-role="footer" ')
        self.assertEqual(self._check(upper + footer, wrap=False), [])

    def test_unframed_group_next_to_filled_panel_but_not_its_own_details(self) -> None:
        label = ('<g id="aside" data-pptx-bounds="306 60 300 128">'
                 '<text x="306" y="112" font-size="20">Important detail</text>'
                 '<text x="306" y="144" font-size="20">Second line</text></g>')
        panel = '<g id="card" data-pptx-bounds="100 60 200 128">' + _rect(100, 60) + '</g>'
        hit, = self._check(label + panel, wrap=False)
        self.assertEqual(hit["metrics"], {"gap_px": 6, "axis": "x", "panels": ["card", "aside"]})
        touching, = self._check(label.replace('306', '300') + panel, wrap=False)
        self.assertEqual(touching['metrics']['gap_px'], 0)
        self.assertEqual(self._check(label + panel), [])

    def test_unframed_text_cannot_hide_enclosed_plates(self) -> None:
        text = ('<g id="copy" data-pptx-bounds="80 30 540 360">'
                '<text x="80" y="60" font-size="20">A heading spanning both painted panels below</text>'
                '<text x="80" y="330" font-size="20">End of section</text></g>')
        pair = _rect(100, 100, attrs='id="west"') + _rect(306, 100, attrs='id="east"')
        finding, = self._check(text + pair, wrap=False)
        self.assertEqual(finding['metrics']['panels'], ['west', 'east'])

    def test_text_edges_must_face_the_nearby_panel(self) -> None:
        header = ('<g id="header" data-pptx-bounds="40 60 720 120">'
                  '<text x="40" y="90" font-size="20">Left title</text>'
                  '<text x="500" y="166" font-size="20">Right subtitle</text></g>')
        left = '<g id="left" data-pptx-bounds="40 174 200 100">' + _rect(40, 174) + '</g>'
        right = '<g id="right" data-pptx-bounds="500 174 200 100">' + _rect(500, 174) + '</g>'
        self.assertEqual(self._check(header + left, wrap=False), [])
        hit, = self._check(header + left + right, wrap=False)
        self.assertEqual(hit['metrics']['panels'], ['header', 'right'])

    def test_number_beside_step_does_not_hide_rule_to_title_gap(self) -> None:
        def step(name, y):
            return (f'<g id="{name}" data-pptx-bounds="100 {y-22} 400 106">'
                    f'<text x="100" y="{y+18}" font-size="24">03</text>'
                    f'<text x="160" y="{y+17}" font-size="20">Review the evidence</text>'
                    f'<text x="160" y="{y+45}" font-size="18">Read the full text</text>'
                    f'<line x1="160" x2="500" y1="{y+80}" y2="{y+80}" stroke="#999999"/></g>')

        hit, = self._check(step('one', 100) + step('two', 184), wrap=False)
        self.assertAlmostEqual(hit['metrics']['gap_px'], 3.5)
        self.assertEqual(self._check(step('one', 100) + step('two', 204), wrap=False), [])

    def test_repeated_gutters_and_boundary_deduplication(self) -> None:
        for gap, count in ((10, 1), (11.9, 1), (12, 0), (20, 0)):
            with self.subTest(gap=gap):
                row = ''.join(_rect(100 + i * (200 + gap), 100) for i in range(3))
                self.assertEqual(len(self._check(row)), count)
        for height in (99, 100):
            with self.subTest(height=height):
                row = _rect(100, 100) + _rect(330, 100, height=height)
                self.assertEqual(self._check(row + _rect(100, 210, 430)), [])

    def test_joined_bands_and_single_gap_thresholds(self) -> None:
        for gap, count in ((-4, 0), (0, 0), (1, 0), (1.1, 1), (8, 1), (8.1, 0), (10, 0), (20, 0)):
            with self.subTest(gap=gap):
                self.assertEqual(len(self._check(_rect(100, 100) + _rect(100, 200 + gap))), count)

    def test_cross_projection_uses_shorter_span_in_root_coordinates(self) -> None:
        for y, count in ((160, 1), (161, 0)):
            with self.subTest(y=y):
                moved = f'<g transform="translate(306,{y})">{_rect(0, 0, height=250)}</g>'
                self.assertEqual(len(self._check(_rect(100, 100) + moved)), count)

    def test_canvas_scale_and_minimum_panel_size(self) -> None:
        for w, h, gap, count in ((200, 80, 16, 1), (200, 80, 17, 0), (199, 80, 6, 0), (200, 79, 6, 0)):
            with self.subTest(w=w, h=h, gap=gap):
                row = _rect(100, 100, w, h) + _rect(100 + w + gap, 100)
                self.assertEqual(len(self._check(row, canvas='2560 1440')), count)

    def test_nested_panels_accents_and_page_backplates(self) -> None:
        pair = _rect(100, 100) + _rect(306, 100)
        for name, body in {
            'nested': _rect(90, 90, 430, 120) + pair,
            'wide strip': _rect(45, 90, 1190, 120) + pair,
            'stripe': _rect(100, 100, 5) + _rect(111, 100),
            'short band': _rect(100, 100, 200, 39) + _rect(100, 145),
            'full width': _rect(0, 0, 1180, 100) + _rect(100, 106),
            'full height': _rect(0, 0, 200, 648) + _rect(206, 100),
            'definition': '<defs>' + _rect(100, 100) + '</defs>' + _rect(306, 100),
            'heatmap': f'<g id="cards-chartArea"><g id="cards-cells">{pair}</g></g>',
        }.items():
            with self.subTest(name=name):
                self.assertEqual(self._check(body), [])
        self.assertEqual(len(self._check(_rect(0, 0, 1280, 720) + pair)), 1)

    def test_photo_backplate_is_not_an_independent_panel(self) -> None:
        picture = self.page.parent.parent / 'images' / 'picture.svg'
        picture.parent.mkdir()
        picture.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
            '<rect width="200" height="100"/></svg>', encoding='utf-8',
        )
        image = '<image x="100" y="100" width="200" height="100" href="../images/picture.svg"/>'
        self.assertEqual(self._check(_rect(100, 100) + image + _rect(306, 100)), [])

    def test_one_described_illustration_does_not_hide_gaps_between_illustrations(self) -> None:
        left = '<g id="facade" data-pptx-alt="Facade with two bands">' + _rect(100, 100) + _rect(100, 206) + '</g>'
        right = '<g id="section" data-pptx-alt="Section">' + _rect(306, 100) + '</g>'
        self.assertEqual(self._check(left), [])
        finding, = self._check(left + right)
        self.assertEqual(finding['metrics']['panels'], ['facade', 'section'])

    def test_invisible_or_ambiguous_panels_are_exempt(self) -> None:
        for attrs in (
            'opacity="0"', 'fill="none" stroke="#000000" stroke-width="0"',
            'fill="none" stroke="#000000" stroke-opacity="0"', 'fill="transparent"',
            'data-pptx-role="decoration"', 'data-pptx-role="background"',
            'transform="rotate(180 200 150)"', 'clip-path="url(#missing)"', 'mask="url(#missing)"',
        ):
            with self.subTest(attrs=attrs):
                first = f'<g {attrs}>{_rect(100, 100)}</g>'
                self.assertEqual(self._check(first + _rect(306, 100), valid=False), [])

    def test_native_internals_never_contribute_gaps(self) -> None:
        for kind, fields in {
            'chart': '"type":"treemap","levels":[["A","B"]],"values":[1,1],"show_legend":false,'
                     '"style":{"colors":["#24638C","#C17A3D"]}',
            'table': '"schema":"ppt-master.semantic-table.v2","header_rows":0,'
                     '"style":{"body_text":"#1A1917"},"rows":[["A","B"]]',
        }.items():
            with self.subTest(kind=kind):
                body = (
                    f'<g id="data" data-pptx-replace-with="{kind}" data-pptx-bounds="100 100 406 100">'
                    '<metadata type="application/json">{"x":100,"y":100,"width":406,"height":100,'
                    f'{fields}}}</metadata>'
                    '<rect x="100" y="100" width="200" height="100" fill="#24638C"/>'
                    '<rect x="306" y="100" width="200" height="100" fill="#C17A3D"/>'
                    '<text x="110" y="150" fill="#1A1917">A</text>'
                    '<text x="320" y="150" fill="#1A1917">B</text></g>'
                )
                self.assertEqual(self._check(body, wrap=False), [])
                note = '<g id="note" data-pptx-bounds="100 208 406 70">' + _rect(100, 208, 406, 70) + '</g>'
                finding, = self._check(body + note, wrap=False)
                self.assertEqual(finding['metrics']['gap_px'], 8)
