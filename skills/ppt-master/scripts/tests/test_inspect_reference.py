#!/usr/bin/env python3
"""
PPT Master - Reference Inspection Tests

Exercise the project CLI with real in-memory presentation content and local images.

Usage:
    python3 -m unittest tests.test_inspect_reference

Examples:
    python3 -m unittest tests.test_inspect_reference.InspectReferenceTests

Dependencies:
    python-pptx, Pillow and the bundled project tools. LibreOffice is optional.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

_SCRIPTS = Path(__file__).resolve().parents[1]
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import pptx_preview  # noqa: E402
import project_manager  # noqa: E402


def _deck(path: Path, *titles: str, pictures: bool = False, layout_picture: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    deck = Presentation()
    deck.slide_width, deck.slide_height = 12192000, 6858000
    if layout_picture:
        bg_png = io.BytesIO()
        Image.new("RGB", (1280, 720), "#E6F0FA").save(bg_png, format="PNG")
        bg_png.seek(0)
        layout = deck.slide_layouts[6]
        _, r_id = layout.part.get_or_add_image_part(bg_png)
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls
        layout._element.cSld.insert(
            0,
            parse_xml(
                f'<p:bg {nsdecls("p", "a", "r")}><p:bgPr><a:blipFill>'
                f'<a:blip r:embed="{r_id}"/><a:stretch><a:fillRect/></a:stretch>'
                f'</a:blipFill><a:effectLst/></p:bgPr></p:bg>'
            ),
        )
    for number, title in enumerate(titles):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        box = slide.shapes.add_textbox(Inches(1), Inches(0.5), Inches(10), Inches(1))
        run = box.text_frame.paragraphs[0].add_run()
        run.text = title
        run.font.name = "Aptos Display"
        run.font.size = Pt(30)
        run.font.color.rgb = RGBColor.from_string("002060")
        if pictures:
            sizes = [(48, 48), (1857, 914)] if number == 0 else [(1857, 914)]
            for size in sizes:
                png = io.BytesIO()
                Image.new("RGB", size, "#348050").save(png, format="PNG")
                slide.shapes.add_picture(png, Inches(1), Inches(2), Inches(5))
    deck.save(path)
    return path


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class InspectReferenceTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base / "work_ppt169_20261221"
        self.project.mkdir()
        self.root = self.project / "analysis/reference_decks"

    def _cli(self, *args, code=0) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = project_manager.main(list(map(str, args)))
        self.assertEqual(result, code, out.getvalue() + err.getvalue())
        if code == 0:
            self.assertEqual(err.getvalue(), "")
        return out.getvalue()

    def _inspect(self, *args, code=0) -> dict:
        output = self._cli("inspect-reference", self.project, *args, "--json", code=code)
        self.assertEqual(len(output.splitlines()), 1, output)
        return json.loads(output)

    def test_summary_counts_slide_styles_and_orders_images_by_area(self) -> None:
        title = "Brand #ABCDEF " + "example " * 20
        source = _deck(self.base / "品牌 样稿.PPTX", title, "Details", pictures=True)
        original = source.read_bytes()
        sources = self.project / "sources"
        sources.mkdir()
        (sources / "facts.md").write_bytes(b"Original facts")
        with patch.object(pptx_preview, "_find_soffice", side_effect=AssertionError("unexpected probe")):
            receipt = self._inspect(source, "--skip-preview")

        entry, = receipt["references"]
        self.assertEqual(receipt["index_path"], "analysis/reference_decks/index.json")
        self.assertEqual(_read(self.project / receipt["index_path"])["references"], [entry])
        self.assertEqual(entry["canvas_sized_image_count"], 1)
        summary = _read(self.project / entry["summary_path"])
        self.assertEqual(summary["source_pptx"], str(source))
        self.assertEqual(summary["name"], source.name)
        self.assertEqual(summary["slug"], "品牌_样稿")
        self.assertEqual(summary["output_dir"], "analysis/reference_decks/品牌_样稿")
        self.assertEqual(summary["preview_status"], "skipped")
        self.assertIsNone(summary["contact_sheet"])
        directory = self.project / summary["output_dir"]
        manifest = _read(directory / "analysis/manifest.json")
        self.assertEqual(summary["canvas"], {"width_px": 1280, "height_px": 720, "viewBox": "0 0 1280 720"})
        self.assertEqual(summary["slide_count"], 2)
        self.assertEqual(summary["master_count"], len(manifest["masters"]))
        self.assertEqual(summary["layout_count"], len(manifest["layouts"]))
        self.assertEqual(summary["theme_colors"], manifest["theme"]["colors"])
        self.assertEqual(summary["theme_fonts"], manifest["theme"]["fonts"])
        self.assertEqual(summary["top_svg_colors"], [{"hex": "#002060", "count": 2}])
        self.assertEqual(summary["top_svg_fonts"], [{"font_family": '"Aptos Display", sans-serif', "count": 2}])
        first, second = summary["slides"]
        self.assertEqual(first["sample_text"], title[:100])
        self.assertEqual(first["layout"], "Blank")
        self.assertEqual(first["svg_file"], "authoring-svg/slide_01.svg")
        self.assertTrue((directory / first["svg_file"]).is_file())
        self.assertTrue((directory / "svg/slide_01.svg").is_file())
        large, small = summary["reusable_images"]
        self.assertEqual((large["width"], large["height"], large["ratio"]), (1857, 914, 2.03))
        self.assertEqual(large["used_on_slides"], [1, 2])
        self.assertFalse(large["from_master_or_layout"])
        self.assertEqual(large["used_in_masters"], [])
        self.assertEqual(large["used_in_layouts"], [])
        self.assertEqual(small["used_on_slides"], [1])
        self.assertEqual(summary["assets_sheet"], "analysis/reference_decks/品牌_样稿/assets_sheet.png")
        self.assertTrue((self.project / summary["assets_sheet"]).is_file())
        self.assertEqual(entry["assets_sheet"], summary["assets_sheet"])
        self.assertEqual(entry["master_layout_image_count"], 0)
        self.assertEqual(second["images"], [large["filename"]])
        self.assertEqual(set(first["images"]), {large["filename"], small["filename"]})
        image = self.project / large["path"]
        self.assertEqual(image, directory / "images" / large["filename"])
        self.assertEqual(large["bytes"], image.stat().st_size)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual({p.name: p.read_bytes() for p in sources.iterdir()}, {"facts.md": b"Original facts"})
        self.assertFalse((self.project / "images").exists())
        self.assertFalse((self.project / "analysis/source_profile.json").exists())

    def test_same_stems_append_and_refresh_only_the_matching_source(self) -> None:
        first = _deck(self.base / "a/Brand.pptx", "First")
        second = _deck(self.base / "b/Brand.pptx", "Second", "Extra", pictures=True)
        with patch.object(pptx_preview, "_find_soffice", return_value=None):
            entries = self._inspect(first, second)["references"]
        self.assertEqual([item["slug"] for item in entries], ["Brand", "Brand_2"])
        for entry in entries:
            summary = _read(self.project / entry["summary_path"])
            self.assertEqual(summary["preview_status"], "skipped_no_libreoffice")
            self.assertIsNone(summary["contact_sheet"])
        first_summary = self.root / "Brand/summary.json"
        before = first_summary.read_bytes()
        third = _deck(self.base / "c/brand.pptx", "Third")
        _deck(second, "Revised")
        updated = self._inspect(third, second, second, "--skip-preview")["references"]
        self.assertEqual([item["slug"] for item in updated], ["brand_3", "Brand_2"])
        index = _read(self.root / "index.json")["references"]
        self.assertEqual({entry["source_pptx"] for entry in index}, set(map(str, (first, second, third))))
        self.assertEqual(len(index), 3)
        self.assertEqual(first_summary.read_bytes(), before)
        refreshed = self.root / "Brand_2"
        self.assertEqual(_read(refreshed / "summary.json")["slides"][0]["sample_text"], "Revised")
        self.assertFalse((refreshed / "authoring-svg/slide_02.svg").exists())
        self.assertEqual(list((refreshed / "images").iterdir()), [])
        self.assertIsNone(_read(refreshed / "summary.json")["assets_sheet"])
        self.assertFalse((refreshed / "assets_sheet.png").exists())
        self.assertFalse((self.project / "sources").exists())

    def test_master_or_layout_images_are_flagged_and_sheet_rendered(self) -> None:
        source = _deck(self.base / "themed.pptx", "Cover", layout_picture=True)
        entry, = self._inspect(source, "--skip-preview")["references"]
        self.assertEqual(entry["master_layout_image_count"], 1)
        summary = _read(self.project / entry["summary_path"])
        bg, = summary["reusable_images"]
        self.assertTrue(bg["from_master_or_layout"])
        self.assertEqual(bg["used_in_layouts"], ["Blank"])
        self.assertEqual(summary["assets_sheet"], "analysis/reference_decks/themed/assets_sheet.png")
        self.assertTrue((self.project / summary["assets_sheet"]).is_file())

    def test_slug_avoids_windows_device_names_and_index_file(self) -> None:
        device = _deck(self.base / "AUX!.pptx", "Device")
        index = _deck(self.base / "Index.json.pptx", "Index")
        entries = self._inspect(device, index, "--skip-preview")["references"]
        self.assertEqual([item["slug"] for item in entries], ["_AUX", "Index.json_2"])
        self.assertEqual(_read(self.root / "index.json")["references"], entries)

    def test_linked_analysis_cannot_write_to_content_sources(self) -> None:
        sources = self.project / "sources"
        sources.mkdir()
        try:
            (self.project / "analysis").symlink_to(sources, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        source = _deck(self.base / "style.pptx", "Report")
        self.assertIn("unlinked", self._inspect(source, "--skip-preview", code=1)["error"])
        self.assertEqual(list(sources.iterdir()), [])

    def test_preview_failure_retains_extraction_and_drops_old_sheet(self) -> None:
        source = _deck(self.base / "example.pptx", "Report")
        run = subprocess.run

        def render(command, **kwargs):
            if Path(command[1]).name != "pptx_preview.py":
                return run(command, **kwargs)
            self.assertEqual(command[2], str(source))
            self.assertIn("--json", command)
            sheet = Path(command[command.index("--out-dir") + 1]) / "contact_sheet.png"
            if sheet_ready:
                sheet.parent.mkdir()
                Image.new("RGB", (32, 24)).save(sheet)
                return subprocess.CompletedProcess(command, 0, json.dumps({"contact_sheet": str(sheet)}), "")
            return subprocess.CompletedProcess(command, 1, "", "Preview failed: Impress timed out")

        with patch.object(pptx_preview, "_find_soffice", return_value="soffice"), \
                patch.object(subprocess, "run", side_effect=render):
            sheet_ready = True
            text = self._cli("inspect-reference", self.project, source)
            summary = _read(self.root / "example/summary.json")
            self.assertEqual(summary["preview_status"], "passed")
            self.assertEqual(summary["contact_sheet"], "analysis/reference_decks/example/preview/contact_sheet.png")
            sheet = self.project / summary["contact_sheet"]
            self.assertTrue(sheet.is_file())
            cues = ("1280 x 720", "#002060", "Aptos Display", "Images: 0", "summary.json", "contact_sheet.png")
            for value in cues:
                self.assertIn(value, text)
            sheet_ready = False
            item, = self._inspect(source)["references"]
        self.assertEqual(item["preview_status"], "failed")
        self.assertIn("Impress timed out", item["preview_error"])
        self.assertIsNone(item["contact_sheet"])
        self.assertFalse(sheet.exists())
        self.assertTrue((self.root / "example/authoring-svg/slide_01.svg").is_file())
        self.assertTrue(item["top_svg_colors"])
        self.assertTrue(item["top_svg_fonts"])

    def test_invalid_inputs_fail_before_import_and_preserve_prior_results(self) -> None:
        source = _deck(self.base / "valid.pptx", "Report")
        missing = self.base / "missing"
        error = self._cli("inspect-reference", missing, source, "--json", code=1)
        self.assertIn(str(missing), json.loads(error)["error"])
        self.assertFalse(missing.exists())
        other = self.base / "report.txt"
        other.write_bytes(b"plain text")
        for invalid in (other, self.base / "missing.pptx"):
            with self.subTest(invalid=invalid):
                error = self._inspect(source, invalid, code=1)["error"]
                self.assertIn(".pptx", error)
                self.assertIn(str(invalid), error)
                self.assertFalse(self.root.exists())

        self._inspect(source, "--skip-preview")
        source.write_bytes(b"broken pptx")
        self.assertIn("pptx_template_import.py", self._inspect(source, "--skip-preview", code=1)["error"])
        self.assertEqual(_read(self.root / "valid/summary.json")["slides"][0]["sample_text"], "Report")
        self.assertEqual(source.read_bytes(), b"broken pptx")

    def test_project_checks_only_see_authored_pages_and_images(self) -> None:
        source = _deck(self.base / "style.pptx", "Reference", pictures=True)
        self._inspect(source, "--skip-preview")
        (self.root / "style/authoring-svg/99_bad.svg").write_text("<invalid", encoding="utf-8")
        (self.root / "style/images/image_sources.json").write_text("invalid", encoding="utf-8")
        page = self.project / "svg_output/01_cover.svg"
        page.parent.mkdir()
        page.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
            'data-pptx-page-role="cover" font-family="Arial, sans-serif">'
            '<g id="title" data-pptx-bounds="80 60 600 100">'
            '<text x="80" y="120" font-size="40" fill="#182F42">New content</text></g></svg>',
            encoding="utf-8",
        )
        validation = self._cli("validate", self.project)
        self.assertNotIn("[WARN]", validation)
        check = subprocess.run(
            [sys.executable, str(_SCRIPTS / "svg_quality_checker.py"), str(self.project),
             "--quick-generate", "--receipt", "json"],
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        receipt = json.loads(check.stdout)
        self.assertEqual(receipt["files_checked"], 1)
        self.assertEqual(receipt["warning_count"], 0)
        result = json.loads(self._cli("quick-verify", self.project, "--skip-preview", "--json"))
        self.assertEqual(result["slide_count"], 1)
        self.assertEqual(result["checker"]["errors"], 0)
        self.assertEqual(result["checker"]["warnings"], 0)
        self.assertEqual(result["delivery"]["blockers"], 0)
