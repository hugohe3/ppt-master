#!/usr/bin/env python3
"""Regression coverage for source font bundles in diagnostic PPTX rebuilds."""

from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from pptx import Presentation
from pptx.util import Inches

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from font_resolver import load_font_catalog  # noqa: E402
from pptx_delivery_check import audit_pptx_delivery, main as check_main  # noqa: E402
from pptx_embedded_fonts import (  # noqa: E402
    FONT_CONTENT_TYPE,
    FONT_MANIFEST_PATH,
    FONT_REL_TYPE,
    PML_NS,
    REL_NS,
    EmbeddedFontError,
    capture_embedded_fonts,
    write_embedded_font_bundle,
)
from pptx_workspace import conversion_report_path  # noqa: E402
from pptx_to_svg.converter import ConvertOptions, convert_pptx_to_svg  # noqa: E402
from svg_to_pptx import create_pptx_with_native_svg  # noqa: E402
from svg_to_pptx.drawingml.theme_fonts import load_theme_font_spec_from_pages  # noqa: E402
from svg_to_pptx.pptx_package.cli import _load_diagnostic_import_source, main as export_main  # noqa: E402


class EmbeddedFontTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.manifest = self.root / FONT_MANIFEST_PATH

    def _capture(self, attributes: dict[str, str], family: str = "Example") -> None:
        source = ET.fromstring(
            f'<p:presentation xmlns:p="{PML_NS}" xmlns:r="{REL_NS}" firstSlideNum="9">'
            f'<p:embeddedFontLst><p:embeddedFont><p:font typeface="{family}"/>'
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

    def _pin_cache(self, *additional_sources: str) -> None:
        cache = self.root / "fonts"
        cache.mkdir()
        builder = FontBuilder(1000, isTTF=True)
        cmap = {ord(ch): f"uni{ord(ch):04X}" for ch in " ABZé—中甲龘"}
        names = [".notdef", *cmap.values()]
        builder.setupGlyphOrder(names)
        builder.setupCharacterMap(cmap)
        builder.setupGlyf({name: TTGlyphPen(None).glyph() for name in names})
        builder.setupHorizontalMetrics(dict.fromkeys(names, (500, 0)))
        builder.setupHorizontalHeader(ascent=800, descent=-200)
        builder.setupNameTable({"familyName": "Tiny", "styleName": "Regular"})
        builder.setupOS2(fsType=0)
        builder.setupPost()
        builder.setupFvar([("wght", 100, 100, 900, "Weight")], [])
        builder.setupGvar({})
        for source in ("inter", "noto-serif-sc", *additional_sources):
            entry = load_font_catalog()[source]
            # Distinct advance widths expose accidental relabeling of upright outlines.
            width = 620 if entry.get("style") == "italic" else 500
            builder.font["hmtx"][cmap[65]] = (width, 0)
            buffer = io.BytesIO()
            builder.save(buffer)
            data = buffer.getvalue()
            (cache / entry["filename"]).write_bytes(data)
            pin = patch.dict(entry, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            pin.start()
            self.addCleanup(pin.stop)
        env = patch.dict(os.environ, PPT_MASTER_FONT_CACHE_DIR=str(cache))
        env.start()
        self.addCleanup(env.stop)

    def _build(self, text: str, **kwargs) -> Path:
        svg = self.root / "01_text.svg"
        svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            f'font-size="24" lang="zh-CN">{text}</svg>', encoding="utf-8",
        )
        output = self.root / "generated.pptx"
        theme = load_theme_font_spec_from_pages(self.root, svg_files=[svg])
        self.assertTrue(create_pptx_with_native_svg(
            [svg], output, resource_root=self.root, pptx_structure="flat",
            theme_font_spec=theme, verbose=False, allow_font_download=False, **kwargs,
        ))
        return output

    def test_build_modes_only_embed_painted_slots_and_resolve_theme(self) -> None:
        self._pin_cache()
        text = (
            '<text x="30" y="50" font-family="Inter, Noto Serif SC Medium">A中</text>'
            '<text x="30" y="90" font-family="Inter, Noto Sans SC" font-weight="bold">B</text>'
            '<text x="30" y="130" font-family="Arial, Microsoft YaHei">Z甲</text>'
        )
        for mode in ("subset", "editable", "full", "none"):
            with self.subTest(mode=mode):
                warnings = []
                path = self._build(text, font_embed=mode, font_warnings=warnings)
                self.assertEqual(warnings, [])
                report = audit_pptx_delivery(path)
                self.assertEqual(report["errors"], [])
                self.assertNotIn("font_glyph_coverage", {item["code"] for item in report["advisories"]})
                with ZipFile(path) as archive:
                    root = ET.fromstring(archive.read("ppt/presentation.xml"))
                    tags = [node.tag.split("}")[-1] for node in root]
                    fonts = [name for name in archive.namelist() if name.endswith(".fntdata")]
                    if mode == "none":
                        self.assertEqual(fonts, [])
                        self.assertNotIn("embeddedFontLst", tags)
                        continue
                    self.assertEqual(len(fonts), 3)
                    self.assertIn(b'typeface="+m', archive.read("ppt/slides/slide1.xml"))
                    self.assertLess(tags.index("notesSz"), tags.index("embeddedFontLst"))
                    self.assertLess(tags.index("embeddedFontLst"), tags.index("defaultTextStyle"))
                    self.assertEqual(root.get("embedTrueTypeFonts"), "1")
                    self.assertEqual(root.get("saveSubsetFonts"), "0" if mode == "full" else "1")
                    summary = report["fonts"]["embedded"]
                    self.assertEqual(summary["part_count"], 3)
                    self.assertEqual(summary["bytes"], sum(archive.getinfo(name).file_size for name in fonts))
                    self.assertEqual(summary["families"], ["Inter", "Noto Serif SC Medium"])
                    self.assertEqual(summary["flags"]["saveSubsetFonts"], root.get("saveSubsetFonts"))
                    ct = ET.fromstring(archive.read("[Content_Types].xml"))
                    self.assertEqual([node.get("ContentType") for node in ct if node.get("Extension") == "fntdata"],
                                     [FONT_CONTENT_TYPE])
                    rels = ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
                    targets = {r.get("Id"): "ppt/" + r.get("Target") for r in rels if r.get("Type") == FONT_REL_TYPE}
                    self.assertCountEqual(targets.values(), fonts)
                    for entry in root.iter(f"{{{PML_NS}}}embeddedFont"):
                        descriptor = entry[0]
                        family = descriptor.get("typeface")
                        cjk = family == "Noto Serif SC Medium"
                        self.assertEqual(descriptor.get("charset"), "-122" if cjk else "0")
                        self.assertEqual(descriptor.get("pitchFamily"), "18" if cjk else "34")
                        for slot in entry[1:]:
                            data = archive.read(targets[slot.get(f"{{{REL_NS}}}id")])
                            size = struct.unpack_from("<I", data, 4)[0]
                            bold = slot.tag.endswith("}bold")
                            with TTFont(io.BytesIO(data[-size:])) as font:
                                self.assertNotIn("fvar", font)
                                self.assertEqual(font["name"].getDebugName(1), family)
                                self.assertEqual(font["OS/2"].usWeightClass, 500 if cjk else 700 if bold else 400)
                                codes = set(font.getBestCmap())
                            if mode == "subset":
                                self.assertEqual(codes, set(map(ord, " 中" if cjk else " B" if bold else " A")))
                            else:
                                self.assertIn(ord("é"), codes)
                                self.assertEqual(ord("龘") in codes, mode == "full")
                                self.assertEqual(ord("甲") in codes, cjk or mode == "full")

    def test_delivery_checks_each_slot_and_only_reports_affected_pages(self) -> None:
        from font_subsetting import build_embedded_eot_font

        self._pin_cache("inter-italic")
        slides = []
        for page, text in enumerate(("A", "AB", "Aλ", "Aλλ"), 1):
            svg = self.root / f"{page:02}_text.svg"
            svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en" font-size="24">'
                '<text x="30" y="50" font-family="Inter">B</text>'
                f'<text x="30" y="90" font-family="Inter" font-weight="bold" font-style="italic">{text}</text>'
                '</svg>', encoding="utf-8",
            )
            slides.append(svg)

        def drop_b(source, family, weight, italic, codes, **kwargs):
            # Leave B in Regular so a family-wide union would hide the defect.
            if italic:
                codes = codes - {ord("B")}
            return build_embedded_eot_font(source, family, weight, italic, codes, **kwargs)

        path = self.root / "missing.pptx"
        with patch("font_subsetting.build_embedded_eot_font", side_effect=drop_b):
            self.assertTrue(create_pptx_with_native_svg(
                slides, path, resource_root=self.root, pptx_structure="flat",
                verbose=False, allow_font_download=False, workers=1,
            ))
        report = audit_pptx_delivery(path)
        error, = report["errors"]
        self.assertEqual(error["code"], "embedded_font_missing_glyph")
        self.assertEqual((error["family"], error["slot"]), ("Inter", "boldItalic"))
        self.assertEqual((error["sample"], error["count"], error["pages"]), ("B", 1, [2]))
        warning, = [item for item in report["advisories"] if item["code"] == "font_glyph_coverage"]
        self.assertEqual((warning["family"], warning["slot"]), ("Inter", "boldItalic"))
        self.assertEqual((warning["sample"], warning["count"], warning["pages"]), ("λ", 1, [3, 4]))
        self.assertIn("fallback", warning["message"])

        with (
            patch.dict(os.environ, PPT_MASTER_FONT_CACHE_DIR=str(self.root / "empty")),
            patch("font_assets.build_opener") as network,
        ):
            report = audit_pptx_delivery(path)
        network.assert_not_called()
        self.assertEqual(report["errors"], [])
        warning, = [item for item in report["advisories"] if item["code"] == "font_glyph_coverage"]
        self.assertEqual((warning["count"], warning["pages"]), (2, [2, 3, 4]))

    def test_delivery_ignores_spacing_controls_selectors_and_unembedded_fonts(self) -> None:
        self._pin_cache()
        path = self._build(
            '<text x="30" y="50" font-family="Inter">A\u00a0 \t\n\u200b\u200d\ufe0f\U000E0100B</text>'
            '<text x="30" y="90" font-family="Arial">λ</text>'
        )
        report = audit_pptx_delivery(path)
        self.assertIn("embedded", report["fonts"])
        self.assertEqual(report["errors"], [])
        self.assertNotIn("font_glyph_coverage", {item["code"] for item in report["advisories"]})
        with patch.dict(sys.modules, {"fontTools": None}):
            report = audit_pptx_delivery(path)
        self.assertEqual(report["errors"], [])
        self.assertIn("font_coverage_unavailable", {item["code"] for item in report["advisories"]})

    def test_source_font_gap_is_advisory_even_for_full_embedding(self) -> None:
        self._pin_cache()
        for mode in ("subset", "full"):
            with self.subTest(mode=mode):
                path = self._build('<text x="30" y="50" font-family="Inter">A✕</text>', font_embed=mode)
                report = audit_pptx_delivery(path)
                self.assertEqual(report["status"], "passed-with-advisories")
                warning, = [item for item in report["advisories"] if item["code"] == "font_glyph_coverage"]
                self.assertEqual((warning["slot"], warning["pages"], warning["sample"]), ("regular", [1], "✕"))

    def test_italic_and_bold_italic_use_the_dedicated_variable_sources(self) -> None:
        self._pin_cache("inter-italic", "source-serif-4-italic", "playfair-display-italic")
        families = ("Inter", "Source Serif 4", "Playfair Display")
        text = '<text x="30" y="50" font-family="Inter">A</text>' + "".join(
            f'<text x="30" y="{100 + i * 80}" font-family="{family}" font-style="italic">'
            'A<tspan font-weight="bold">A</tspan></text>'
            for i, family in enumerate(families)
        )
        warnings = []
        path = self._build(text, font_embed="subset", font_warnings=warnings)
        self.assertEqual(warnings, [])
        with ZipFile(path) as archive:
            root = ET.fromstring(archive.read("ppt/presentation.xml"))
            rels = ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
            targets = {r.get("Id"): "ppt/" + r.get("Target") for r in rels if r.get("Type") == FONT_REL_TYPE}
            self.assertEqual(len(targets), 7)
            slots = {e[0].get("typeface"): list(e)[1:] for e in root.iter(f"{{{PML_NS}}}embeddedFont")}
            self.assertCountEqual(slots, families)
            for family, entries in slots.items():
                expected = (["regular"] if family == "Inter" else []) + ["italic", "boldItalic"]
                self.assertEqual([node.tag.split("}")[-1] for node in entries], expected)
                for node, style in zip(entries, expected):
                    data = archive.read(targets[node.get(f"{{{REL_NS}}}id")])
                    size = struct.unpack_from("<I", data, 4)[0]
                    italic = style != "regular"
                    self.assertEqual(data[27], int(italic))
                    with TTFont(io.BytesIO(data[-size:])) as font:
                        self.assertNotIn("fvar", font)
                        self.assertEqual(font["OS/2"].usWeightClass, 700 if style == "boldItalic" else 400)
                        self.assertEqual(font["hmtx"][font.getBestCmap()[65]][0], 620 if italic else 500)

    def test_preserved_family_gets_only_missing_slots(self) -> None:
        self._pin_cache()
        self._capture({"saveSubsetFonts": "0"}, "Inter")
        bundle = _load_diagnostic_import_source(self.root)[3]
        text = (
            '<text x="30" y="50" font-family="Inter">A</text>'
            '<text x="30" y="90" font-family="Inter" font-weight="bold">B</text>'
        )
        path = self._build(text, source_embedded_fonts=bundle)
        with ZipFile(path) as archive:
            self.assertEqual(archive.read("ppt/fonts/font1.fntdata"), b"source font")
            self.assertIn("ppt/fonts/font2.fntdata", archive.namelist())
            root = ET.fromstring(archive.read("ppt/presentation.xml"))
            entry, = root.iter(f"{{{PML_NS}}}embeddedFont")
            self.assertEqual([node.tag.split("}")[-1] for node in entry], ["font", "regular", "bold"])
            self.assertNotEqual(entry[1].attrib, entry[2].attrib)
        with ZipFile(self._build(text, font_embed="none", source_embedded_fonts=bundle)) as archive:
            self.assertEqual(archive.read("ppt/fonts/font1.fntdata"), b"source font")
            self.assertNotIn("ppt/fonts/font2.fntdata", archive.namelist())

    def test_real_font_bytes_bound_to_draft_check_and_publish(self) -> None:
        self._pin_cache()
        svg = self.root / "svg_final/01_title.svg"
        svg.parent.mkdir()
        svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            '<text x="10" y="20" font-family="Inter" font-size="20">AB</text></svg>',
            encoding="utf-8",
        )
        preview = self.root / "validation/preview"
        receipt = preview / "delivery_receipt.json"
        opts = ["--font-embed", "full", "--no-font-download"]
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            status = export_main([str(self.root), "-s", "final", "--draft", *opts])
            self.assertEqual(status, 0, log.getvalue())
            status = check_main([
                str(preview / "draft.pptx"), "--source-report", str(preview / "draft.report.json"),
                "--json", "--receipt-out", str(receipt),
            ])
            self.assertEqual(status, 0, log.getvalue())
            result = json.loads(receipt.read_bytes())
            self.assertEqual(result["font_embed"], "full")
            info = result["embedded_fonts"]
            self.assertEqual(info["families"], ["Inter"])
            self.assertEqual(info["flags"]["saveSubsetFonts"], "0")
            self.assertEqual(info, json.loads((preview / "draft_meta.json").read_bytes())["embedded_fonts"])
            self.assertRegex(info["fingerprint"], r"^[0-9a-f]{64}$")
            self.assertNotEqual(export_main([str(self.root), "--publish-draft"]), 0)
            with patch("font_subsetting.build_embedded_eot_font") as rebuild:
                self.assertEqual(export_main([str(self.root), "--publish-draft", *opts]), 0, log.getvalue())
                rebuild.assert_not_called()
        published, = (self.root / "exports").glob("*.pptx")
        self.assertEqual(hashlib.sha256(published.read_bytes()).hexdigest(), result["pptx_sha256"])

    def test_new_roundtrip_slot_covers_passthrough_pages_without_changing_them(self) -> None:
        self._pin_cache()
        source = self.root / "source.pptx"
        project = self.root / "workspace"
        result = self.root / "result.pptx"
        deck = Presentation()
        for text, family in (("B", "Inter"), ("Z", "Inter"), ("甲", "Noto Serif SC")):
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            shape = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(1))
            run = shape.text_frame.paragraphs[0].add_run()
            run.font.name = family
            run.text = text
        deck.save(source)
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            convert_pptx_to_svg(source, project, ConvertOptions(inheritance_mode="both", roundtrip=True))
            page = project / "authoring-svg-flat/slide_01.svg"
            svg = page.read_text(encoding="utf-8")
            self.assertIn(">B<", svg)
            page.write_text(svg.replace(">B<", ">A<"), encoding="utf-8")
            status = export_main([str(project), "--roundtrip", "--no-font-download", "-o", str(result)])
        self.assertEqual(status, 0, log.getvalue())
        with ZipFile(result) as archive, ZipFile(source) as original:
            for page in ("ppt/slides/slide2.xml", "ppt/slides/slide3.xml"):
                self.assertEqual(archive.read(page), original.read(page))
            part, = (name for name in archive.namelist() if name.endswith(".fntdata"))
            data = archive.read(part)
            with TTFont(io.BytesIO(data[-struct.unpack_from("<I", data, 4)[0]:])) as font:
                self.assertEqual(font["name"].getDebugName(1), "Inter")
                self.assertEqual(set(font.getBestCmap()), set(map(ord, " AZ")))

    def test_no_asset_work_for_standard_decks_or_disabled_embedding(self) -> None:
        with (
            patch("font_assets.ensure_fonts_for_faces") as fetch,
            patch("font_subsetting.require_fonttools") as require,
        ):
            self._build('<text x="30" y="50" font-family="Arial, STKaiti">A中</text>')
            self._build('<text x="30" y="50" font-family="Inter">A</text>', font_embed="none")
        fetch.assert_not_called()
        require.assert_not_called()

    def test_missing_fonttools_and_offline_misses_are_recoverable(self) -> None:
        text = '<text x="30" y="50" font-family="Inter">A</text>'
        for unavailable in (True, False):
            warnings = []
            with (
                patch.dict(os.environ, PPT_MASTER_FONT_CACHE_DIR=str(self.root / "absent")),
                patch.dict(sys.modules, {"fontTools": None} if unavailable else {}),
                patch("font_assets.build_opener") as network,
                redirect_stderr(io.StringIO()) as log,
            ):
                path = self._build(text, font_warnings=warnings)
            network.assert_not_called()
            self.assertEqual(len(warnings), 1)
            self.assertIn("fonttools" if unavailable else "offline", warnings[0].lower())
            self.assertIn(warnings[0], log.getvalue())
            with ZipFile(path) as archive:
                self.assertFalse(any(part.endswith(".fntdata") for part in archive.namelist()))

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
