#!/usr/bin/env python3
"""
PPT Master - Reference Inspection Tests

Exercise the project CLI with locally generated presentations, PDFs and images.

Usage:
    python3 -m unittest tests.test_inspect_reference

Examples:
    python3 -m unittest tests.test_inspect_reference.InspectReferenceTests

Dependencies:
    python-pptx, Pillow and the bundled project tools. PyMuPDF enables full PDF cases.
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

from PIL import Image, ImageDraw, features
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

_SCRIPTS = Path(__file__).resolve().parents[1]
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import pptx_preview  # noqa: E402
import project_manager  # noqa: E402
from pptx_delivery.pdf import load_pymupdf  # noqa: E402

_PDF = load_pymupdf()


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


def _pdf(path: Path, count: int = 1) -> Path:
    with _PDF.open() as doc:
        for _ in range(count):
            doc.new_page(width=720, height=405)
        doc.save(path)
    return path


def _image(path: Path) -> Path:
    Image.new("RGB", (80, 40), "#002060").save(path)
    return path


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class ReferenceCase(unittest.TestCase):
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

    def _summary(self, *args) -> dict:
        item, = self._inspect(*args)["references"]
        summary = _read(self.project / item["summary_path"])
        self.assertIn(item, _read(self.root / "index.json")["references"])
        for key in ("contact_sheet", "contact_sheets", "preview_mode"):
            if key in summary:
                self.assertEqual(item[key], summary[key])
        return summary

    def _labeled_summary(self, *args) -> tuple[dict, list[str]]:
        with patch.object(ImageDraw.ImageDraw, "text", autospec=True, side_effect=ImageDraw.ImageDraw.text) as draw:
            summary = self._summary(*args)
        labels = [call.args[2] for call in draw.call_args_list]
        badges = [label for label in labels if label.startswith("P") and label[1:].isdigit()]
        rows = summary["slides"] if summary["source_type"] == "pptx" else summary["pages"]
        self.assertEqual(badges, [f"P{row['index']:02d}" for row in rows])
        return summary, labels

    def _assert_sheets(self, summary: dict, *names: str) -> None:
        preview = Path(summary["output_dir"]) / "preview"
        paths = [(preview / name).as_posix() for name in names]
        self.assertEqual(summary["contact_sheets"], paths)
        self.assertEqual(summary["contact_sheet"], paths[0] if paths else None)
        actual = sorted(p.name for p in (self.project / preview).glob("contact_sheet*.png"))
        self.assertEqual(actual, list(names))


class InspectReferenceTests(ReferenceCase):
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
        self.assertEqual(summary["source_type"], "pptx")
        self.assertEqual(summary["source_path"], str(source))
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
            self._assert_sheets(summary)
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
        references = [_deck(self.base / "style.pptx", "Report"), _image(self.base / "style.png")]
        if _PDF:
            references.append(_pdf(self.base / "style.pdf"))
        for source in references:
            with self.subTest(source=source.name):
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
            directory = Path(command[command.index("--out-dir") + 1]) / "png"
            if sheet_ready:
                directory.mkdir(parents=True)
                png = _image(directory / "slide-01.png")
                return subprocess.CompletedProcess(command, 0, json.dumps({"pngs": [str(png)]}), "")
            return subprocess.CompletedProcess(command, 1, "", "Preview failed: Impress timed out")

        with patch.object(pptx_preview, "_find_soffice", return_value="soffice"), \
                patch.object(subprocess, "run", side_effect=render):
            sheet_ready = True
            text = self._cli("inspect-reference", self.project, source)
            summary = _read(self.root / "example/summary.json")
            self.assertEqual(summary["preview_status"], "passed")
            self._assert_sheets(summary, "contact_sheet.png")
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
        self._assert_sheets(item)
        self.assertFalse(sheet.exists())
        self.assertTrue((self.root / "example/authoring-svg/slide_01.svg").is_file())
        self.assertTrue(item["top_svg_colors"])
        self.assertTrue(item["top_svg_fonts"])

    def test_pptx_paginates_rendered_slides_without_an_intermediate_giant_sheet(self) -> None:
        source = _deck(self.base / "long.pptx", *[f"Slide {i}" for i in range(1, 19)])
        deck = Presentation(source)
        deck.slides[1].element.set("show", "0")
        deck.save(source)
        original = source.read_bytes()
        run = subprocess.run

        def render(command, **kwargs):
            if Path(command[1]).name != "pptx_preview.py":
                return run(command, **kwargs)
            self.assertIn("--no-contact-sheet", command)
            self.assertNotEqual(command[2], str(source))
            self.assertIsNone(Presentation(command[2]).slides[1].element.get("show"))
            directory = Path(command[command.index("--out-dir") + 1]) / "png"
            directory.mkdir(parents=True)
            pngs = [_image(directory / f"slide-{i:02d}.png") for i in range(1, 19)]
            receipt = {"pngs": list(map(str, pngs)), "png_count": len(pngs), "png_dir": str(directory)}
            return subprocess.CompletedProcess(command, 0, json.dumps(receipt), "")

        with patch.object(pptx_preview, "_find_soffice", return_value="soffice"), \
                patch.object(subprocess, "run", side_effect=render):
            summary, labels = self._labeled_summary(source)
        self.assertEqual(summary["slide_count"], 18)
        self._assert_sheets(summary, "contact_sheet_01.png", "contact_sheet_02.png")
        self.assertRegex(" ".join(labels), r"Slides 17[–-]18 of 18.*Sheet 2/2")
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual((self.project / summary["output_dir"] / "sources/source.pptx").read_bytes(), original)
        self.assertFalse(list(self.root.rglob("long.pptx")))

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
        error = self._inspect(source, "--skip-preview", code=1)["error"]
        self.assertIn("pptx_template_import.py", error)
        self.assertIn(str(source), error)
        self.assertEqual(_read(self.root / "valid/summary.json")["slides"][0]["sample_text"], "Report")
        self.assertEqual(source.read_bytes(), b"broken pptx")

    def test_project_checks_only_see_authored_pages_and_images(self) -> None:
        source = _deck(self.base / "style.pptx", "Reference", pictures=True)
        self._inspect(source, "--skip-preview")
        visuals = [_image(self.base / "art.png")]
        if _PDF:
            visuals.append(_pdf(self.base / "report.pdf"))
        for entry in self._inspect(*visuals)["references"]:
            (self.project / entry["contact_sheet"]).write_bytes(b"invalid PNG")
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


@unittest.skipUnless(_PDF, "PyMuPDF is required to generate PDF fixtures")
class PdfReferenceTests(ReferenceCase):
    def test_visual_evidence_counts_visible_spans_without_importing_content(self) -> None:
        source = self.base / "report.PDF"
        with _PDF.open() as doc:
            doc.set_metadata({"title": "METADATA_SENTINEL"})
            for index in range(2):
                page = doc.new_page(width=720, height=405)
                for x in range(index + 1):
                    page.draw_rect((40 + x * 50, 90, 70 + x * 50, 120),
                                   fill=(0, 32 / 255, 96 / 255), color=(1, 0.2, 0))
                page.insert_text((50, 50), "BODY_SENTINEL", fontsize=18, color=(0.2, 0.4, 0.6))
                page.insert_text((50, 70), "OCR_SENTINEL", fontsize=9, fontname="cour", render_mode=3)
            doc.xref_set_key(page.get_fonts()[0][0], "BaseFont", "/ABCDEF+Helvetica")
            doc.save(source)
        original = source.read_bytes()
        preserved = ("sources/facts.md", "images/image_sources.json", "analysis/source_profile.json")
        for name in preserved:
            path = self.project / name
            path.parent.mkdir()
            path.write_bytes(b"unchanged")
        with patch.object(pptx_preview, "_find_soffice", side_effect=AssertionError("unexpected probe")), \
                patch.object(subprocess, "run", side_effect=AssertionError("unexpected converter")):
            receipt = self._inspect(source)
            summary = _read(self.project / receipt["references"][0]["summary_path"])
            text = self._cli("inspect-reference", self.project, source, "--skip-preview")
        self.assertEqual((summary["source_type"], summary["backend"], summary["analysis_level"]),
                         ("pdf", "pymupdf", "full"))
        self.assertEqual(summary["source_path"], str(source))
        self.assertEqual(summary["top_fill_colors"], [{"hex": "#002060", "count": 3, "page_count": 2}])
        self.assertEqual(summary["top_stroke_colors"], [{"hex": "#FF3300", "count": 3, "page_count": 2}])
        self.assertEqual(summary["top_text_colors"], [{"hex": "#336699", "count": 2, "page_count": 2}])
        font, = summary["top_fonts"]
        self.assertEqual((font["font_family"], font["count"], font["page_count"]), ("Helvetica", 2, 2))
        subset, = [font for font in summary["font_resources"] if font["subset"]]
        self.assertEqual((subset["raw_name"], subset["font_family"]), ("ABCDEF+Helvetica", "Helvetica"))
        size, = summary["font_sizes_pt"]
        self.assertEqual((size["size"], size["count"]), (18, 2))
        for row in summary["pages"]:
            layout = row["layout"]
            self.assertEqual((layout["text_span_count"], layout["largest_font_pt"]), (1, 18))
            self.assertTrue(all(0 <= value <= 1 for value in layout["text_bounds_ratio"]))
        for cue in ("PDF", "#002060", "Helvetica", "summary.json"):
            self.assertIn(cue, text)
        metadata = json.dumps([receipt, summary, _read(self.root / "index.json"), text])
        for marker in ("SENTINEL", "sample_text", '"chars"'):
            self.assertNotIn(marker, metadata)
        self.assertEqual(source.read_bytes(), original)
        untouched = {p.relative_to(self.project).as_posix(): p.read_bytes() for p in self.project.rglob("*")
                     if p.is_file() and self.root not in p.parents}
        self.assertEqual(untouched, {name: b"unchanged" for name in preserved})
        self.assertFalse(list(self.root.rglob("*.md")))

    def test_display_geometry_uses_crop_box_and_rotation_once(self) -> None:
        source = self.base / "rotation.pdf"
        with _PDF.open() as doc:
            doc.new_page(width=720, height=405)
            for angle in (90, 270):
                page = doc.new_page(width=640, height=360)
                page.set_cropbox(_PDF.Rect(20, 30, 620, 330))
                page.set_rotation(angle)
            doc.new_page(width=144, height=144)
            doc.save(source)
        summary = self._summary(source)
        self.assertEqual(summary["sampled_pages"], [1, 2, 3, 4])
        self.assertEqual(summary["sampling"], {"method": "all", "max_pages": 100})
        self.assertEqual(summary["preview_mode"], "full")
        self.assertTrue(summary["mixed_page_sizes"])
        self.assertEqual(summary["dominant_orientation"], "portrait")
        self.assertEqual(summary["orientation_counts"], {"landscape": 1, "portrait": 2, "square": 1})
        self.assertEqual(summary["preview_status"], "passed")
        self._assert_sheets(summary, "contact_sheet.png")
        sizes = [(720, 405, 0), (300, 600, 90), (300, 600, 270), (144, 144, 0)]
        for page, (width, height, angle) in zip(summary["pages"], sizes, strict=True):
            self.assertEqual((page["width_pt"], page["height_pt"], page["rotation"]), (width, height, angle))
            self.assertAlmostEqual(page["aspect_ratio"], width / height, places=5)
            self.assertEqual(page["preview_file"], f"preview/png/p{page['index']:04d}.png")
            with Image.open(self.project / summary["output_dir"] / page["preview_file"]) as preview:
                self.assertEqual(max(preview.size), 1440)
                self.assertAlmostEqual(preview.width / preview.height, width / height, places=3)

    def test_overview_scans_every_page_and_renders_only_sheets(self) -> None:
        source = self.base / "overview.pdf"
        with _PDF.open() as doc:
            for index in range(1, 21):
                page = doc.new_page(width=720, height=405)
                page.draw_rect((30, 50, 80, 90), fill=(1, 0, 0), color=(0, 1, 0))
                page.insert_text((50, 40), "BODY_SENTINEL", fontsize=18, color=(0, 0, 1))
                if index == 18:
                    page.set_rotation(90)
            doc.save(source)
        with patch.object(_PDF.Page, "get_text", side_effect=AssertionError("unexpected text extraction")):
            summary, labels = self._labeled_summary(source)
        self.assertEqual(summary["sampling"], {"method": "all", "max_pages": 100})
        self.assertEqual(summary["sampled_pages"], list(range(1, 21)))
        self.assertEqual([page["index"] for page in summary["pages"]], summary["sampled_pages"])
        self.assertEqual(summary["preview_mode"], "overview")
        self.assertEqual(summary["orientation_counts"], {"landscape": 19, "portrait": 1, "square": 0})
        for key in ("top_fill_colors", "top_stroke_colors", "top_text_colors", "top_fonts", "font_sizes_pt"):
            stat, = summary[key]
            self.assertEqual((stat["count"], stat["page_count"]), (20, 20), key)
        self.assertNotIn("SENTINEL", json.dumps(summary))
        self.assertTrue(all(p["preview_file"] is None for p in summary["pages"]))
        self._assert_sheets(summary, "contact_sheet_01.png", "contact_sheet_02.png")
        self.assertEqual(sorted(self.root.rglob("*.png")), [self.project / p for p in summary["contact_sheets"]])
        self.assertRegex(" ".join(labels), r"Pages 1[–-]16 of 20.*Sheet 1/2.*Pages 17[–-]20 of 20.*Sheet 2/2")

    def test_targeted_detail_replaces_overview_only_after_success(self) -> None:
        source = _pdf(self.base / "refresh.pdf", 20)
        text = self._cli("inspect-reference", self.project, source)
        for cue in ("contact_sheet_01.png", "contact_sheet_02.png", "--pages", "1440"):
            self.assertIn(cue, text)
        index = _read(self.root / "index.json")
        overview, = index["references"]
        self.assertEqual(overview["preview_mode"], "overview")
        with patch.object(Image.Image, "save", side_effect=OSError("write failed")):
            self._inspect(source, "--pages", "1,3,20", code=1)
        self.assertEqual(_read(self.root / "index.json"), index)
        previous = _read(self.project / overview["summary_path"])
        self._assert_sheets(previous, "contact_sheet_01.png", "contact_sheet_02.png")
        detail = self._summary(source, "--pages", "1,3,20")
        self.assertEqual(detail["output_dir"], overview["output_dir"])
        self.assertEqual(detail["preview_mode"], "full")
        self._assert_sheets(detail, "contact_sheet.png")
        self.assertEqual([p["preview_file"] for p in detail["pages"]],
                         ["preview/png/p0001.png", "preview/png/p0003.png", "preview/png/p0020.png"])

    def test_detail_threshold_and_explicit_override(self) -> None:
        source = _pdf(self.base / "detail.pdf", 20)
        limited = self._summary(source, "--max-pages", 16)
        self.assertEqual(limited["preview_mode"], "full")
        self._assert_sheets(limited, "contact_sheet.png")
        summary, labels = self._labeled_summary(source, "--pages", "1-16,20")
        self.assertEqual(summary["preview_mode"], "full")
        self.assertEqual(summary["sampling"]["method"], "explicit")
        self._assert_sheets(summary, "contact_sheet_01.png", "contact_sheet_02.png")
        self.assertIn("P20", labels)
        self.assertNotIn("P17", labels)
        self.assertEqual(len(summary["pages"]), 17)
        for page in summary["pages"]:
            with Image.open(self.project / summary["output_dir"] / page["preview_file"]) as image:
                self.assertEqual(max(image.size), 1440)

    def test_default_limit_warns_only_above_one_hundred_pages(self) -> None:
        full = self._summary(_pdf(self.base / "all.pdf", 100), "--skip-preview")
        self.assertEqual(full["sampled_pages"], list(range(1, 101)))
        self.assertEqual(full["sampling"]["method"], "all")
        self.assertFalse(full["warnings"])
        limited = self._summary(_pdf(self.base / "long.pdf", 101), "--skip-preview")
        self.assertEqual(limited["sampling"], {"method": "uniform", "max_pages": 100})
        self.assertEqual(limited["sampled_pages"], [i for i in range(1, 102) if i != 51])
        self.assertIn("--pages", " ".join(limited["warnings"]))

    def test_uniform_sampling_and_per_pdf_limits(self) -> None:
        expected = {
            1: [1], 12: list(range(1, 13)),
            40: [1, 5, 8, 12, 15, 19, 22, 26, 29, 33, 36, 40],
            60: [1, 6, 12, 17, 22, 28, 33, 39, 44, 49, 55, 60],
            80: [1, 8, 15, 23, 30, 37, 44, 51, 58, 66, 73, 80],
        }
        for count, pages in expected.items():
            source = _pdf(self.base / f"report{count}.pdf", count)
            summary = self._summary(source, "--max-pages", 12, "--skip-preview")
            self.assertEqual(summary["page_count"], count)
            self.assertEqual(summary["sampled_pages"], pages)
            self.assertEqual([p["index"] for p in summary["pages"]], pages)
            self.assertEqual(summary["sampling"]["method"], "uniform" if count > 12 else "all")
            self.assertEqual("--pages" in " ".join(summary["warnings"]), count > 12)
        self.assertEqual(self._summary(source, "--max-pages", 1, "--skip-preview")["sampled_pages"], [1])
        entries = self._inspect(source, self.base / "report60.pdf", "--max-pages", 2, "--skip-preview")
        self.assertEqual([_read(self.project / e["summary_path"])["sampled_pages"] for e in entries["references"]],
                         [[1, 80], [1, 60]])

    def test_explicit_pages_keep_original_labels_and_refresh_previews(self) -> None:
        source = _pdf(self.base / "sample.pdf", 15)
        summary, labels = self._labeled_summary(source, source, "--pages", "15,3-5,1,3,4-5")
        expected = [1, 3, 4, 5, 15]
        self.assertEqual(summary["sampled_pages"], expected)
        self.assertIn("5 pages", labels)
        self.assertEqual([p["preview_file"] for p in summary["pages"]],
                         [f"preview/png/p{number:04d}.png" for number in expected])
        directory = self.project / summary["output_dir"]
        self._inspect(source, "--pages", "2")
        self.assertEqual([p.name for p in (directory / "preview/png").iterdir()], ["p0002.png"])
        skipped = self._summary(source, "--pages", "1-14", "--skip-preview")
        self.assertEqual(skipped["sampled_pages"], list(range(1, 15)))
        self.assertEqual(skipped["preview_status"], "skipped")
        self.assertEqual(skipped["preview_mode"], "skipped")
        self._assert_sheets(skipped)
        self.assertFalse(list(directory.rglob("*.png")))

    def test_invalid_selection_is_a_json_error_before_any_publication(self) -> None:
        first = _pdf(self.base / "one.pdf", 4)
        second = _pdf(self.base / "two.pdf")
        image = _image(self.base / "style.png")
        invalid_ranges = ("0", "-1", "5", "4-2", "", "1,,2", "2-", "1-2-3", "1,a", "1-99999999")
        cases = [
            ("--pages", "1"), ("--max-pages", "1"),
            (first, second, "--pages", "1"), (first, "--pages", "1", "--max-pages", 12),
            *((first, "--max-pages", n) for n in ("0", "-1", "1.5", "none")),
            *((first, "--pages", s) for s in invalid_ranges),
        ]
        for args in cases:
            with self.subTest(args=args):
                self.assertTrue(self._inspect(image, *args, code=1)["error"])
                self.assertFalse((self.root / "style").exists())

    def test_scan_has_no_invented_font_usage(self) -> None:
        source = self.base / "scan.pdf"
        with _PDF.open() as doc:
            page = doc.new_page(width=600, height=300)
            page.insert_image(page.rect, filename=str(_image(self.base / "art.png")))
            doc.save(source)
        summary = self._summary(source)
        self.assertEqual(summary["top_fonts"], [])
        self.assertEqual(summary["top_text_colors"], [])
        self.assertTrue((self.project / summary["contact_sheet"]).is_file())
        self.assertNotIn("reusable_images", summary)

    def test_encrypted_corrupt_and_disguised_pdf_preserve_previous_result(self) -> None:
        source = _pdf(self.base / "old.pdf")
        previous = self._summary(source)
        with _PDF.open() as doc:
            doc.new_page()
            encrypted = doc.tobytes(encryption=_PDF.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="reader")
        for bad in (encrypted, b"%PDF-1.7\nbroken\n", _image(self.base / "art.png").read_bytes()):
            source.write_bytes(bad)
            with patch.object(subprocess, "run", side_effect=AssertionError("unexpected fallback")):
                self.assertIn(source.name, self._inspect(source, code=1)["error"])
            self.assertEqual(_read(self.root / "old/summary.json"), previous)
            self.assertTrue((self.project / previous["contact_sheet"]).is_file())

    def test_mixed_batch_rebuilds_compact_index_with_legacy_deck(self) -> None:
        deck = _deck(self.base / "brand.pptx", "Existing reference")
        pdf = _pdf(self.base / "brand.pdf", 3)
        image = _image(self.base / "brand.png")
        entries = self._inspect(deck, pdf, image, "--pages", "2,3", "--skip-preview")["references"]
        self.assertEqual([e["source_type"] for e in entries], ["pptx", "pdf", "image"])
        self.assertEqual([e["slug"] for e in entries], ["brand", "brand_2", "brand_3"])
        self.assertEqual((entries[1]["page_count"], entries[1]["sample_count"]), (3, 2))
        for entry in entries:
            self.assertFalse({"slides", "pages", "reusable_images", "font_resources", "font_sizes_pt"} & entry.keys())
        legacy_path = self.project / entries[0]["summary_path"]
        legacy = _read(legacy_path)
        for key in ("source_path", "source_type", "backend", "warnings", "contact_sheets"):
            legacy.pop(key, None)
        legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
        deck.rename(self.base / "retired.pptx")
        index = self.root / "index.json"
        index.unlink()
        refreshed, = self._inspect(pdf, "--pages", "1", "--skip-preview")["references"]
        self.assertEqual((refreshed["slug"], refreshed["sample_count"]), ("brand_2", 1))
        restored = {item["slug"]: item for item in _read(index)["references"]}
        self.assertEqual(set(restored), {"brand", "brand_2", "brand_3"})
        self.assertEqual(restored["brand"]["source_pptx"], str(deck))
        self.assertEqual(restored["brand"]["contact_sheets"], [])
        self.assertEqual(restored["brand_2"], refreshed)
        self.assertEqual(restored["brand_3"], entries[2])
        self.assertEqual(_read(legacy_path), legacy)

    def test_linked_outputs_and_disguised_reference_links_are_rejected(self) -> None:
        source = _pdf(self.base / "report.pdf")
        image = _image(self.base / "art.png")
        alias = self.base / "report.png"
        assets = self.project / "images"
        assets.mkdir()
        self.root.parent.mkdir()
        try:
            alias.symlink_to(source)
            self.root.symlink_to(assets, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self.assertIn(str(alias), self._inspect(alias, code=1)["error"])
        for path in (image, source):
            self.assertIn("unlinked", self._inspect(path, code=1)["error"])
        self.assertEqual(list(assets.iterdir()), [])


class ImageReferenceTests(ReferenceCase):
    def test_existing_content_and_assets_are_flagged_and_left_in_place(self) -> None:
        inputs = []
        for folder in ("sources", "images"):
            directory = self.project / folder
            directory.mkdir()
            inputs.append(_image(directory / "chart.png"))
        original = [path.read_bytes() for path in inputs]
        entries = self._inspect(*inputs, "--skip-preview")["references"]
        self.assertTrue(all(entry["warnings"] for entry in entries))
        self.assertEqual([path.read_bytes() for path in inputs], original)

    def test_static_formats_use_independent_workspaces_in_input_order(self) -> None:
        formats = {"png": "PNG", "JPG": "JPEG", "jpeg": "JPEG"}
        if features.check("webp"):
            formats["webp"] = "WEBP"
        originals = {_image(self.base / f"art.{ext}"): fmt for ext, fmt in formats.items()}
        before = {path: path.read_bytes() for path in originals}
        with patch("project_management.reference_pdf.load_pymupdf", side_effect=AssertionError("unexpected PDF probe")):
            entries = self._inspect(*originals, next(iter(originals)))["references"]
        self.assertEqual([e["name"] for e in entries], [p.name for p in originals])
        self.assertEqual(len({e["slug"] for e in entries}), len(originals))
        for entry, fmt in zip(entries, originals.values(), strict=True):
            summary = _read(self.project / entry["summary_path"])
            self.assertEqual((summary["source_type"], summary["backend"], summary["image_format"]),
                             ("image", "pillow", fmt))
            self.assertIsNone(summary["top_fonts"])
            self.assertEqual(summary["preview_status"], "passed")
            self.assertTrue((self.project / entry["contact_sheet"]).is_file())
        self.assertEqual({path: path.read_bytes() for path in originals}, before)
        self.assertEqual(set(self.project.iterdir()), {self.project / "analysis"})
        self.assertEqual(set((self.project / "analysis").iterdir()), {self.root})

    def test_exif_orientation_and_normalized_png(self) -> None:
        source = self.base / "photo.jpg"
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (1600, 800), "red").save(source, exif=exif)
        summary = self._summary(source)
        page, = summary["pages"]
        self.assertEqual((page["width_px"], page["height_px"], page["orientation"]), (800, 1600, "portrait"))
        with Image.open(self.project / summary["output_dir"] / page["preview_file"]) as image:
            self.assertEqual((image.format, image.size), ("PNG", (720, 1440)))
            self.assertNotIn(274, image.getexif())

    def test_pixel_shares_use_visible_colors_even_without_preview(self) -> None:
        source = self.base / "palette.png"
        image = Image.new("RGBA", (80, 40), (0, 0, 0, 0))
        image.paste("#002060", (0, 0, 60, 40))
        image.save(source)
        text = self._cli("inspect-reference", self.project, source)
        self.assertIn("80 x 40 px", text)
        self.assertIn("#002060", text)
        summary = self._summary(source, "--skip-preview")
        self.assertEqual(summary["top_pixel_colors"], [
            {"hex": "#002060", "share": 0.75}, {"hex": "#FFFFFF", "share": 0.25},
        ])
        self.assertIsNone(summary["contact_sheet"])
        self.assertFalse(list(self.root.rglob("*.png")))

    def test_reject_animated_mislabeled_damaged_and_oversize_images(self) -> None:
        source = self.base / "bad.png"
        frames = [Image.new("RGB", (24, 16), color) for color in ("red", "blue")]
        for ext in ("png", "webp") if features.check("webp") else ("png",):
            animated = source.with_suffix(f".{ext}")
            frames[0].save(animated, save_all=True, append_images=frames[1:], duration=100, loop=0)
            self.assertIn("static", self._inspect(animated, code=1)["error"])
        source.write_bytes(b"invalid")
        self.assertIn(source.name, self._inspect(source, code=1)["error"])
        frames[0].save(source, format="JPEG")
        self.assertIn(source.name, self._inspect(source, code=1)["error"])
        frames[0].save(source)
        for limit in (300, 100):
            with patch.object(Image, "MAX_IMAGE_PIXELS", limit):
                self.assertIn(source.name, self._inspect(source, code=1)["error"])
        with patch.object(features, "check", return_value=False):
            unsupported = self.base / "bad.webp"
            unsupported.touch()
            self.assertIn("WebP", self._inspect(unsupported, code=1)["error"])
        self.assertFalse((self.root / "index.json").exists())

    def test_failed_second_input_preserves_first_and_refresh_cannot_overwrite_input(self) -> None:
        first = _image(self.base / "first.png")
        second = self.base / "second.jpg"
        second.write_bytes(b"broken")
        self.assertIn(second.name, self._inspect(first, second, code=1)["error"])
        entry, = _read(self.root / "index.json")["references"]
        nested = self.project / entry["contact_sheet"]
        before = nested.read_bytes()
        self.assertTrue(self._inspect(first, nested, "--skip-preview", code=1)["error"])
        self.assertEqual(nested.read_bytes(), before)


class PopplerReferenceTests(ReferenceCase):
    def setUp(self) -> None:
        super().setUp()
        self.source = self.base / "fallback.pdf"
        self.source.write_bytes(b"%PDF-1.7\n")
        self.tools = {"pdfinfo": "pdfinfo", "pdftoppm": "pdftoppm"}
        for mock in (patch("project_management.reference_pdf.load_pymupdf", return_value=None),
                     patch("shutil.which", side_effect=self.tools.get)):
            mock.start()
            self.addCleanup(mock.stop)

    def _poppler(self, command, **kwargs):
        self.assertGreater(kwargs["timeout"], 0)
        self.assertFalse(kwargs.get("shell"))
        self.assertIn(str(self.source), list(map(str, command)))
        if command[0] == "pdfinfo":
            data = (b"Title:           METADATA_SENTINEL\nPages: 88\nPage 3 size: 100 x 100 pts\n"
                    b"Page 3 rot: 180\nPages:           4\nEncrypted:       no\n"
                    b"Page    3 size:  720 x 405 pts\nPage    3 rot:   90\n"
                    b"Page    3 CropBox:      0.00     0.00   720.00   405.00\n")
        elif command[0] == "pdftoppm":
            for flag in ("-f", "-l"):
                self.assertEqual(command[command.index(flag) + 1], "3")
            self.assertEqual(command[command.index("-scale-to") + 1], "1440")
            stream = io.BytesIO()
            Image.new("RGB", (810, 1440), "#002060").save(stream, format="PNG")
            data = stream.getvalue()
        else:
            self.assertEqual(command[0], "pdffonts")
            data = (b"name                                 type              encoding         emb sub uni object ID\n"
                    b"------------------------------------ ----------------- ---------------- --- --- --- ---------\n"
                    b"ABCDEF+Helvetica                     Type 1            WinAnsi          yes yes no       5  0\n")
        return subprocess.CompletedProcess(command, 0, data, b"")

    def test_overview_batches_contiguous_pages_and_discards_temporary_tiles(self) -> None:
        batches = []

        def render(command, **kwargs):
            first = int(command[command.index("-f") + 1]) if "-f" in command else 1
            last = int(command[command.index("-l") + 1]) if "-l" in command else 1
            if command[0] == "pdfinfo":
                data = b"Pages: 20\n" + b"".join(
                    f"Page {i:4d} size: 720 x 405 pts\nPage {i:4d} rot: {90 if i == 18 else 0}\n".encode()
                    for i in range(first, last + 1)
                )
            elif command[0] == "pdftoppm":
                self.assertEqual(command[command.index("-scale-to") + 1], "560")
                self.assertNotIn("-singlefile", command)
                self.assertIn("-hide-annotations", command)
                self.assertIn("-cropbox", command)
                batches.append(range(first, last + 1))
                for i in batches[-1]:
                    _image(Path(f"{command[-1]}-{i:02d}.ppm"))
                data = b""
            else:
                return self._poppler(command, **kwargs)
            return subprocess.CompletedProcess(command, 0, data, b"")

        with patch.object(subprocess, "run", side_effect=render):
            summary, labels = self._labeled_summary(self.source)
        self.assertLessEqual(len(batches), 2)
        self.assertEqual([i for batch in batches for i in batch], list(range(1, 21)))
        self.assertEqual(summary["preview_mode"], "overview")
        self.assertEqual(summary["pages"][17]["rotation"], 90)
        self.assertEqual(summary["top_pixel_colors"], [{"hex": "#002060", "share": 1}])
        self.assertTrue(all(p["preview_file"] is None for p in summary["pages"]))
        self.assertFalse(list(self.root.rglob("*.ppm")))
        self.assertIn("P20", labels)
        self._assert_sheets(summary, "contact_sheet_01.png", "contact_sheet_02.png")

    def test_raster_fallback_distinguishes_fonts_from_actual_usage(self) -> None:
        with patch.object(subprocess, "run", side_effect=self._poppler):
            summary = self._summary(self.source, "--pages", "3")
            self.assertEqual((summary["backend"], summary["analysis_level"]), ("poppler", "raster"))
            self.assertEqual(summary["preview_mode"], "full")
            self.assertEqual(summary["page_count"], 4)
            self.assertEqual(summary["sampled_pages"], [3])
            page, = summary["pages"]
            self.assertEqual(page["preview_file"], "preview/png/p0003.png")
            self.assertEqual((page["width_pt"], page["height_pt"], page["rotation"]), (405, 720, 90))
            self.assertEqual(summary["top_pixel_colors"], [{"hex": "#002060", "share": 1}])
            self.assertTrue((self.project / summary["contact_sheet"]).is_file())
            self.assertTrue(summary["warnings"])
            self.assertNotIn("METADATA_SENTINEL", json.dumps(summary))
            for key in ("top_fonts", "font_sizes_pt", "top_fill_colors", "top_text_colors",
                        "top_stroke_colors", "font_resources"):
                self.assertIsNone(summary[key])
            self.tools["pdffonts"] = "pdffonts"
            enhanced = self._summary(self.source, "--pages", "3")
            self.assertIsNone(enhanced["top_fonts"])
            font, = enhanced["font_resources"]
            self.assertEqual((font["font_family"], font["embedded"], font["subset"]), ("Helvetica", True, True))
            skipped = self._summary(self.source, "--pages", "3", "--skip-preview")
            self.assertIsNone(skipped["contact_sheet"])
            self.assertFalse(list(self.root.rglob("*.png")))

    def test_missing_tools_and_timeout_keep_previous_workspace(self) -> None:
        with patch.object(subprocess, "run", side_effect=self._poppler):
            previous = self._summary(self.source, "--pages", "3")

        def timeout(command, **kwargs):
            if command[0] == "pdftoppm":
                raise subprocess.TimeoutExpired(command, 60)
            return self._poppler(command, **kwargs)

        with patch.object(subprocess, "run", side_effect=timeout):
            error = self._inspect(self.source, "--pages", "3", code=1)["error"]
            self.assertIn(self.source.name, error)
            self.assertIn("pdftoppm", error)
        self.tools.clear()
        self.assertIn("PyMuPDF", self._inspect(self.source, code=1)["error"])
        self.assertEqual(_read(self.root / "fallback/summary.json"), previous)
        self.assertTrue((self.project / previous["contact_sheet"]).is_file())
