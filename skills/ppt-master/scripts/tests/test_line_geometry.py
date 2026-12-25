#!/usr/bin/env python3
"""Tests for near-axis slanted lines, text-crossing rules, and numeric-only cover theme font isolation.

Usage:
    PYTHONPATH=skills/ppt-master/scripts python3 -m unittest tests.test_line_geometry
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from project_management.quick_verify import _compact_warnings
from svg_quality.checker import SVGQualityChecker
from svg_slide import Slide
from svg_to_pptx.drawingml.theme_fonts import load_theme_font_spec_from_pages


class LineGeometryTests(unittest.TestCase):
    """Verify advisory warnings for accidental slanted lines and text-slicing dividers."""

    def _check_svg(self, svg_text: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "01_test.svg"
            path.write_text(svg_text, encoding="utf-8")
            checker = SVGQualityChecker(quick_generate=True, canonical_authoring=True)
            return checker.check_file(str(path))

    def _rules(self, result: dict, rule: str) -> list[dict]:
        return [d for d in result.get("diagnostics", []) if d.get("rule") == rule]

    def test_map_review_uses_registered_images_and_paint_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            images = Path(tmp) / 'images'
            images.mkdir()
            (images / 'map.svg').write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 300">'
                '<rect width="600" height="300" fill="#EEEEEE"/></svg>', encoding='utf-8',
            )
            output = Path(tmp) / 'svg_output'
            output.mkdir()
            path = output / '01_test.svg'
            def check(markup):
                path.write_text(
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
                    'lang="en" data-pptx-page-role="content">'
                    '<g id="map" data-pptx-bounds="60 60 600 300">'
                    '<image x="60" y="60" width="600" height="300" href="../images/map.svg"/>'
                    f'{markup}</g></svg>', encoding='utf-8',
                )
                result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(path))
                self.assertTrue(result['passed'], result['errors'])
                return self._rules(result, 'map_callout')

            pin = '<circle cx="200" cy="150" r="5" fill="#335577"/>'
            text = '<text x="186" y="156" font-size="18">Port</text>'
            leader = '<line x1="200" y1="150" x2="420" y2="225" stroke="#335577"/>'
            self.assertEqual(check(text + pin + leader), [])
            (images / 'image_sources.json').write_text(json.dumps({'items': [
                {'filename': 'map.svg', 'provider': 'geo_map', 'generated_by': 'geo_map.py'},
            ]}), encoding='utf-8')
            problem, = check(text + pin + leader)
            self.assertIn('over "Port"', problem['message'])
            self.assertIn('away from text', problem['message'])
            overlap, = check(pin + pin.replace('200', '203') + text)
            self.assertIn('overlaid pins', overlap['message'])
            self.assertEqual(check(pin + pin.replace('r="5"', 'r="3"') + text), [])
            self.assertEqual(check(pin + leader + text.replace('186', '427').replace('156', '230')), [])
            self.assertEqual(check(pin + leader + pin.replace('200', '420').replace('150', '225') + text), [])
            self.assertEqual(check(text + pin.replace('r="5"', 'r="5" opacity="0.2"')), [])

    def test_catches_near_vertical_slanted_accent_bar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "01_slanted.svg"
            s = Slide(bg="#F3F0E7", font="Microsoft YaHei, Calibri")
            with s.group("callout") as g:
                g.rule(72, 586, 78, 642, stroke="#DD9528", width=3)
                g.text(96, 586, 600, "Accidental 6px slanted accent bar.", size=16, color="#10272A")
            s.save(page)
            result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(page))
        self.assertTrue(result["passed"])
        hits = self._rules(result, "near_axis_slanted_line")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["metrics"]["orientation"], "near-vertical")
        self.assertEqual(hits[0]["metrics"]["count"], 1)
        self.assertAlmostEqual(hits[0]["metrics"]["offset_px"], 6.0, places=1)

    def test_catches_near_horizontal_slanted_divider(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "01_slanted_h.svg"
            s = Slide(bg="#FFFFFF", font="Microsoft YaHei, Calibri")
            with s.group("divider") as g:
                g.rule(72, 300, 600, 305, stroke="#CCCCCC", width=2)
                g.text(72, 120, 500, "Near-horizontal slanted rule.", size=18, color="#111111")
            s.save(page)
            result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(page))
        self.assertTrue(result["passed"])
        hits = self._rules(result, "near_axis_slanted_line")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["metrics"]["orientation"], "near-horizontal")

    def test_ignores_straight_rules_true_diagonals_and_arrows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "01_clean.svg"
            s = Slide(bg="#FFFFFF", font="Microsoft YaHei, Calibri")
            with s.group("valid-lines") as g:
                g.rule(72, 100, 72, 220, stroke="#0E5962", width=3)
                g.rule(72, 240, 1208, 240, stroke="#CCCCCC", width=1)
                g.line(100, 300, 260, 460, stroke="#0E5962", stroke_width=2)
                g.line(300, 300, 306, 380, stroke="#0E5962", stroke_width=2, marker_end="arrow")
            s.save(page)
            result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(page))
        self.assertEqual(self._rules(result, "near_axis_slanted_line"), [])
        self.assertEqual(self._rules(result, "rule_crosses_text"), [])

    def test_catches_opaque_horizontal_rule_slicing_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "01_slice.svg"
            s = Slide(bg="#F3F0E7", font="Microsoft YaHei, Calibri")
            with s.group("note") as g:
                g.text(72, 566, 900, "Uptime 样本均值低于 8 kW，图中作为上界标示。", size=14, color="#56696A")
            with s.group("callout") as g:
                g.rule(72, 574, 1208, 574, stroke="#D2CBBA", width=1)
            s.save(page)
            result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(page))
        self.assertTrue(result["passed"])
        hits = self._rules(result, "rule_crosses_text")
        self.assertEqual(len(hits), 1)
        self.assertAlmostEqual(hits[0]["metrics"]["rule_y"], 574.0, places=1)

    def test_cjk_top_cut_and_underline_have_different_margins(self) -> None:
        # At 32 px the estimated line box runs from y=370 to y=408.4.
        for y, expected in ((371, 0), (374, 1), (403, 1), (405, 0)):
            with self.subTest(y=y):
                result = self._check_svg(
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
                    'lang="zh-CN" font-family="Microsoft YaHei" data-pptx-page-role="content">'
                    '<g id="ledger" data-pptx-bounds="70 360 1140 60">'
                    f'<line x1="72" y1="{y}" x2="1208" y2="{y}" stroke="#333333"/>'
                    '<text x="964" y="397.2" font-size="32" fill="#111111">延期</text></g></svg>'
                )
                self.assertTrue(result["passed"], result["errors"])
                hits = self._rules(result, "rule_crosses_text")
                self.assertEqual(len(hits), expected)
                if hits:
                    self.assertEqual(hits[0]["metrics"], {"count": 1, "rule_y": y, "text": "延期"})

    def test_ignores_low_opacity_or_decoration_grid_lines(self) -> None:
        svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" font-family="Microsoft YaHei, Calibri">
  <rect width="1280" height="720" fill="#07191D"/>
  <line x1="0" y1="200" x2="1280" y2="200" stroke="#A8D2CF" stroke-width="1" stroke-opacity="0.44" data-pptx-role="decoration"/>
  <line x1="80" y1="200" x2="900" y2="200" stroke="#A8D2CF" stroke-width="1" opacity="0.1"/>
  <g id="copy"><text x="100" y="206" font-size="24" fill="#FFFFFF">Grid background behind copy</text></g>
</svg>"""
        result = self._check_svg(svg)
        self.assertEqual(self._rules(result, "rule_crosses_text"), [])

    def test_quick_verify_warning_summary_surfaces_line_rules(self) -> None:
        report = {
            "diagnostics": [
                {
                    "severity": "warning",
                    "rule": "near_axis_slanted_line",
                    "page": "11_risks.svg",
                    "message": "7 near-vertical slanted line(s) (first: 112,166 -> 118,254, offset=6.0px). Keep x1==x2.",
                },
                {
                    "severity": "warning",
                    "rule": "rule_crosses_text",
                    "page": "06_racks.svg",
                    "message": "1 horizontal rule(s) cross text (first: y=574 cuts 'Uptime'). Move the divider line.",
                },
            ]
        }
        summary = _compact_warnings({}, report)
        self.assertEqual([e["rule"] for e in summary], ["near_axis_slanted_line", "rule_crosses_text"])
        self.assertNotIn("Keep x1==x2", summary[0]["sample"])
        self.assertNotIn("Move the divider", summary[1]["sample"])


class ThemeFontNumericHeroTests(unittest.TestCase):
    """Ensure a numeric-only cover KPI badge does not hijack majorFont from the real cover title."""

    def test_numeric_only_kpi_does_not_hijack_cover_title_font(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            svg_dir = project / "svg_output"
            svg_dir.mkdir()
            (svg_dir / "01_cover.svg").write_text(
                """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" font-family="Microsoft YaHei, Calibri">
  <rect width="1280" height="720" fill="#07191D"/>
  <g id="cover-title">
    <text x="72" y="180" font-size="60" font-weight="bold" fill="#F7F4EC">2026 全球 AI 算力与电力瓶颈</text>
    <text x="72" y="250" font-size="18" fill="#BDD0D1">电力到位速度决定算力何时开始收费。</text>
  </g>
  <g id="cover-kpi">
    <text x="804" y="210" font-size="98" font-family="Georgia" font-weight="bold" fill="#F7F4EC">945</text>
  </g>
</svg>""",
                encoding="utf-8",
            )
            spec = load_theme_font_spec_from_pages(project, "zh-CN")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.major.ea, "Microsoft YaHei")
        self.assertEqual(spec.major.latin, "Calibri")
        self.assertNotEqual(spec.major.latin, "Georgia")
        self.assertNotEqual(spec.major.ea, "SimSun")


if __name__ == "__main__":
    unittest.main()
