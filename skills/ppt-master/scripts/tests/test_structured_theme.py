#!/usr/bin/env python3
"""Verify authored and mirrored theme parts through preview and project exports.

Usage:
    python3 -m unittest tests.test_structured_theme

Dependencies:
    python-pptx and the native export runtime.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from pptx import Presentation

import template_preview_pptx
from project_management.compile_lock import compile_lock
from svg_to_pptx.drawingml.theme_fonts import MasterTextStyleSpec
from svg_to_pptx.pptx_package.builder import create_pptx_with_native_svg
from svg_to_pptx.pptx_package.template_structure import SOURCE_THEMES_SCHEMA


SCRIPTS = Path(__file__).resolve().parents[1]
PAGE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" width="1280" height="720"
    data-pptx-master="m1" data-pptx-master-name="Master 1" lang="zh-CN" font-family="Georgia, SimSun, serif"
    data-pptx-layout="l1" data-pptx-layout-name="Layout 1">
  <rect id="paper" width="1280" height="720" fill="#FAF9F3" data-pptx-layer="master"/>
  <rect id="rule" x="80" y="90" width="80" height="6" fill="#E6A349" data-pptx-layer="layout"/>
  <g id="heading" data-pptx-placeholder="title" data-pptx-bounds="80 110 950 100">
    <text x="80" y="175" font-size="52" fill="#194F43" data-pptx-carrier="true">Report</text>
  </g>
  <g id="intro" data-pptx-placeholder="body" data-pptx-bounds="80 240 950 100">
    <text x="80" y="285" font-size="28" font-family="Segoe UI, Microsoft YaHei, sans-serif"
          fill="#213934" data-pptx-carrier="true">Findings</text>
  </g>
</svg>"""
DECK = """---
kind: deck
deck_id: sample
replication_mode: standard
native_structure_mode: structured
canvas_viewbox: "0 0 1280 720"
primary_color: "#194F43"
---
# Sample
## I. Template Overview
Report
## II. Color Scheme
| Role | HEX | Use |
|---|---|---|
| Primary | #194F43 | Titles |
| Paper | #FAF9F3 | Ground |
| Ink | #213934 | Body |
| Secondary text | #4E665F | Notes |
| Jade | #368C72 | Highlights |
## IV. Signature Design Elements
Rule
## V. Page Roster
- `01_report.svg`
"""
BRAND = """---
kind: brand
brand_id: brand
summary: Brand
primary_color: "#B03060"
---
# Brand
## I. Brand Overview
Reports
## II. Color Scheme
| Role | HEX | Provenance |
|---|---|---|
| primary | `#B03060` | fact |
## III. Typography
| Role | Family | Weight |
|---|---|---|
| title | `Cambria, SimHei, serif` | 700 |
| body | `Arial, Microsoft YaHei, sans-serif` | 400 |
"""


def _themes(path: Path) -> list[bytes]:
    with ZipFile(path) as archive:
        return [archive.read(name) for name in sorted(archive.namelist())
                if name.startswith("ppt/theme/theme") and name.endswith(".xml")]


def _theme_values(data: bytes) -> tuple[dict[str, str], list[str]]:
    root = ET.fromstring(data)
    colors = {node.tag.split("}")[-1]: node.find("{*}srgbClr").get("val")
              for node in root.find(".//{*}clrScheme")}
    fonts = [
        root.find(f".//{{*}}{role}/{{*}}{script}").get("typeface")
        for role in ("majorFont", "minorFont") for script in ("latin", "ea")
    ]
    return colors, fonts


class StructuredThemeTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "sample_ppt169_20261221"
        self.templates = self.project / "templates"
        self.templates.mkdir(parents=True)
        self.spec = self.templates / "design_spec.deck.sample.md"
        self.spec.write_text(DECK, encoding="utf-8")
        self.slide = self.templates / "01_report.svg"
        self.slide.write_text(PAGE, encoding="utf-8")

    def _preview(self) -> list[bytes]:
        output = self.project / "preview.pptx"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(template_preview_pptx.main([str(self.project), "-o", str(output)]), 0)
        return _themes(output)

    def _export(self, *, guided: bool = False) -> list[bytes]:
        pages = self.project / "svg_output"
        pages.mkdir()
        for path in self.templates.glob("*.svg"):
            (pages / path.name).write_bytes(path.read_bytes())
        flags = [] if guided else ["--quick-generate"]
        for command in (
            ["svg_quality_checker.py", "--canonical-authoring", "--stage", "final", "--receipt", "json"],
            ["svg_to_pptx.py"],
        ):
            result = subprocess.run(
                [sys.executable, SCRIPTS / command[0], self.project, *flags, *command[1:]],
                capture_output=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        output, = (self.project / "exports").glob("*.pptx")
        return _themes(output)

    def _second_master(self) -> Path:
        path = self.templates / "02_other.svg"
        path.write_text(PAGE.replace("m1", "m2").replace("l1", "l2").replace(" 1\"", " 2\""), encoding="utf-8")
        return path

    def test_preview_and_quick_apply_deck_palette_and_svg_faces_to_each_master(self) -> None:
        self._second_master()
        preview = self._preview()
        quick = self._export()
        self.assertEqual((len(preview), len(quick)), (2, 2))
        for data in preview + quick:
            colors, fonts = _theme_values(data)
            self.assertEqual(len(colors), 12)
            self.assertEqual(colors["accent1"], "194F43")
            self.assertEqual(colors["accent2"], "368C72")
            self.assertEqual(colors["lt1"], "FAF9F3")
            self.assertEqual(colors["dk1"], "213934")
            self.assertEqual(colors["dk2"], "4E665F")
            self.assertEqual((colors["hlink"], colors["folHlink"]), ("194F43", "368C72"))
            self.assertEqual(fonts, ["Georgia", "SimSun", "Segoe UI", "Microsoft YaHei"])
            self.assertEqual(_theme_values(data), _theme_values(preview[0]))

    def test_bare_fidelity_layout_infers_from_master_layout_and_slide(self) -> None:
        self.spec.rename(self.templates / "design_spec.md")
        (self.templates / "design_spec.md").write_text(
            '---\nkind: layout\nlayout_id: sample\nreplication_mode: fidelity\n'
            'canvas_viewbox: "0 0 1280 720"\n---\n# Layout\n', encoding="utf-8",
        )
        colors, fonts = _theme_values(self._preview()[0])
        self.assertEqual((colors["lt1"], colors["accent1"], colors["dk1"]), ("FAF9F3", "E6A349", "213934"))
        self.assertEqual(fonts, ["Georgia", "SimSun", "Segoe UI", "Microsoft YaHei"])

    def test_brand_owns_identity_and_explicit_fonts_override_svg_defaults(self) -> None:
        (self.templates / "design_spec.brand.brand.md").write_text(BRAND, encoding="utf-8")
        colors, fonts = _theme_values(self._export()[0])
        self.assertEqual(colors["accent1"], "B03060")
        self.assertNotIn("368C72", colors.values())
        self.assertEqual(fonts, ["Cambria", "SimHei", "Arial", "Microsoft YaHei"])

    def test_brand_omissions_do_not_inherit_deck_identity(self) -> None:
        brand = BRAND.split("## II.")[0].replace('primary_color: "#B03060"\n', "")
        (self.templates / "design_spec.brand.brand.md").write_text(
            brand + "## IV. Logo\nUse a wordmark.\n", encoding="utf-8",
        )
        colors, fonts = _theme_values(self._preview()[0])
        self.assertEqual(colors["accent1"], "E6A349")
        self.assertEqual(fonts, ["Georgia", "SimSun", "Segoe UI", "Microsoft YaHei"])

    def test_lock_overrides_palette_and_only_its_declared_face(self) -> None:
        (self.templates / "design_spec.brand.brand.md").write_text(BRAND, encoding="utf-8")
        (self.project / "spec_lock.md").write_text(
            "## colors\n- primary: #112233\n## typography\n- title_family: Verdana, SimSun\n",
            encoding="utf-8",
        )
        colors, fonts = _theme_values(self._preview()[0])
        self.assertEqual(colors["accent1"], "112233")
        self.assertEqual(fonts, ["Verdana", "SimSun", "Arial", "Microsoft YaHei"])

    def test_guided_structure_lock_without_identity_uses_the_template(self) -> None:
        (self.project / "design_spec.md").write_text("""<!-- ppt-master-schema: design-spec/v1 -->
# Report

## I. Project Information
| Item | Value |
| --- | --- |
| Project Name | Report |
| Primary Language | zh-CN |
| Outline Mode | planned |
| Required Coverage | Summarize the report. |
| Page Count | 1 |
| Reading Mode | unrestricted |
| Image Usage | unrestricted |
| AI Image Acquisition Path | auto |
| Generation Mode | continuous |
| Spec Refinement | disabled |
| Speaker Notes | disabled |
| Custom Animations | disabled |
| Narration Audio | disabled |

## II. Canvas Specification
| Property | Value |
| --- | --- |
| Format | PPT 16:9 |
| Dimensions | 1280 × 720 |
| viewBox | `0 0 1280 720` |

## IX. Content Outline
### Part 1 - Report

#### Slide 01 - Report
- **Audience move**: Understand the findings.
- **Relationships**: none
""", encoding="utf-8")
        receipt = compile_lock(self.project)
        self.assertIn("colors", receipt["unrestricted"])
        self.assertIn("typography", receipt["unrestricted"])
        self.assertEqual(_theme_values(self._export(guided=True)[0]), _theme_values(self._preview()[0]))

    def test_only_compiled_layout_definitions_contribute_samples(self) -> None:
        definition = self._second_master()
        (self.templates / "unused.svg").write_text("invalid unused SVG", encoding="utf-8")
        self.slide.write_text(PAGE.split("  <rect")[0] + "</svg>", encoding="utf-8")
        output = self.project / "sample.pptx"
        self.assertTrue(create_pptx_with_native_svg(
            [self.slide], output, resource_root=self.project, layout_definition_files=[definition],
            master_text_style_spec=MasterTextStyleSpec(3000, 1800), verbose=False,
        ))
        for data in _themes(output):
            colors, fonts = _theme_values(data)
            self.assertIn("E6A349", colors.values())
            self.assertEqual(fonts, ["Georgia", "SimSun", "Segoe UI", "Microsoft YaHei"])

    def test_mirror_preview_and_quick_keep_distinct_source_xml_bytes(self) -> None:
        self._second_master()
        self.spec.write_text(DECK.replace("standard", "mirror"), encoding="utf-8")
        source = io.BytesIO()
        Presentation().save(source)
        with ZipFile(source) as archive:
            original = archive.read("ppt/theme/theme1.xml")
        themes = [original.replace(b"4F81BD", color) for color in (b"ABCDEF", b"765432")]
        self.assertNotEqual(*themes)
        records = {
            f"m{i}": {"encoding": "base64", "payload": base64.b64encode(data).decode("ascii"),
                      "sha256": hashlib.sha256(data).hexdigest()}
            for i, data in enumerate(themes, 1)
        }
        (self.templates / "source_themes.json").write_text(
            json.dumps({"schema": SOURCE_THEMES_SCHEMA, "masters": records}), encoding="utf-8",
        )
        self.assertEqual(self._preview(), themes)
        self.assertEqual(self._export(), themes)
