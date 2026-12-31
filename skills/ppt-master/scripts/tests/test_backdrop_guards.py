#!/usr/bin/env python3
"""Unit tests for static backdrop image telemetry, paint order, and contrast checks."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_quality.cli import main as check_main  # noqa: E402


class StaticBackdropGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.images = self.root / "images"
        self.svgs = self.root / "svg_output"
        self.images.mkdir()
        self.svgs.mkdir()

        # Calm light warm-paper backdrop.
        Image.new("RGB", (128, 72), (244, 239, 230)).save(self.images / "paper.png")
        # Calm dark slate backdrop.
        Image.new("RGB", (128, 72), (24, 38, 40)).save(self.images / "slate.png")
        # Subject photo placed inside canvas.
        Image.new("RGB", (120, 80), (60, 90, 110)).save(self.images / "subject.png")
        # High-frequency checkerboard to verify busy-patch conservatism.
        busy = Image.new("RGB", (128, 72), (255, 255, 255))
        for x in range(128):
            for y in range(72):
                if (x + y) % 2 == 0:
                    busy.putpixel((x, y), (0, 0, 0))
        busy.save(self.images / "busy.png")

    def _write_slide(self, name: str, body: str) -> Path:
        path = self.svgs / name
        path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            'lang="en-US" data-pptx-page-role="content" font-family="Arial">'
            f"{body}</svg>",
            encoding="utf-8",
        )
        return path

    def _receipt(self, mode: str) -> str:
        args = ["svg_quality_checker.py", str(self.root), "--quick-generate", "--receipt", mode]
        stream = io.StringIO()
        with patch.object(sys, "argv", args), redirect_stdout(stream), self.assertRaises(SystemExit) as exit_info:
            check_main()
        self.assertEqual(exit_info.exception.code, 0, stream.getvalue())
        return stream.getvalue()

    def test_background_role_image_excluded_from_edge_bleed_and_subject_frame_share(self) -> None:
        slide = self._write_slide(
            "01_content.svg",
            '<rect width="1280" height="720" fill="#F4EFE6"/>'
            '<image id="bg-paper" data-pptx-role="background" href="../images/paper.png" '
            'x="0" y="0" width="1280" height="720" preserveAspectRatio="xMidYMid slice"/>'
            '<g id="hero" data-pptx-bounds="80 140 320 200">'
            '<image href="../images/subject.png" x="80" y="140" width="320" height="200" '
            'preserveAspectRatio="xMidYMid meet"/></g>'
            '<g id="copy" data-pptx-bounds="440 160 600 120">'
            '<text x="440" y="210" font-size="24" fill="#1E242B">Readable title</text></g>',
        )
        checker = SVGQualityChecker(quick_generate=True)
        result = checker.check_file(str(slide))
        receipt = result["info"]["carrier_receipt"]
        self.assertEqual(receipt["images"]["placements"], 1)
        self.assertEqual(receipt["images"]["background_placements"], 1)
        self.assertLess(receipt["images"]["max_frame_share"], 0.2)
        self.assertEqual(receipt["images"]["files"], ["paper.png", "subject.png"])
        self.assertEqual(receipt["framing"]["edge_bleed_photos"], 0)
        self.assertFalse(receipt["framing"]["non_rect_visual"])

        summary = checker._carrier_receipt_summary()
        self.assertEqual(summary["totals"]["image_placements"], 1)
        self.assertEqual(summary["totals"]["background_images"], 1)
        self.assertEqual(summary["framing"]["edge_bleed_photos"], 0)
        self.assertEqual(summary["framing"]["non_rect_visual_pages"], 0)

    def test_background_role_image_after_text_triggers_image_over_text(self) -> None:
        good = self._write_slide(
            "01_good.svg",
            '<rect width="1280" height="720" fill="#F4EFE6"/>'
            '<image id="bg-paper" data-pptx-role="background" href="../images/paper.png" '
            'x="0" y="0" width="1280" height="720" preserveAspectRatio="xMidYMid slice"/>'
            '<g id="copy" data-pptx-bounds="80 140 600 120">'
            '<text x="80" y="210" font-size="28" fill="#1E242B">Visible heading</text></g>',
        )
        bad = self._write_slide(
            "02_bad.svg",
            '<rect width="1280" height="720" fill="#F4EFE6"/>'
            '<g id="copy" data-pptx-bounds="80 140 600 120">'
            '<text x="80" y="210" font-size="28" fill="#1E242B">Covered heading</text></g>'
            '<image id="bg-paper" data-pptx-role="background" href="../images/paper.png" '
            'x="0" y="0" width="1280" height="720" preserveAspectRatio="xMidYMid slice"/>',
        )
        checker = SVGQualityChecker(quick_generate=True)
        good_res = checker.check_file(str(good))
        bad_res = checker.check_file(str(bad))
        self.assertNotIn("image_over_text", {d["rule"] for d in good_res["diagnostics"]})
        self.assertIn("image_over_text", {d["rule"] for d in bad_res["diagnostics"]})

    def test_contrast_checks_raster_backdrop_scrim_and_gradients(self) -> None:
        # 1. Light paper backdrop with readable dark text vs unreadable white text.
        slide = self._write_slide(
            "01_paper_contrast.svg",
            '<rect width="1280" height="720" fill="#F4EFE6"/>'
            '<image id="bg-paper" data-pptx-role="background" href="../images/paper.png" '
            'x="0" y="0" width="1280" height="720" preserveAspectRatio="xMidYMid slice"/>'
            '<g id="t1" data-pptx-bounds="80 100 500 60">'
            '<text x="80" y="140" font-size="20" fill="#1E242B">Dark readable</text></g>'
            '<g id="t2" data-pptx-bounds="80 200 500 60">'
            '<text x="80" y="240" font-size="20" fill="#FFFFFF">White unreadable</text></g>',
        )
        res = SVGQualityChecker(quick_generate=True).check_file(str(slide))
        self.assertEqual(res["info"]["contrast_coverage"]["checked"], 2)
        self.assertEqual(res["info"]["contrast_coverage"]["skipped_unknown_bg"], 0)
        contrast_warns = [w for w in res["warnings"] if "Low contrast on backdrop" in w]
        self.assertEqual(len(contrast_warns), 1, res["warnings"])
        self.assertIn("White unreadable", contrast_warns[0])

        # 2. Translucent dark scrim over light paper makes white readable and dark unreadable.
        scrim = self._write_slide(
            "02_scrim_contrast.svg",
            '<rect width="1280" height="720" fill="#F4EFE6"/>'
            '<image id="bg-paper" data-pptx-role="background" href="../images/paper.png" '
            'x="0" y="0" width="1280" height="720" preserveAspectRatio="xMidYMid slice"/>'
            '<rect x="0" y="0" width="1280" height="720" fill="#000000" fill-opacity="0.78"/>'
            '<g id="t1" data-pptx-bounds="80 100 500 60">'
            '<text x="80" y="140" font-size="20" fill="#FFFFFF">White on scrim</text></g>'
            '<g id="t2" data-pptx-bounds="80 200 500 60">'
            '<text x="80" y="240" font-size="20" fill="#222222">Dark on scrim</text></g>',
        )
        scrim_res = SVGQualityChecker(quick_generate=True).check_file(str(scrim))
        self.assertEqual(scrim_res["info"]["contrast_coverage"]["checked"], 2)
        scrim_warns = [w for w in scrim_res["warnings"] if "Low contrast on backdrop" in w]
        self.assertEqual(len(scrim_warns), 1, scrim_res["warnings"])
        self.assertIn("Dark on scrim", scrim_warns[0])

        # 3. Linear gradient full-canvas ground checks contrast at each text position.
        grad = self._write_slide(
            "03_gradient_contrast.svg",
            '<defs><linearGradient id="g" x1="0%" y1="0%" x2="100%" y2="0%">'
            '<stop offset="0%" stop-color="#101820"/>'
            '<stop offset="100%" stop-color="#F6F4EF"/>'
            '</linearGradient></defs>'
            '<rect width="1280" height="720" fill="url(#g)"/>'
            '<g id="left" data-pptx-bounds="60 100 300 120">'
            '<text x="80" y="140" font-size="20" fill="#FFFFFF">Light on dark</text>'
            '<text x="80" y="190" font-size="20" fill="#18222C">Dark on dark</text></g>',
        )
        grad_res = SVGQualityChecker(quick_generate=True).check_file(str(grad))
        self.assertEqual(grad_res["info"]["contrast_coverage"]["checked"], 2)
        grad_warns = [w for w in grad_res["warnings"] if "Low contrast on backdrop" in w]
        self.assertEqual(len(grad_warns), 1, grad_res["warnings"])
        self.assertIn("Dark on dark", grad_warns[0])

        # 4. High-variance busy checkerboard backdrop stays conservative (no false positive).
        busy = self._write_slide(
            "04_busy_backdrop.svg",
            '<rect width="1280" height="720" fill="#808080"/>'
            '<image id="bg-busy" data-pptx-role="background" href="../images/busy.png" '
            'x="0" y="0" width="1280" height="720" preserveAspectRatio="xMidYMid slice"/>'
            '<g id="t1" data-pptx-bounds="80 100 500 60">'
            '<text x="80" y="140" font-size="20" fill="#7F7F7F">Mid gray</text></g>',
        )
        busy_res = SVGQualityChecker(quick_generate=True).check_file(str(busy))
        self.assertEqual(busy_res["info"]["contrast_coverage"]["checked"], 0)
        self.assertEqual(busy_res["info"]["contrast_coverage"]["skipped_unknown_bg"], 1)
        self.assertEqual([w for w in busy_res["warnings"] if "Low contrast" in w], [])

    def test_shared_pixels_keep_page_specific_fit_crop_and_opacity(self) -> None:
        image = Image.new("RGB", (1440, 720), "black")
        image.paste("white", (720, 0, 1440, 720))
        path = self.images / "split.png"
        image.save(path)
        slides = [
            self._write_slide(
                f"{number:02}_split.svg",
                '<rect width="1280" height="720" fill="#000000"/>'
                '<image id="bg" data-pptx-role="background" href="../images/split.png" '
                f'height="720" width="{width}" preserveAspectRatio="{mode}" opacity="{opacity}"/>'
                '<g id="label" data-pptx-bounds="60 100 300 80">'
                '<text x="80" y="140" font-size="24" fill="#FFFFFF">Label</text></g>',
            )
            for number, (mode, width, opacity) in enumerate((
                ("xMinYMid slice", 720, 1),
                ("xMaxYMid slice", 720, 1),
                ("xMaxYMid slice", 720, 0.1),
                ("xMidYMid meet", 480, 1),
            ), 1)
        ]
        checker = SVGQualityChecker(quick_generate=True)
        with (
            patch.object(Path, "read_bytes", autospec=True, side_effect=Path.read_bytes) as read,
            patch.object(Image.Image, "convert", autospec=True, side_effect=Image.Image.convert) as convert,
        ):
            results = [checker.check_file(str(slide)) for slide in slides]
        self.assertEqual(sum(call.args[0] == path for call in read.call_args_list), 1)
        self.assertEqual(sum(call.args[1:] == ("RGBA",) for call in convert.call_args_list), 1)
        self.assertEqual(
            [[w for w in r["warnings"] if w.startswith("Low contrast")] for r in results],
            [[], ['Low contrast on backdrop for text "Label" (24px): fg #FFFFFF on bg #FFFFFF (1.00:1 < 3.0:1)'],
             [], []],
        )
        for slide, result in zip(slides, results):
            self.assertTrue(result["passed"], result["errors"])
            standalone = SVGQualityChecker(quick_generate=True).check_file(str(slide))
            self.assertEqual(result["warnings"], standalone["warnings"])
            self.assertEqual(result["info"]["contrast_coverage"], standalone["info"]["contrast_coverage"])

    def test_shared_href_does_not_cross_project_roots(self) -> None:
        first = self._write_slide(
            "01.svg",
            '<image id="bg" data-pptx-role="background" href="../images/paper.png" width="1280" height="720"/>'
            '<g id="copy" data-pptx-bounds="60 100 300 80">'
            '<text x="80" y="140" font-size="24" fill="#FFFFFF">Paper</text></g>',
        )
        other = self.root / "second"
        second = other / "svg_output" / first.name
        second.parent.mkdir(parents=True)
        (other / "images").mkdir()
        second.write_bytes(first.read_bytes())
        (other / "images" / "paper.png").write_bytes((self.images / "slate.png").read_bytes())
        checker = SVGQualityChecker(quick_generate=True)
        results = [checker.check_file(str(page)) for page in (first, second)]
        for result in results:
            self.assertTrue(result["passed"], result["errors"])
            self.assertEqual(result["info"]["contrast_coverage"]["checked"], 1)
        self.assertEqual([any("Low contrast" in m for m in r["warnings"]) for r in results], [True, False])

    def test_receipt_groups_contrast_by_source_and_authored_ink(self) -> None:
        image = Image.new("RGB", (1280, 720), "white")
        image.paste("#EEEEEE", (640, 0, 1280, 720))
        image.save(self.images / "shade.png")
        image.save(self.images / "other.png")
        for index, (asset, ink) in enumerate((
            ("shade", "#FFFFFF"), ("shade", "#FFFFFF"), ("other", "#FFFFFF"), ("shade", "#DDDDDD"),
        ), 1):
            self._write_slide(
                f"{index:02}.svg",
                f'<image id="bg" data-pptx-role="background" href="../images/{asset}.png" '
                'width="1280" height="720"/>'
                '<g id="copy" data-pptx-bounds="60 100 1100 100">'
                f'<text x="80" y="140" font-size="20" fill="{ink}" fill-opacity="0.8">Label {index}</text>'
                f'<text x="760" y="180" font-size="20" fill="{ink}" fill-opacity="0.8">Another</text></g>',
            )

        receipt = json.loads(self._receipt("json"))
        report = json.loads(Path(receipt["report_path"]).read_text(encoding="utf-8"))
        findings = [d for d in report["diagnostics"] if d["rule"] == "backdrop_contrast"]
        self.assertEqual(len(findings), 8)
        self.assertTrue(all(d["severity"] == "warning" and d["metrics"]["advisory"] for d in findings))
        self.assertEqual(findings[1]["metrics"]["background"], "#EEEEEE")
        self.assertEqual(findings[1]["metrics"]["foreground"], "#FFFFFF")
        self.assertNotEqual(findings[1]["metrics"]["effective_foreground"], "#FFFFFF")
        groups = [w for w in receipt["warning_summary"] if w["rule"] == "backdrop_contrast"]
        self.assertEqual([g["count"] for g in groups], [4, 2, 2])
        self.assertEqual([g["page_count"] for g in groups], [2, 1, 1])
        self.assertEqual(groups[0]["files"], ["01.svg", "02.svg"])
        self.assertTrue(groups[0]["advisory"])
        self.assertIn("images/shade.png", groups[0]["sample"])
        self.assertIn("01.svg", groups[0]["sample"])
        self.assertIn("[backdrop_contrast] Advisory on 2 pages", self._receipt("text"))

    def test_gradient_id_is_local_and_translucent_scrim_retains_source(self) -> None:
        for index, color in enumerate(("#EEEEEE", "#F6F6F6", "#EEEEEE"), 1):
            self._write_slide(
                f"{index:02}.svg",
                '<defs><linearGradient id="paper"><stop offset="0" stop-color="#FFFFFF"/>'
                f'<stop offset="1" stop-color="{color}"/></linearGradient></defs>'
                '<rect width="1280" height="720" fill="url(#paper)"/>'
                '<rect width="1280" height="720" fill="#000000" fill-opacity="0.1"/>'
                '<g id="caption" data-pptx-bounds="60 100 300 80">'
                '<text x="80" y="140" font-size="24"><tspan fill="#FFFFFF">Label</tspan></text></g>',
            )
        receipt = json.loads(self._receipt("json"))
        groups = [w for w in receipt["warning_summary"] if w["rule"] == "backdrop_contrast"]
        self.assertEqual([g["files"] for g in groups], [["01.svg", "03.svg"], ["02.svg"]])
        self.assertIn("linearGradient #paper", groups[0]["sample"])


if __name__ == "__main__":
    unittest.main()
