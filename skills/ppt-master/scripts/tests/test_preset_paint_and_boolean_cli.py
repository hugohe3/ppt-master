#!/usr/bin/env python3
"""Regression tests for preset gradient/pattern/dash paints and Boolean stdin/spec CLI."""

from __future__ import annotations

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

import preset_shape_svg  # noqa: E402
import shape_boolean_svg  # noqa: E402
from pptx_to_svg.preset_authoring import (  # noqa: E402
    render_preset_shape_fragment,
    validate_authored_preset_tree,
)
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402


class PresetPaintUnblockTests(unittest.TestCase):
    def test_gradient_fill_and_dashed_stroke_roundtrip_to_native_drawingml(self) -> None:
        arrow = render_preset_shape_fragment(
            "rightArrow",
            (80, 260, 1120, 80),
            element_id="span-arrow",
            style={"fill": "url(#rampGrad)", "stroke": "none"},
        )
        dotted_bar = render_preset_shape_fragment(
            "roundRect",
            (80, 400, 320, 80),
            element_id="pattern-bar",
            style={"fill": "url(#dotPat)", "stroke": "none"},
        )
        dashed_arc = render_preset_shape_fragment(
            "arc",
            (920, 120, 220, 220),
            element_id="orbit-arc",
            style={
                "fill": "none",
                "stroke": "#2563EB",
                "stroke-width": "2.5",
                "stroke-dasharray": "6,4",
            },
        )
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">\n'
            "<defs>\n"
            '  <linearGradient id="rampGrad" x1="0%" y1="0%" x2="100%" y2="0%">\n'
            '    <stop offset="0%" stop-color="#1D4ED8"/>\n'
            '    <stop offset="100%" stop-color="#06B6D4"/>\n'
            "  </linearGradient>\n"
            '  <pattern id="dotPat" width="12" height="12" patternUnits="userSpaceOnUse" '
            'data-pptx-pattern="pct20" data-pptx-fg="#2563EB" data-pptx-bg="#FFFFFF">\n'
            '    <rect width="12" height="12" fill="#FFFFFF"/>\n'
            '    <circle cx="6" cy="6" r="2" fill="#2563EB"/>\n'
            "  </pattern>\n"
            "</defs>\n"
            f'<g id="hero-arrow" data-pptx-bounds="80 260 1120 80">{arrow}</g>\n'
            f'<g id="pat-block" data-pptx-bounds="80 400 320 80">{dotted_bar}</g>\n'
            f'<g id="arc-ring" data-pptx-bounds="920 120 220 220">{dashed_arc}</g>\n'
            "</svg>"
        )

        root = ET.fromstring(svg)
        self.assertEqual(validate_authored_preset_tree(root), [])

        with tempfile.TemporaryDirectory() as tmpdir:
            svg_path = Path(tmpdir) / "01_test.svg"
            svg_path.write_text(svg, encoding="utf-8")
            result = SVGQualityChecker().check_file(str(svg_path))
            self.assertEqual(result["errors"], [], result)
            self.assertEqual(result["warnings"], [], result)

            slide_xml = convert_svg_to_slide_shapes(
                svg_path,
                resource_root=Path(tmpdir),
            )[0]
            self.assertIn('prst="rightArrow"', slide_xml)
            self.assertIn("<a:gradFill", slide_xml)
            self.assertIn('prst="roundRect"', slide_xml)
            self.assertIn("<a:pattFill", slide_xml)
            self.assertIn('prst="arc"', slide_xml)
            self.assertIn("<a:custDash>", slide_xml)

    def test_preset_cli_accepts_gradient_fill_and_batch_dasharray(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = preset_shape_svg.main([
                "render",
                "rightArrow",
                "--id",
                "cli-arrow",
                "--frame",
                "40",
                "100",
                "600",
                "72",
                "--fill",
                "url(#gradA)",
                "--stroke",
                "none",
            ])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn('fill="url(#gradA)"', out.getvalue())

        batch_payload = json.dumps([
            {
                "preset": "arc",
                "id": "batch-arc",
                "frame": [100, 100, 200, 200],
                "fill": "none",
                "stroke": "url(#strokeGrad)",
                "stroke_width": 2,
                "stroke_dasharray": "8,4",
            },
        ])
        out = io.StringIO()
        err = io.StringIO()
        with (
            patch.object(preset_shape_svg, "read_utf8_stdin", return_value=batch_payload),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = preset_shape_svg.main(["render-batch", "--input", "-"])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn('stroke="url(#strokeGrad)"', out.getvalue())
        self.assertIn('stroke-dasharray="8,4"', out.getvalue())

    def test_preset_rejects_invalid_paint_or_dasharray(self) -> None:
        with self.assertRaises(ValueError):
            render_preset_shape_fragment(
                "rightArrow",
                (0, 0, 100, 60),
                element_id="bad-paint",
                style={"fill": "rgb(1,2,3)", "stroke": "none"},
            )
        for bad_dash in ("6", "6,0", "0 5", "6,,4", "0,0"):
            with self.subTest(bad_dash=bad_dash), self.assertRaises(ValueError):
                render_preset_shape_fragment(
                    "arc",
                    (0, 0, 100, 100),
                    element_id="bad-dash",
                    style={
                        "fill": "none",
                        "stroke": "#2563EB",
                        "stroke-width": "2",
                        "stroke-dasharray": bad_dash,
                    },
                )
        # Degenerate inner horizontal line preset rejects gradient stroke, allows gradient fill
        with self.assertRaises(ValueError):
            render_preset_shape_fragment(
                "flowChartSort",
                (0, 0, 200, 140),
                element_id="bad-grad-stroke",
                style={"fill": "none", "stroke": "url(#g)", "stroke-width": "2"},
            )
        ok_fill = render_preset_shape_fragment(
            "flowChartSort",
            (0, 0, 200, 140),
            element_id="ok-grad-fill",
            style={"fill": "url(#g)", "stroke": "#2563EB", "stroke-width": "2"},
        )
        self.assertIn('fill="url(#g)"', ok_fill)

    def test_partial_clip_falls_back_to_custgeom_and_meet_mismatch_blocks(self) -> None:
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "images").mkdir()
            img_path = root / "images" / "tall.png"
            Image.new("RGB", (100, 200), (80, 120, 180)).save(img_path)

            # Partial circle clip (r=49.99 on 100x100) + slice -> custGeom, 0 errors
            ok_svg = root / "01_ok.svg"
            ok_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">\n'
                '<defs><clipPath id="c1"><circle cx="150" cy="150" r="49.5"/></clipPath></defs>\n'
                '<g id="img-g" data-pptx-bounds="100 100 100 100">'
                '<image href="images/tall.png" x="100" y="100" width="100" height="100" '
                'preserveAspectRatio="xMidYMid slice" clip-path="url(#c1)"/>'
                "</g></svg>",
                encoding="utf-8",
            )
            res_ok = SVGQualityChecker().check_file(str(ok_svg))
            self.assertEqual(res_ok["errors"], [], res_ok)
            slide_xml = convert_svg_to_slide_shapes(ok_svg, resource_root=root)[0]
            self.assertIn("<a:custGeom>", slide_xml)

            # Same clip + meet on mismatched 100x200 image in 100x100 box -> blocked
            bad_svg = root / "02_bad.svg"
            bad_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">\n'
                '<defs><clipPath id="c2"><circle cx="150" cy="150" r="50"/></clipPath></defs>\n'
                '<g id="img-g" data-pptx-bounds="100 100 100 100">'
                '<image href="images/tall.png" x="100" y="100" width="100" height="100" '
                'preserveAspectRatio="xMidYMid meet" clip-path="url(#c2)"/>'
                "</g></svg>",
                encoding="utf-8",
            )
            res_bad = SVGQualityChecker().check_file(str(bad_svg))
            self.assertTrue(
                any("combines clip-path with preserveAspectRatio" in e for e in res_bad["errors"]),
                res_bad,
            )


class ShapeBooleanCliErgonomicsTests(unittest.TestCase):
    def test_render_accepts_dash_stdin_svg(self) -> None:
        svg_in = (
            '<svg xmlns="http://www.w3.org/2000/svg">'
            '<rect id="panel" x="80" y="180" width="480" height="280" fill="#214695" stroke="none"/>'
            '<circle id="cut" cx="560" cy="320" r="120" fill="#000000" stroke="none"/>'
            "</svg>"
        )
        out = io.StringIO()
        err = io.StringIO()
        with (
            patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=svg_in),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = shape_boolean_svg.main([
                "render",
                "-",
                "--operation",
                "subtract",
                "--source",
                "panel",
                "--source",
                "cut",
                "--id",
                "notched-panel",
            ])
        self.assertEqual(code, 0, err.getvalue())
        elem = ET.fromstring(out.getvalue().strip())
        self.assertEqual(elem.get("id"), "notched-panel")
        self.assertEqual(elem.get("fill"), "#214695")
        self.assertTrue((elem.get("d") or "").startswith("M "))

    def test_render_spec_single_preset_and_batch_wings(self) -> None:
        batch_spec = json.dumps([
            {
                "operation": "subtract",
                "id": "wing-left",
                "fill": "url(#wingGrad)",
                "stroke": "none",
                "operands": [
                    {"type": "rect", "frame": [80, 180, 480, 260], "rx": 12},
                    {"type": "circle", "cx": 560, "cy": 310, "r": 120},
                ],
            },
            {
                "operation": "subtract",
                "id": "notched-arrow",
                "fill": "#0F766E",
                "stroke": "none",
                "operands": [
                    {"type": "preset", "preset": "rightArrow", "frame": [100, 100, 400, 140]},
                    {"type": "circle", "cx": 160, "cy": 170, "r": 40},
                ],
            },
        ])
        out = io.StringIO()
        err = io.StringIO()
        with (
            patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=batch_spec),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = shape_boolean_svg.main(["render-spec", "--input", "-"])
        self.assertEqual(code, 0, err.getvalue())
        lines = [line for line in out.getvalue().strip().splitlines() if line.strip()]
        self.assertEqual(len(lines), 2)
        first = ET.fromstring(lines[0])
        second = ET.fromstring(lines[1])
        self.assertEqual(first.get("id"), "wing-left")
        self.assertEqual(first.get("fill"), "url(#wingGrad)")
        self.assertEqual(second.get("id"), "notched-arrow")
        self.assertEqual(second.get("fill"), "#0F766E")

    def test_render_spec_fragment_emits_indexed_paths_and_rejects_bad_input(self) -> None:
        frag_spec = json.dumps({
            "operation": "fragment",
            "id": "slice",
            "fill": "#2563EB",
            "operands": [
                {"type": "circle", "cx": 300, "cy": 300, "r": 120},
                {"type": "rect", "frame": [160, 280, 280, 40]},
            ],
        })
        out = io.StringIO()
        err = io.StringIO()
        with (
            patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=frag_spec),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = shape_boolean_svg.main(["render-spec", "--input", "-"])
        self.assertEqual(code, 0, err.getvalue())
        lines = [line for line in out.getvalue().strip().splitlines() if line.strip()]
        self.assertGreaterEqual(len(lines), 3)
        self.assertIn('id="slice-1"', lines[0])

        bad_out = io.StringIO()
        bad_err = io.StringIO()
        with (
            patch.object(
                shape_boolean_svg,
                "read_utf8_stdin",
                return_value=json.dumps({
                    "operation": "subtract",
                    "id": "bad",
                    "fill": "#2563EB",
                    "operands": [{"type": "unknown"}],
                }),
            ),
            redirect_stdout(bad_out),
            redirect_stderr(bad_err),
        ):
            bad_code = shape_boolean_svg.main(["render-spec", "--input", "-"])
        self.assertEqual(bad_code, 1)
        self.assertIn("Error:", bad_err.getvalue())

    def test_render_spec_batch_fragment_id_collision_and_strict_validation(self) -> None:
        overlap_ops = [
            {"type": "rect", "frame": [0, 0, 10, 10]},
            {"type": "rect", "frame": [5, 0, 10, 10]},
        ]
        # Both batch orders must reject fragment a-1 colliding with explicit a-1
        for batch in (
            [
                {"operation": "fragment", "id": "a", "fill": "#2563EB", "operands": overlap_ops},
                {"operation": "union", "id": "a-1", "fill": "#10B981", "operands": overlap_ops},
            ],
            [
                {"operation": "union", "id": "a-1", "fill": "#10B981", "operands": overlap_ops},
                {"operation": "fragment", "id": "a", "fill": "#2563EB", "operands": overlap_ops},
            ],
        ):
            out = io.StringIO()
            err = io.StringIO()
            with (
                patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=json.dumps(batch)),
                redirect_stdout(out),
                redirect_stderr(err),
            ):
                code = shape_boolean_svg.main(["render-spec", "--input", "-"])
            self.assertEqual(code, 1)
            self.assertIn("duplicate output id", err.getvalue())

        # Strict paint, null types, and unknown operand keys rejected cleanly
        invalid_specs = [
            {"operation": "union", "id": "x", "fill": "bogus", "operands": overlap_ops},
            {"operation": "union", "id": "x", "operands": overlap_ops},
            {"operation": "union", "id": "x", "fill": "none", "stroke": "none", "operands": overlap_ops},
            {"operation": "union", "id": "x", "fill": "#2563EB", "fill_opacity": "NaN", "operands": overlap_ops},
            {"operation": "union", "id": "x", "fill": "#2563EB", "stroke": "#111111", "stroke_width": -1, "operands": overlap_ops},
            {"operation": "union", "id": None, "fill": "#2563EB", "operands": overlap_ops},
            {"operation": "union", "id": "x", "fill": "#2563EB", "operands": [
                {"type": "rect", "frame": [0, 0, None, 10]},
                {"type": "rect", "frame": [5, 0, 10, 10]},
            ]},
            {"operation": "union", "id": "x", "fill": "#2563EB", "operands": [
                {"type": "rect", "frame": [0, 0, 10, 10], "typo": 1},
                {"type": "rect", "frame": [5, 0, 10, 10]},
            ]},
        ]
        for spec in invalid_specs:
            with self.subTest(spec=spec):
                out = io.StringIO()
                err = io.StringIO()
                with (
                    patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=json.dumps(spec)),
                    redirect_stdout(out),
                    redirect_stderr(err),
                ):
                    code = shape_boolean_svg.main(["render-spec", "--input", "-"])
                self.assertEqual(code, 1)
                self.assertIn("Error:", err.getvalue())

        # Integer-valued float adjustment on preset operand works cleanly
        ok_float_adj = json.dumps({
            "operation": "subtract",
            "id": "adj-ok",
            "fill": "#2563EB",
            "operands": [
                {"type": "preset", "preset": "rightArrow", "frame": [0, 0, 200, 100], "adjustments": {"adj1": 25000.0}},
                {"type": "circle", "cx": 40, "cy": 50, "r": 15},
            ],
        })
        out = io.StringIO()
        err = io.StringIO()
        with (
            patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=ok_float_adj),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = shape_boolean_svg.main(["render-spec", "--input", "-"])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn('id="adj-ok"', out.getvalue())
