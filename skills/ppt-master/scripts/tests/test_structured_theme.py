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
from svg_to_pptx.drawingml.theme_colors import (
    _contrast_ratio,
    resolve_project_colors,
    resolve_structured_colors,
)
from svg_to_pptx.drawingml.theme_fonts import (
    MasterTextStyleSpec,
    load_theme_font_spec_from_pages,
    resolve_master_text_style,
)
from svg_to_pptx.pptx_package.builder import create_pptx_with_native_svg
from svg_to_pptx.pptx_package.template_structure import SOURCE_THEMES_SCHEMA


SCRIPTS = Path(__file__).resolve().parents[1]
COVER_TEXT = """
    <text x="80" y="120" font-size="9.5" font-family="Georgia">ANNUAL MARKET REVIEW</text>
    <text x="80" y="220" font-size="52" font-family="SimSun">年度回顾</text>
"""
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


def _flat_page(content: str, *, role: str = "cover") -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
        f'data-pptx-page-role="{role}" lang="zh-CN" font-family="Microsoft YaHei">'
        f'<g id="summary" data-pptx-bounds="60 60 1160 560">{content}</g></svg>'
    )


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

    def test_cover_subtitle_outweighs_long_micro_kicker(self) -> None:
        self.slide.write_text(_flat_page(
            COVER_TEXT + '<text x="80" y="300" font-size="20">市场概览</text>'
        ), encoding="utf-8")
        _, fonts = _theme_values(self._export()[0])
        self.assertEqual(fonts[1:], ["SimSun", "Microsoft YaHei", "Microsoft YaHei"])

    def test_micro_only_cover_uses_dominant_body_across_later_pages(self) -> None:
        self.slide.write_text(_flat_page(COVER_TEXT), encoding="utf-8")
        for index, family, text in (
            (2, "Arial", "Short"),
            (3, "Microsoft YaHei", "需求变化"),
            (4, "Microsoft YaHei", "市场趋势"),
        ):
            (self.templates / f"0{index}_body.svg").write_text(_flat_page(
                f'<text x="80" y="200" font-family="{family}" font-size="18">{text}</text>',
                role="content",
            ), encoding="utf-8")
        _, fonts = _theme_values(self._export()[0])
        self.assertEqual(fonts[1:], ["SimSun", "Microsoft YaHei", "Microsoft YaHei"])

    def test_cover_kicker_yields_to_content_and_semantic_body(self) -> None:
        self.slide.write_text(_flat_page(
            COVER_TEXT + '<text font-family="Georgia" font-size="20">ANNUAL REPORT</text>'
        ), encoding="utf-8")
        pages = [self.slide]
        for index, family, text in (
            (2, "Cambria", "Review"),
            (3, "Arial", "市场分析"),
            (4, "Arial", "市场需求"),
        ):
            page = self.templates / f"0{index}_body.svg"
            page.write_text(_flat_page(
                f'<text font-family="{family}" font-size="24">{text}</text>', role="content",
            ), encoding="utf-8")
            pages.append(page)
        spec = load_theme_font_spec_from_pages(self.project, svg_files=pages)
        self.assertEqual((spec.major_family, spec.minor_family), ("SimSun", "Arial"))

        pages[-1].write_text(PAGE, encoding="utf-8")
        spec = load_theme_font_spec_from_pages(self.project, svg_files=pages)
        self.assertEqual((spec.major_family, spec.minor.latin), ("SimSun", "Segoe UI"))

    def test_stronger_content_page_outweighs_unmarked_first_page(self) -> None:
        self.slide.write_text(_flat_page(
            COVER_TEXT + '<text font-size="20">市场概览</text>'
        ).replace(' data-pptx-page-role="cover"', ''), encoding="utf-8")
        second = self.templates / "02_content.svg"
        second.write_text(_flat_page(
            '<text font-size="24" font-family="Arial">Sales increased this quarter.</text>',
            role="content",
        ), encoding="utf-8")
        spec = load_theme_font_spec_from_pages(self.project, svg_files=[self.slide, second])
        self.assertEqual((spec.major_family, spec.minor_family), ("SimSun", "Arial"))

    def test_oversized_amounts_do_not_contribute_to_title_or_body(self) -> None:
        for value in (
            "945", "50%", "2030年", "100 GW", "404 TWh", "82.6%", "3,800 MW",
            "85<tspan>GW</tspan>", "7.5 kg", "52 亿元",
        ):
            with self.subTest(value=value):
                self.slide.write_text(_flat_page(
                    f'<text font-family="Georgia" font-size="90">{value}</text>'
                    '<text font-family="Cambria" font-size="42">2026 AI</text>'
                    '<text font-family="Arial" font-size="24">市场</text>'
                ), encoding="utf-8")
                spec = load_theme_font_spec_from_pages(self.project, svg_files=[self.slide])
                self.assertEqual((spec.major_family, spec.minor_family), ("Cambria", "Arial"))

    def test_unit_amounts_at_title_and_body_sizes_still_count(self) -> None:
        self.slide.write_text(_flat_page(
            '<text font-family="Cambria" font-size="42">峰值</text>'
            '<text font-family="Georgia" font-size="42">100 GW</text>'
            '<text font-family="Arial" font-size="24">2030年</text>'
        ), encoding="utf-8")
        spec = load_theme_font_spec_from_pages(self.project, svg_files=[self.slide])
        self.assertEqual((spec.major_family, spec.minor_family), ("Georgia", "Arial"))

    def test_font_weights_count_visible_spans_and_tails_once(self) -> None:
        self.slide.write_text(_flat_page("""
            <text font-family="Arial" font-size="42">1      2</text>
            <text font-family="SimSun" font-size="42">年度回顾</text>
            <text font-family="Georgia" font-size="20">
                AB<tspan font-family="Arial">12345</tspan>CD</text>
            <text style="font-size:14px">需求趋势<tspan>分析</tspan></text>
            <text font-size="18" display="none" font-family="Georgia">This is not visible.</text>
        """), encoding="utf-8")
        spec = load_theme_font_spec_from_pages(self.project, svg_files=[self.slide])
        self.assertEqual((spec.major_family, spec.minor_family), ("SimSun", "Microsoft YaHei"))

    def test_inferred_master_body_floor_preserves_smaller_locked_body(self) -> None:
        self.slide.write_text(_flat_page(COVER_TEXT), encoding="utf-8")
        _, fonts = _theme_values(self._export()[0])
        self.assertEqual(fonts[2], "Georgia")
        output, = (self.project / "exports").glob("*.pptx")
        with ZipFile(output) as package:
            master = ET.fromstring(package.read("ppt/slideMasters/slideMaster1.xml"))
        body = master.find(".//{*}bodyStyle/{*}lvl1pPr/{*}defRPr")
        self.assertEqual(body.get("sz"), "1200")
        (self.project / "spec_lock.md").write_text("## typography\n- body: 12\n", encoding="utf-8")
        self.assertEqual(resolve_master_text_style(self.project).body_hpt, 900)

    def test_inferred_paints_skip_paper_and_keep_legible_ink_and_links(self) -> None:
        pages = self.project / "svg_output"
        pages.mkdir()
        cards = '<rect width="120" height="80" fill="#FFFFFF"/>' * 12
        paper = '<rect width="1280" height="720" fill="#FAF9F3"/>'
        (pages / "01_cards.svg").write_text(_flat_page(paper + cards + """
            <rect width="40" height="40" fill="#F2F0EA"/>
            <rect width="40" height="40" fill="#E6A349"/>
            <path stroke="#24688A" d="M40 40 H200"/>
            <text fill="#FFFFFF">White labels on multiple cards</text>
            <text fill="#888888">Low contrast text</text>
            <text fill="#182B35">Legible</text>
            <text fill="#224466">Note</text>
        """), encoding="utf-8")
        colors = resolve_project_colors(self.project).slots
        self.assertEqual(colors["lt1"], "FAF9F3")
        self.assertEqual(colors["dk1"], "182B35")
        self.assertEqual((colors["accent1"], colors["accent2"]), ("E6A349", "24688A"))
        self.assertEqual((colors["hlink"], colors["folHlink"]), ("24688A", "24688A"))
        for key, minimum in (("dk1", 4.5), ("hlink", 3.0), ("folHlink", 3.0)):
            self.assertGreaterEqual(_contrast_ratio(colors[key], colors["lt1"]), minimum)
            self.assertNotIn(colors[key], {"FFFFFF", "F2F0EA"})

    def test_sparse_palette_uses_readable_ink_and_shades_faint_links(self) -> None:
        self.assertEqual(_contrast_ratio("#000000", "#FFFFFF"), 21.0)
        self.assertAlmostEqual(_contrast_ratio("777777", "FFFFFF"), 4.478, places=3)
        pages = self.project / "svg_output"
        pages.mkdir()
        for paper, paint, ink in (
            ("FFFFFF", "F5F5F5", "1A1A1A"),
            ("101010", "151515", "FFFFFF"),
            ("FFFFFF", "888888", "888888"),
        ):
            with self.subTest(paper=paper, paint=paint):
                swatches = "".join(
                    f'<rect width="30" height="20" fill="#{int(paint, 16) + n:06X}"/>'
                    for n in range(1, 7)
                )
                (pages / "01_sparse.svg").write_text(_flat_page(
                    f'<rect width="1280" height="720" fill="#{paper}"/>'
                    f'<text fill="#{paint}">Title</text>{swatches}'
                ), encoding="utf-8")
                colors = resolve_project_colors(self.project).slots
                self.assertEqual(colors["dk1"], ink)
                for key in ("hlink", "folHlink"):
                    self.assertGreaterEqual(_contrast_ratio(colors[key], paper), 3.0)

    def test_declared_paper_guides_inferred_ink_without_recoloring_locked_accent(self) -> None:
        colors = resolve_structured_colors(
            self.project, [self.slide], {"paper": "101010", "primary": "121212"},
        ).slots
        self.assertEqual((colors["lt1"], colors["dk1"], colors["accent1"]), ("101010", "FFFFFF", "121212"))
        self.assertEqual(colors["hlink"], "E6A349")

    def test_auto_secondary_ink_is_legible_on_both_surfaces(self) -> None:
        pages = self.project / "svg_output"
        pages.mkdir()
        for paper, ink in (("FFFFFF", "555555"), ("202020", "B0B0B0"), ("FFFFFF", "707070")):
            with self.subTest(paper=paper, ink=ink):
                (pages / "01_body.svg").write_text(_flat_page(
                    f'<rect width="1280" height="720" fill="#{paper}"/>'
                    f'<text fill="#{ink}">Body text</text>'
                ), encoding="utf-8")
                slots = resolve_project_colors(self.project).slots
                self.assertEqual((slots["lt1"], slots["dk1"]), (paper, ink))
                self.assertNotEqual(slots["lt2"], paper)
                for surface in ("lt1", "lt2"):
                    self.assertGreaterEqual(_contrast_ratio(slots["dk2"], slots[surface]), 4.5)

    def test_secondary_contrast_preserves_explicit_surface_and_ink(self) -> None:
        palette = {"paper": "FFFFFF", "ink": "222222", "surface": "BBBBBB"}
        slots = resolve_structured_colors(self.project, [self.slide], palette).slots
        self.assertEqual(slots["lt2"], "BBBBBB")
        self.assertGreaterEqual(_contrast_ratio(slots["dk2"], slots["lt2"]), 4.5)
        palette["muted_text"] = "EEEEEE"
        slots = resolve_structured_colors(self.project, [self.slide], palette).slots
        self.assertEqual((slots["lt2"], slots["dk2"]), ("BBBBBB", "EEEEEE"))

        (self.project / "spec_lock.md").write_text(
            "## colors\n- secondary_bg: #CCCCCC\n- text_secondary: #DDDDDD\n", encoding="utf-8",
        )
        slots = resolve_structured_colors(self.project, [self.slide], palette).slots
        self.assertEqual((slots["lt2"], slots["dk2"]), ("CCCCCC", "DDDDDD"))

    def test_bound_text_uses_layout_capacity_in_preview_and_regular_export(self) -> None:
        self._preview()
        self._export()
        output, = (self.project / "exports").glob("*.pptx")
        for deck in (self.project / "preview.pptx", output):
            slide = Presentation(deck).slides[0]
            layouts = {shape.placeholder_format.idx: shape for shape in slide.slide_layout.placeholders}
            self.assertEqual(len(slide.placeholders), 2)
            for shape in slide.placeholders:
                slot = layouts[shape.placeholder_format.idx]
                self.assertEqual(shape.width, 950 * 9525)
                self.assertEqual((shape.left, shape.top, shape.width, shape.height),
                                 (slot.left, slot.top, slot.width, slot.height))
                self.assertIsNotNone(shape._element.find(".//{*}bodyPr/{*}noAutofit"))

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
