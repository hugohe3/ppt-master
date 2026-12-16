#!/usr/bin/env python3
"""
PPT Master - Tests for Declarative Preset Shorthand Expansion

Verify inline ``data-pptx-preset`` shorthands across ``preset_shorthand.py``,
``preset_shape_svg.py expand``, ``svg_quality_checker.py``, ``svg_to_pptx``,
and ``svg_editor/server.py`` Live Preview.

Usage:
    python3 -m unittest discover -s skills/ppt-master/scripts/tests -p "test_preset_shorthand.py" -v

Dependencies:
    Standard library unittest plus local PPT Master script modules (Flask for
    Live Preview route tests when installed).
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import preset_shape_svg  # noqa: E402
from pptx_to_svg.preset_authoring import validate_authored_preset_tree  # noqa: E402
from pptx_to_svg.preset_shorthand import (  # noqa: E402
    expand_preset_shorthands_in_svg_text,
)
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx.drawingml.converter import (  # noqa: E402
    SvgNativeConversionError,
    convert_svg_to_slide_shapes,
)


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

    def test_rejects_invalid_shorthands_with_clear_errors(self) -> None:
        cases = [
            (
                "unsupported tag",
                '<g id="bad" data-pptx-preset="chevron" x="0" y="0" width="100" height="50" fill="#111111"/>',
                "only on <rect>",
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

        editor_dir = _SCRIPTS_DIR / "svg_editor"
        if str(editor_dir) not in sys.path:
            sys.path.insert(0, str(editor_dir))
        import server as svg_editor_server  # noqa: E402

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

            app = svg_editor_server.create_app(proj)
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
                json={"element_id": "hero-tag", "attrs": {"fill": "#000000"}},
            )
            self.assertEqual(edit_resp.status_code, 400)
            self.assertIn("preset_shape_svg.py expand", edit_resp.get_json()["error"])


if __name__ == "__main__":
    unittest.main()
