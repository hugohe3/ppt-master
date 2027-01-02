#!/usr/bin/env python3
"""
PPT Master - Visual Diagnostics Tests

Exercise advisory image measurements and both opt-in preview integrations
with local PNGs and simulated browser and Office boundaries.

Usage:
    python3 -m unittest tests.test_visual_diagnostics

Examples:
    python3 -m unittest tests.test_visual_diagnostics.SlideComparisonTests

Dependencies:
    Pillow
"""

from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import powerpoint_diff  # noqa: E402
import pptx_preview  # noqa: E402
import visual_review  # noqa: E402
from visual_diagnostics import analyze_image_density, analyze_text_contrast, compare_slide_pngs  # noqa: E402


def _png(image: Image.Image) -> bytes:
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _text(**options) -> dict:
    return {
        "element_id": "key", "text_preview": "42%", "bbox": [20, 10, 100, 20],
        "fill_rgb": [255, 255, 255], "opacity": 1, "font_size_px": 16, "font_weight": 400,
        "complex_fill": False, **options,
    }


def _image(width: int, height: int, mode: str = "xMidYMid meet", **options) -> dict:
    return {
        "element_id": "hero", "bbox": [0, 0, 200, 200], "natural_width": width,
        "natural_height": height, "preserve_aspect_ratio": mode, **options,
    }


class SamplingTests(unittest.TestCase):
    def test_highlight_at_edge_of_dark_photo(self) -> None:
        image = Image.new("RGB", (320, 180), "black")
        image.paste("white", (200, 20, 280, 60))
        findings = analyze_text_contrast(_png(image), [_text()], canvas_width=160, canvas_height=90)
        self.assertEqual(findings, [{
            "kind": "low_local_contrast", "element_id": "key", "text_preview": "42%",
            "bbox": [20, 10, 100, 20], "threshold": 4.5, "text_rgb": [255, 255, 255],
            "p15_contrast": 1.0, "median_contrast": 21.0,
        }])

    def test_clear_or_unmeasurable_text(self) -> None:
        image = Image.new("RGB", (160, 90), "black")
        self.assertEqual(analyze_text_contrast(image, [_text()], canvas_width=160, canvas_height=90), [])
        items = [_text(complex_fill=True), _text(opacity=0), _text(text_preview=" "),
                 _text(bbox=[0, 0, 1, 1]), _text(font_size_px=1)]
        white = Image.new("RGB", image.size, "white")
        self.assertEqual(analyze_text_contrast(white, items, canvas_width=160, canvas_height=90), [])

    def test_large_text_cutoffs_and_translucent_ink(self) -> None:
        image = Image.new("RGB", (160, 90), "#888888")
        items = [
            _text(font_size_px=24), _text(font_size_px=18.67, font_weight="700"),
            _text(font_size_px=18.66, font_weight="bold"), _text(font_size_px=23, font_weight=600),
            _text(font_size_px=24, opacity=0.2),
        ]
        findings = analyze_text_contrast(image, items, canvas_width=160, canvas_height=90)
        self.assertEqual([f["threshold"] for f in findings], [4.5, 4.5, 3.0])
        self.assertAlmostEqual(findings[0]["median_contrast"], 3.5449, places=3)
        self.assertLess(findings[-1]["p15_contrast"], 2)

    def test_clamped_overflow_and_two_pixel_tolerance(self) -> None:
        image = Image.new("RGB", (160, 90), "black")
        items = [_text(bbox=[-2, -2, 164, 94]), _text(bbox=[-5, -4, 80, 20]),
                 _text(bbox=[170, 92, 12, 10])]
        findings = analyze_text_contrast(image, items, canvas_width=160, canvas_height=90)
        self.assertEqual([item["kind"] for item in findings], ["text_canvas_overflow"] * 2)
        self.assertEqual([item["edges"] for item in findings], [["left", "top"], ["right", "bottom"]])

    def test_slice_meet_and_stretch_use_painted_dimensions(self) -> None:
        findings = analyze_image_density([_image(100, 50, mode) for mode in ("xMinYMax slice", "meet", "none")])
        self.assertEqual([f["effective_scale"] for f in findings], [0.25, 0.5, 0.25])
        self.assertEqual([f["rendered_size"] for f in findings], [[200, 200], [200, 100], [200, 200]])
        self.assertEqual(findings[0]["kind"], "image_upscaled")
        self.assertEqual(findings[0]["natural_size"], [100, 50])
        self.assertEqual(analyze_image_density([_image(400, 100)]), [])
        self.assertEqual(analyze_image_density([_image(400, 100, "slice")])[0]["effective_scale"], 0.5)

    def test_ignore_small_or_sufficiently_dense_images_and_unknown_sources(self) -> None:
        items = [_image(600, 400), _image(10, 10, bbox=[0, 0, 24, 24]),
                 _image(130, 130), _image(0, 0), _image(30, 10, bbox=[0, 0, 100, 140])]
        self.assertEqual(analyze_image_density(items), [])


class SlideComparisonTests(unittest.TestCase):
    def test_identical_slides_and_resizing(self) -> None:
        ref = _png(Image.new("RGB", (160, 90), "navy"))
        for size, resize in [((160, 90), False), ((320, 180), True), ((32, 18), True)]:
            result = compare_slide_pngs(ref, _png(Image.new("RGB", size, "navy")))
            self.assertEqual(result, {
                "mean_abs_error": 0.0, "changed_fraction": 0.0, "needs_review": False,
                "resized": resize, "hotspots": [],
            })

    def test_lower_right_change_and_diff_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "before.png"
            image = Image.new("RGB", (160, 90), "black")
            image.save(path)
            image.paste("red", (120, 60, 160, 90))
            diff = Path(tmp) / "report" / "diff.png"
            result = compare_slide_pngs(path, _png(image), diff_out=diff)
            self.assertTrue(result["needs_review"])
            self.assertAlmostEqual(result["mean_abs_error"], 1 / 12)
            self.assertAlmostEqual(result["changed_fraction"], 1 / 12)
            self.assertEqual(result["hotspots"], [{"bbox": [120, 60, 40, 30], "changed_fraction": 1}])
            self.assertEqual(result["diff_path"], str(diff))
            with Image.open(diff) as output:
                self.assertEqual((output.format, output.size), ("PNG", image.size))
                self.assertNotEqual(output.getpixel((130, 70)), output.getpixel((20, 20)))

    def test_strict_tolerance_independent_thresholds_and_four_neighbors(self) -> None:
        image = Image.new("RGB", (100, 100), "black")
        ref = _png(image)
        image.paste((16, 0, 0), (0, 0, 100, 100))
        result = compare_slide_pngs(ref, _png(image))
        self.assertEqual(result["changed_fraction"], 0)
        self.assertTrue(result["needs_review"])  # Mean alone exceeds 0.03.
        image.paste("black", (0, 0, 100, 100))
        image.paste((0, 17, 0), (0, 0, 100, 8))
        self.assertFalse(compare_slide_pngs(ref, _png(image))["needs_review"])
        image.paste((0, 17, 0), (0, 8, 100, 9))
        self.assertTrue(compare_slide_pngs(ref, _png(image))["needs_review"])

        image.paste("black", (0, 0, 100, 100))
        for i in range(10):
            image.paste("white", (10 * i, 10 * i, 11 * i + 1, 11 * i + 1))
        result = compare_slide_pngs(ref, _png(image), grid_cols=10, grid_rows=10)
        self.assertEqual(len(result["hotspots"]), 8)
        self.assertEqual(result["hotspots"][0]["bbox"], [90, 90, 10, 10])


class PowerPointTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.deck = self.root / "demo's $file.pptx"
        self.reference = self.root / ".preview"
        self.actual = self.root / "actual"
        self.out = self.root / "results"
        self.reference.mkdir()
        self.actual.mkdir()
        self.size = (160, 90)
        for i, color in [(10, "blue"), (2, "black")]:
            image = Image.new("RGB", self.size, color)
            image.save(self.reference / f"{i:02d}_heading.png")
            image.save(self.actual / f"slide-{i}.png")
        (self.reference / "contact_sheet.png").write_bytes(b"not a slide")

    def _cli(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(_SCRIPTS_DIR / "powerpoint_diff.py"), str(self.deck),
             "--reference-dir", str(self.reference), "--actual-dir", str(self.actual),
             "--out-dir", str(self.out), "--json"],
            capture_output=True, encoding="utf-8", timeout=30,
        )

    def test_directory_cli_passed_differences_and_corrupt_input(self) -> None:
        process = self._cli()
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(result["status"], "passed")
        self.assertEqual([s["actual"] for s in result["slides"]], ["slide-2.png", "slide-10.png"])
        changed = self.actual / "slide-10.png"
        Image.new("RGB", self.size, "red").save(changed)
        process = self._cli()
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(result["status"], "differences_found")
        self.assertTrue(result["slides"][1]["needs_review"])
        self.assertTrue(Path(result["slides"][1]["diff_path"]).is_file())
        changed.write_bytes(b"truncated")
        process = self._cli()
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(json.loads(process.stdout)["status"], "render_failed")

    def test_unavailable_platform_powershell_or_powerpoint(self) -> None:
        for platform, shell in [("linux", None), ("darwin", None), ("win32", None), ("win32", "powershell")]:
            stdout = io.StringIO()
            with (
                self.subTest(platform=platform, shell=shell),
                patch.object(sys, "platform", platform),
                patch.object(powerpoint_diff.shutil, "which", return_value=shell),
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 3, "", "absent")) as run,
                redirect_stdout(stdout),
            ):
                code = powerpoint_diff.main([str(self.deck), "--reference-dir", str(self.reference), "--json"])
                result = json.loads(stdout.getvalue())
                self.assertEqual((code, result["status"], result["slides"]), (0, "skipped_no_powerpoint", []))
                self.assertTrue(result["reason"])
                self.assertEqual(run.call_count, int(bool(shell)))

    def test_exporter_injection_and_missing_reference_in_the_middle(self) -> None:
        def export(pptx, directory, **options):
            self.assertEqual(pptx, self.deck)
            self.assertEqual(options, {"width": 1280, "height": 720, "timeout": 180})
            paths = []
            for i, color in [(1, "black"), (2, "black"), (3, "red")]:
                path = directory / f"slide-{i:02d}.png"
                Image.new("RGB", self.size, color).save(path)
                paths.append(path)
            return paths

        with patch.object(powerpoint_diff, "_export_powerpoint", side_effect=export):
            result = powerpoint_diff.compare_with_powerpoint(self.deck, self.reference)
            self.assertEqual(result["status"], "differences_found")
            self.assertEqual(result["slide_count_mismatch"], {"reference": 2, "actual": 3})
            self.assertEqual([p["slide"] for p in result["slides"]], [2])
            self.assertFalse(result["slides"][0]["needs_review"])

    def test_real_export_boundary_and_script_invariants(self) -> None:
        def run(command, **kwargs):
            self.assertIn("-STA", command)
            self.assertIn("-EncodedCommand", command)
            script = base64.b64decode(command[-1]).decode("utf-16-le")
            self.assertNotIn(str(self.deck), script)
            self.assertIn("GetTypeFromProgID", script)
            self.assertIn("GetActiveObject", script)
            self.assertIn("WaitOne", script)
            self.assertIn("ReleaseMutex()", script)
            self.assertIn("Release-ComObject $slide", script)
            self.assertRegex(script, r"(?s)AutomationSecurity = 3\s+.*\.Open\(\$inputPath, -1, 0, 0\)"
                                     r"\s+\} finally \{\s+\$powerPoint.AutomationSecurity = \$previousSecurity")
            self.assertRegex(script, r"if \(\$ownsApplication .*Count -eq 0\) \{\s+\$powerPoint.Quit\(\)")
            self.assertNotIn("Stop-Process", script)
            self.assertNotIn("taskkill", script.lower())
            env = kwargs["env"]
            self.assertEqual(env["PPT_MASTER_DIFF_INPUT"], str(self.deck))
            self.assertEqual(env["PPT_MASTER_DIFF_TIMEOUT"], "45")
            self.assertGreaterEqual(kwargs["timeout"], 45)
            for i, color in enumerate(("black", "blue"), 1):
                target = Path(env["PPT_MASTER_DIFF_OUTPUT"]) / f"slide-{i:02d}.png"
                Image.new("RGB", self.size, color).save(target)
            return subprocess.CompletedProcess(command, 0, "2\n", "")

        with (
            patch.object(sys, "platform", "win32"),
            patch.object(powerpoint_diff.shutil, "which", return_value="powershell.exe"),
            patch.object(subprocess, "run", side_effect=run),
        ):
            result = powerpoint_diff.compare_with_powerpoint(
                self.deck, self.reference, width=160, height=90, timeout=45,
            )
        self.assertEqual(result["status"], "passed")
        self.assertEqual(len(result["slides"]), 2)
        self.assertTrue(all(Path(s["diff_path"]).exists() for s in result["slides"]))

    def test_incomplete_export_and_timeout_are_not_skips(self) -> None:
        with (
            patch.object(sys, "platform", "win32"),
            patch.object(powerpoint_diff.shutil, "which", return_value="powershell.exe"),
            patch.object(subprocess, "run", side_effect=[
                subprocess.CompletedProcess([], 0, "1", ""), subprocess.TimeoutExpired("powershell", 180),
                subprocess.CompletedProcess([], 1, "", "cannot open deck"),
            ]),
        ):
            for reason in ("exported 0", "timed out", "cannot open deck"):
                result = powerpoint_diff.compare_with_powerpoint(self.deck, self.reference)
                self.assertEqual(result["status"], "render_failed")
                self.assertIn(reason, result["reason"])

    def test_corrupt_export_and_empty_directories_cannot_pass(self) -> None:
        def corrupt(command, **kwargs):
            directory = Path(kwargs["env"]["PPT_MASTER_DIFF_OUTPUT"])
            (directory / "slide-01.png").write_bytes(b"broken")
            return subprocess.CompletedProcess(command, 0, "1", "")

        with (
            patch.object(sys, "platform", "win32"),
            patch.object(powerpoint_diff.shutil, "which", return_value="powershell.exe"),
            patch.object(subprocess, "run", side_effect=corrupt),
        ):
            result = powerpoint_diff.compare_with_powerpoint(self.deck, self.reference)
        self.assertEqual(result["status"], "render_failed")
        empty = self.root / "empty"
        empty.mkdir()
        result = powerpoint_diff.compare_with_powerpoint(self.deck, empty, actual_dir=empty)
        self.assertEqual(result["status"], "render_failed")
        self.assertEqual(result["slides"], [])


class PreviewIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.original = _png(Image.new("RGB", (320, 180), "black"))
        self.background = _png(Image.new("RGB", (320, 180), "white"))

    def _review(self, *options: str, background=None) -> tuple[dict, MagicMock, str]:
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180"/>'
        source = self.root / "svg_output"
        source.mkdir(exist_ok=True)
        (source / "01.svg").write_text(svg, encoding="utf-8")
        images = self.root / "images"
        images.mkdir(exist_ok=True)
        Image.new("RGB", (50, 50), "red").save(images / "small photo.png")
        (images / "bad.png").write_bytes(b"invalid bitmap")
        (self.root / "outside.png").write_bytes(self.original)
        api = MagicMock()
        browser = api.sync_playwright.return_value.__enter__.return_value.chromium.launch.return_value
        page = browser.new_context.return_value.new_page.return_value
        page.screenshot.side_effect = [self.original, background or self.background]
        page.evaluate.side_effect = [None, {
            "text_items": [_text(), _text(complex_fill=True)],
            "image_items": [
                _image(0, 0, href="../images/bad.png"),
                _image(0, 0, href="../images/small%20photo.png"),
                _image(0, 0, href="../images/%2e%2e/outside.png"),
                _image(0, 0, href="https://invalid.example/sample.png"),
                _image(640, 480),
            ],
        }]
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.dict(sys.modules, {"playwright": MagicMock(), "playwright.sync_api": api}),
            patch.object(visual_review, "check_server"),
            patch.object(visual_review, "fetch_slide_content", return_value=svg),
            redirect_stdout(out), redirect_stderr(err),
        ):
            code = visual_review.main([str(self.root), "--server-url", "http://localhost", *options])
        self.assertEqual(code, 0, err.getvalue())
        result = json.loads(out.getvalue())
        self.assertEqual((result["rendered"], result["failed"]), (1, 0))
        rec = result["pages"][0]
        self.assertTrue(rec["ok"])
        self.assertEqual(Path(rec["path"]).read_bytes(), self.original)
        return rec, page, err.getvalue()

    def test_diagnostics_sample_real_pngs_and_resolve_only_local_images(self) -> None:
        original, page, _ = self._review()
        self.assertNotIn("visual_diagnostics", original)
        page.screenshot.assert_called_once()
        page.add_style_tag.assert_not_called()
        rec, page, err = self._review("--diagnostics")
        self.assertEqual(page.screenshot.call_count, 2)
        page.add_style_tag.return_value.evaluate.assert_called_once()
        data = rec["visual_diagnostics"]
        self.assertEqual((data["text_checked"], data["images_checked"]), (1, 2))
        self.assertEqual([f["kind"] for f in data["findings"]], ["low_local_contrast", "image_upscaled"])
        self.assertEqual(data["findings"][1]["natural_size"], [50, 50])
        self.assertIn("image density skipped", err)

    def test_second_capture_failure_restores_visibility_and_keeps_original(self) -> None:
        result, page, err = self._review("--diagnostics", background=RuntimeError("capture unavailable"))
        page.add_style_tag.return_value.evaluate.assert_called_once()
        self.assertTrue(result["all_background"])
        self.assertIn("all-background", err)
        self.assertIn("visual diagnostics skipped (capture unavailable)", err)
        self.assertNotIn("error", result)

    def _preview(self, *options: str) -> dict:
        from pptx import Presentation

        deck = self.root / "exports" / "deck.pptx"
        deck.parent.mkdir(exist_ok=True)
        presentation = Presentation()
        presentation.slides.add_slide(presentation.slide_layouts[6])
        presentation.save(deck)

        def convert(soffice, pptx, work, fmt, *, fonts=None):
            pdf = work / "deck.pdf"
            pdf.write_bytes(b"PDF")
            return pdf

        def render(pdf, dpi, engine, *, fonts=None, pdftoppm=None):
            path = pdf.parent / "slide-1.png"
            path.write_bytes(self.original)
            return [path]

        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(pptx_preview.renderers, "find_soffice", return_value="soffice"),
            patch.object(pptx_preview.shutil, "which", return_value="pdftoppm"),
            patch.object(pptx_preview, "_convert", side_effect=convert),
            patch.object(pptx_preview, "_render_pngs", side_effect=render),
            redirect_stdout(out), redirect_stderr(err),
        ):
            code = pptx_preview.main([str(deck), "--no-pdf-toc", "--json", *options])
        self.assertEqual(code, 0, err.getvalue())
        result = json.loads(out.getvalue())
        self.assertEqual(Path(result["pngs"][0]).read_bytes(), self.original)
        return result

    def test_office_unavailable_keeps_default_bundle_and_exit_code(self) -> None:
        with patch.object(powerpoint_diff, "compare_with_powerpoint") as compare:
            original = self._preview()
            compare.assert_not_called()
            self.assertNotIn("office_diff", original)
        with patch.object(sys, "platform", "linux"):
            result = self._preview("--office-diff")
        diff = result.pop("office_diff")
        self.assertEqual(diff["status"], "skipped_no_powerpoint")
        self.assertEqual(diff["reference_dir"], original["png_dir"])
        self.assertEqual(result, original)

    def test_office_baseline_selection_and_advisory_failures(self) -> None:
        def export(pptx, directory, **kwargs):
            path = directory / "slide-01.png"
            path.write_bytes(self.original)
            return [path]

        ref = self.root / ".preview"
        ref.mkdir()
        (ref / "contact_sheet.png").write_bytes(self.background)
        with patch.object(powerpoint_diff, "_export_powerpoint", side_effect=export):
            shared = self.root / "shared"
            shared.mkdir()
            (shared / "slide-02.png").write_bytes(self.background)
            result = self._preview("--office-diff", "--png-dir", str(shared))
            self.assertEqual(result["office_diff"]["status"], "passed")
            self.assertEqual(result["office_diff"]["reference_count"], 1)
            (ref / "01_cover.png").write_bytes(self.background)
            result = self._preview("--office-diff")
            diff = result["office_diff"]
            self.assertEqual(diff["reference_dir"], str(ref))
            self.assertEqual((diff["status"], diff["review_slides"]), ("differences_found", [1]))
            self.assertNotIn("slides", diff)
            override = self._preview("--office-diff", result["png_dir"])
            self.assertEqual(override["office_diff"]["status"], "passed")
            sheet = self.root / "exports/deck_preview/office_diff/diff-01.png"
            conflict = self._preview("--office-diff", "--contact-sheet", str(sheet))
            self.assertEqual(conflict["office_diff"]["status"], "render_failed")
            with Image.open(sheet) as image:
                self.assertNotEqual(image.size, (320, 180))
        with patch.object(powerpoint_diff, "compare_with_powerpoint", side_effect=RuntimeError("backend error")):
            failed = self._preview("--office-diff")
            self.assertEqual(failed["office_diff"], {"status": "render_failed", "reason": "backend error"})
