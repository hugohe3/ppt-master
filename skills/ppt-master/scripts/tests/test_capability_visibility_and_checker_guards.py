"""Regression tests for capability-visibility prompt contracts and checker guards."""

from __future__ import annotations

import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_quality.checker import SVGQualityChecker
from svg_to_pptx.native_objects.marker_status import (
    design_spec_missing_native_ready_warnings,
)

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8b8AAAAASUVORK5CYII="
)


class CapabilityCheckerGuardsTest(unittest.TestCase):
    def test_structured_master_layout_accepts_picture_effect_carrier(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            images_dir = project / "images"
            svg_dir = project / "svg_output"
            images_dir.mkdir(parents=True)
            svg_dir.mkdir(parents=True)
            (images_dir / "photo.png").write_bytes(TINY_PNG)
            svg_path = svg_dir / "01_slide.svg"
            svg_path.write_text(
                """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720"
                     data-pptx-master="master-default" data-pptx-master-name="Default Master"
                     data-pptx-layout="content-a" data-pptx-layout-name="Content A">
                  <defs>
                    <clipPath id="badgeClip"><circle cx="100" cy="100" r="40"/></clipPath>
                    <filter id="badgeShadow">
                      <feDropShadow dx="0" dy="4" stdDeviation="6" flood-color="#000000" flood-opacity="0.25"/>
                    </filter>
                  </defs>
                  <rect id="master-bg" data-pptx-layer="master" x="0" y="0" width="1280" height="720" fill="#FFFFFF"/>
                  <g id="layout-pic-effect" data-pptx-layer="layout" filter="url(#badgeShadow)">
                    <image href="../images/photo.png" x="60" y="60" width="80" height="80"
                           preserveAspectRatio="xMidYMid slice" clip-path="url(#badgeClip)"/>
                  </g>
                </svg>""",
                encoding="utf-8",
            )
            checker = SVGQualityChecker()
            result = checker.check_file(str(svg_path))
            self.assertFalse(
                any("Master/Layout fixed visuals must be root-level atomic elements" in e for e in result["errors"]),
                result["errors"],
            )

    def test_text_image_fill_triggers_sourced_image_attribution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            images_dir = project / "images"
            svg_dir = project / "svg_output"
            images_dir.mkdir(parents=True)
            svg_dir.mkdir(parents=True)
            (images_dir / "tex.png").write_bytes(TINY_PNG)
            (images_dir / "image_sources.json").write_text(
                json.dumps({
                    "items": [
                        {
                            "filename": "tex.png",
                            "author": "Jane Photographer",
                            "license_name": "CC BY 4.0",
                            "license_tier": "attribution-required",
                            "attribution_required": True,
                            "attribution_text": "Photo by Jane Photographer (CC BY 4.0)",
                        }
                    ]
                }),
                encoding="utf-8",
            )
            svg_path = svg_dir / "01_cover.svg"
            svg_path.write_text(
                """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" data-pptx-page-role="cover">
                  <defs>
                    <pattern id="titleTex" data-pptx-text-image-fill="stretch"
                             patternUnits="objectBoundingBox" patternContentUnits="objectBoundingBox" width="1" height="1">
                      <image href="../images/tex.png" x="0" y="0" width="1" height="1" preserveAspectRatio="none"/>
                    </pattern>
                  </defs>
                  <rect id="bg" data-pptx-role="background" x="0" y="0" width="1280" height="720" fill="#FFFFFF"/>
                  <g id="hero-title" data-pptx-bounds="80 120 800 120">
                    <text x="80" y="200" font-family="Arial" font-size="72" fill="url(#titleTex)">HERO</text>
                  </g>
                </svg>""",
                encoding="utf-8",
            )
            checker = SVGQualityChecker()
            result = checker.check_file(str(svg_path))
            self.assertTrue(
                any("Jane Photographer" in e or "tex.png" in e for e in result["errors"]),
                result["errors"],
            )

    def test_tabler_outline_per_instance_stroke_width_checked_against_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            icons_dir = project / "icons" / "tabler-outline"
            svg_dir = project / "svg_output"
            icons_dir.mkdir(parents=True)
            svg_dir.mkdir(parents=True)
            icon_src = SCRIPTS_DIR.parent / "templates" / "icons" / "tabler-outline" / "home.svg"
            (icons_dir / "home.svg").write_bytes(icon_src.read_bytes())
            (project / "spec_lock.md").write_text(
                """<!-- ppt-master-schema: spec-lock/v1 -->
# Execution Lock

## canvas
- viewBox: 0 0 1280 720
- format: ppt169

## colors
- background: #FFFFFF
- body_text: #111111

## typography
- font_family: Arial
- title_family: Arial
- body_family: Arial
- title: 36
- body: 18

## icons
- library: tabler-outline
- stroke_width: 1.5
- inventory: tabler-outline/home

## pptx_structure
- mode: flat
""",
                encoding="utf-8",
            )
            svg_path = svg_dir / "01_slide.svg"
            # Two instances of the SAME icon: first omits stroke-width, second mismatches (3 vs 1.5).
            svg_path.write_text(
                """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" data-pptx-page-role="content">
                  <rect id="bg" data-pptx-role="background" x="0" y="0" width="1280" height="720" fill="#FFFFFF"/>
                  <g id="icons-block" data-pptx-bounds="80 80 300 100">
                    <use data-icon="tabler-outline/home" x="80" y="80" width="32" height="32" fill="#111111"/>
                    <use data-icon="tabler-outline/home" x="140" y="80" width="32" height="32" fill="#111111" stroke-width="3"/>
                  </g>
                </svg>""",
                encoding="utf-8",
            )
            checker = SVGQualityChecker()
            result = checker.check_file(str(svg_path))
            self.assertTrue(
                any("omit explicit stroke-width" in w for w in result["warnings"]),
                result["warnings"],
            )
            self.assertTrue(
                any("stroke-width differs from spec_lock" in w for w in result["warnings"]),
                result["warnings"],
            )

    def test_solid_background_contrast_warns_only_on_deterministic_solid_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            images_dir = project / "images"
            icons_dir = project / "icons" / "tabler-outline"
            svg_dir = project / "svg_output"
            images_dir.mkdir(parents=True)
            icons_dir.mkdir(parents=True)
            svg_dir.mkdir(parents=True)
            (images_dir / "photo.png").write_bytes(TINY_PNG)
            icon_src = SCRIPTS_DIR.parent / "templates" / "icons" / "tabler-outline" / "home.svg"
            (icons_dir / "home.svg").write_bytes(icon_src.read_bytes())

            svg_path = svg_dir / "01_contrast.svg"
            svg_path.write_text(
                """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" data-pptx-page-role="content">
                  <rect id="bg" data-pptx-role="background" x="0" y="0" width="1280" height="720" fill="#1E242B"/>
                  <g id="card-solid" data-pptx-bounds="80 80 420 260">
                    <rect x="80" y="80" width="420" height="260" fill="#2B3036"/>
                    <text x="100" y="140" font-family="Arial" font-size="16" fill="#B85D3B">Low contrast body</text>
                    <text x="100" y="180" font-family="Arial" font-size="16" fill="#F2F4F7">Good <tspan fill="#4A6B6E">bad inline</tspan></text>
                    <use data-icon="tabler-outline/home" x="100" y="210" width="32" height="32" fill="#4A6B6E" stroke-width="2"/>
                  </g>
                  <g id="card-boundary" data-pptx-bounds="80 360 420 120">
                    <rect x="80" y="360" width="420" height="120" fill="#F6F4F0"/>
                    <text x="100" y="420" font-family="Arial" font-size="16" fill="#A65D3B">Boundary 4.50</text>
                  </g>
                  <g id="photo-side" data-pptx-bounds="640 80 560 400">
                    <image href="../images/photo.png" x="640" y="80" width="560" height="400" preserveAspectRatio="xMidYMid slice"/>
                    <text x="680" y="140" font-family="Arial" font-size="16" fill="#2B3036">Over photo skipped</text>
                  </g>
                </svg>""",
                encoding="utf-8",
            )
            checker = SVGQualityChecker()
            result = checker.check_file(str(svg_path))
            contrast_warnings = [w for w in result["warnings"] if "Low contrast on solid background" in w]
            self.assertEqual(len(contrast_warnings), 3, contrast_warnings)
            self.assertFalse(any("Over photo skipped" in w for w in contrast_warnings))
            self.assertFalse(any("Boundary 4.50" in w for w in contrast_warnings))

    def test_missing_native_ready_diagnostic_for_planned_visualization(self) -> None:
        spec = """## IX. Content Outline

#### Slide 03 - Comparison Table
- **Visualization**: table/record_table
- **Content**: Summary matrix

#### Slide 04 - Custom Visual
- **Visualization**: chart/line_chart
- **Native-ready**: revenue-trend=yes

#### Slide 05 - Non-Native Chart
- **Visualization**: chart/heatmap
- **Native-ready**: regional-heat=no

#### Slide 06 - Pure Prose
- **Visualization**: none
"""
        warnings = design_spec_missing_native_ready_warnings(spec)
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("Slide 03", warnings[0])


if __name__ == "__main__":
    unittest.main()
