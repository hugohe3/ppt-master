#!/usr/bin/env python3
"""
PPT Master - Tests for Declarative Preset Shorthand Expansion

Verify inline ``data-pptx-preset`` shorthands across ``preset_shorthand.py``,
``preset_shape_svg.py expand``, ``svg_quality_checker.py``, ``svg_to_pptx``,
and ``svg_editor/server.py`` Live Preview.

Usage:
    python3 -m unittest tests.test_preset_shorthand

Dependencies:
    Standard library unittest plus local PPT Master script modules (Flask for
    Live Preview route tests when installed).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import finalize_svg  # noqa: E402
import preset_shape_svg  # noqa: E402
import stamp_native_fallbacks  # noqa: E402
import svg_draft  # noqa: E402
import svg_write_guard  # noqa: E402
from pptx_shapes import svg_native_fallback_fingerprint  # noqa: E402
from pptx_shapes.models import EvaluatedTextRectangle  # noqa: E402
from pptx_to_svg import preset_shorthand  # noqa: E402
from pptx_to_svg.preset_authoring import (  # noqa: E402
    materialize_compact_authored_preset_tree,
    validate_authored_preset_tree,
)
from pptx_to_svg.preset_shorthand import (  # noqa: E402
    expand_preset_shorthands_in_file,
    expand_preset_shorthands_in_svg_text,
    find_preset_shorthands,
)
from resource_paths import svg_data_uri_payload_error, svg_image_payload_error  # noqa: E402
from stamp_native_fallbacks import NativeFallbackStampError, stamp_file  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx.drawingml.converter import (  # noqa: E402
    SvgNativeConversionError,
    convert_svg_to_slide_shapes,
)
from svg_to_pptx.shape_boolean import (  # noqa: E402
    render_boolean_svg_fragments,
    render_boolean_svg_fragments_from_xml,
)
from svg_write_guard import SvgWriteConflict, guarded_svg_replace  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
BADGE = '<rect id="tag" data-pptx-preset="chevron" width="100" height="50" fill="#123456"/>'
CLIP = '<clipPath id="cut" data-pptx-preset="hexagon" data-pptx-frame="0 0 100 50"/>'


def _base_svg(body: str, *, defs: str = "") -> str:
    defs_block = f"  <defs>\n{defs}\n  </defs>\n" if defs else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" width="1280" height="720">\n'
        f"{defs_block}"
        "  <!-- Preserve top comment -->\n"
        '  <rect id="bg" x="0" y="0" width="1280" height="720" fill="#F5F1E8"/>\n'
        f"{body}\n"
        "</svg>\n"
    )


class PresetShorthandUnitTests(unittest.TestCase):
    def test_framed_group_matches_rect_on_disk_and_in_preview(self) -> None:
        group = '<g id="tag" data-pptx-preset="chevron" data-pptx-frame="0 0 100 50" fill="#123456"/>'
        expected, _, _ = expand_preset_shorthands_in_svg_text(_base_svg(BADGE))
        actual, stats, _ = expand_preset_shorthands_in_svg_text(_base_svg(group))
        self.assertEqual(actual, expected)
        self.assertEqual(stats.shapes, 1)
        preview, warnings = preset_shorthand.prepare_preview_presets(ET.fromstring(_base_svg(group)))
        self.assertEqual(warnings, [])
        atom, = preview.values()
        self.assertEqual((atom.get("id"), atom.get("data-pptx-prst")), ("tag", "chevron"))

    def test_shape_clip_connector_and_comments_expand_cleanly(self) -> None:
        svg = _base_svg(
            defs=(
                '    <linearGradient id="g1" x1="0" y1="0" x2="1" y2="0">'
                '<stop offset="0%" stop-color="#1E2421"/>'
                '<stop offset="100%" stop-color="#C45A3B"/>'
                "</linearGradient>\n"
                '    <marker id="tip" viewBox="0 0 10 10" refX="8" refY="5" '
                'markerWidth="6" markerHeight="6" orient="auto">'
                '<path d="M0,0 L10,5 L0,10 Z" fill="#C45A3B"/>'
                "</marker>\n"
                '    <clipPath id="arch-clip" data-pptx-preset="round2SameRect" '
                'data-pptx-frame="80 120 420 500" data-pptx-adj="adj1=35%; adj2=0%"/>'
            ),
            body=(
                '  <!-- <rect data-pptx-preset="chevron" x="0" y="0" width="50" height="20" fill="#000000"/> -->\n'
                '  <rect id="step1" data-pptx-preset="chevron" x="100" y="240" width="220" height="64" '
                'fill="url(#g1)" data-pptx-adj="adj=25%" data-pptx-role="page-frame"/>\n'
                '  <rect data-pptx-preset="snip1Rect" x="340" y="240" width="180" height="64" '
                'fill="#C45A3B" data-pptx-rotate="15" data-pptx-shape-name="Badge"/>\n'
                '  <rect id="conn1" data-pptx-preset="bentConnector3" x="540" y="260" width="160" height="80" '
                'stroke="#C45A3B" stroke-width="2" marker-end="url(#tip)"/>\n'
                '  <g id="note" data-doc="literal data-pptx-preset=ignored"/>'
            ),
        )
        expanded, stats, warnings = expand_preset_shorthands_in_svg_text(svg)
        self.assertEqual(warnings, [])
        self.assertEqual(stats.shapes, 3)
        self.assertEqual(stats.clips, 1)
        connector = next(item for item in stats.items if item["id"] == "conn1")
        self.assertIsNone(connector["text_rect_px"])
        self.assertIn("<!-- Preserve top comment -->", expanded)
        self.assertIn('<!-- <rect data-pptx-preset="chevron"', expanded)
        self.assertIn('data-doc="literal data-pptx-preset=ignored"', expanded)

        root = ET.fromstring(expanded)
        self.assertEqual(validate_authored_preset_tree(root), [])

        # Verify explicit id, auto id, connector kind, template attr, and clipPath
        ns = {"svg": "http://www.w3.org/2000/svg"}
        step1 = root.find('.//svg:g[@id="step1"]', ns)
        self.assertIsNotNone(step1)
        self.assertEqual(step1.get("data-pptx-authoring"), "preset")
        self.assertEqual(step1.get("data-pptx-prst"), "chevron")
        self.assertEqual(step1.get("data-pptx-role"), "page-frame")

        auto_snip = root.find('.//svg:g[@id="preset-snip1Rect-1"]', ns)
        self.assertIsNotNone(auto_snip)
        self.assertEqual(auto_snip.get("data-pptx-shape-name"), "Badge")
        self.assertIn("rotate(15 ", auto_snip.get("transform", ""))

        conn1 = root.find('.//svg:g[@id="conn1"]', ns)
        self.assertIsNotNone(conn1)
        self.assertEqual(conn1.get("data-pptx-object"), "connector")
        self.assertEqual(conn1.get("fill"), "none")

        clip = root.find('.//svg:clipPath[@id="arch-clip"]', ns)
        self.assertIsNotNone(clip)
        self.assertIsNone(clip.get("data-pptx-preset"))
        self.assertEqual(len(list(clip)), 1)
        self.assertTrue((clip[0].get("d") or "").startswith("M "))

        # Idempotent second pass
        expanded2, stats2, _ = expand_preset_shorthands_in_svg_text(expanded)
        self.assertEqual(stats2.total, 0)
        self.assertEqual(expanded2, expanded)

    def test_paired_tags_center_transform_and_auto_id_collision_avoidance(self) -> None:
        svg = _base_svg(
            defs=(
                '    <clipPath id="c-pair" data-pptx-preset="hexagon" '
                'x="60" y="60" width="200" height="200">\n    </clipPath>'
            ),
            body=(
                '  <rect id="preset-chevron-1" x="0" y="0" width="10" height="10" fill="#111111"/>\n'
                '  <rect data-pptx-preset="chevron" data-pptx-frame="100 100 200 80" '
                'fill="#2563EB" transform="rotate(30 200 140)" data-pptx-av-adj="20%"></rect>'
            ),
        )
        expanded, stats, _ = expand_preset_shorthands_in_svg_text(svg)
        self.assertEqual(stats.shapes, 1)
        self.assertEqual(stats.clips, 1)
        root = ET.fromstring(expanded)
        self.assertEqual(validate_authored_preset_tree(root), [])
        ns = {"svg": "http://www.w3.org/2000/svg"}
        self.assertIsNotNone(root.find('.//svg:g[@id="preset-chevron-2"]', ns))

    def test_auto_id_skips_dangling_local_use_references(self) -> None:
        svg = _base_svg(
            BADGE.replace(' id="tag"', "")
            + '<use href="#preset-chevron-1"/>'
            + '<use xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="#preset-chevron-2"/>'
        )
        expanded, stats, _ = expand_preset_shorthands_in_svg_text(svg)
        self.assertEqual(stats.shapes, 1)
        group = ET.fromstring(expanded).find(f"{{{SVG_NS}}}g")
        self.assertEqual(group.get("id"), "preset-chevron-3")
        preview, warnings = preset_shorthand.prepare_preview_presets(ET.fromstring(svg))
        self.assertEqual(warnings, [])
        self.assertEqual([node.get("id") for node in preview.values()], [group.get("id")])

    def test_rejects_invalid_shorthands_with_clear_errors(self) -> None:
        cases = [
            (
                "unsupported tag",
                '<path id="bad" data-pptx-preset="chevron" data-pptx-frame="0 0 100 50" fill="#111111"/>',
                "only on <rect>",
            ),
            (
                "group without a frame",
                '<g id="bad" data-pptx-preset="chevron" x="0" y="0" width="100" height="50" fill="#111111"/>',
                "requires data-pptx-frame",
            ),
            (
                "group without paint",
                '<g id="stage" data-pptx-preset="homePlate" data-pptx-frame="80 200 240 72"/>',
                "both fill and stroke set to none",
            ),
            (
                "non-empty shorthand",
                '<rect id="bad" data-pptx-preset="chevron" x="0" y="0" width="100" height="50" fill="#111111"><title>x</title></rect>',
                "must be empty",
            ),
            (
                "rx rejected",
                '<rect id="bad" data-pptx-preset="snip1Rect" x="0" y="0" width="100" height="50" rx="8" fill="#111111"/>',
                "rx/ry",
            ),
            (
                "opacity rejected",
                '<rect id="bad" data-pptx-preset="chevron" x="0" y="0" width="100" height="50" fill="#111111" opacity="0.5"/>',
                "fill-opacity/stroke-opacity",
            ),
            (
                "both frame and xywh",
                '<rect id="bad" data-pptx-preset="chevron" data-pptx-frame="0 0 100 50" x="0" y="0" width="100" height="50" fill="#111111"/>',
                "not both",
            ),
            (
                "off-center transform",
                '<rect id="bad" data-pptx-preset="chevron" x="100" y="100" width="200" height="80" fill="#111111" transform="rotate(30 0 0)"/>',
                "frame center",
            ),
            (
                "stroke-width without stroke",
                '<rect id="bad" data-pptx-preset="chevron" x="0" y="0" width="100" height="50" fill="#111111" stroke-width="2"/>',
                "non-none stroke",
            ),
            (
                "clip without id",
                '<clipPath data-pptx-preset="hexagon" data-pptx-frame="0 0 100 100"/>',
                "requires a unique id",
            ),
            (
                "clip with fill",
                '<clipPath id="c1" data-pptx-preset="hexagon" data-pptx-frame="0 0 100 100" fill="#111111"/>',
                "no paint or filter",
            ),
            (
                "unknown preset",
                '<rect id="bad" data-pptx-preset="notARealPreset" x="0" y="0" width="100" height="50" fill="#111111"/>',
                "Unknown DrawingML preset",
            ),
        ]
        for label, snippet, expected in cases:
            with self.subTest(label=label):
                svg = _base_svg(f"  {snippet}")
                with self.assertRaises(ValueError) as ctx:
                    expand_preset_shorthands_in_svg_text(svg)
                self.assertIn(expected, str(ctx.exception))


class PresetShorthandPipelineTests(unittest.TestCase):
    def test_cli_expand_checker_and_native_export_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "demo_proj"
            svg_dir = proj / "svg_output"
            img_dir = proj / "images"
            svg_dir.mkdir(parents=True)
            img_dir.mkdir(parents=True)
            # Minimal valid 4x4 PNG (pure stdlib)
            import struct, zlib
            def _chunk(ctype: bytes, data: bytes) -> bytes:
                return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)
            raw_scan = b"".join(b"\x00" + b"\x80\x60\x40" * 4 for _ in range(4))
            (img_dir / "sample.png").write_bytes(
                b"\x89PNG\r\n\x1a\n"
                + _chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
                + _chunk(b"IDAT", zlib.compress(raw_scan))
                + _chunk(b"IEND", b"")
            )
            slide = svg_dir / "01_cover.svg"
            slide.write_text(
                _base_svg(
                    defs=(
                        '    <clipPath id="arch" data-pptx-preset="round2SameRect" '
                        'data-pptx-frame="640 80 560 560" data-pptx-adj="adj1=30%;adj2=0%"/>'
                    ),
                    body=(
                        '  <rect id="badge" data-pptx-preset="snip1Rect" x="80" y="100" '
                        'width="220" height="48" fill="#C45A3B" data-pptx-adj="adj=22%"/>\n'
                        '  <image id="hero-img" href="../images/sample.png" x="640" y="80" '
                        'width="560" height="560" preserveAspectRatio="xMidYMid slice" clip-path="url(#arch)"/>\n'
                        '  <text x="100" y="132" font-family="Arial" font-size="22" fill="#FFFFFF">PRITZKER</text>'
                    ),
                ),
                encoding="utf-8",
            )

            # 1. Checker blocks unexpanded shorthand with actionable message
            checker = SVGQualityChecker()
            pre_res = checker.check_file(str(slide))
            self.assertFalse(pre_res["passed"])
            self.assertTrue(
                any("Unexpanded preset shorthand" in err for err in pre_res["errors"]),
                pre_res["errors"],
            )

            # 2. Direct svg_to_pptx conversion also rejects unexpanded shorthand
            with self.assertRaises(SvgNativeConversionError) as exc_info:
                convert_svg_to_slide_shapes(slide, resource_root=proj)
            self.assertIn("Unexpanded data-pptx-preset", str(exc_info.exception))

            # 3. CLI dry-run validates without mutating
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = preset_shape_svg.main(["expand", str(proj), "--dry-run", "--json"])
            self.assertEqual(rc, 0, err.getvalue())
            dry_payload = json.loads(out.getvalue())
            self.assertEqual(dry_payload["expanded"], 2)
            items = dry_payload["changed"][0]["items"]
            self.assertEqual(len(items), 2)
            shape_meta = next(item for item in items if item["kind"] == "shape")
            self.assertEqual(shape_meta["preset"], "snip1Rect")
            self.assertIn("text_rect_px", shape_meta)
            self.assertEqual(len(shape_meta["text_rect_px"]), 4)
            clip_meta = next(item for item in items if item["kind"] == "clip")
            self.assertNotIn("text_rect_px", clip_meta)
            self.assertIn("data-pptx-preset=", slide.read_text(encoding="utf-8"))

            # 4. Real expand mutates in place atomically
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = preset_shape_svg.main(["expand", str(proj)])
            self.assertEqual(rc, 0, err.getvalue())
            self.assertIn("[PRESET-EXPAND] files=1 changed=1 expanded=2 (shapes=1, clips=1)", out.getvalue())

            # 5. Checker passes cleanly after expand and reports 1 native preset + 1 shaped clip
            post_res = checker.check_file(str(slide))
            self.assertEqual(post_res["errors"], [])
            receipt = post_res["info"]["carrier_receipt"]
            self.assertEqual(receipt["geometry"]["preset_shapes"], 1)
            self.assertEqual(receipt["images"]["shaped_clips"], 1)

            # 6. Native DrawingML export emits real prstGeom="snip1Rect" and image custGeom clip
            slide_xml = convert_svg_to_slide_shapes(slide, resource_root=proj)[0]
            self.assertIn('prst="snip1Rect"', slide_xml)
            self.assertIn("<a:custGeom>", slide_xml)

            # 7. Second CLI expand is idempotent no-op
            out2 = io.StringIO()
            with redirect_stdout(out2):
                rc2 = preset_shape_svg.main(["expand", str(proj)])
            self.assertEqual(rc2, 0)
            self.assertIn("changed=0 expanded=0", out2.getvalue())

    def test_cli_expand_error_does_not_partially_write_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            svg_path = Path(tmp) / "01_bad.svg"
            original = _base_svg(
                '  <rect id="ok" data-pptx-preset="chevron" x="40" y="40" width="120" height="40" fill="#2563EB"/>\n'
                '  <rect id="bad" data-pptx-preset="nonexistent" x="40" y="100" width="120" height="40" fill="#2563EB"/>'
            )
            svg_path.write_text(original, encoding="utf-8")
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = preset_shape_svg.main(["expand", str(svg_path)])
            self.assertEqual(rc, 1)
            self.assertIn("Unknown DrawingML preset", err.getvalue())
            self.assertEqual(svg_path.read_text(encoding="utf-8"), original)

    def test_live_preview_expands_in_memory_and_blocks_direct_edit(self) -> None:
        try:
            import flask  # noqa: F401
        except ImportError:
            self.skipTest("Flask not installed")

        from svg_editor import server as svg_editor_server

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "live_proj"
            svg_dir = proj / "svg_output"
            svg_dir.mkdir(parents=True)
            slide = svg_dir / "01_live.svg"
            original = _base_svg(
                defs=(
                    '    <clipPath id="arch" data-pptx-preset="round2SameRect" '
                    'data-pptx-frame="640 80 560 560" data-pptx-adj="adj1=30%;adj2=0%"/>'
                ),
                body=(
                    '  <rect id="hero-tag" data-pptx-preset="chevron" x="80" y="100" '
                    'width="220" height="52" fill="#C45A3B"/>\n'
                    '  <rect id="bad-tag" data-pptx-preset="bogusPreset" x="80" y="200" '
                    'width="100" height="40" fill="#111111"/>'
                ),
            )
            slide.write_text(original, encoding="utf-8")

            app = svg_editor_server.create_app(proj, idle_timeout=0)
            client = app.test_client()

            resp = client.get("/api/slide/01_live.svg")
            self.assertEqual(resp.status_code, 200)
            payload = resp.get_json()
            # Valid shape & clip expanded in preview memory
            self.assertIn('data-pptx-authoring="preset"', payload["content"])
            self.assertIn('data-pptx-prst="chevron"', payload["content"])
            self.assertIn('<clipPath id="arch">', payload["content"])
            # Invalid shorthand surfaced as non-fatal warning
            self.assertTrue(
                any(w.get("preset") == "bogusPreset" for w in payload["warnings"]),
                payload["warnings"],
            )
            # Disk file remains untouched
            self.assertEqual(slide.read_text(encoding="utf-8"), original)

            # Direct edit against unexpanded shorthand is rejected cleanly (400)
            edit_resp = client.post(
                "/api/slide/01_live.svg/edit",
                json={
                    "source_digest": payload["source_digest"],
                    "element_id": "hero-tag",
                    "attrs": {"fill": "#000000"},
                },
            )
            self.assertEqual(edit_resp.status_code, 400)
            self.assertIn("preset_shape_svg.py expand", edit_resp.get_json()["error"])


class _ProjectCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.slide = self.project / "svg_output" / "01.svg"
        self.slide.parent.mkdir()


class PresetLayoutTests(_ProjectCase):
    def _cli_json(self, *args: str) -> dict:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = preset_shape_svg.main(list(args))
        self.assertEqual(code, 0, err.getvalue())
        return json.loads(out.getvalue())

    def _check_layout(self, preset, expected, *, degrees=0, transform=False, adj=None, frame=(10, 20, 200, 80)):
        drawing = svg_draft.Draft("part", 400, 300)
        with drawing.group("parent", tx=50, ty=80):
            bounds = drawing.preset(preset, *frame, rotate=degrees, stroke="#112233",
                                    adjustments={"adj": adj} if adj else None)
        self.assertEqual(bounds, expected)

        x, y, width, height = frame
        frame_text = " ".join(map(str, frame))
        center_rotation = f"rotate({degrees} {x + width / 2:g} {y + height / 2:g})"
        rotation = f'transform="{center_rotation}"' if transform else f'data-pptx-rotate="{degrees}"'
        adjustment = f'data-pptx-adj="adj={adj}"' if adj else ""
        self.slide.write_text(_base_svg(
            f'<g transform="translate(50 80)"><g id="stage" data-pptx-preset="{preset}" '
            f'data-pptx-frame="{frame_text}" {rotation} {adjustment} stroke="#112233"/></g>'
        ), encoding="utf-8")
        item, = self._cli_json("expand", str(self.slide), "--json")["changed"][0]["items"]
        args = ["describe", preset, "--frame", *map(str, frame)]
        if degrees:
            args.extend(["--rotate", str(degrees)])
        if adj:
            args.extend(["--adjust", f"adj={adj}"])
        if transform:
            args.append("--compact")
        described = self._cli_json(*args)
        self.assertEqual(item["text_rect_px"], list(expected) if expected else None)
        self.assertEqual(described["text_rectangle_px"],
                         dict(zip(("x", "y", "width", "height"), expected)) if expected else None)
        if degrees:
            self.assertEqual(item["transform"], center_rotation)
            self.assertEqual(item["transform"], described["transform"])
            self.assertEqual(item["text_corners_px"], described["text_corners_px"])
        return item, described

    def test_parent_local_rotated_text_bounds_and_connection_sites(self) -> None:
        self._check_layout("homePlate", (10, 20, 180, 80))
        item, described = self._check_layout("homePlate", (70, -40, 80, 180), degrees=90)
        self.assertEqual(item["text_corners_px"], [[150, -40], [150, 140], [70, 140], [70, -40]])
        self.assertIn((110, 160), [(p["x"], p["y"]) for p in described["connection_sites_px"]])
        self._check_layout("homePlate", (30, 20, 180, 80), degrees=180, transform=True)
        self._check_layout("homePlate", (11.01, -38.99, 183.85, 183.85), degrees=45, transform=True)
        self._check_layout("chevron", (70, -20, 80, 160), degrees=-90, adj="25%")

    def test_reference_rectangles_can_span_notches_and_holes(self) -> None:
        self._check_layout("chevron", (0, 0, 100, 100), frame=(0, 0, 100, 100))
        self._check_layout("donut", (39.29, 31.72, 141.42, 56.57))
        self._check_layout("blockArc", (10, 20, 200, 40))

    def test_describe_rotation_requires_a_frame_and_finite_degrees(self) -> None:
        for args in (["--rotate", "90"], ["--frame", "10", "20", "200", "80", "--rotate", "nan"]):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(args=args), redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(preset_shape_svg.main(["describe", "homePlate", *args]), 1)
                self.assertIn("rotate", err.getvalue())
                self.assertEqual(out.getvalue(), "")

    def test_label_preflight_then_expand_once(self) -> None:
        atom = '<g id="stage" data-pptx-preset="homePlate" data-pptx-frame="80 200 240 72" fill="#2563EB"/>'
        source = _base_svg(f'<g id="step" data-pptx-bounds="80 200 240 72">{atom}</g>')
        self.slide.write_text(source, encoding="utf-8")
        dry_run = self._cli_json("expand", str(self.slide), "--dry-run", "--json")
        self.assertEqual(self.slide.read_text(encoding="utf-8"), source)
        item, = dry_run["changed"][0]["items"]
        self.assertEqual(item["text_rect_px"], [80, 200, 222, 72])
        x, y, w, h = item["text_rect_px"]
        label = (f'<text x="{x + w / 2}" y="{y + h / 2}" text-anchor="middle" '
                 'font-family="Arial" font-size="22" fill="#FFFFFF">Review</text>')
        self.slide.write_text(source.replace(atom, atom + label), encoding="utf-8")
        expanded = self._cli_json("expand", str(self.slide), "--json")
        self.assertEqual(expanded["changed"], dry_run["changed"])
        self.assertEqual(self._cli_json("expand", str(self.slide), "--json")["changed"], [])
        native = convert_svg_to_slide_shapes(self.slide, resource_root=self.project)[0]
        self.assertIn('prst="homePlate"', native)
        self.assertIn("Review", native)

    def test_inverted_missing_and_nonfinite_rectangles_have_no_reference(self) -> None:
        for preset in ("pie", "chartX", "chartStar", "chartPlus"):
            with self.subTest(preset=preset):
                item, _ = self._check_layout(preset, None, degrees=45)
                self.assertIsNone(item["text_corners_px"])
        for right, bottom in ((0, 40), (-1, 40), (40, -1), (float("inf"), 40), (40, float("nan"))):
            rect = EvaluatedTextRectangle(0, 0, right, bottom)
            with self.subTest(rect=rect), patch("pptx_shapes.registry._evaluate_text_rectangle", return_value=rect):
                self._check_layout("homePlate", None)


class ShorthandFileTests(_ProjectCase):
    def _expand_cli(self, path: Path) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = preset_shape_svg.main(["expand", str(path), "--json"])
        return rc, out.getvalue(), err.getvalue()

    def test_offsets_ignore_literals_and_preserve_original_utf8_bytes(self) -> None:
        prefix = (
            f'\ufeff<svg xmlns="{SVG_NS}">\r\n'
            f'  <?example > {BADGE} ?>\r\n'
            f'  <!-- 文本 {BADGE} -->\n'
            f'  <metadata><![CDATA[{BADGE}]]></metadata>\r\n'
            '  <g data-doc="literal > data-pptx-preset=ignored">\r\n    '
        )
        suffix = '\r\n  </g><!-- leave me -->\n</svg>\r\n'
        for target in (BADGE, BADGE.replace("/>", ">\r\n    </rect>")):
            with self.subTest(target=target):
                self.slide.write_bytes((prefix + target + suffix).encode())
                self.assertEqual(expand_preset_shorthands_in_file(self.slide).shapes, 1)
                result = self.slide.read_bytes().decode()
                self.assertTrue(result.startswith(prefix))
                self.assertTrue(result.endswith(suffix))
                inserted = result[len(prefix):-len(suffix)]
                self.assertIn("\r\n    <path", inserted)
                self.assertNotIn("\n", inserted.replace("\r\n", ""))
                self.assertEqual(find_preset_shorthands(ET.fromstring(result)), [])
                self.assertEqual(expand_preset_shorthands_in_file(self.slide).total, 0)

    def test_inherited_local_and_foreign_namespaces(self) -> None:
        foreign = '<metadata><rect xmlns="urn:other" data-pptx-preset="unknown"/></metadata>'
        for root_start, target in (
            (f'<svg:svg xmlns:svg="{SVG_NS}">', BADGE.replace("<rect", "<svg:rect")),
            ('<svg>', BADGE.replace("<rect", f'<svg:rect xmlns:svg="{SVG_NS}"')),
            ('<svg>', BADGE.replace("<rect", f'<rect xmlns="{SVG_NS}"')),
        ):
            with self.subTest(target=target):
                close = "</svg:svg>" if root_start.startswith("<svg:") else "</svg>"
                clip = CLIP.replace("<clipPath", f'<s:clipPath xmlns:s="{SVG_NS}"')
                svg = root_start + foreign + target + clip + close
                result, stats, _ = expand_preset_shorthands_in_svg_text(svg)
                self.assertEqual((stats.shapes, stats.clips), (1, 1))
                self.assertIn(foreign, result)
                root = ET.fromstring(result)
                self.assertEqual(find_preset_shorthands(root), [])
                for name in ("g", "clipPath"):
                    self.assertIsNotNone(root.find(f"{{{SVG_NS}}}{name}/{{{SVG_NS}}}path"))

    def test_unqualified_and_foreign_metadata_are_not_presets(self) -> None:
        metadata = (
            '<metadata xmlns:m="urn:private">'
            '<rect xmlns="" data-pptx-preset="chevron" width="100" height="50"/>'
            '<g xmlns="" data-pptx-authoring="preset" data-pptx-frame="private"/>'
            '<m:g data-pptx-authoring="preset" data-pptx-prst="private"/>'
            '<m:rect data-pptx-authoring="other"/>'
            '</metadata>'
        )
        svg = _base_svg(metadata + BADGE)
        expanded, stats, _ = expand_preset_shorthands_in_svg_text(svg)
        self.assertEqual(stats.shapes, 1)
        self.assertIn(metadata, expanded)
        root = ET.fromstring(expanded)
        self.assertEqual(find_preset_shorthands(root), [])
        self.assertEqual(validate_authored_preset_tree(root), [])
        self.assertEqual(materialize_compact_authored_preset_tree(root), 1)
        self.slide.write_text(expanded, encoding="utf-8")
        self.assertEqual(SVGQualityChecker().check_file(str(self.slide))["errors"], [])
        xml = convert_svg_to_slide_shapes(self.slide, resource_root=self.project)[0]
        self.assertIn('prst="chevron"', xml)

        legacy, stats, _ = expand_preset_shorthands_in_svg_text(f"<svg>{BADGE}</svg>")
        self.assertEqual(stats.shapes, 1)
        self.assertEqual(ET.fromstring(legacy)[0].tag, "g")

    def test_entity_expanded_shorthand_cannot_bypass_literal_check(self) -> None:
        encoded = BADGE.replace("preset", "pre&#115;et")
        svg = f"""<!DOCTYPE svg [<!ENTITY badge '{encoded}'>]><svg xmlns="{SVG_NS}">&badge;</svg>"""
        self.assertNotIn("data-pptx-preset", svg)
        self.assertEqual(len(find_preset_shorthands(ET.fromstring(svg))), 1)
        self.slide.write_bytes(svg.encode())
        with self.assertRaisesRegex(ValueError, "literal SVG elements.*XML entities"):
            expand_preset_shorthands_in_file(self.slide)
        self.assertEqual(self.slide.read_bytes(), svg.encode())
        result, stats, warnings = expand_preset_shorthands_in_svg_text(svg, tolerant=True)
        self.assertEqual((result, stats.total), (svg, 0))
        self.assertIn("XML entities", warnings[0]["reason"])

    def test_invalid_inputs_are_element_scoped_and_do_not_write(self) -> None:
        cases = [
            (BADGE.replace('id="tag"', 'id=" preset-chevron-1 "'), "Invalid SVG id"),
            (BADGE.replace('id="tag"', 'id="tag "'), "Invalid SVG id"),
            (BADGE.replace("/>", "><!-- keep --></rect>"), "comments"),
            (BADGE.replace("/>", "><?test > ?></rect>"), "processing instructions"),
            (BADGE.replace('width="100"', 'width="1e308"'), "EMU"),
            (BADGE.replace('width="100"', 'width="1e-15"'), "EMU"),
            (CLIP.replace("100 50", "100 1e308"), "EMU"),
            (f"<symbol>{BADGE}</symbol>", "symbol"),
            (f'<g id="ref">{BADGE}</g><use href="#ref"/>', "local <use>"),
            (BADGE + '<use xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="#tag"/>', "local <use>"),
        ]
        other = BADGE.replace(' id="tag"', "")
        for broken, expected in cases:
            with self.subTest(broken=broken):
                svg = _base_svg(broken + other)
                self.slide.write_bytes(svg.encode())
                rc, out, err = self._expand_cli(self.slide)
                self.assertNotEqual(rc, 0)
                self.assertIn(expected, err)
                self.assertIn(expected, json.loads(out)["errors"][0]["error"])
                self.assertEqual(self.slide.read_bytes(), svg.encode())
                result, stats, warnings = expand_preset_shorthands_in_svg_text(svg, tolerant=True)
                self.assertEqual(stats.total, 1)
                self.assertEqual(len(warnings), 1)
                self.assertIn(expected, warnings[0]["reason"])
                self.assertIn(broken, result)

    def test_normalized_frame_and_disabled_markers_survive_native_export(self) -> None:
        shape = BADGE.replace("chevron", "quadArrow").replace('width="100"', 'width="200.0000000001"')
        connector = (
            '<rect id="conn" data-pptx-preset="bentConnector3" width="160" height="80" '
            'stroke="#112233" marker-start="none" marker-end=" none "/>'
        )
        self.slide.write_text(_base_svg(shape + connector), encoding="utf-8")
        self.assertEqual(expand_preset_shorthands_in_file(self.slide).total, 2)
        svg = self.slide.read_text(encoding="utf-8")
        self.assertIn('data-pptx-frame="0 0 200 50"', svg)
        self.assertNotIn("marker-", svg)
        self.assertEqual(validate_authored_preset_tree(ET.fromstring(svg)), [])
        xml = convert_svg_to_slide_shapes(self.slide, resource_root=self.project)[0]
        self.assertIn('prst="quadArrow"', xml)
        self.assertNotIn("<a:headEnd", xml)
        self.assertNotIn("<a:tailEnd", xml)

    def test_strict_expansion_validates_generated_output_before_replacing(self) -> None:
        original = _base_svg(BADGE)
        self.slide.write_bytes(original.encode())
        generated = expand_preset_shorthands_in_svg_text(BADGE)[0]
        for invalid, message in (
            (generated.replace("<path ", '<path transform="translate(1)" '), "registry output"),
            (BADGE, "Unexpanded preset shorthand"),
        ):
            with self.subTest(message=message), patch.object(
                preset_shorthand, "render_preset_shape_fragment", return_value=invalid,
            ):
                with self.assertRaisesRegex(ValueError, message):
                    expand_preset_shorthands_in_file(self.slide)
                self.assertEqual(self.slide.read_bytes(), original.encode())

    def test_concurrent_writes_keep_the_newer_bytes(self) -> None:
        original = _base_svg(BADGE).encode()
        saved = original.replace(b"</svg>", b"<text>New</text></svg>")
        self.slide.write_bytes(original)

        def expand_while_saving(svg: str, **kwargs):
            result = expand_preset_shorthands_in_svg_text(svg, **kwargs)
            guarded_svg_replace(self.slide, hashlib.sha256(original).hexdigest(), saved)
            return result

        with patch.object(preset_shorthand, "expand_preset_shorthands_in_svg_text", expand_while_saving):
            with self.assertRaisesRegex(SvgWriteConflict, "changed on disk"):
                expand_preset_shorthands_in_file(self.slide)
        self.assertEqual(self.slide.read_bytes(), saved)
        self.assertFalse(list(self.slide.parent.glob("*.tmp")))

    def test_simultaneous_publications_only_one_wins(self) -> None:
        original = _base_svg(BADGE).encode()
        self.slide.write_bytes(original)
        digest = hashlib.sha256(original).hexdigest()
        barrier = threading.Barrier(2, timeout=5)

        def publish(payload: bytes) -> bytes | None:
            barrier.wait()
            try:
                guarded_svg_replace(self.slide, digest, payload)
            except SvgWriteConflict:
                return None
            return payload

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(publish, (b"<svg id='a'/>", b"<svg id='b'/>")))
        self.assertCountEqual(results, [None, self.slide.read_bytes()])
        self.assertFalse(list(self.slide.parent.glob("*.tmp")))

    def test_symlink_inputs_never_replace_links_or_change_targets(self) -> None:
        original = _base_svg(BADGE).encode()
        target = self.project / "target.svg"
        target.write_bytes(original)
        linked = self.project / "linked"
        linked.mkdir()
        try:
            self.slide.symlink_to(target)
            (linked / "svg_output").symlink_to(self.project, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Cannot create symlinks: {exc}")
        for path in (self.slide, self.project, linked, linked / "svg_output" / target.name):
            with self.subTest(path=path):
                rc, _, err = self._expand_cli(path)
                self.assertNotEqual(rc, 0)
                self.assertIn("symlink", err)
        with self.assertRaisesRegex(ValueError, "symlink"):
            expand_preset_shorthands_in_file(self.slide)
        self.assertTrue(self.slide.is_symlink())
        self.assertEqual(target.read_bytes(), original)

    def test_empty_workspace_does_not_report_success(self) -> None:
        rc, out, err = self._expand_cli(self.project)
        self.assertEqual(rc, 1)
        self.assertIn("No SVG files", err)
        self.assertEqual(json.loads(out)["files_scanned"], 0)


class ShorthandConsumerTests(_ProjectCase):
    def _add_icon(self, content: str) -> Path:
        path = self.project / "icons" / "custom" / "badge.svg"
        path.parent.mkdir(parents=True)
        path.write_text(
            f'<svg xmlns="{SVG_NS}" xmlns:m="urn:private" viewBox="0 0 100 50" '
            f'data-icon-style="preserve-color">{content}</svg>',
            encoding="utf-8",
        )
        self.slide.write_text(
            _base_svg('<use data-icon="custom/badge" width="100" height="50"/>'), encoding="utf-8",
        )
        return path

    def _assert_publish_refused(self, message: str) -> None:
        previous = self.project / "svg_final" / self.slide.name
        previous.parent.mkdir(exist_ok=True)
        previous.write_bytes(b"unchanged")
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(err):
            self.assertFalse(finalize_svg.finalize_project(self.project, {"embed_icons": True}, quiet=True))
        self.assertIn(message, err.getvalue())
        self.assertEqual(previous.read_bytes(), b"unchanged")
        self.assertFalse(list(self.project.glob(".svg_final.candidate-*")))

    def test_real_icon_error_identifies_asset_before_and_after_inlining(self) -> None:
        path = self._add_icon(BADGE)
        result = SVGQualityChecker().check_file(str(self.slide))
        self.assertFalse(result["passed"])
        self.assertTrue(any(str(path) in e and "move native presets onto the slide" in e for e in result["errors"]))
        with self.assertRaises(SvgNativeConversionError) as raised:
            convert_svg_to_slide_shapes(self.slide, resource_root=self.project)
        self.assertIn(str(path), str(raised.exception))
        self.assertIn("move native presets onto the slide", str(raised.exception))
        self._assert_publish_refused(str(path))

    def test_injected_tree_is_checked_even_if_resource_loader_did_not_validate(self) -> None:
        self.slide.write_text(_base_svg(""), encoding="utf-8")

        def inject_element(root, _icons_dir):
            root.append(ET.fromstring(_base_svg(BADGE))[-1])
            return 1

        def inject_file(candidate, _icons_dir, **kwargs):
            candidate.write_text(_base_svg(BADGE), encoding="utf-8")
            return 1

        with patch("svg_to_pptx.use_expander.expand_use_data_icons", inject_element):
            with self.assertRaisesRegex(SvgNativeConversionError, "move native presets onto the slide"):
                convert_svg_to_slide_shapes(self.slide, resource_root=self.project)
        with patch.object(finalize_svg, "embed_icons_in_file", inject_file):
            self._assert_publish_refused("move native presets onto the slide")

    def test_roundtrip_and_standalone_finalize_reject_shorthand(self) -> None:
        self.slide.write_text(_base_svg(BADGE), encoding="utf-8")
        result = SVGQualityChecker()._check_roundtrip_file(
            self.slide, SimpleNamespace(source_refs={}), ET.fromstring(_base_svg("")), {}, {},
            output_index=1, source_slide=1,
        )
        self.assertFalse(result["passed"])
        self.assertTrue(any("preset_shape_svg.py expand" in e for e in result["errors"]), result["errors"])
        self._assert_publish_refused("preset_shape_svg.py expand")

    def test_foreign_metadata_is_ignored_in_slide_and_icon(self) -> None:
        metadata = '<metadata><m:rect data-pptx-preset="other" data-pptx-frame="private"/></metadata>'
        self._add_icon(metadata + '<rect width="80" height="40" fill="#112233"/>')
        page = self.slide.read_text(encoding="utf-8").replace(
            "<use ", metadata.replace("<metadata>", '<metadata xmlns:m="urn:private">') + "<use ",
        )
        self.slide.write_text(page, encoding="utf-8")
        self.assertEqual(expand_preset_shorthands_in_file(self.slide).total, 0)
        result = SVGQualityChecker().check_file(str(self.slide))
        self.assertEqual(result["errors"], [])
        xml = convert_svg_to_slide_shapes(self.slide, resource_root=self.project)[0]
        self.assertIn('prst="rect"', xml)
        self.assertTrue(finalize_svg.finalize_project(self.project, {"embed_icons": True}, quiet=True))
        final = ET.parse(self.project / "svg_final" / self.slide.name).getroot()
        self.assertEqual(len(list(final.iter("{urn:private}rect"))), 2)

    def test_boolean_operands_exclude_foreign_namespaces_and_metadata(self) -> None:
        rect = '<rect id="target" width="100" height="50"/>'
        other = '<rect id="half" width="50" height="50"/>'
        foreign = rect.replace("<rect", '<m:rect xmlns:m="urn:private"')
        for target, expected in (
            (f"<metadata>{foreign}</metadata>", "metadata"),
            (f"<metadata><g>{rect}</g></metadata>", "metadata"),
            (foreign, "SVG namespace"),
            (rect.replace("<rect", '<rect xmlns=""'), "SVG namespace"),
            (f'<m:g xmlns:m="urn:private">{rect}</m:g>', "SVG namespace"),
        ):
            svg = _base_svg(target + other)
            self.slide.write_text(svg, encoding="utf-8")
            for render, source in (
                (render_boolean_svg_fragments, self.slide),
                (render_boolean_svg_fragments_from_xml, svg),
            ):
                with self.subTest(target=target, render=render.__name__), self.assertRaisesRegex(ValueError, expected):
                    render(source, operation="intersect", source_ids=["half", "target"], output_id="combined")

    def test_boolean_inputs_require_real_preset_geometry(self) -> None:
        foreign = '<metadata><rect xmlns="urn:other" data-pptx-preset="ignored"/></metadata>'
        svg = _base_svg(foreign + BADGE + '<rect id="half" width="50" height="50" fill="#000000"/>')
        self.slide.write_text(svg, encoding="utf-8")
        options = dict(operation="intersect", source_ids=["tag", "half"], output_id="cut")
        for render, source in (
            (render_boolean_svg_fragments, self.slide),
            (render_boolean_svg_fragments_from_xml, svg),
        ):
            with self.subTest(render=render.__name__), self.assertRaisesRegex(ValueError, "preset_shape_svg.py expand"):
                render(source, **options)
        expand_preset_shorthands_in_file(self.slide)
        path = ET.fromstring(render_boolean_svg_fragments(self.slide, **options))
        self.assertIn("25 25", path.get("d"))

    def test_nested_image_shorthands_never_reach_the_media_package(self) -> None:
        def data_uri(content: bytes) -> str:
            return "data:image/svg+xml;base64," + base64.b64encode(content).decode("ascii")

        image = _base_svg(BADGE).encode()
        nested = _base_svg(f'<image width="100" height="50" href="{data_uri(image)}"/>').encode()
        self.assertIn("data-pptx-preset", svg_image_payload_error(image))
        self.assertIn("data-pptx-preset", svg_data_uri_payload_error(data_uri(nested)))
        (self.slide.parent / "nested.svg").write_bytes(nested)
        for href in (data_uri(image), data_uri(nested), "nested.svg"):
            with self.subTest(href=href[:40]):
                self.slide.write_text(_base_svg(f'<image width="100" height="50" href="{href}"/>'), encoding="utf-8")
                errors = SVGQualityChecker().check_file(str(self.slide))["errors"]
                self.assertTrue(any("data-pptx-preset" in error for error in errors), errors)
                with self.assertRaisesRegex(SvgNativeConversionError, "data-pptx-preset"):
                    convert_svg_to_slide_shapes(self.slide, resource_root=self.project)


def _ratings_table(fallback: str) -> str:
    payload = {
        "schema": "ppt-master.semantic-table.v2", "name": "ratings",
        "x": 0, "y": 0, "width": 100, "height": 50,
        "header_rows": 0, "column_widths": [100], "row_heights": [50],
        "rows": [[{"text": "A"}]],
    }
    return (
        '<g id="ratings" data-pptx-replace-with="table" data-pptx-bounds="0 0 100 50">'
        f'<metadata type="application/json">{json.dumps(payload)}</metadata>{fallback}</g>'
    )


class NativeFallbackTests(_ProjectCase):
    def test_svg_first_fallback_requires_expansion_before_stamp(self) -> None:
        original = _base_svg(_ratings_table(BADGE))
        self.slide.write_bytes(original.encode())
        with self.assertRaisesRegex(NativeFallbackStampError, "preset_shape_svg.py expand"):
            stamp_file(self.slide, write=True)
        self.assertEqual(self.slide.read_bytes(), original.encode())
        old_hash = 'data-pptx-fallback-sha256="' + "a" * 64 + '"'
        expanded, _, _ = expand_preset_shorthands_in_svg_text(original.replace("<g ", f"<g {old_hash} "))
        self.assertIn(old_hash, expanded)
        expand_preset_shorthands_in_file(self.slide)
        self.assertEqual(stamp_file(self.slide, write=True), (1, 0, True))
        self.assertEqual(stamp_file(self.slide, write=False), (1, 0, False))
        result = SVGQualityChecker().check_file(str(self.slide))
        self.assertEqual(result["errors"], [])
        xml = convert_svg_to_slide_shapes(self.slide, resource_root=self.project, native_objects=True)[0]
        self.assertIn("<a:tbl>", xml)
        self.slide.write_bytes(self.slide.read_bytes().replace(b"#123456", b"#654321"))
        with self.assertRaisesRegex(RuntimeError, "fallback was edited"):
            convert_svg_to_slide_shapes(self.slide, resource_root=self.project, native_objects=True)

    def test_stamp_rejects_shorthand_in_referenced_defs(self) -> None:
        marker = _ratings_table('<image width="100" height="50" clip-path="url(#cut)" href="photo.jpg"/>')
        original = _base_svg(marker, defs=CLIP).encode()
        self.slide.write_bytes(original)
        with self.assertRaisesRegex(NativeFallbackStampError, 'clipPath id="cut"'):
            stamp_file(self.slide, write=True)
        self.assertEqual(self.slide.read_bytes(), original)

    def test_stamp_never_overwrites_a_newer_file_and_continues_the_directory(self) -> None:
        original = _base_svg(_ratings_table('<text id="t">A</text>')).replace("\n", "\r\n").encode()
        saved = original.replace(b">A<", b">saved<")
        other = self.slide.with_name("02.svg")
        other.write_bytes(original)
        prepare = stamp_native_fallbacks._prepare_file

        def save_after_prepare(path):
            result = prepare(path)
            if path == self.slide:
                guarded_svg_replace(path, hashlib.sha256(original).hexdigest(), saved)
            return result

        for path in (self.slide, self.slide.parent):
            self.slide.write_bytes(original)
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(path=path), redirect_stdout(out), redirect_stderr(err), patch.object(
                stamp_native_fallbacks, "_prepare_file", save_after_prepare,
            ):
                self.assertEqual(stamp_native_fallbacks.main([str(path), "--write"]), 1)
                self.assertIn("01.svg: conflict, not published", err.getvalue())
                self.assertNotIn("01.svg: updated", out.getvalue())
                self.assertEqual(self.slide.read_bytes(), saved)
        self.assertIn("02.svg: updated", out.getvalue())
        self.assertIn("changed=1", out.getvalue())
        self.assertIn(b"data-pptx-fallback-sha256", other.read_bytes())
        self.assertFalse(list(self.slide.parent.glob("*.tmp")))

    def test_stamp_rejects_linked_input_before_resolving(self) -> None:
        original = _base_svg(_ratings_table('<text>A</text>')).encode()
        self.slide.write_bytes(original)
        link = self.project / "linked.svg"
        directory = self.project / "linked"
        try:
            link.symlink_to(self.slide)
            directory.symlink_to(self.slide.parent, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Cannot create symlinks: {exc}")
        for path in (link, directory, directory / self.slide.name):
            err = io.StringIO()
            with self.subTest(path=path), redirect_stderr(err):
                self.assertEqual(stamp_native_fallbacks.main([str(path), "--write"]), 1)
                self.assertIn("symlink", err.getvalue())
        with self.assertRaisesRegex(SvgWriteConflict, "symlink"):
            stamp_file(link, write=True)
        self.assertEqual(self.slide.read_bytes(), original)

    def test_windows_junction_without_path_is_junction(self) -> None:
        mount_point = 0xA0000003
        parent = SimpleNamespace(is_symlink=lambda: False)
        child = SimpleNamespace(parents=[parent], is_symlink=lambda: False)
        with (
            patch.object(svg_write_guard.stat, "IO_REPARSE_TAG_MOUNT_POINT", mount_point, create=True),
            patch.object(os, "lstat", return_value=SimpleNamespace(st_reparse_tag=mount_point)) as lstat,
        ):
            with self.assertRaisesRegex(SvgWriteConflict, "junction"):
                svg_write_guard.reject_svg_symlinks(child)
            lstat.assert_called_once_with(parent)
            lstat.return_value = SimpleNamespace()
            svg_write_guard.reject_svg_symlinks(child)
            lstat.side_effect = FileNotFoundError
            svg_write_guard.reject_svg_symlinks(child)


class PresetPreviewTests(_ProjectCase):
    endpoint = "/api/slide/01.svg"

    def setUp(self) -> None:
        super().setUp()
        try:
            import flask  # noqa: F401
        except ImportError:
            self.skipTest("Flask not installed")
        from svg_editor import server

        self.server = server
        self.draft = self.project / "live_preview" / "draft.json"
        self.svg = _base_svg(BADGE + '<text x="40" y="100">A</text><text x="50" y="150">B</text>')
        self.slide.write_bytes(self.svg.encode())
        self.client = self._client()

    def _client(self):
        with patch.object(self.server.threading.Thread, "start"):
            app = self.server.create_app(self.project, idle_timeout=0)
        app.config["TESTING"] = True
        return app.test_client()

    def _snapshot(self) -> dict:
        response = self.client.get(self.endpoint)
        self.assertEqual(response.status_code, 200, response.get_json())
        result = response.get_json()
        self.assertEqual(result["source_digest"], hashlib.sha256(self.slide.read_bytes()).hexdigest())
        return result

    def _post(self, action: str, digest: str, element_id: str, **fields):
        return self.client.post(
            self.endpoint + "/" + action,
            json={"source_digest": digest, "element_id": element_id, **fields},
        )

    def test_stale_first_edit_and_annotation_cannot_move_to_another_element(self) -> None:
        mtime = self.slide.stat().st_mtime_ns
        before = self._snapshot()
        old = before["source_digest"]
        self.assertIn('id="_edit_1">B</text>', before["content"])
        expand_preset_shorthands_in_file(self.slide)
        os.utime(self.slide, ns=(mtime, mtime))
        expanded = self.slide.read_bytes()
        for action, fields in (("edit", {"text": "changed"}), ("annotate", {"annotation": "note"})):
            with self.subTest(action=action):
                response = self._post(action, old, "_edit_1", **fields)
                self.assertEqual(response.status_code, 409)
                missing = self.client.post(self.endpoint + "/" + action, json={"element_id": "_edit_1", **fields})
                self.assertEqual(missing.status_code, 409)
        deleted = self.client.delete(self.endpoint + "/annotate/_edit_1", json={"source_digest": old})
        self.assertEqual(deleted.status_code, 409)
        self.assertFalse(self.draft.exists())
        self.assertEqual(self.client.post("/api/save-all").get_json()["files_modified"], [])
        self.assertEqual(self.slide.read_bytes(), expanded)
        fresh = self._snapshot()
        self.assertNotEqual(fresh["source_digest"], old)
        self.assertIn('id="_edit_1">B</text>', fresh["content"])
        self.assertEqual(self._post("edit", fresh["source_digest"], "_edit_1", text="B2").status_code, 200)
        self.assertEqual(self.client.post("/api/save-all").status_code, 200)
        saved = ET.parse(self.slide).getroot()
        self.assertEqual([e.text for e in saved.iter(f"{{{SVG_NS}}}text")], ["A", "B2"])
        self.assertEqual(validate_authored_preset_tree(saved), [])

    def test_anonymous_shape_and_clip_do_not_shift_following_temp_ids(self) -> None:
        body = BADGE.replace(' id="tag"', "") + '<text>A</text><text>B</text>'
        self.slide.write_text(_base_svg(body, defs=CLIP), encoding="utf-8")
        snapshots = [self._snapshot()]
        expand_preset_shorthands_in_file(self.slide)
        snapshots.append(self._snapshot())
        ids = []
        for snapshot in snapshots:
            root = ET.fromstring(snapshot["content"])
            self.assertTrue(all(node.get("id") is None for node in root.iter(f"{{{SVG_NS}}}path")))
            ids.append([(node.get("id"), node.text) for node in root.iter(f"{{{SVG_NS}}}text")])
        self.assertEqual(ids[0], ids[1])

    def test_same_mtime_cache_and_annotation_only_pending_are_bound_to_content(self) -> None:
        old = self._snapshot()
        mtime = self.slide.stat().st_mtime_ns
        self.slide.write_bytes(self.svg.replace(">B<", ">C<").encode())
        os.utime(self.slide, ns=(mtime, mtime))
        new = self._snapshot()
        self.assertIn(">C</text>", new["content"])
        self.assertNotEqual(old["source_digest"], new["source_digest"])
        response = self._post("annotate", new["source_digest"], "_edit_1", annotation="note for C")
        self.assertEqual(response.status_code, 200)
        self.slide.write_bytes(self.svg.encode())
        self.assertEqual(self.client.get(self.endpoint).status_code, 409)
        self.assertEqual(self.client.post("/api/save-all").status_code, 409)
        self.assertEqual(self.slide.read_bytes(), self.svg.encode())

    def test_server_refuses_stale_pending_and_restored_edits(self) -> None:
        digest = self._snapshot()["source_digest"]
        self.assertEqual(self._post("edit", digest, "_edit_1", text="B2").status_code, 200)
        self.assertIn("B2", self._snapshot()["content"])
        expand_preset_shorthands_in_file(self.slide)
        current = self.slide.read_bytes()
        fresh = hashlib.sha256(current).hexdigest()
        self.assertEqual(self.client.get(self.endpoint).status_code, 409)
        self.assertEqual(self._post("edit", fresh, "_edit_1", text="B3").status_code, 409)
        self.assertEqual(self._post("annotate", fresh, "tag", annotation="note").status_code, 409)
        self.assertEqual(self.client.post("/api/save-all").status_code, 409)
        self.assertTrue(self.draft.exists())
        self.client = self._client()
        draft = self.client.get("/api/config").get_json()["draft"]
        self.assertEqual(draft["startup"]["conflicts"], [self.slide.name])
        self.assertEqual(draft["pending"], {})
        self.assertNotIn("B2", self._snapshot()["content"])
        self.assertEqual(self.slide.read_bytes(), current)

    def test_save_race_with_expand_keeps_new_file_and_pending_draft(self) -> None:
        digest = self._snapshot()["source_digest"]
        self.assertEqual(self._post("edit", digest, "_edit_1", text="B2").status_code, 200)

        def concurrent_expand(path, expected_digest, payload):
            expand_preset_shorthands_in_file(path)
            return guarded_svg_replace(path, expected_digest, payload)

        with patch.object(self.server, "guarded_svg_replace", concurrent_expand):
            response = self.client.post("/api/save-all")
        self.assertEqual(response.status_code, 409)
        self.assertIn(b'data-pptx-authoring="preset"', self.slide.read_bytes())
        self.assertNotIn(b"B2", self.slide.read_bytes())
        self.assertIn(b"B2", self.draft.read_bytes())

    def test_annotation_changes_ignore_url_dependencies_but_paint_changes_invalidate(self) -> None:
        defs = (
            '<linearGradient id="ink"><stop offset="0%" stop-color="#334455"/>'
            '<stop offset="100%" stop-color="#778899"/></linearGradient>'
        )
        self.slide.write_text(_base_svg(_ratings_table(BADGE), defs=defs), encoding="utf-8")
        expand_preset_shorthands_in_file(self.slide)
        stamp_file(self.slide, write=True)

        def fingerprint():
            root = ET.parse(self.slide).getroot()
            return svg_native_fallback_fingerprint(root.find('.//*[@id="ratings"]'), document_root=root)

        baseline = fingerprint()
        for note in ("darker", "use url(#ink)", None):
            digest = self._snapshot()["source_digest"]
            if note is None:
                response = self.client.delete(self.endpoint + "/annotate/tag", json={"source_digest": digest})
            else:
                response = self._post("annotate", digest, "tag", annotation=note)
            self.assertEqual(response.status_code, 200, response.get_json())
            self.assertEqual(self.client.post("/api/save-all").get_json()["files_modified"], ["01.svg"])
            self.assertEqual(ET.parse(self.slide).find('.//*[@id="tag"]').get("data-edit-annotation"), note)
            self.assertEqual(fingerprint(), baseline)
            self.assertEqual(SVGQualityChecker().check_file(str(self.slide))["errors"], [])
            xml = convert_svg_to_slide_shapes(self.slide, resource_root=self.project, native_objects=True)[0]
            self.assertIn("<a:tbl>", xml)
        self.slide.write_bytes(self.slide.read_bytes().replace(b"#123456", b"#654321"))
        self.assertNotEqual(fingerprint(), baseline)

    def test_annotations_survive_preview_cli_save_and_export(self) -> None:
        note = 'darker <& "red">\nsecond\tline'
        self.slide.write_text(_base_svg(BADGE.replace(' id="tag"', ""), defs=CLIP), encoding="utf-8")
        before = self._snapshot()
        group = ET.fromstring(before["content"]).find(f"{{{SVG_NS}}}g")
        element_id = group.get("id")
        for target in (element_id, "cut"):
            response = self._post("annotate", before["source_digest"], target, annotation=note)
            self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(self.client.post("/api/save-all").status_code, 200)
        self.assertIn(b"data-pptx-preset", self.slide.read_bytes())
        for on_disk in (False, True):
            if on_disk:
                expand_preset_shorthands_in_file(self.slide)
            snapshot = self._snapshot()
            self.assertEqual(snapshot["warnings"], [])
            self.assertEqual({a["element_id"] for a in snapshot["annotations"]}, {element_id, "cut"})
            root = ET.fromstring(snapshot["content"])
            for target in (element_id, "cut"):
                elem = root.find(f'.//*[@id="{target}"]')
                self.assertEqual(elem.get("data-edit-annotation"), note)
                self.assertEqual(elem.get("data-edit-target"), "true")
            self.assertEqual(validate_authored_preset_tree(root), [])
        self.assertEqual(validate_authored_preset_tree(ET.parse(self.slide).getroot()), [])
        self.assertEqual(SVGQualityChecker().check_file(str(self.slide))["errors"], [])
        xml = convert_svg_to_slide_shapes(self.slide, resource_root=self.project)[0]
        self.assertIn('prst="chevron"', xml)
        updated = self._post("annotate", snapshot["source_digest"], element_id, annotation="new")
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(self.client.post("/api/save-all").status_code, 200)
        self.assertIn(b'data-edit-annotation="new"', self.slide.read_bytes())
        self.assertEqual(validate_authored_preset_tree(ET.parse(self.slide).getroot()), [])

    def test_missing_clip_id_and_numeric_errors_are_warnings_on_the_original_elements(self) -> None:
        styled = BADGE.replace("tag", "styled").replace('width="100"', 'style="width: 100px"')
        svg = _base_svg(
            BADGE.replace('width="100"', 'width="1e308"') + styled + BADGE.replace("tag", "valid"),
            defs=CLIP.replace(' id="cut"', ""),
        )
        self.slide.write_text(svg, encoding="utf-8")
        snapshot = self._snapshot()
        messages = {w["element_id"]: w["reason"] for w in snapshot["warnings"]}
        self.assertIn("requires a unique id", messages[""])
        self.assertIn("EMU", messages["tag"])
        self.assertIn("style", messages["styled"])
        self.assertIn('data-pptx-authoring="preset"', snapshot["content"])
        self.assertEqual(self.slide.read_text(encoding="utf-8"), svg)

    def test_atomic_preset_and_generated_layers_are_protected_in_all_replay_paths(self) -> None:
        expanded = expand_preset_shorthands_in_svg_text(self.svg)[0]
        with_child = expanded.replace("<path ", '<path id="layer" ', 1)
        for source, target in ((self.svg, "tag"), (expanded, "tag"), (with_child, "layer")):
            with self.subTest(target=target):
                self.slide.write_bytes(source.encode())
                digest = hashlib.sha256(source.encode()).hexdigest()
                record = {"element_id": target, "attrs": {"transform": "translate(10 0)"}}
                edit = self._post("edit", digest, **record)
                self.assertEqual(edit.status_code, 400, edit.get_json())
                if target == "layer":
                    ann = self._post("annotate", digest, target, annotation="invalid")
                    self.assertEqual(ann.status_code, 400)
                self.draft.parent.mkdir(exist_ok=True)
                self.draft.write_text(json.dumps({
                    "version": self.server.DRAFT_VERSION,
                    "pages": {self.slide.name: {"digest": digest, "edits": [record]}},
                }), encoding="utf-8")
                self.client = self._client()
                startup = self.client.get("/api/config").get_json()["draft"]["startup"]
                self.assertEqual(startup["conflicts"], [self.slide.name])
                self.assertEqual(self._snapshot()["undo_depth"], 0)
                config = self.client.application.config
                config["PENDING_EDITS"][self.slide.name] = [record]
                config["DRAFT_BASES"][self.slide.name] = {"digest": digest}
                self.assertEqual(self.client.get(self.endpoint).status_code, 409)
                self.assertEqual(self.client.post("/api/save-all").status_code, 409)
                self.assertEqual(self.slide.read_bytes(), source.encode())
                self.client = self._client()


@unittest.skipUnless(shutil.which("node"), "Node.js is required for the editor VM")
class PresetPreviewScriptTests(unittest.TestCase):
    def test_preview_clicks_warnings_and_requests_use_the_rendered_snapshot(self) -> None:
        program = r"""
const vm = require("vm");
const source = require("fs").readFileSync(process.argv[1], "utf8");
const requests = [];
const listeners = {};
const context = {
    navigator: {language: "en"},
    window: {addEventListener() {}},
    document: {
        getElementById(id) {
            return {addEventListener: (name, fn) => {listeners[id + ":" + name] = fn;}};
        },
        addEventListener() {}
    },
    fetch(url, options) {
        requests.push([url, options.method, JSON.parse(options.body).source_digest]);
        return new Promise(() => {});
    },
    listeners,
    result: {requests}
};
const exercise = [
    'showWarning = message => {result.warning = message;};',
    'showPreviewWarnings([{icon: "custom/badge"}, {preset: "bad", element_id: "tag", reason: "bad size"}]);',
    'const layer = {id: "child", closest: s => s.includes("data-pptx-authoring") ? {id: "tag"} : null};',
    'result.picked = selectableOwner(layer).id;',
    'currentSnapshot = {name: "01.svg", digest: "old"};',
    'selectedElementIds.add("tag");',
    'annotationText.value = "note";',
    'listeners["btn-add-annotation:click"]();',
    'removeAnnotation("tag");',
    'const queued = currentSnapshot;',
    'currentSnapshot = {name: "02.svg", digest: "new"};',
    'stageEditRequest("text", {text: "A"}, queued);',
    'stageEditRequest("text", {text: "B"});',
    '})();'
].join("\n");
vm.runInNewContext(source.slice(0, source.indexOf("//  Boot")) + exercise, context);
process.stdout.write(JSON.stringify(context.result));
"""
        result = subprocess.run(
            ["node", "-e", program, str(_SCRIPTS_DIR / "svg_editor" / "static" / "app.js")],
            text=True, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["picked"], "tag")
        for fragment in ("1 icon", "custom/badge", "1 preset", "#tag", "bad size"):
            self.assertIn(fragment, payload["warning"])
        self.assertEqual(payload["requests"], [
            ["/api/slide/01.svg/annotate", "POST", "old"],
            ["/api/slide/01.svg/annotate/tag", "DELETE", "old"],
            ["/api/slide/01.svg/edit", "POST", "old"],
            ["/api/slide/02.svg/edit", "POST", "new"],
        ])

    def test_inline_connect_shorthand_binds_groups_presets_and_exports_cxnsp(self) -> None:
        svg = _base_svg(
            '<g id="node-a" data-pptx-bounds="80 120 200 90">'
            '<rect x="80" y="120" width="200" height="90" rx="8" fill="#F1F5F9" stroke="#1E293B"/>'
            '<text x="180" y="170" text-anchor="middle" font-size="18" fill="#1E293B">Start</text>'
            '</g>'
            '<g id="node-b" data-pptx-preset="homePlate" data-pptx-frame="420 120 200 90" fill="#DBEAFE" stroke="#1D4ED8"/>'
            '<g id="node-c" data-pptx-bounds="420 340 200 90">'
            '<rect id="box-c" x="420" y="340" width="200" height="90" fill="#FEF3C7" stroke="#B45309"/>'
            '</g>'
            '<g id="w1" data-pptx-connect="node-a -> node-b" stroke="#0F766E" stroke-width="2" marker-end="arrow"/>'
            '<g id="w2" data-pptx-connect="node-b -> node-c" data-pptx-style="elbow" stroke="#0F766E" stroke-width="2" marker-end="arrow"/>'
            '<g id="w3" data-pptx-connect="box-c:left -> node-a:bottom" data-pptx-style="curved" stroke="#DC2626" stroke-width="1.5" stroke-dasharray="6 4" marker-end="stealth"/>'
        )
        expanded, stats, warnings = expand_preset_shorthands_in_svg_text(svg)
        self.assertEqual(warnings, [])
        self.assertEqual(stats.shapes, 4)  # 1 preset shape + 3 connectors
        root = ET.fromstring(expanded)
        self.assertEqual(find_preset_shorthands(root), [])
        # Idempotent second pass
        expanded2, stats2, _ = expand_preset_shorthands_in_svg_text(expanded)
        self.assertEqual((expanded2, stats2.total), (expanded, 0))
        # Passes quality checker and exports real bound DrawingML <p:cxnSp>
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            slide = project / "svg_output" / "01.svg"
            slide.parent.mkdir(parents=True, exist_ok=True)
            slide.write_text(expanded, encoding="utf-8")
            qc = SVGQualityChecker().check_file(str(slide))
            self.assertEqual(qc["errors"], [], qc)
            xml = convert_svg_to_slide_shapes(slide, resource_root=project)[0]
        slide_root = ET.fromstring(xml)
        cxns = slide_root.findall(".//{*}cxnSp")
        self.assertEqual(len(cxns), 3)
        for cxn in cxns:
            self.assertIsNotNone(cxn.find(".//{*}stCxn"))
            self.assertIsNotNone(cxn.find(".//{*}endCxn"))
        prsts = [c.find(".//{*}prstGeom").get("prst") for c in cxns]
        self.assertEqual(prsts, ["straightConnector1", "bentConnector3", "curvedConnector3"])


class CircularArrowSegmentedTests(unittest.TestCase):
    @staticmethod
    def _path_vertices(d: str) -> list[tuple[float, float]]:
        """Extract endpoint coordinates from M/L/A commands in a preset path."""
        vertices: list[tuple[float, float]] = []
        for match in re.finditer(r"([MLA])\s*([^MLAZ]+)", d):
            cmd = match.group(1)
            nums = [float(tok) for tok in re.findall(r"[+-]?\d+(?:\.\d+)?", match.group(2))]
            if cmd in ("M", "L"):
                for i in range(0, len(nums) - 1, 2):
                    vertices.append((nums[i], nums[i + 1]))
            elif cmd == "A":
                for i in range(0, len(nums) - 6, 7):
                    vertices.append((nums[i + 5], nums[i + 6]))
        return vertices

    @staticmethod
    def _angle_deg(cx: float, cy: float, x: float, y: float) -> float:
        return math.degrees(math.atan2(y - cy, x - cx)) % 360.0

    @staticmethod
    def _cw_span(start_deg: float, angle_deg: float) -> float:
        # Preserve tiny negative rounding jitter near the tail as ~0 instead of ~360.
        return ((angle_deg - start_deg + 10.0) % 360.0) - 10.0

    @staticmethod
    def _ccw_span(start_deg: float, angle_deg: float) -> float:
        return ((start_deg - angle_deg + 10.0) % 360.0) - 10.0

    def test_three_segment_concentric_circular_arrow_flywheel_geometry_and_native_export(self) -> None:
        frame = "340 160 320 320"
        cx, cy = 500.0, 320.0
        starts = (0, 120, 240)
        segments = "\n".join(
            f'  <g id="fw-{idx}" data-pptx-preset="circularArrow" data-pptx-frame="{frame}" '
            f'data-pptx-adj="adj1=12%;adj2=14deg;adj3={st + 100}deg;adj4={st}deg;adj5=10%" '
            f'fill="{color}"/>'
            for idx, (st, color) in enumerate(zip(starts, ("#1E40AF", "#0F766E", "#B45309")), 1)
        )
        svg = _base_svg(segments)
        expanded, stats, warnings = expand_preset_shorthands_in_svg_text(svg)
        self.assertEqual(warnings, [])
        self.assertEqual(stats.shapes, 3)
        expanded2, stats2, _ = expand_preset_shorthands_in_svg_text(expanded)
        self.assertEqual((expanded2, stats2.total), (expanded, 0))

        root = ET.fromstring(expanded)
        for idx, st in enumerate(starts, 1):
            group = root.find(f".//{{{SVG_NS}}}g[@id='fw-{idx}']")
            self.assertIsNotNone(group)
            self.assertEqual(group.get("data-pptx-prst"), "circularArrow")
            path = group.find(f"{{{SVG_NS}}}path")
            self.assertIsNotNone(path)
            pts = self._path_vertices(path.get("d") or "")
            self.assertGreaterEqual(len(pts), 6)
            radii = [math.hypot(x - cx, y - cy) for x, y in pts]
            # Innermost wing stays clear of a 0.575*R (=92px) hub disc (expected min ~96px)
            self.assertGreater(min(radii), 93.0)
            self.assertLessEqual(max(radii), 160.5)
            # Every vertex stays inside its 120deg sector with >=5deg clearance before next tail
            spans = [self._cw_span(st, self._angle_deg(cx, cy, x, y)) for x, y in pts]
            self.assertGreaterEqual(min(spans), -0.2)
            self.assertGreaterEqual(max(spans), 112.0)
            self.assertLessEqual(max(spans), 115.0)
            # Tip reaches adj3 + adj2 = st + 114deg
            self.assertAlmostEqual(max(spans), 114.0, delta=0.8)

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            slide = project / "svg_output" / "01.svg"
            slide.parent.mkdir(parents=True, exist_ok=True)
            slide.write_text(expanded, encoding="utf-8")
            qc = SVGQualityChecker().check_file(str(slide))
            self.assertEqual(qc["errors"], [], qc)
            xml = convert_svg_to_slide_shapes(slide, resource_root=project)[0]

        slide_root = ET.fromstring(xml)
        prsts = slide_root.findall(".//{*}prstGeom")
        circular_geoms = [el for el in prsts if el.get("prst") == "circularArrow"]
        self.assertEqual(len(circular_geoms), 3)
        self.assertEqual(slide_root.findall(".//{*}custGeom"), [])
        expected_adj3 = {"val 6000000", "val 13200000", "val 20400000"}
        expected_adj4 = {"val 0", "val 7200000", "val 14400000"}
        actual_adj3, actual_adj4 = set(), set()
        for geom in circular_geoms:
            guides = {gd.get("name"): gd.get("fmla") for gd in geom.findall(".//{*}avLst/{*}gd")}
            self.assertEqual(guides.get("adj1"), "val 12000")
            self.assertEqual(guides.get("adj2"), "val 840000")
            self.assertEqual(guides.get("adj5"), "val 10000")
            actual_adj3.add(guides.get("adj3"))
            actual_adj4.add(guides.get("adj4"))
        self.assertEqual(actual_adj3, expected_adj3)
        self.assertEqual(actual_adj4, expected_adj4)

    def test_circular_arrow_wraparound_counterclockwise_and_bidirectional_native_export(self) -> None:
        body = (
            '  <g id="cw-wrap" data-pptx-preset="circularArrow" data-pptx-frame="100 100 300 300" '
            'data-pptx-adj="adj1=12%;adj2=14deg;adj3=20deg;adj4=280deg;adj5=10%" fill="#1E40AF"/>\n'
            '  <g id="ccw-seg" data-pptx-preset="leftCircularArrow" data-pptx-frame="460 100 300 300" '
            'data-pptx-adj="adj1=12%;adj2=-14deg;adj3=20deg;adj4=120deg;adj5=10%" fill="#0F766E"/>\n'
            '  <g id="bi-seg" data-pptx-preset="leftRightCircularArrow" data-pptx-frame="820 100 300 300" '
            'data-pptx-adj="adj1=12%;adj2=14deg;adj3=100deg;adj4=20deg;adj5=10%" fill="#B45309"/>'
        )
        expanded, stats, warnings = expand_preset_shorthands_in_svg_text(_base_svg(body))
        self.assertEqual(warnings, [])
        self.assertEqual(stats.shapes, 3)

        root = ET.fromstring(expanded)
        # cw-wrap: sweeps clockwise from 280deg across 0deg to tip at 20 + 14 = 34deg (114deg span)
        wrap_pts = self._path_vertices(root.find(f".//{{{SVG_NS}}}g[@id='cw-wrap']/{{{SVG_NS}}}path").get("d") or "")
        wrap_spans = [self._cw_span(280.0, self._angle_deg(250.0, 250.0, x, y)) for x, y in wrap_pts]
        self.assertAlmostEqual(max(wrap_spans), 114.0, delta=0.8)

        # ccw-seg: sweeps counterclockwise from 120deg to tip at 20 - 14 = 6deg (114deg CCW span)
        ccw_pts = self._path_vertices(root.find(f".//{{{SVG_NS}}}g[@id='ccw-seg']/{{{SVG_NS}}}path").get("d") or "")
        ccw_spans = [self._ccw_span(120.0, self._angle_deg(610.0, 250.0, x, y)) for x, y in ccw_pts]
        self.assertGreaterEqual(min(ccw_spans), -0.2)
        self.assertAlmostEqual(max(ccw_spans), 114.0, delta=0.8)

        # bi-seg: tips extend outward to 20 - 14 = 6deg and 100 + 14 = 114deg
        bi_pts = self._path_vertices(root.find(f".//{{{SVG_NS}}}g[@id='bi-seg']/{{{SVG_NS}}}path").get("d") or "")
        bi_angles = [self._angle_deg(970.0, 250.0, x, y) for x, y in bi_pts]
        self.assertAlmostEqual(min(bi_angles), 6.0, delta=0.8)
        self.assertAlmostEqual(max(bi_angles), 114.0, delta=0.8)

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            slide = project / "svg_output" / "01.svg"
            slide.parent.mkdir(parents=True, exist_ok=True)
            slide.write_text(expanded, encoding="utf-8")
            self.assertEqual(SVGQualityChecker().check_file(str(slide))["errors"], [])
            xml = convert_svg_to_slide_shapes(slide, resource_root=project)[0]

        slide_root = ET.fromstring(xml)
        exported_prsts = {el.get("prst") for el in slide_root.findall(".//{*}prstGeom")}
        self.assertTrue({"circularArrow", "leftCircularArrow", "leftRightCircularArrow"} <= exported_prsts)
        self.assertEqual(slide_root.findall(".//{*}custGeom"), [])

    def test_describe_exposes_adjustment_notes_for_arrows_and_radial_presets(self) -> None:
        expected_tokens = {
            "circularArrow": ("adj4", "adj3 + adj2"),
            "leftCircularArrow": ("adj4", "adj3 - |adj2|"),
            "leftRightCircularArrow": ("adj4 - adj2", "adj3 + adj2"),
            "blockArc": ("adj1", "adj3"),
            "arc": ("adj1", "adj2"),
            "pie": ("adj1", "adj2"),
            "donut": ("adj", "50%"),
            "rightArrow": ("adj1", "adj2"),
            "leftArrow": ("adj1", "adj2"),
            "upArrow": ("adj1", "adj2"),
            "downArrow": ("adj1", "adj2"),
            "chevron": ("adj", "notch"),
            "homePlate": ("adj", "min(w, h)"),
            "bentUpArrow": ("adj1", "adj2", "adj3"),
            "bentArrow": ("adj1", "2×adj2", "adj4"),
            "uturnArrow": ("adj1", "adj4", "adj5"),
            "curvedRightArrow": ("circularArrow", "adj1", "adj2"),
            "curvedLeftArrow": ("circularArrow", "adj1", "adj2"),
            "curvedUpArrow": ("circularArrow", "adj1", "adj2"),
            "curvedDownArrow": ("circularArrow", "adj1", "adj2"),
            "swooshArrow": ("adj1", "adj2"),
        }
        for preset, tokens in expected_tokens.items():
            out = io.StringIO()
            with self.subTest(preset=preset), redirect_stdout(out):
                rc = preset_shape_svg.main(["describe", preset, "--frame", "100", "100", "300", "300", "--compact"])
            self.assertEqual(rc, 0)
            payload = json.loads(out.getvalue())
            note = payload.get("adjustment_notes")
            self.assertIsInstance(note, str)
            for token in tokens:
                self.assertIn(token, note)

    def test_describe_reports_clamped_effective_adjustment_values(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            rc = preset_shape_svg.main([
                "describe", "circularArrow", "--frame", "100", "100", "300", "300",
                "--adjust", "adj1=30%", "--adjust", "adj5=10%", "--compact",
            ])
        self.assertEqual(rc, 0)
        by_name = {item["name"]: item for item in json.loads(out.getvalue())["adjustments"]}
        self.assertTrue(by_name["adj1"].get("clamped"))
        self.assertEqual(by_name["adj1"]["evaluated_value"], 30000.0)
        self.assertEqual(by_name["adj1"]["effective_value"], 20000.0)
        self.assertEqual(by_name["adj1"]["effective_human"], "20%")
        self.assertNotIn("clamped", by_name["adj5"])

        out_ccw = io.StringIO()
        with redirect_stdout(out_ccw):
            rc = preset_shape_svg.main([
                "describe", "leftCircularArrow", "--frame", "100", "100", "300", "300",
                "--adjust", "adj2=14deg", "--compact",
            ])
        self.assertEqual(rc, 0)
        by_name_ccw = {item["name"]: item for item in json.loads(out_ccw.getvalue())["adjustments"]}
        self.assertTrue(by_name_ccw["adj2"].get("clamped"))
        self.assertEqual(by_name_ccw["adj2"]["effective_value"], -840000.0)
        self.assertEqual(by_name_ccw["adj2"]["effective_human"], "-14deg")

    def test_grouped_list_search_supports_bilingual_aliases_and_rejects_unknown_cjk(self) -> None:
        def search_presets(query: str) -> tuple[int, set[str]]:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = preset_shape_svg.main(["list", "--grouped", f"--search={query}"])
            if rc != 0:
                return rc, set()
            payload = json.loads(out.getvalue())
            names = {
                name
                for cat in payload["office_categories"]
                for grp in cat["groups"]
                for name in grp["presets"]
            }
            return rc, names

        rc_all, all_names = search_presets("")
        self.assertEqual(rc_all, 0)
        self.assertEqual(len(all_names), 187)

        expected_flywheel = {"blockArc", "circularArrow", "leftCircularArrow", "leftRightCircularArrow"}
        for query in ("飞轮", "flywheel"):
            rc, names = search_presets(query)
            self.assertEqual((rc, names), (0, expected_flywheel), query)

        self.assertEqual(search_presets("顺时针飞轮"), (0, {"circularArrow"}))
        self.assertEqual(search_presets("逆时针飞轮"), (0, {"leftCircularArrow"}))
        self.assertEqual(
            search_presets("环形箭头"),
            (0, {"circularArrow", "leftCircularArrow", "leftRightCircularArrow"}),
        )
        rc_curved, curved_names = search_presets("弯箭头")
        self.assertEqual(rc_curved, 0)
        self.assertTrue({"circularArrow", "curvedRightArrow", "swooshArrow"} <= curved_names)

        for unknown in ("不存在的中文", "###"):
            rc, names = search_presets(unknown)
            self.assertEqual((rc, names), (1, set()), unknown)


if __name__ == "__main__":
    unittest.main()
