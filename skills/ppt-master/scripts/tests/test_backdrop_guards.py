#!/usr/bin/env python3
"""Unit tests for static backdrop image telemetry, paint order, and contrast checks."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_quality.checker import SVGQualityChecker  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
