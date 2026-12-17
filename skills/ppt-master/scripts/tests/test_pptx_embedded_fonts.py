#!/usr/bin/env python3
"""Regression coverage for source font bundles in diagnostic PPTX rebuilds."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pptx_embedded_fonts import (  # noqa: E402
    FONT_MANIFEST_PATH,
    FONT_REL_TYPE,
    PML_NS,
    REL_NS,
    EmbeddedFontError,
    capture_embedded_fonts,
    write_embedded_font_bundle,
)
from pptx_workspace import conversion_report_path  # noqa: E402
from svg_to_pptx import create_pptx_with_native_svg  # noqa: E402
from svg_to_pptx.pptx_package.cli import _load_diagnostic_import_source  # noqa: E402


class EmbeddedFontTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.manifest = self.root / FONT_MANIFEST_PATH

    def _capture(self, attributes: dict[str, str]) -> None:
        source = ET.fromstring(
            f'<p:presentation xmlns:p="{PML_NS}" xmlns:r="{REL_NS}" firstSlideNum="9">'
            '<p:embeddedFontLst><p:embeddedFont><p:font typeface="Example"/>'
            '<p:regular r:id="rId80"/></p:embeddedFont></p:embeddedFontLst></p:presentation>'
        )
        source.attrib.update(attributes)
        target = "ppt/fonts/sample.fntdata"
        bundle = capture_embedded_fonts(
            source, {"rId80": {"type": FONT_REL_TYPE, "target": target}},
            {target: b"source font"}.get,
        )
        descriptor, _ = write_embedded_font_bundle(self.root, bundle)
        report = conversion_report_path(self.root)
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps({"sourceDocument": {"embeddedFonts": descriptor}}), encoding="utf-8")

    def test_source_font_flags_survive_capture_sidecar_and_reinstall(self) -> None:
        for flags in (
            {"embedTrueTypeFonts": "1", "saveSubsetFonts": "0"},
            {"embedTrueTypeFonts": "false", "saveSubsetFonts": "true"},
            {},
        ):
            with self.subTest(flags=flags):
                self._capture(flags)
                bundle = _load_diagnostic_import_source(self.root)[3]
                svg = self.root / "01_text.svg"
                svg.write_text(
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
                    '<text x="20" y="50" font-family="Example" font-size="20">Sample</text></svg>',
                    encoding="utf-8",
                )
                output = self.root / "rebuilt.pptx"
                self.assertTrue(create_pptx_with_native_svg(
                    [svg], output, resource_root=self.root, pptx_structure="flat",
                    source_embedded_fonts=bundle, verbose=False,
                ))
                with ZipFile(output) as archive:
                    presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
                    self.assertEqual(archive.read("ppt/fonts/font1.fntdata"), b"source font")
                for name in ("embedTrueTypeFonts", "saveSubsetFonts"):
                    self.assertEqual(presentation.get(name), flags.get(name))
                self.assertNotEqual(presentation.get("firstSlideNum"), "9")
                self.assertIsNotNone(presentation.find(f"{{{PML_NS}}}embeddedFontLst"))

    def test_legacy_and_invalid_sidecar_flags(self) -> None:
        self._capture({"embedTrueTypeFonts": "1"})
        manifest = json.loads(self.manifest.read_text(encoding="utf-8"))
        del manifest["presentationAttributes"]
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertIsNone(_load_diagnostic_import_source(self.root)[3].presentation_attributes)
        for invalid in ({"firstSlideNum": "1"}, {"embedTrueTypeFonts": "yes"}, []):
            with self.subTest(invalid=invalid):
                manifest["presentationAttributes"] = invalid
                self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaises(EmbeddedFontError):
                    _load_diagnostic_import_source(self.root)
