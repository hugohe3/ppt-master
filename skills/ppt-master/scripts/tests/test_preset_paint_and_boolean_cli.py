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
from pptx_to_svg.preset_shorthand import expand_preset_shorthands_in_svg_text  # noqa: E402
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
    def test_miter_limit_is_exact_across_both_boolean_cli_inputs(self) -> None:
        raw = (
            '{"operation":"union","id":"result","stroke":"#123456","stroke_miterlimit":LIMIT,'
            '"operands":[{"type":"rect","frame":[10.5,20,80.5,80]},'
            '{"type":"rect","frame":[60,20,80,80]}]}'
        )
        xml = (
            '<svg stroke="#123456" stroke-miterlimit="8">'
            '<rect id="a" width="80" height="80"/><rect id="b" x="10" width="80" height="80"/></svg>'
        )
        for limit in ("1.1234549", "0.999999999999999999", "21474.83647000000001", "1e" + "9" * 32):
            for source, argv in (
                (raw.replace("LIMIT", limit), ["render-spec", "--input", "-"]),
                (xml, ["render", "-", "--operation", "union", "--source", "a", "--source", "b",
                       "--id", "result", "--stroke-miterlimit", limit]),
            ):
                with self.subTest(command=argv[0], limit=limit):
                    out, err = io.StringIO(), io.StringIO()
                    with (
                        patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=source),
                        redirect_stdout(out),
                        redirect_stderr(err),
                    ):
                        status = shape_boolean_svg.main(argv)
                    if limit == "1.1234549":
                        self.assertEqual(status, 0, err.getvalue())
                        self.assertEqual(ET.fromstring(out.getvalue()).get("stroke-miterlimit"), limit)
                    else:
                        self.assertEqual(status, 1)
                        self.assertFalse(out.getvalue())
                        self.assertIn("Error:", err.getvalue())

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


class PresetHumanUnitsRotateAndScaleGuardTests(unittest.TestCase):
    def _preset_cli(self, *args: str, status: int = 0) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(preset_shape_svg.main(args), status, err.getvalue())
        if status:
            self.assertEqual(out.getvalue(), "")
            return err.getvalue()
        return out.getvalue()

    def test_unknown_presets_suggest_canonical_names_without_rendering(self) -> None:
        for command, args in (("describe", ()), ("render", ("--id", "arc", "--frame", "0 0 100 100"))):
            for name, suggestion in (("blockarc", "blockArc"), ("circluarArrow", "circularArrow")):
                with self.subTest(command=command, name=name):
                    error = self._preset_cli(command, name, *args, status=1)
                    self.assertIn(f"Unknown DrawingML preset: {name!r}", error)
                    self.assertIn(f"Did you mean {suggestion!r}?", error)
            error = self._preset_cli(command, "zzzzzzz", *args, status=1)
            self.assertNotIn("Did you mean", error)

    def test_packed_frames_match_four_numbers_in_describe_and_render(self) -> None:
        for args in (("describe", "blockArc", "--compact"),
                     ("render", "blockArc", "--id", "arc", "--fill", "#2563EB")):
            expected = self._preset_cli(*args, "--frame", "500", "220", "380", "380")
            for frame in ("500 220 380 380", "500,220,380,380", "500, 220, 380, 380"):
                with self.subTest(args=args, frame=frame):
                    self.assertEqual(self._preset_cli(*args, "--frame", frame), expected)
            for bad in ("0 0 0 380", "0,0,380,inf"):
                with self.subTest(args=args, bad=bad):
                    self.assertIn("frame", self._preset_cli(*args, "--frame", bad, status=1))
        connector = self._preset_cli("render", "--frame", "-10,20,380,0", "straightConnector1",
                                     "--id", "link", "--object-kind", "connector", "--stroke", "#123456")
        self.assertEqual(ET.fromstring(connector).get("data-pptx-frame"), "-10 20 380 0")

    def test_invalid_adjustments_fail_identically_with_and_without_frame(self) -> None:
        frame = ("--frame", "500 220 380 380")
        for value, hint in (("0.33", "integer coordinate"), ("val 0.33", "integer coordinate"),
                            ("1e-3", "integer coordinate"), ("99999999999999999", "OOXML coordinate range")):
            adjust = ("--adjust", f"adj3={value}")
            with self.subTest(value=value):
                error = self._preset_cli("render", "blockArc", *frame, "--id", "arc", "--fill", "#123456",
                                         *adjust, status=1)
                self.assertEqual(self._preset_cli("describe", "blockArc", *adjust, status=1), error)
                self.assertEqual(self._preset_cli("describe", "blockArc", *frame, *adjust, status=1), error)
                self.assertIn(hint, error)
                if hint == "integer coordinate":
                    for unit in ("33%", "222deg", "val 33000"):
                        self.assertIn(unit, error)

    def test_raw_integer_adjustments_survive_shorthand_copy(self) -> None:
        payload = json.loads(self._preset_cli("describe", "blockArc", "--adjust", "adj1=222deg",
                                              "--adjust", "adj3=33"))
        self.assertEqual(payload["data-pptx-adj"], "adj1=222deg; adj3=33")
        by_name = {item["name"]: item for item in payload["adjustments"]}
        self.assertEqual(by_name["adj3"]["formula"], "val 33")
        self.assertEqual(by_name["adj3"]["evaluated_human"], "0.033%")
        self.assertEqual(by_name["adj1"]["evaluated_human"], "222deg")
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400">'
               '<g id="arc" data-pptx-preset="blockArc" data-pptx-frame="0 0 380 380" '
               f'data-pptx-adj="{payload["data-pptx-adj"]}" stroke="#2563EB"/></svg>')
        expanded, _, _ = expand_preset_shorthands_in_svg_text(svg)
        group = ET.fromstring(expanded)[0]
        self.assertEqual(group.get("data-pptx-av-adj3"), "val 33")
        self.assertEqual(group.get("data-pptx-av-adj1"), "val 13320000")

    def test_preset_human_units_deg_pct_and_rotate_roundtrip_native(self) -> None:
        arc_frag = render_preset_shape_fragment(
            "blockArc",
            (200, 120, 240, 240),
            adjustments={"adj1": "-90deg", "adj2": "180deg", "adj3": "25%"},
            element_id="arc-rot",
            style={"fill": "#1D4ED8", "stroke": "none"},
            rotate=45,
        )
        self.assertIn('data-pptx-av-adj1="val -5400000"', arc_frag)
        self.assertIn('data-pptx-av-adj2="val 10800000"', arc_frag)
        self.assertIn('data-pptx-av-adj3="val 25000"', arc_frag)
        self.assertIn('transform="rotate(45 320 240)"', arc_frag)

        # Teardrop supports >100% ratios (e.g. 200% = val 200000) without clamping
        drop_frag = render_preset_shape_fragment(
            "teardrop",
            (520, 140, 160, 160),
            adjustments={"adj": "200%"},
            element_id="petal-200",
            style={"fill": "#0F766E", "stroke": "none"},
            rotate=-30,
        )
        self.assertIn('data-pptx-av-adj="val 200000"', drop_frag)
        self.assertIn('transform="rotate(-30 600 220)"', drop_frag)

        # Also accept "val 90deg" / "val 32%" through CLI render and render-batch
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = preset_shape_svg.main([
                "render", "blockArc", "--id", "cli-arc",
                "--frame", "100", "100", "200", "200",
                "--fill", "#2563EB", "--rotate", "30",
                "--adjust", "adj1=val 90deg", "--adjust", "adj3=val 32%",
            ])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn('data-pptx-av-adj1="val 5400000"', out.getvalue())
        self.assertIn('data-pptx-av-adj3="val 32000"', out.getvalue())
        self.assertIn('transform="rotate(30 200 200)"', out.getvalue())

        batch_payload = json.dumps([{
            "preset": "teardrop",
            "id": "batch-drop",
            "frame": [100, 100, 120, 120],
            "fill": "#B45309",
            "rotate": 60,
            "adjustments": {"adj": "150%"},
        }])
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(preset_shape_svg, "read_utf8_stdin", return_value=batch_payload),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = preset_shape_svg.main(["render-batch", "--input", "-"])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn('data-pptx-av-adj="val 150000"', out.getvalue())
        self.assertIn('transform="rotate(60 160 160)"', out.getvalue())

        # Full checker + PPTX export produces native prstGeom + rot xfrm
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">\n'
            f'<g id="g-arc" data-pptx-bounds="140 60 360 360">{arc_frag}</g>\n'
            f'<g id="g-drop" data-pptx-bounds="480 100 240 240">{drop_frag}</g>\n'
            "</svg>"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            svg_path = Path(tmpdir) / "01_units.svg"
            svg_path.write_text(svg, encoding="utf-8")
            result = SVGQualityChecker().check_file(str(svg_path))
            self.assertEqual(result["errors"], [], result)
            slide_xml = convert_svg_to_slide_shapes(
                svg_path, resource_root=Path(tmpdir)
            )[0]
            self.assertIn('prst="blockArc"', slide_xml)
            self.assertIn('rot="2700000"', slide_xml)
            self.assertIn('prst="teardrop"', slide_xml)
            self.assertIn('val 200000', slide_xml)

        # Malformed units and invalid rotate fail closed
        for bad_adj in ("abcdeg", "NaN%", "25%%"):
            with self.subTest(bad_adj=bad_adj), self.assertRaises(ValueError):
                render_preset_shape_fragment(
                    "blockArc",
                    (0, 0, 200, 200),
                    adjustments={"adj1": bad_adj},
                    element_id="bad-unit",
                    style={"fill": "#2563EB", "stroke": "none"},
                )
        for bad_rot in (True, float("nan"), float("inf")):
            with self.subTest(bad_rot=bad_rot), self.assertRaises(ValueError):
                render_preset_shape_fragment(
                    "chevron",
                    (0, 0, 200, 100),
                    element_id="bad-rot",
                    style={"fill": "#2563EB", "stroke": "none"},
                    rotate=bad_rot,
                )

    def test_preset_describe_emits_unit_hints_human_defaults_and_evaluated_values(self) -> None:
        payload = json.loads(self._preset_cli("describe", "blockArc", "--compact"))
        by_name = {entry["name"]: entry for entry in payload["adjustments"]}
        self.assertIn("adj3=val 25000", payload["data-pptx-adj"])
        self.assertEqual(by_name["adj1"]["unit_hint"], "angle (deg or 60000/deg)")
        self.assertEqual(by_name["adj1"]["default_human"], "180deg")
        self.assertEqual(by_name["adj3"]["unit_hint"], "ratio (% or 100000=100%)")
        self.assertEqual(by_name["adj3"]["default_human"], "25%")

        payload2 = json.loads(self._preset_cli(
            "describe", "blockArc", "--compact", "--adjust", "adj1=90deg", "--adjust", "adj3=20%",
        ))
        by_name2 = {entry["name"]: entry for entry in payload2["adjustments"]}
        self.assertEqual(by_name2["adj1"]["formula"], "val 5400000")
        self.assertEqual(by_name2["adj1"]["default_formula"], "val 10800000")
        self.assertEqual(by_name2["adj1"]["evaluated_value"], 5400000)
        self.assertEqual(by_name2["adj1"]["evaluated_human"], "90deg")
        self.assertEqual(by_name2["adj3"]["formula"], "val 20000")
        self.assertEqual(by_name2["adj3"]["evaluated_value"], 20000)
        self.assertEqual(by_name2["adj3"]["evaluated_human"], "20%")
        self.assertEqual(payload2["data-pptx-adj"], "adj1=90deg; adj3=20%")

    def test_nonuniform_scale_on_aspect_sensitive_preset_checker_and_custgeom_fallback(self) -> None:
        chev = render_preset_shape_fragment(
            "chevron",
            (100, 100, 300, 120),
            element_id="chev-stretched",
            style={"fill": "#2563EB", "stroke": "none"},
        )
        bad_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">\n'
            f'<g id="wrap" transform="scale(2 1)">{chev}</g>\n'
            "</svg>"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            svg_path = Path(tmpdir) / "01_stretched.svg"
            svg_path.write_text(bad_svg, encoding="utf-8")
            result = SVGQualityChecker().check_file(str(svg_path))
            self.assertTrue(
                any("non-uniform scale" in err for err in result["errors"]),
                result["errors"],
            )
            # Direct conversion falls back cleanly to lossless custGeom instead of distorted prstGeom
            slide_xml = convert_svg_to_slide_shapes(
                svg_path, resource_root=Path(tmpdir)
            )[0]
            self.assertNotIn('prst="chevron"', slide_xml)
            self.assertIn("<a:custGeom>", slide_xml)

            # Pure reflection (scale(-1 1)) and center rotation stay native prstGeom with 0 errors
            chev_ok = render_preset_shape_fragment(
                "chevron",
                (100, 100, 300, 120),
                element_id="chev-ok",
                style={"fill": "#2563EB", "stroke": "none"},
                rotate=15,
            )
            ok_svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">\n'
                f'<g id="flip" transform="translate(800 0) scale(-1 1)">{chev_ok}</g>\n'
                "</svg>"
            )
            ok_path = Path(tmpdir) / "02_ok.svg"
            ok_path.write_text(ok_svg, encoding="utf-8")
            ok_res = SVGQualityChecker().check_file(str(ok_path))
            self.assertEqual(ok_res["errors"], [], ok_res)
            ok_xml = convert_svg_to_slide_shapes(
                ok_path, resource_root=Path(tmpdir)
            )[0]
            self.assertIn('prst="chevron"', ok_xml)


class ShapeBooleanPartitionSharedAndRotateTests(unittest.TestCase):
    def test_partition_drops_outer_cutter_tails_supports_exclude_cutters_and_fills(self) -> None:
        triangle = {"type": "polygon", "points": [[400, 100], [600, 500], [200, 500]]}
        wide_bar = {"type": "rect", "frame": [100, 280, 600, 40]}

        # Compare fragment (5 pieces: 3 inside + 2 protruding bar tails) vs partition (3 inside)
        out_f, err_f = io.StringIO(), io.StringIO()
        with (
            patch.object(
                shape_boolean_svg,
                "read_utf8_stdin",
                return_value=json.dumps({
                    "operation": "fragment",
                    "id": "frag",
                    "fill": "#2563EB",
                    "operands": [triangle, wide_bar],
                }),
            ),
            redirect_stdout(out_f),
            redirect_stderr(err_f),
        ):
            self.assertEqual(shape_boolean_svg.main(["render-spec", "--input", "-"]), 0, err_f.getvalue())
        self.assertEqual(len([l for l in out_f.getvalue().splitlines() if l.strip()]), 5)

        out_p, err_p = io.StringIO(), io.StringIO()
        with (
            patch.object(
                shape_boolean_svg,
                "read_utf8_stdin",
                return_value=json.dumps({
                    "operation": "partition",
                    "id": "part",
                    "fills": ["#0D47A1", "#1976D2", "#42A5F5"],
                    "operands": [triangle, wide_bar],
                }),
            ),
            redirect_stdout(out_p),
            redirect_stderr(err_p),
        ):
            self.assertEqual(shape_boolean_svg.main(["render-spec", "--input", "-"]), 0, err_p.getvalue())
        part_lines = [l for l in out_p.getvalue().splitlines() if l.strip()]
        self.assertEqual(len(part_lines), 3)
        elems = [ET.fromstring(line) for line in part_lines]
        self.assertEqual([e.get("id") for e in elems], ["part-1", "part-2", "part-3"])
        self.assertEqual([e.get("fill") for e in elems], ["#0D47A1", "#1976D2", "#42A5F5"])

        # exclude_cutters=True with 3 gap bars yields 4 gapped pyramid tiers top-to-bottom
        pyramid_spec = {
            "operation": "partition",
            "id": "tier",
            "exclude_cutters": True,
            "fills": ["#0D47A1", "#1976D2", "#42A5F5", "#90CAF9"],
            "operands": [
                triangle,
                {"type": "rect", "frame": [100, 195, 600, 10]},
                {"type": "rect", "frame": [100, 295, 600, 10]},
                {"type": "rect", "frame": [100, 395, 600, 10]},
            ],
        }
        out_t, err_t = io.StringIO(), io.StringIO()
        with (
            patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=json.dumps(pyramid_spec)),
            redirect_stdout(out_t),
            redirect_stderr(err_t),
        ):
            self.assertEqual(shape_boolean_svg.main(["render-spec", "--input", "-"]), 0, err_t.getvalue())
        tier_elems = [ET.fromstring(l) for l in out_t.getvalue().splitlines() if l.strip()]
        self.assertEqual([e.get("id") for e in tier_elems], ["tier-1", "tier-2", "tier-3", "tier-4"])
        self.assertEqual([e.get("fill") for e in tier_elems], ["#0D47A1", "#1976D2", "#42A5F5", "#90CAF9"])

        # CLI render --operation partition --exclude-cutters via stdin SVG
        svg_in = (
            '<svg xmlns="http://www.w3.org/2000/svg">'
            '<polygon id="tri" points="400,100 600,500 200,500" fill="#1D4ED8"/>'
            '<rect id="gap" x="100" y="290" width="600" height="20" fill="#000000"/>'
            "</svg>"
        )
        out_cli, err_cli = io.StringIO(), io.StringIO()
        with (
            patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=svg_in),
            redirect_stdout(out_cli),
            redirect_stderr(err_cli),
        ):
            code = shape_boolean_svg.main([
                "render", "-", "--operation", "partition", "--exclude-cutters",
                "--source", "tri", "--source", "gap", "--id", "cli-tier",
            ])
        self.assertEqual(code, 0, err_cli.getvalue())
        cli_elems = [ET.fromstring(l) for l in out_cli.getvalue().splitlines() if l.strip()]
        self.assertEqual([e.get("id") for e in cli_elems], ["cli-tier-1", "cli-tier-2"])

        # Invalid option combinations fail closed
        for bad_spec in (
            {"operation": "subtract", "id": "x", "fill": "#2563EB", "exclude_cutters": True, "operands": [triangle, wide_bar]},
            {"operation": "union", "id": "x", "fills": ["#2563EB"], "operands": [triangle, wide_bar]},
            {"operation": "partition", "id": "x", "fills": ["none"], "stroke": "none", "operands": [triangle, wide_bar]},
        ):
            with self.subTest(bad_spec=bad_spec):
                out_b, err_b = io.StringIO(), io.StringIO()
                with (
                    patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=json.dumps(bad_spec)),
                    redirect_stdout(out_b),
                    redirect_stderr(err_b),
                ):
                    self.assertEqual(shape_boolean_svg.main(["render-spec", "--input", "-"]), 1)

    def test_shared_operands_and_center_rotate_across_operand_types(self) -> None:
        wrapper = {
            "shared": {
                "hub": {"type": "circle", "cx": 640, "cy": 360, "r": 120},
                "gap": {"type": "rect", "frame": [460, 354, 360, 12]},
            },
            "items": [
                {
                    "operation": "subtract",
                    "id": "wing-l",
                    "fill": "#1D4ED8",
                    "operands": [
                        {"type": "rect", "frame": [220, 260, 420, 200], "rx": 12},
                        {"$ref": "hub"},
                    ],
                },
                {
                    "operation": "subtract",
                    "id": "wing-r",
                    "fill": "#0F766E",
                    "operands": [
                        {"type": "rect", "frame": [640, 260, 420, 200], "rx": 12},
                        {"$ref": "hub"},
                    ],
                },
                {
                    "operation": "partition",
                    "id": "ring-q",
                    "exclude_cutters": True,
                    "fills": ["#0D47A1", "#1976D2", "#42A5F5", "#90CAF9"],
                    "operands": [
                        {
                            "type": "preset",
                            "preset": "donut",
                            "frame": [490, 210, 300, 300],
                            "adjustments": {"adj": "22%"},
                        },
                        {"$ref": "gap"},
                        {"$ref": "gap", "rotate": 90},
                    ],
                },
                {
                    "operation": "union",
                    "id": "rot-combo",
                    "fill": "#B45309",
                    "operands": [
                        {"type": "ellipse", "cx": 300, "cy": 300, "rx": 90, "ry": 35, "rotate": 45},
                        {"type": "polygon", "points": [[260, 240], [340, 240], [340, 360], [260, 360]], "rotate": 30},
                        {"type": "path", "d": "M 240 280 L 360 280 L 360 320 L 240 320 Z", "rotate": -45},
                    ],
                },
            ],
        }
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=json.dumps(wrapper)),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = shape_boolean_svg.main(["render-spec", "--input", "-"])
        self.assertEqual(code, 0, err.getvalue())
        elems = [ET.fromstring(l) for l in out.getvalue().splitlines() if l.strip()]
        ids = [e.get("id") for e in elems]
        self.assertEqual(
            ids,
            ["wing-l", "wing-r", "ring-q-1", "ring-q-2", "ring-q-3", "ring-q-4", "rot-combo"],
        )

        # Reject simultaneous rotate + transform, unknown $ref, and nested $ref in shared
        bad_wrappers = [
            {
                "operation": "union",
                "id": "both-rot-tf",
                "fill": "#2563EB",
                "operands": [
                    {"type": "rect", "frame": [0, 0, 100, 50], "rotate": 15, "transform": "translate(10 0)"},
                    {"type": "circle", "cx": 50, "cy": 25, "r": 20},
                ],
            },
            {
                "shared": {"a": {"type": "circle", "cx": 0, "cy": 0, "r": 10}},
                "items": [{
                    "operation": "union",
                    "id": "missing-ref",
                    "fill": "#2563EB",
                    "operands": [{"$ref": "nope"}, {"type": "circle", "cx": 0, "cy": 0, "r": 10}],
                }],
            },
            {
                "shared": {"a": {"$ref": "b"}},
                "items": [{
                    "operation": "union",
                    "id": "nested-ref",
                    "fill": "#2563EB",
                    "operands": [{"type": "rect", "frame": [0, 0, 20, 20]}, {"type": "circle", "cx": 10, "cy": 10, "r": 8}],
                }],
            },
        ]
        for bad in bad_wrappers:
            with self.subTest(bad=bad):
                out_b, err_b = io.StringIO(), io.StringIO()
                with (
                    patch.object(shape_boolean_svg, "read_utf8_stdin", return_value=json.dumps(bad)),
                    redirect_stdout(out_b),
                    redirect_stderr(err_b),
                ):
                    self.assertEqual(shape_boolean_svg.main(["render-spec", "--input", "-"]), 1)
