#!/usr/bin/env python3
"""Exercise data visual validation, SVG expansion and guarded publication through the CLI."""

from __future__ import annotations

import io
import json
import os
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

from data_visual_svg import main
from finalize_svg import finalize_project
from svg_quality.checker import SVGQualityChecker
from svg_to_pptx.drawingml.converter import SvgNativeConversionError, convert_svg_to_slide_shapes
from svg_xml import reject_fragment_stubs
from visualization_layout import render

PAPER = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
FRAME = dict(x=10, y=10, width=500, height=200)
TABLE = dict(type="record_table", frame=FRAME, headers=["A", "B"], rows=[["X", 34]])
CHART = dict(type="column_chart", frame=FRAME, categories=["A", "B"], series=[dict(name="Data", values=[10, 20])])


def _host(spec, *, attrs="", extra=""):
    return (PAPER + extra + f'<g id="wrap" data-pptx-bounds="0 0 540 240" {attrs}>'
            '<g id="test" data-pptx-visual-spec="1">'
            f'<metadata type="application/json">{json.dumps(spec)}</metadata></g></g></svg>').encode()


def _cli(*args, spec=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err), patch("sys.stdin", io.StringIO(json.dumps(spec))):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


class VisualExpansionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.slide = self.project / "01.svg"
        self.second = self.project / "02.svg"

    def _reject(self, *args, spec=None):
        code, out, err = _cli(*args, spec=spec)
        self.assertEqual((code, out), (2, ""))
        return json.loads(err)

    def _reject_page(self, page):
        self.slide.write_bytes(page)
        receipt = self._reject("expand", str(self.slide))
        self.assertEqual(self.slide.read_bytes(), page)
        return receipt

    def _convert(self, native):
        return convert_svg_to_slide_shapes(self.slide, resource_root=self.project, native_objects=native)[0]

    def test_inherited_paint_alpha_is_reset_for_both_exports(self):
        for spec in (TABLE, CHART):
            with self.subTest(kind=spec["type"]):
                self.slide.write_bytes(_host(spec, attrs='fill-opacity="0" style="stroke-opacity: 0"'))
                self.assertEqual(_cli("expand", str(self.slide))[0], 0)
                marker = ET.parse(self.slide).find(".//*[@id='test']")
                for attr in ("fill-opacity", "stroke-opacity"):
                    self.assertEqual(marker.get(attr), "1")
                for native in (False, True):
                    xml = self._convert(native)
                    self.assertNotRegex(xml, r'<a:alpha(?:Mod)? val="0"')
                    slide = ET.fromstring(xml)
                    if native and spec is CHART:
                        self.assertIsNotNone(slide.find(".//{*}chart"))
                    else:
                        self.assertIn("A", [t.text for t in slide.findall(".//{*}t")])

    def test_ancestor_opacity_blocks_only_incompatible_replacements(self):
        for attrs in ('opacity="0.5"', 'opacity="1" style="fill: red; opacity: .5"'):
            with self.subTest(attrs=attrs):
                self.assertIn("opacity", self._reject_page(_host(TABLE, attrs=attrs))["error"])
        for native, opacity in ((True, 1), (False, 0.5)):
            self.slide.write_bytes(_host(dict(TABLE, native=native), attrs=f'opacity="{opacity}"'))
            self.assertEqual(_cli("expand", str(self.slide))[0], 0)

    def test_lossy_integer_input_fails_before_rendering(self):
        for value in (9007199254740993, -9007199254740993, 10000000000000002, 2**54, 10**400):
            spec = dict(CHART, key="test", categories=["A"], series=[dict(name="Data", values=[value])])
            error = self._reject("render", "--input", "-", "--check-only", spec=spec)["error"]
            self.assertIn("input.series[0].values[0]", error)
            self.assertIn("scale", error)
        self.assertIn(str(2**53), render(dict(TABLE, key="test", rows=[["A", 2**53]])))

    def test_absolute_frame_and_host_bounds(self):
        for x, y in ((-10, 0), (0, -10), (5376, 0), (0, 5376)):
            spec = dict(CHART, key="test", frame=dict(FRAME, x=x, y=y))
            self._reject("render", "--input", "-", "--check-only", spec=spec)
        self.assertTrue(render(dict(CHART, key="test", frame=dict(FRAME, x=4876, y=5176))))
        table = dict(TABLE, headers=["A"], rows=[["X"]])
        self.assertTrue(render(dict(table, key="test", frame=dict(FRAME, x=5276.3, width=99.7))))
        self.slide.write_bytes(_host(dict(table, frame=dict(FRAME, x=1190.2, width=89.8))))
        self.assertEqual(_cli("expand", str(self.slide))[0], 0)
        for attrs in ("", ' viewBox="0 0 0 720"', ' viewBox="0 0 5377 720"'):
            page = _host(CHART).replace(b' viewBox="0 0 1280 720"', attrs.encode())
            self.assertIn("viewBox", self._reject_page(page)["error"])

    def test_table_suggests_a_single_retry_inside_the_host(self):
        for count in (40, 250):
            with self.subTest(count=count):
                frame = dict(x=40, y=30, width=15, height=20)
                spec = dict(TABLE, frame=frame, headers=["A"], rows=[["中" * count]])
                frame.update(self._reject_page(_host(spec))["min_required"])
                self.assertLessEqual(frame["width"] + frame["x"], 1280)
                self.assertLessEqual(frame["height"] + frame["y"], 720)
                self.slide.write_bytes(_host(spec))
                self.assertEqual(_cli("expand", str(self.slide))[0], 0)
                self.assertIn("<a:tbl>", self._convert(True))

    def test_impossible_table_never_recommends_an_invalid_frame(self):
        for frame in (dict(x=1210, y=680, width=15, height=20), dict(FRAME, width=1300)):
            receipt = self._reject_page(_host(dict(TABLE, frame=frame)))
            self.assertNotIn("min_required", receipt)
            self.assertIn("page", receipt["error"])

    def test_tiny_chart_at_page_corner_does_not_recommend_off_page_size(self):
        spec = dict(CHART, frame=dict(x=1220, y=680, width=15, height=20))
        receipt = self._reject_page(_host(spec))
        self.assertNotIn("min_required", receipt)
        self.assertIn("page", receipt["error"])

    def test_standalone_table_retry_honors_the_powerpoint_limit(self):
        frame = dict(x=40, y=30, width=15, height=20)
        spec = dict(TABLE, key="test", frame=frame, headers=["A"], rows=[["中" * 250]])
        frame.update(self._reject("render", "--input", "-", "--check-only", spec=spec)["min_required"])
        self.assertLessEqual(frame["x"] + frame["width"], 5376)
        self.assertLessEqual(frame["y"] + frame["height"], 5376)
        self.assertEqual(_cli("render", "--input", "-", "--check-only", spec=spec)[0], 0)

    def test_wrong_xml_encoding_returns_a_json_error_before_splicing(self):
        page = _host(dict(TABLE, rows=[["上海", 34]], native=False))
        for encoding in ("ISO-8859-1", "bogus"):
            declaration = f"<?xml version='1.0'\n encoding = '{encoding}'?>".encode()
            self.assertIn("UTF-8", self._reject_page(declaration + page)["error"])
        for encoding in ("utf-16-le", "utf-16"):
            self.assertIn("UTF-8", self._reject_page(page.decode().encode(encoding))["error"])
        declaration = b'\xef\xbb\xbf<?xml version="1.0" encoding="UTF-8"?>'
        self.slide.write_bytes(declaration + page)
        self.assertEqual(_cli("expand", str(self.slide))[0], 0)
        self.assertIn("上海", "".join(ET.parse(self.slide).getroot().itertext()))

    def test_use_cannot_target_visual_generated_id_stub_or_ancestor(self):
        for target in ("test-bars", "test", "wrap"):
            for href in ("href", 'xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href'):
                with self.subTest(target=target, href=href):
                    page = _host(CHART, extra=f'<use {href}="#{target}" x="520" y="10"/>')
                    self.assertIn("<use>", self._reject_page(page)["error"])
        self.slide.write_bytes(_host(CHART, extra='<rect id="other" width="2" height="2"/><use href="#other"/>'))
        self.assertEqual(_cli("expand", str(self.slide))[0], 0)

    def test_checker_and_both_exports_reject_reserved_spec_on_metadata(self):
        page = (PAPER + '<g id="test" data-pptx-bounds="10 10 500 200">'
                '<metadata data-pptx-visual-spec="1" type="application/json">{}</metadata></g></svg>')
        self.slide.write_text(page, encoding="utf-8")
        message = "Unexpanded data-pptx-visual-spec"
        self.assertIn(message, "\n".join(SVGQualityChecker().check_file(str(self.slide))["errors"]))
        with self.assertRaisesRegex(ValueError, message):
            reject_fragment_stubs(ET.parse(self.slide).getroot(), source="01.svg")
        for native in (False, True):
            with self.assertRaisesRegex(SvgNativeConversionError, message):
                self._convert(native)

    def test_finalize_project_rejects_unexpanded_visual_spec_until_expanded(self):
        svg_output = self.project / "svg_output"
        svg_output.mkdir()
        page = svg_output / "01.svg"
        page.write_bytes(_host(CHART))
        options = {
            "embed_icons": True,
            "align_images": True,
            "flatten_text": True,
            "materialize_geometry": True,
        }
        err = io.StringIO()
        with redirect_stderr(err):
            ok = finalize_project(self.project, options, quiet=True)
        self.assertFalse(ok)
        self.assertIn("Unexpanded data-pptx-visual-spec", err.getvalue())
        self.assertFalse((self.project / "svg_final").exists())

        self.assertEqual(_cli("expand", str(page))[0], 0)
        err = io.StringIO()
        with redirect_stderr(err):
            ok = finalize_project(self.project, options, quiet=True)
        self.assertTrue(ok, err.getvalue())
        finalized = (self.project / "svg_final" / "01.svg").read_bytes()
        self.assertNotIn(b"data-pptx-visual-spec", finalized)

    def test_mid_batch_failure_restores_only_unchanged_outputs(self):
        replace = os.replace
        for concurrent in (False, True):
            self.slide.write_bytes(_host(TABLE))
            self.second.write_bytes(_host(CHART))
            updated = b'<svg id="newer"/>'

            def fail_second(source, destination):
                if destination == self.second:
                    self.assertNotIn(b"data-pptx-visual-spec", self.slide.read_bytes())
                    if concurrent:
                        self.slide.write_bytes(updated)
                    raise OSError("simulated second page failure")
                replace(source, destination)

            with self.subTest(concurrent=concurrent), patch("svg_write_guard.os.replace", fail_second):
                error = self._reject("expand", str(self.project))["error"]
                self.assertIn("simulated second page failure", error)
                self.assertEqual("Incomplete rollback" in error, concurrent)
                self.assertEqual(self.slide.read_bytes(), updated if concurrent else _host(TABLE))
                self.assertEqual(self.second.read_bytes(), _host(CHART))
                self.assertFalse(list(self.project.glob("*.tmp")))

    def test_all_digests_are_verified_before_the_first_replacement(self):
        self.slide.write_bytes(_host(TABLE))
        self.second.write_bytes(_host(CHART))
        original_read = Path.read_bytes

        def stale_second(path):
            original = original_read(path)
            if path == self.second:
                self.second.write_bytes(b'<svg id="new"/>')
            return original

        with patch.object(Path, "read_bytes", stale_second), patch("svg_write_guard.os.replace") as replace:
            self.assertIn("changed on disk", self._reject("expand", str(self.project))["error"])
            replace.assert_not_called()
        self.assertEqual(self.slide.read_bytes(), _host(TABLE))
        self.assertEqual(self.second.read_bytes(), b'<svg id="new"/>')

    def test_zero_measured_width_labels_fail_but_covered_cells_can_be_empty(self):
        for native in (False, True):
            for spec in (dict(CHART, categories=["A", "\u00ad"]), dict(TABLE, rows=[["\u00ad", 34]]),
                         dict(TABLE, rows=[["ABC\n\u00ad", 34]])):
                data = dict(spec, key="test", native=native)
                self.assertIn("visible", self._reject("render", "--input", "-", spec=data)["error"])
            merged = dict(TABLE, key="test", native=native, headers=["A", ""],
                          merges=[dict(row=0, col=0, col_span=2)])
            self.assertTrue(render(merged))
