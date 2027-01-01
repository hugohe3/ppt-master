#!/usr/bin/env python3
"""PPT Master - SVG image source and encoding regressions

Exercise byte-level validation through both quality checking and native export.

Usage:
    python3 -m unittest tests.test_svg_image_sources

Examples:
    python3 -m unittest tests.test_svg_image_sources.SvgSourceTests

Dependencies:
    Pillow and local PPT Master scripts.
"""

import base64
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote_from_bytes

from PIL import Image
from PIL.PngImagePlugin import PngInfo

from resource_paths import svg_data_uri_payload_error, svg_image_payload_error
from svg_quality.checker import SVGQualityChecker
from svg_to_pptx.drawingml.converter import SvgNativeConversionError, convert_svg_to_slide_shapes
from svg_to_pptx.pptx_package.cli import main as export_main


def _document(body: str, encoding: str = "UTF-8") -> bytes:
    return (
        f"<?xml version='1.0'\n encoding = '{encoding}'?>"
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN">'
        f"{body}</svg>"
    ).encode("utf-8")


def _inline(mime: str, payload: bytes) -> str:
    return f"DATA:image/{mime};charset=utf-8;BASE64," + base64.b64encode(payload).decode("ascii")


class SvgSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        self.slide = self.project / "svg_output" / "01_page.svg"
        self.slide.parent.mkdir()

    def _picture(self, href: str) -> None:
        self.slide.write_bytes(_document(
            f'<image id="photo" data-pptx-role="background" width="64" height="64" href="{href}"/>'
        ))

    def _check(self) -> dict:
        return SVGQualityChecker().check_file(str(self.slide))

    def _export(self, **settings):
        return convert_svg_to_slide_shapes(self.slide, resource_root=self.project, **settings)

    def test_truncated_jpeg_fails_with_and_without_optimization(self) -> None:
        stream = io.BytesIO()
        Image.new("RGB", (64, 64), "red").save(stream, "JPEG")
        data = stream.getvalue()
        truncated = data[:data.index(b"\xff\xda") + 14]
        (self.slide.parent / "broken.jpg").write_bytes(truncated)
        for source in ("broken.jpg", _inline("jpeg", truncated)):
            with self.subTest(source=source[:18]):
                self._picture(source)
                result = self._check()
                self.assertFalse(result["passed"])
                self.assertIn("invalid image source", " ".join(result["errors"]))
                for optimize in (False, True):
                    with self.assertRaisesRegex(SvgNativeConversionError, "invalid image source"):
                        self._export(image_optimize=optimize)

    def test_optional_reencoding_failure_preserves_verified_original(self) -> None:
        path = self.slide.parent / "photo.jpg"
        Image.new("RGB", (64, 64), "blue").save(path)
        self._picture(path.name)
        for step in ("resize", "save"):
            with self.subTest(step=step), patch.object(Image.Image, step, side_effect=OSError(step)) as optimize:
                _, media, *_ = self._export(image_max_dimension=32)
                optimize.assert_called_once()
                self.assertEqual(list(media.values()), [path.read_bytes()])

    def test_encoding_errors_are_reported_by_page_directory_and_export(self) -> None:
        for encoding, label in (("x-foo", "ASCII"), ("GBK", "ASCII"), ("ISO-8859-1", "收入")):
            with self.subTest(encoding=encoding), redirect_stdout(io.StringIO()):
                self.slide.write_bytes(_document(f'<text x="50" y="100">{label}</text>', encoding))
                for quick in (False, True):
                    checker = SVGQualityChecker(quick_generate=quick)
                    result, = checker.check_directory(str(self.project))
                    self.assertFalse(result["passed"])
                    self.assertIn("UTF-8", " ".join(result["errors"]))
                with self.assertRaisesRegex(SvgNativeConversionError, "UTF-8"):
                    self._export()
                diagnostic = self.project / "input"
                diagnostic.mkdir(exist_ok=True)
                (diagnostic / self.slide.name).write_bytes(self.slide.read_bytes())
                for flags in (["--quick-generate"], ["--source", "input"]):
                    with redirect_stderr(io.StringIO()) as errors:
                        status = export_main([str(self.project), *flags])
                    self.assertEqual(status, 1)
                    self.assertIn("UTF-8", errors.getvalue())
                self.assertFalse(list(self.project.rglob("*.pptx")))

    def test_utf8_declaration_preserves_text_with_or_without_bom(self) -> None:
        for prefix in (b"", b"\xef\xbb\xbf"):
            self.slide.write_bytes(prefix + _document('<text x="50" y="100" font-size="24">收入</text>', "uTf-8"))
            result = self._check()
            self.assertTrue(result["passed"], result["errors"])
            xml, *_ = self._export()
            self.assertIn("收入", xml)

    def test_project_scans_isolate_invalid_xml_with_outline_and_animations(self) -> None:
        (self.project / "design_spec.md").write_text(
            "## IX. Content Outline\n### Slide 01\n- Hyperlinks: none\n- Native Ready: none\n",
            encoding="utf-8",
        )
        (self.project / "animations.json").write_text('{"slides":{"01_page":{}}}', encoding="utf-8")
        self.slide.write_bytes(_document("", "x-foo"))
        good = self.slide.with_name("02_page.svg")
        good.write_bytes(_document('<rect width="40" height="40" fill="#003366"/>'))
        with redirect_stdout(io.StringIO()):
            bad_result, good_result = SVGQualityChecker().check_directory(str(self.project))
        self.assertIn("UTF-8", " ".join(bad_result["errors"]))
        self.assertTrue(good_result["passed"], good_result["errors"])

    def test_nested_encoding_errors_are_resource_diagnostics(self) -> None:
        for encoding in ("x-foo", "GBK"):
            with self.subTest(encoding=encoding):
                source = _document("", encoding)
                self.assertIn("invalid SVG XML", svg_image_payload_error(source))
                self._picture(_inline("svg+xml", source))
                self.assertIn("invalid SVG XML", " ".join(self._check()["errors"]))
                with self.assertRaisesRegex(SvgNativeConversionError, "invalid SVG XML"):
                    self._export()

    def test_mixed_case_data_and_escaped_payloads_preserve_exact_bytes(self) -> None:
        info = PngInfo()
        info.add_text("label", "#23%23")
        stream = io.BytesIO()
        Image.new("RGB", (2, 2), "red").save(stream, "PNG", pnginfo=info)
        png = stream.getvalue()
        encoded = _inline("png", png)
        escaped = quote_from_bytes(png, safe="")
        self.assertIn("%23", escaped)
        header, payload = encoded.split(",", 1)
        self.assertTrue(payload.endswith("="))
        for href in (
            encoded,
            header + "," + quote_from_bytes(payload.encode()) + "#left",
            "dAtA:image/png," + escaped + "#left",
        ):
            with self.subTest(href=href[:40]):
                self._picture(href)
                result = self._check()
                self.assertTrue(result["passed"], result["errors"])
                _, media, *_ = self._export(image_optimize=False)
                self.assertEqual(list(media.values()), [png])

    def test_nested_svg_decoding_strips_fragments_without_relaxing_base64(self) -> None:
        nested = _document('<rect width="2" height="2" fill="#123456"/>')
        header, payload = _inline("svg+xml", nested).split(",", 1)
        for uri in (
            header + "," + quote_from_bytes(payload.encode()),
            "DaTa:image/svg+xml," + quote_from_bytes(nested),
        ):
            with self.subTest(uri=uri[:40]):
                self.assertIsNone(svg_data_uri_payload_error(uri + "#left"))
                self.assertIsNone(svg_image_payload_error(_document(f'<image href="{uri}#left"/>')))
        for invalid in ("%21", "%20", "%253D"):
            error = svg_data_uri_payload_error(header + "," + invalid + payload)
            self.assertIn("invalid embedded SVG data URI", error)
            self._picture("DATA:image/png;base64," + invalid + payload)
            with self.assertRaisesRegex(SvgNativeConversionError, "valid encoding"):
                self._export()
