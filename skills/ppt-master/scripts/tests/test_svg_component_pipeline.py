#!/usr/bin/env python3
"""PPT Master - SVG Component Pipeline Tests

Verify that preview and native export require fully materialized SVG.

Usage:
    python3 -m unittest tests.test_svg_component_pipeline

Examples:
    python3 -m unittest tests.test_svg_component_pipeline.ComponentPipelineTests

Dependencies:
    Local SVG tools, Flask, skia-pathops and the native PPTX exporter.
"""

import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from finalize_svg import finalize_project  # noqa: E402
from pptx_delivery_check import main as delivery_main  # noqa: E402
from pptx_ooxml.ooxml import NS  # noqa: E402
from preset_shape_svg import main as preset_main  # noqa: E402
from shape_boolean_svg import main as boolean_main  # noqa: E402
from svg_components import main as expand_main  # noqa: E402
from svg_draft import Draft  # noqa: E402
from svg_editor.server import create_app  # noqa: E402
from svg_quality.cli import main as check_main  # noqa: E402
from svg_to_pptx.drawingml.converter import (  # noqa: E402
    SvgNativeConversionError,
    convert_svg_to_slide_shapes,
)
from svg_to_pptx.pptx_package.cli import main as export_main  # noqa: E402


class ComponentPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.page = self.project / "svg_output" / "01.svg"
        self.page.parent.mkdir()
        self._write(
            '<g id="topic" data-pptx-bounds="120 80 100 50" data-pptx-component="label" '
            'data-pptx-component-x="120" '
            """data-pptx-component-params='{"title":"R&amp;D","y":80}'/>"""
        )
        label = {
            "template": (
                '<rect width="100" height="50" fill="#EEEEEE"/>'
                '<text x="10" y="32" font-size="20" fill="#112233">{{title}}</text>'
            ),
            "params": {"title": {"type": "string", "required": True}},
        }
        self.library = self.project / "svg_components.json"
        self.library.write_text(json.dumps({"components": {"label": label}}), encoding="utf-8")
        self.client = create_app(str(self.project), idle_timeout=0).test_client()

    def _write(self, body: str) -> None:
        self.page.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
            f'data-pptx-page-role="content" font-family="Arial">{body}</svg>',
            encoding="utf-8",
        )

    def _check(self, expected: int) -> dict:
        args = [
            "svg_quality_checker.py", str(self.project), "--canonical-authoring",
            "--quick-generate", "--stage", "final", "--json",
        ]
        log = io.StringIO()
        with patch.object(sys, "argv", args), redirect_stdout(log):
            with self.assertRaises(SystemExit) as exit_code:
                check_main()
        self.assertEqual(exit_code.exception.code, expected, log.getvalue())
        report = self.project / "validation" / "svg_quality_report.json"
        return json.loads(report.read_text(encoding="utf-8"))

    def _export_slide(self) -> ET.Element:
        output = self.project / "release.pptx"
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            code = export_main([str(self.project), "--quick-generate", "-o", str(output)])
        self.assertEqual(code, 0, log.getvalue())
        with redirect_stdout(io.StringIO()) as result:
            self.assertEqual(delivery_main([str(output), "--json"]), 0, result.getvalue())
        delivery = json.loads(result.getvalue())
        self.assertEqual((delivery["blocking_count"], delivery["warning_count"]), (0, 0), delivery["issues"])
        with ZipFile(output) as deck:
            return ET.fromstring(deck.read("ppt/slides/slide1.xml"))

    def test_unexpanded_component_blocks_all_consumers(self) -> None:
        self._assert_blocked("component", "svg_components.py expand")

    def test_unexpanded_boolean_blocks_all_consumers(self) -> None:
        self._write('<g id="topic" data-pptx-bounds="120 80 100 50" data-pptx-boolean="{}"/>')
        self._assert_blocked("boolean", "shape_boolean_svg.py expand")

    def _assert_blocked(self, kind: str, command: str) -> None:
        report = self._check(1)
        finding, = [d for d in report["diagnostics"] if d["rule"] == f"unexpanded_{kind}"]
        self.assertEqual((finding["severity"], finding["group_id"]), ("error", "topic"))
        self.assertIn(command, finding["fix_hint"])
        issues = report["categories"]["blocking"]["issues"]
        self.assertIn(finding["message"], [issue["message"] for issue in issues])
        listed, = self.client.get("/api/slides").get_json()["slides"]
        self.assertFalse(listed["ok"])
        self.assertIn(command, listed["error"])
        response = self.client.get("/api/slide/01.svg")
        self.assertEqual(response.status_code, 400)
        self.assertIn(command, response.get_json()["error"])
        digest = hashlib.sha256(self.page.read_bytes()).hexdigest()
        for action, fields in (("annotate", {"annotation": "note"}), ("edit", {"attrs": {"fill": "#112233"}})):
            response = self.client.post(f"/api/slide/01.svg/{action}", json={
                "source_digest": digest, "element_id": "topic", **fields,
            })
            self.assertEqual(response.status_code, 400)
            self.assertIn(command, response.get_json()["error"])
        with redirect_stderr(io.StringIO()) as errors:
            self.assertFalse(finalize_project(self.project, {}, quiet=True))
        self.assertIn(command, errors.getvalue())
        self.assertFalse((self.project / "svg_final").exists())
        for native in (False, True):
            with self.assertRaisesRegex(SvgNativeConversionError, f"Unexpanded data-pptx-{kind}"):
                convert_svg_to_slide_shapes(
                    self.page, resource_root=self.project, native_objects=native,
                )

    def test_empty_marker_on_nested_metadata_still_blocks(self) -> None:
        for kind in ("component", "boolean"):
            with self.subTest(kind=kind):
                self._write(
                    '<g id="topic" data-pptx-bounds="20 20 100 50">'
                    f'<metadata data-pptx-{kind}=""/></g>'
                )
                report = self._check(1)
                self.assertIn(f"unexpanded_{kind}", {d["rule"] for d in report["diagnostics"]})
                with self.assertRaisesRegex(SvgNativeConversionError, f"Unexpanded data-pptx-{kind}"):
                    convert_svg_to_slide_shapes(self.page, resource_root=self.project)

    def test_drafted_and_inline_booleans_export_beside_an_adjustable_preset(self) -> None:
        drawing = Draft("lens", 180, 120)
        paint = drawing.linear_gradient("steel", [(0, "#324567"), (1, ("#8CAACC", 0.8))])
        circles = [{"type": "circle", "cx": x, "cy": 60, "r": 60} for x in (60, 120)]
        drawing.boolean("intersect", circles, fill=paint, stroke=("#123456", 0.35), elem_id="overlap")
        drawing.save(self.project / "fragments" / "lens.svg")
        library = {"components": {"lens": {"file": "fragments/lens.svg", "x": 120, "y": 80}}}
        self.library.write_text(json.dumps(library), encoding="utf-8")
        spec = json.dumps({"operation": "subtract", "fill": "#0F766E", "operands": [
            {"type": "rect", "frame": [340, 80, 200, 120]},
            {"type": "circle", "cx": 440, "cy": 140, "r": 36},
        ]})
        self._write(
            '<g id="assembly" data-pptx-bounds="120 80 180 120" data-pptx-component="lens"/>'
            f"""<g id="panel" data-pptx-bounds="340 80 200 120" data-pptx-boolean='{spec}'/>"""
            '<g id="step" data-pptx-preset="chevron" data-pptx-frame="600 80 200 120" '
            'data-pptx-adj="adj=30%" fill="#123456"/>'
        )
        for expand in (expand_main, boolean_main, preset_main):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(expand(["expand", str(self.project)]), 0, errors.getvalue())
        report = self._check(0)
        self.assertEqual(report["categories"]["blocking"]["count"], 0, report["diagnostics"])
        self.assertEqual(self.client.get("/api/slide/01.svg").status_code, 200)
        self.assertTrue(finalize_project(self.project, {}, quiet=True))
        slide = self._export_slide()
        contours = slide.findall(".//p:sp/p:spPr/a:custGeom", NS)
        self.assertEqual(len(contours), 2)
        self.assertEqual(sorted(len(g.findall(".//a:moveTo", NS)) for g in contours), [1, 2])
        self.assertIsNotNone(slide.find(".//p:sp/p:spPr/a:gradFill", NS))
        self.assertIsNotNone(slide.find('.//a:ln/a:solidFill/*/a:alpha[@val="35000"]', NS))
        preset = slide.find('.//a:prstGeom[@prst="chevron"]', NS)
        self.assertIsNotNone(preset)
        self.assertEqual(preset.find('a:avLst/a:gd[@name="adj"]', NS).get("fmla"), "val 30000")
        self.assertIsNone(slide.find(".//p:pic", NS))

    def test_drafted_hardware_exports_as_editable_grouped_shapes(self) -> None:
        drawing = Draft("board", 360, 260)
        metal = drawing.linear_gradient("steel", [(0, "#324567"), (1, ("#8CAACC", 0.8))], angle=35)
        with drawing.group("chassis", tx=12, ty=8):
            drawing.iso_box(0, 0, 0, 135, 100, 25, ox=125, oy=95, top_fill=metal, group_id="base")
            drawing.iso_cylinder(144, 86, 19, 9, 38, side_fill=metal, group_id="switch")
        with drawing.group("rivets"):
            drawing.dots([(70, 192), (90, 202), (110, 212)], 3, fill="#112233")
        drawing.lines([(152, 207, 272, 147), (165, 213, 285, 153)], stroke="#556677")
        drawing.save(self.project / "fragments" / "hardware.svg")
        self.library.write_text(json.dumps({"components": {"device": {"file": "fragments/hardware.svg"}}}),
                                encoding="utf-8")
        self._write('<g id="hardware" data-pptx-bounds="120 80 360 260" data-pptx-component="device" '
                    'data-pptx-component-x="120" data-pptx-component-y="80"/>')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(expand_main(["expand", str(self.project)]), 0)
        report = self._check(0)
        self.assertEqual(report["categories"]["blocking"]["count"], 0, report["diagnostics"])
        self.assertTrue(finalize_project(self.project, {}, quiet=True))
        slide = self._export_slide()
        self.assertIsNotNone(slide.find(".//p:grpSp/p:grpSp/p:grpSp", NS))
        self.assertIsNotNone(slide.find('.//p:grpSp/p:nvGrpSpPr/p:cNvPr[@name="rivets"]', NS))
        self.assertIsNotNone(slide.find(".//p:sp/p:spPr/a:custGeom", NS))
        self.assertIsNotNone(slide.find(".//p:sp/p:spPr/a:gradFill", NS))
        self.assertIsNone(slide.find(".//p:pic", NS))

    def test_materialized_slide_is_independent_of_the_library(self) -> None:
        with redirect_stdout(io.StringIO()):
            self.assertEqual(expand_main(["expand", str(self.project)]), 0)
        self.library.write_text("invalid JSON", encoding="utf-8")
        report = self._check(0)
        self.assertEqual(report["categories"]["blocking"]["count"], 0)
        self.assertEqual(report["diagnostics"], [])
        response = self.client.get("/api/slide/01.svg")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(finalize_project(self.project, {}, quiet=True))
        final = self.project / "svg_final" / self.page.name
        for svg in (ET.fromstring(response.get_json()["content"]), ET.parse(final).getroot()):
            self.assertEqual(svg.findtext(".//{*}text"), "R&D")
            self.assertIsNotNone(svg.find(".//{*}rect"))
        slide = self._export_slide()
        self.assertEqual(slide.findtext(".//p:sp/p:txBody//a:t", namespaces=NS), "R&D")
        self.assertIsNotNone(slide.find('.//p:sp/p:spPr/a:prstGeom[@prst="rect"]', NS))
        self.assertIsNone(slide.find(".//p:pic", NS))
