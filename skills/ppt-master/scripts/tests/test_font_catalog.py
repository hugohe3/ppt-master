#!/usr/bin/env python3
"""PPT Master - Curated source coverage and measured glyph advances.

Usage:
    python3 -m unittest tests.test_font_catalog

Examples:
    python3 -m unittest tests.test_font_catalog.CuratedFontTests

Dependencies:
    Bundled font metadata and the DrawingML width estimator.
"""

import unittest

from font_resolver import load_font_catalog
from svg_to_pptx.drawingml.utils import get_font_advances


class CuratedFontTests(unittest.TestCase):
    def test_family_sources_and_styles(self) -> None:
        sources = [e for e in load_font_catalog().values() if e["availability"] == "curated-ofl"]
        self.assertEqual({e["family"] for e in sources}, {
            "Noto Serif SC", "Noto Sans SC", "LXGW WenKai", "Ma Shan Zheng", "Noto Serif TC",
            "Noto Serif JP", "Noto Sans KR", "Source Serif 4", "Inter", "Playfair Display",
            "Space Grotesk", "IBM Plex Mono", "ZCOOL KuaiLe", "LXGW Marker Gothic",
            "Swei Gothic CJK SC", "Fredoka", "Smiley Sans", "ZCOOL XiaoWei",
        })
        self.assertEqual({e["id"] for e in sources if "style" in e}, {
            "source-serif-4-italic", "playfair-display-italic", "inter-italic",
        })
        self.assertEqual({e["id"] for e in sources if "archive_member" in e}, {"smiley-sans"})
        for entry in sources:
            with self.subTest(source=entry["id"]):
                if "style" in entry:
                    self.assertEqual(entry["style"], "italic")
                    self.assertIn("wght", entry["axes"])
                self.assertIn("0", get_font_advances(
                    entry["family"], str(entry["weight_class"]), entry.get("style", "normal"),
                ))

    def test_measured_regular_and_bold_digits_at_export_weights(self) -> None:
        for family, regular, bold in (
            ("ZCOOL KuaiLe", 0.666, None), ("LXGW Marker Gothic", 0.594, None),
            ("Swei Gothic CJK SC", 0.555, 0.589), ("Fredoka", 0.587, 0.565),
            ("Smiley Sans", 0.490, None), ("ZCOOL XiaoWei", 0.584, None),
        ):
            with self.subTest(family=family):
                self.assertEqual(get_font_advances(family)["0"], regular)
                if bold is not None:
                    self.assertEqual(get_font_advances(family, "700")["0"], bold)

    def test_true_italic_advances_are_distinct_from_upright(self) -> None:
        for family, italic, bold_italic in (
            ("Inter", 0.6304, 0.6738), ("Source Serif 4", 0.511, 0.546), ("Playfair Display", 0.565, 0.621),
        ):
            for weight, expected in (("400", italic), ("bold", bold_italic)):
                with self.subTest(family=family, weight=weight):
                    self.assertEqual(get_font_advances(family, weight, "italic")["0"], expected)
                    self.assertNotEqual(get_font_advances(family, weight)["0"], expected)
