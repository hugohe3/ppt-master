#!/usr/bin/env python3
"""
PPT Master - Offline Preview Font Tests

Check browser-only SVG font mounting and subprocess isolation with a temporary
TrueType cache. No installed fonts, browser, office suite or network are needed.

Usage:
    python3 -m unittest tests.test_font_preview

Examples:
    python3 -m unittest tests.test_font_preview.FontPreviewTests

Dependencies:
    Flask, fontTools and Pillow
"""

import hashlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import quote
from xml.etree import ElementTree as ET

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from PIL import Image

import font_assets
import pptx_preview
import visual_review
from font_resolver import load_font_catalog
from svg_editor import server


def _font_bytes() -> bytes:
    font = FontBuilder(1000, isTTF=True)
    glyphs = [".notdef", "A"]
    font.setupGlyphOrder(glyphs)
    font.setupCharacterMap({65: "A"})
    font.setupGlyf({name: TTGlyphPen(None).glyph() for name in glyphs})
    font.setupHorizontalMetrics({name: (500, 0) for name in glyphs})
    font.setupHorizontalHeader(ascent=800, descent=-200)
    font.setupNameTable({"familyName": "Demo", "styleName": "Regular"})
    font.setupOS2(fsType=0)
    font.setupPost()
    output = io.BytesIO()
    font.font.save(output)
    return output.getvalue()


class FontPreviewTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cache = self.root / "fonts & test"
        self.cache.mkdir()
        self.data = _font_bytes()
        self.entry = load_font_catalog()["noto-serif-sc"]
        self.path = self.cache / self.entry["filename"]
        self.url = "/fonts/" + quote(self.path.name)
        self.slide = self.root / "svg_output/01.svg"
        self.slide.parent.mkdir()
        self.slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            '<g style="font-family:Arial, Noto Serif SC Medium"><text id="t">示例</text></g>'
            '<text font-family="Noto Serif SC" display="none">Hidden</text></svg>',
            encoding="utf-8",
        )
        for change in (
            patch.dict(os.environ, PPT_MASTER_FONT_CACHE_DIR=str(self.cache)),
            patch.dict(self.entry, bytes=len(self.data), sha256=hashlib.sha256(self.data).hexdigest()),
            patch.object(font_assets, "_download", side_effect=AssertionError("Unexpected network access")),
            patch.dict(server._SLIDE_CACHE, clear=True),
        ):
            change.start()
            self.addCleanup(change.stop)

    def _client(self):
        with patch.object(server.threading.Thread, "start"):
            app = server.create_app(str(self.root), idle_timeout=0)
        app.testing = True
        return app.test_client()

    def test_route_limits_get_to_verified_catalog_files(self) -> None:
        client = self._client()
        self.assertEqual(client.get(self.url).status_code, 404)
        self.path.write_bytes(self.data)
        response = client.get(self.url)
        self.assertEqual((response.status_code, response.mimetype, response.data), (200, "font/ttf", self.data))
        self.assertEqual(client.post(self.url).status_code, 405)
        (self.cache / "foreign.ttf").write_bytes(self.data)
        for name in ("foreign.ttf", "..%2Fforeign.ttf", "..%5Cforeign.ttf", "sub/" + self.path.name):
            self.assertEqual(client.get("/fonts/" + name).status_code, 404)
        self.path.write_bytes(self.data[:-1] + bytes([self.data[-1] ^ 1]))
        self.assertEqual(client.get(self.url).status_code, 404)

    def test_route_rejects_symlink_even_for_matching_bytes(self) -> None:
        outside = self.root / "outside.ttf"
        outside.write_bytes(self.data)
        try:
            self.path.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self.assertEqual(self._client().get(self.url).status_code, 404)

    def test_only_visible_faces_follow_cache_and_staged_edits_without_persisting_css(self) -> None:
        client = self._client()
        url = "/api/slide/01.svg"
        original = self.slide.read_bytes()
        self.assertNotIn("@font-face", client.get(url).get_json()["content"])
        self.path.write_bytes(self.data)
        slide = client.get(url).get_json()
        css = ET.fromstring(slide["content"]).findtext("{http://www.w3.org/2000/svg}style")
        self.assertEqual(css.count("@font-face"), 1)
        self.assertIn(self.url, css)
        self.assertIn('"Noto Serif SC Medium"', css)
        self.assertIn('"wght" 500', css)
        self.assertNotIn("Arial", css)
        self.assertEqual(original, self.slide.read_bytes())
        response = client.post(url + "/edit", json={
            "source_digest": slide["source_digest"], "element_id": "t",
            "attrs": {"font-family": "思源宋体"},
        })
        self.assertEqual(response.status_code, 200)
        staged = client.get(url).get_json()["content"]
        self.assertIn('font-family:"思源宋体"', staged)
        self.assertIn("font-weight:200 900", staged)
        self.assertEqual(client.post("/api/save-all").get_json()["files_modified"], ["01.svg"])
        saved = self.slide.read_text(encoding="utf-8")
        self.assertIn("思源宋体", saved)
        self.assertNotIn("@font-face", saved)
        self.assertNotIn("/fonts/", saved)

    def test_legacy_font_names_are_quoted_only_in_preview_responses(self) -> None:
        original = (
            '<svg xmlns="http://www.w3.org/2000/svg" font-family="Source Serif 4, Noto Serif SC">'
            '<g style="fill:red; font-family: Hawaii 5-0, serif; font-size:20">'
            '<text id="t" font-family="Inter, Noto Sans SC">A'
            """<tspan font-family="'Source Serif 4', 'LXGW WenKai'">B</tspan>"""
            '</text></g></svg>'
        )
        self.slide.write_text(original, encoding="utf-8")
        client = self._client()
        url = "/api/slide/01.svg"
        slide = client.get(url).get_json()
        self.assertEqual(client.get(url).get_json()["content"], slide["content"])
        root = ET.fromstring(slide["content"])
        self.assertEqual(root.get("font-family"), "'Source Serif 4', Noto Serif SC")
        self.assertEqual(root[0].get("style"), "fill:red; font-family: 'Hawaii 5-0', serif; font-size:20")
        self.assertEqual(root[0][0].get("font-family"), "Inter, Noto Sans SC")
        self.assertEqual(root[0][0][0].get("font-family"), "'Source Serif 4', 'LXGW WenKai'")
        self.assertEqual(self.slide.read_text(encoding="utf-8"), original)

        response = client.post(url + "/edit", json={
            "source_digest": slide["source_digest"], "element_id": "t",
            "attrs": {"font-family": "Source Serif 4, LXGW WenKai"},
        })
        self.assertEqual(response.status_code, 200)
        staged = ET.fromstring(client.get(url).get_json()["content"])
        self.assertEqual(staged[0][0].get("font-family"), "'Source Serif 4', LXGW WenKai")
        self.assertEqual(client.post("/api/save-all").get_json()["files_modified"], ["01.svg"])
        saved = ET.parse(self.slide).getroot()
        self.assertEqual(saved.get("font-family"), "Source Serif 4, Noto Serif SC")
        self.assertEqual(saved[0].get("style"), ET.fromstring(original)[0].get("style"))
        self.assertEqual(saved[0][0].get("font-family"), "Source Serif 4, LXGW WenKai")

    def test_inline_styles_use_the_cached_italic_source_only_for_italic_runs(self) -> None:
        svg = (
            '<svg><text font-family="Inter">A<tspan font-style="italic">B</tspan></text>'
            '<text font-family="Fredoka" font-style="italic">C</text></svg>'
        )
        faces = server._preview_faces(ET.fromstring(svg))
        paths = {face.catalog_id: self.cache / load_font_catalog()[face.catalog_id]["filename"] for face in faces}
        self.assertEqual(set(paths), {"inter", "inter-italic", "fredoka"})
        with patch.object(server, "ensure_fonts_for_faces", return_value=paths):
            css = ET.fromstring(server._inline_fonts(svg, faces)).findtext("style")
        self.assertEqual(css.count("@font-face"), 3)
        self.assertEqual(css.count("font-style:italic"), 1)
        self.assertIn(quote(paths["inter-italic"].name) + '");font-weight:100 900;font-style:italic', css)

    def _overlay(self, env):
        overlay = Path(env["FONTCONFIG_FILE"])
        self.assertEqual(ET.parse(overlay).findtext("dir"), str(self.cache.resolve()))
        self.assertNotEqual(os.environ.get("FONTCONFIG_FILE"), str(overlay))
        return overlay

    def test_office_and_poppler_share_one_temporary_overlay(self) -> None:
        from pptx import Presentation

        self.path.write_bytes(self.data)
        deck = self.root / "deck.pptx"
        presentation = Presentation()
        presentation.slides.add_slide(presentation.slide_layouts[6])
        presentation.save(deck)
        overlays = []

        def run(command, *, env, **kwargs):
            overlays.append(self._overlay(env))
            if command[0] == "pdftoppm":
                Image.new("RGB", (20, 10)).save(command[-1] + "-1.ppm")
            else:
                work = Path(command[command.index("--outdir") + 1])
                fmt = command[command.index("--convert-to") + 1]
                (work / f"deck.{fmt}").write_bytes(b"test")
                if sys.platform.startswith("linux"):
                    self.assertEqual(Path(env["XDG_RUNTIME_DIR"]), work / "runtime")
            return subprocess.CompletedProcess(command, 0)

        args = pptx_preview.build_parser().parse_args([str(deck), "--no-contact-sheet", "--odp"])
        with (
            patch.object(pptx_preview.shutil, "which", side_effect=lambda tool: tool),
            patch.object(pptx_preview, "_needs_libreofficekit", return_value=False),
            patch.object(pptx_preview.subprocess, "run", side_effect=run),
        ):
            self.assertEqual(pptx_preview._preview(args, None)["png_count"], 1)
        self.assertEqual((len(overlays), len(set(overlays))), (3, 1))
        self.assertFalse(overlays[0].exists())

    def test_chart_reference_uses_isolated_svg_renderer(self) -> None:
        self.path.write_bytes(self.data)
        overlays = []

        def run(command, *, env):
            self.assertEqual(Path(command[1]).name, "svg_draft.py")
            overlays.append(self._overlay(env))

        with patch.object(pptx_preview, "_run", side_effect=run):
            pptx_preview._render_reference(self.slide, self.root / "slide.png")
        self.assertFalse(overlays[0].exists())

    def test_chromium_keeps_overlay_until_close_and_waits_for_webfonts(self) -> None:
        self.path.write_bytes(self.data)
        slide = self._client().get("/api/slide/01.svg").get_json()["content"]
        api = MagicMock()
        chromium = api.sync_playwright.return_value.__enter__.return_value.chromium
        browser = chromium.launch.return_value
        page = browser.new_context.return_value.new_page.return_value
        png = io.BytesIO()
        Image.new("RGB", (100, 100)).save(png, "PNG")
        page.screenshot.return_value = png.getvalue()
        overlays = []
        browser.close.side_effect = lambda: overlays.append(self._overlay(chromium.launch.call_args.kwargs["env"]))
        with (
            patch.dict(sys.modules, {"playwright": MagicMock(), "playwright.sync_api": api}),
            patch.object(visual_review, "fetch_slide_content", return_value=slide),
        ):
            records = visual_review.render_pages("http://localhost", ["01.svg"], self.root / "png")
        self.assertTrue(records[0]["ok"])
        self.assertIn("document.fonts.ready", page.evaluate.call_args.args[0])
        self.assertFalse(overlays[0].exists())
