#!/usr/bin/env python3
"""PPT Master - Unrestricted design contract and native export regression tests.

Usage:
    python3 -m unittest tests.test_unrestricted_design_spec

Examples:
    python3 -m unittest tests.test_unrestricted_design_spec.CompilationTests

Dependencies:
    Local PPT Master scripts and their ordinary export dependencies.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from project_management.compile_lock import compile_lock  # noqa: E402
from project_management.project_specs import (  # noqa: E402
    SCHEMA_DIR,
    parse_spec_lock,
    validate_markdown_text,
    validate_project_artifacts,
)

MINIMAL = """<!-- ppt-master-schema: design-spec/v1 -->
# Survey - Design Spec

## I. Project Information

| Item | Value |
| --- | --- |
| Project Name | Survey |
| Outline Mode | unrestricted |
| Page Count | unrestricted |
| Primary Language | zh-CN |
| Target Audience | |
| Communication Intent | |
| Desired Audience Outcome | |
| Core Message / Ask / Action | |
| Delivery Context | |
| Artifact Afterlife | |
| Reading Mode | unrestricted |
| Content Strategy | |
| Design Style | unrestricted |
| AI Image Acquisition Path | manual |
| Generation Mode | continuous |
| Spec Refinement | disabled |
| Speaker Notes | disabled |
| Custom Animations | disabled |
| Narration Audio | disabled |
| Required Coverage | Report the survey results. |

## II. Canvas Specification

| Property | Value |
| --- | --- |
| Format | PPT 16:9 |
| Dimensions | 1280 × 720 |
| viewBox | `0 0 1280 720` |
"""

PALETTE = """
## III. Visual Theme
### Color Scheme

| Role | HEX | Purpose |
| --- | --- | --- |
| Background | #F4F6EE | Canvas |
| Primary | #315578 | Title |
| Accent | #A64620 | Highlights |
| Body text | #182B35 | Text |
"""

OUTLINE = """
## IX. Content Outline
### Part 1 - Results

#### Slide 01 - Heading
- **Audience move**: Learn the scope.
- **Relationships**: none

#### Slide 02 - Result
- **Audience move**: Compare results.
- **Relationships**: contrast
"""

PLANNED = MINIMAL.replace("Outline Mode | unrestricted", "Outline Mode | planned").replace(
    "Page Count | unrestricted", "Page Count | 2",
) + OUTLINE

PAGE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720"
        data-pptx-page-role="cover" lang="zh-CN" font-family="Arial, sans-serif">
  <rect id="paper" data-pptx-role="background" width="1280" height="720" fill="#F4F6EE"/>
  <g id="summary" data-pptx-bounds="80 120 800 300">
    <rect x="80" y="130" width="120" height="8" fill="#A64620"/>
    <text x="80" y="228" font-size="52" font-family="Georgia, serif" fill="#315578">Survey</text>
    <text x="80" y="316" font-size="28" fill="#182B35">Results in 2026</text>
  </g>
</svg>
"""


def _cli(script: str, *args: str | Path, status: int = 0) -> str:
    result = subprocess.run(
        [sys.executable, SCRIPTS_DIR / script, *args], capture_output=True, encoding="utf-8",
    )
    if result.returncode != status:
        raise AssertionError(f"{script} exited {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result.stdout


class CompilationTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "survey_ppt169_20261220"
        self.svg = self.project / "svg_output" / "01_cover.svg"
        self.svg.parent.mkdir(parents=True)
        self.svg.write_text(PAGE, encoding="utf-8")
        self.design = self.project / "design_spec.md"
        self.lock = self.project / "spec_lock.md"
        self.design.write_text(MINIMAL, encoding="utf-8")

    def _check_and_export(self, *args: str) -> None:
        _cli("project_manager.py", "validate", self.project)
        _cli("svg_quality_checker.py", self.project, "--canonical-authoring", "--stage", "final", "--receipt", "json")
        _cli("svg_to_pptx.py", self.project, *args)

    def _verify_package(self, path: Path, first_accent: str, second_accent: str) -> None:
        with zipfile.ZipFile(path) as package:
            theme = ET.fromstring(package.read("ppt/theme/theme1.xml"))
            master = ET.fromstring(package.read("ppt/slideMasters/slideMaster1.xml"))
            slide = ET.fromstring(package.read("ppt/slides/slide1.xml"))
            presentation = ET.fromstring(package.read("ppt/presentation.xml"))
            properties = ET.fromstring(package.read("docProps/core.xml"))
        slots = theme.find(".//{*}clrScheme")
        expected = {"lt1": "F4F6EE", "dk1": "182B35", "accent1": first_accent, "accent2": second_accent}
        for name, color in expected.items():
            self.assertEqual(slots.find(f"{{*}}{name}/{{*}}srgbClr").get("val"), color)
        self.assertEqual({node.get("val") for node in slide.iterfind(".//{*}schemeClr")}, set(expected))
        self.assertEqual([node.get("typeface") for node in slide.iterfind(".//{*}rPr/{*}latin")],
                         ["+mj-lt", "+mn-lt"])
        for role, family in (("majorFont", "Georgia"), ("minorFont", "Arial")):
            self.assertEqual(theme.find(f".//{{*}}{role}/{{*}}latin").get("typeface"), family)
        for role, size in (("titleStyle", "3900"), ("bodyStyle", "2100")):
            defaults = master.find(f".//{{*}}{role}/{{*}}lvl1pPr/{{*}}defRPr")
            self.assertEqual(defaults.get("sz"), size)
        self.assertEqual(properties.findtext("{*}language"), "zh-CN")
        canvas = presentation.find("{*}sldSz")
        self.assertEqual((canvas.get("cx"), canvas.get("cy")), ("12192000", "6858000"))

    def test_minimal_native_export_draft_and_publish(self) -> None:
        self.assertEqual(len(MINIMAL.splitlines()), 35)
        missing = _cli("project_manager.py", "validate", self.project, status=1)
        self.assertIn("compile-lock", missing)
        receipt = json.loads(_cli("project_manager.py", "compile-lock", self.project, "--json"))
        self.assertIn("colors", receipt["unrestricted"])
        self.assertEqual(set(receipt["locked"]), {"canvas", "communication", "project", "pptx_structure", "forbidden"})
        locked = parse_spec_lock(self.lock)
        self.assertEqual(locked["project"], {"outline_mode": "unrestricted", "page_count": "unrestricted"})
        self.assertEqual(locked["communication"], {
            "primary_language": "zh-CN", "audience": "", "objective": "", "core_message": "",
        })
        before = self.lock.read_bytes()
        summary = _cli("project_manager.py", "compile-lock", self.project)
        self.assertIn("locked=[", summary)
        self.assertIn("unrestricted=[", summary)
        self.assertEqual(before, self.lock.read_bytes())
        self._check_and_export("--draft")
        preview = self.project / "validation" / "preview"
        draft = preview / "draft.pptx"
        self._verify_package(draft, "A64620", "315578")
        _cli("pptx_delivery_check.py", draft, "--json", "--receipt-out", preview / "delivery_receipt.json")
        _cli("svg_to_pptx.py", self.project, "--publish-draft")
        published, = (self.project / "exports").glob("*.pptx")
        self.assertEqual(published.read_bytes(), draft.read_bytes())
        _cli("svg_to_pptx.py", self.project)
        self.assertEqual(len(list((self.project / "exports").glob("*.pptx"))), 2)

    def test_palette_only_overrides_observed_accent_and_infers_fonts(self) -> None:
        self.design.write_text(MINIMAL + PALETTE, encoding="utf-8")
        compile_lock(self.project)
        self.assertEqual(set(parse_spec_lock(self.lock)), {
            "project", "canvas", "communication", "pptx_structure", "colors", "forbidden",
        })
        self._check_and_export()
        output, = (self.project / "exports").glob("*.pptx")
        self._verify_package(output, "315578", "A64620")

    def _quick_export(self, project: Path, page: str = PAGE) -> Path:
        svg = project / "svg_output" / "01_cover.svg"
        svg.parent.mkdir(parents=True)
        svg.write_text(page, encoding="utf-8")
        receipt = json.loads(_cli(
            "svg_quality_checker.py", project, "--quick-generate", "--canonical-authoring",
            "--stage", "final", "--receipt", "json",
        ))
        self.assertEqual((receipt["blocking_count"], receipt["warning_count"]), (0, 0), receipt)
        _cli("svg_to_pptx.py", project, "--quick-generate")
        output, = (project / "exports").glob("*.pptx")
        return output

    def test_flat_quick_infers_theme_and_master_from_finished_pages(self) -> None:
        project = self.project.parent / "quick_ppt169_20261220"
        self._verify_package(self._quick_export(project), "A64620", "315578")
        self.assertFalse((project / "spec_lock.md").exists())

    def test_quick_title_subscript_is_not_a_body_style_sample(self) -> None:
        project = self.project.parent / "chemistry_ppt169_20261220"
        page = PAGE.replace(">Survey<", '>H<tspan baseline-shift="sub" font-size="35.36">2</tspan>S<')
        with zipfile.ZipFile(self._quick_export(project, page)) as package:
            theme = ET.fromstring(package.read("ppt/theme/theme1.xml"))
            master = ET.fromstring(package.read("ppt/slideMasters/slideMaster1.xml"))
        self.assertEqual(theme.find(".//{*}dk1/{*}srgbClr").get("val"), "182B35")
        self.assertEqual(theme.find(".//{*}minorFont/{*}latin").get("typeface"), "Arial")
        self.assertEqual(master.find(".//{*}bodyStyle/{*}lvl1pPr/{*}defRPr").get("sz"), "2100")

    def test_flat_quick_merges_locked_roles_and_infers_with_installed_templates(self) -> None:
        for marker in ("spec_lock.md", "templates/design_spec.brand.demo.md", "templates/design_spec.style.demo.md"):
            with self.subTest(marker=marker):
                project = self.project.parent / Path(marker).stem
                path = project / marker
                path.parent.mkdir(parents=True)
                path.write_text("## colors\n- accent: #A64620\n", encoding="utf-8")
                expected = ("315578", "A64620") if marker == "spec_lock.md" else ("A64620", "315578")
                self._verify_package(self._quick_export(project), *expected)

    def test_guided_accent_only_infers_text_background_and_faces(self) -> None:
        self.design.write_text(MINIMAL + """
## III. Visual Theme
### Color Scheme
- Accent: #A64620
""", encoding="utf-8")
        compile_lock(self.project)
        self._check_and_export()
        output, = (self.project / "exports").glob("*.pptx")
        self._verify_package(output, "315578", "A64620")

    def test_independent_type_and_image_rendering_choices(self) -> None:
        from svg_to_pptx.drawingml.theme_colors import resolve_project_colors
        from svg_to_pptx.drawingml.theme_fonts import resolve_project_typography

        self.design.write_text(MINIMAL + """
## III. Visual Theme
- **Mode**:
- **Visual style**: unrestricted
### AI Image Strategy
- **Image Rendering**: flat
## IV. Typography System
- **Body stack**: Calibri, sans-serif
### Font Size Hierarchy
| Purpose | Size |
| --- | --- |
| Title | 60px |
""", encoding="utf-8")
        compile_lock(self.project)
        lock = parse_spec_lock(self.lock)
        self.assertNotIn("visual_style", lock)
        self.assertNotIn("mode", lock)
        self.assertEqual(lock["typography"], {"body_family": "Calibri, sans-serif", "title": "60"})
        self.assertEqual(lock["colors"], {"image_rendering": "flat"})
        self.assertEqual(resolve_project_colors(self.project).slots["accent1"], "A64620")
        faces, sizes = resolve_project_typography(self.project, "zh-CN")
        self.assertEqual((faces.major.latin, faces.minor.latin), ("Georgia", "Calibri"))
        self.assertEqual((sizes.title_hpt, sizes.body_hpt), (4500, 2100))

    def test_atomic_replace_failure_preserves_lock_and_cleans_temporary_file(self) -> None:
        self.lock.write_bytes(b"previous lock")
        before = set(self.project.iterdir())
        with patch("project_management.compile_lock.os.replace", side_effect=OSError("busy")):
            with self.assertRaisesRegex(OSError, "busy"):
                compile_lock(self.project)
        self.assertEqual(self.lock.read_bytes(), b"previous lock")
        self.assertEqual(set(self.project.iterdir()), before)

    def test_compiled_lock_cannot_outlive_design_source(self) -> None:
        from project_utils import validate_project_structure

        self.design.write_text(MINIMAL + PALETTE, encoding="utf-8")
        compile_lock(self.project)
        before = {path: path.read_bytes() for path in (self.svg, self.lock)}
        self.design.unlink()
        for errors in (validate_project_artifacts(self.project)[0],
                       validate_project_artifacts(self.project, include_design=False)[0],
                       validate_project_structure(str(self.project))[1]):
            self.assertIn("Missing design_spec.md", " ".join(errors))
        result = subprocess.run(
            [sys.executable, SCRIPTS_DIR / "update_spec.py", self.project, "accent=#334455"],
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("Missing design_spec.md", result.stderr)
        for mode in ("auto", "guided"):
            receipt = json.loads(_cli(
                "project_manager.py", "quick-verify", self.project, "--mode", mode, "--json", status=1,
            ))
            self.assertIn("Missing design_spec.md", receipt["error"])
            self.assertEqual(receipt["expanded"], [])
        self.assertEqual(before, {path: path.read_bytes() for path in before})

    def test_outline_decisions_are_mandatory_for_both_modes(self) -> None:
        for design in (MINIMAL, PLANNED):
            # Generation Mode is retired for new specs; omitting it must succeed while legacy rows stay accepted.
            without_legacy = design.replace("| Generation Mode | continuous |\n", "")
            self.design.write_text(without_legacy, encoding="utf-8")
            compile_lock(self.project)
            self.assertEqual(validate_project_artifacts(self.project)[0], [])
            for name in ("Required Coverage", "AI Image Acquisition Path",
                         "Spec Refinement", "Speaker Notes", "Custom Animations", "Narration Audio"):
                line = next(row for row in design.splitlines() if row.startswith(f"| {name} |"))
                for replacement in ("", f"| {name} | |"):
                    with self.subTest(name=name, replacement=replacement):
                        self.design.write_text(design.replace(line, replacement), encoding="utf-8")
                        with self.assertRaisesRegex(ValueError, name):
                            compile_lock(self.project)
                        self.assertIn(name, " ".join(validate_project_artifacts(self.project)[0]))

    def test_coverage_abbreviations_need_continuation_or_a_reference(self) -> None:
        for coverage in (
            "Cover Fig. 2, Figs. 3-4, Tab. 1 vs. baselines (e.g. GPT-5.5, et al.). Note limits.",
            "Compare Fig. S1 to Tab. IV. Explain Eq. (2). Cite Ms. Lee.",
            "Allow 200 ms. per request. Wait 2 min. before testing. Compare results.",
        ):
            with self.subTest(coverage=coverage):
                self.design.write_text(MINIMAL.replace("Report the survey results.", coverage), encoding="utf-8")
                compile_lock(self.project)
        for coverage in (
            "First sentence. Second sentence. Third sentence. Fourth sentence.",
            "Review the tables. Compare the tabs. List the changes. Explain the metrics.",
            "Review the tables. A new analysis follows. List the changes. Explain the metrics.",
            "Latency was 200 ms. Compare variants. Define limits. Conclude.",
            "Wait 5 min. Compare variants. Define limits. Conclude.",
            "Check Fig. Compare Tab. Revise Eq. Summarize.",
        ):
            with self.subTest(coverage=coverage), self.assertRaisesRegex(ValueError, "at most three sentences"):
                self.design.write_text(MINIMAL.replace("Report the survey results.", coverage), encoding="utf-8")
                compile_lock(self.project)

    def test_forbidden_rejects_every_malformed_nonblank_row(self) -> None:
        compile_lock(self.project)
        previous = self.lock.read_bytes()
        for invalid in ("- No logos", "* No logos (user)", "No logos (user)", "- (user)", "- No logos (user) extra"):
            self.design.write_text(MINIMAL + f"## Forbidden\n- No shadows (user)\n\n{invalid}\n", encoding="utf-8")
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "Forbidden"):
                compile_lock(self.project)
            self.assertEqual(self.lock.read_bytes(), previous)

    def test_primary_selectors_and_system_emoji(self) -> None:
        for section, key, value in (
            ("III. Visual Theme", "Mode", "unknown-mode"),
            ("III. Visual Theme", "Visual style", "unknown-style"),
            ("III. Visual Theme", "Image Rendering", "unknown-rendering"),
            ("III. Visual Theme", "Image Rendering", "../modes/pyramid"),
            ("VI. Icon Usage Specification", "Primary bundled library", "unknown-library"),
        ):
            self.design.write_text(MINIMAL + f"## {section}\n- **{key}**: {value}\n", encoding="utf-8")
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, value):
                compile_lock(self.project)
        icons = "## VI. Icon Usage Specification\n- Primary bundled library: emoji\n"
        self.design.write_text(MINIMAL + icons, encoding="utf-8")
        compile_lock(self.project)
        self.assertEqual(parse_spec_lock(self.lock)["icons"], {"library": "none", "inventory": "none"})
        bad = self.lock.read_text(encoding="utf-8").replace("library: none", "library: emoji")
        self.assertTrue(validate_markdown_text(bad, SCHEMA_DIR / "spec_lock.schema.json", markdown_path=self.lock))

    def test_active_constraints_do_not_bypass_schema_checks(self) -> None:
        for body in (
            PALETTE.replace("#F4F6EE", "#BAD"),
            "## III. Visual Theme\n- **Mode**: invalid",
            "## III. Visual Theme\n- **Visual style**: custom",
            "## IV. Typography System\n| Purpose | Size |\n| --- | --- |\n| Body | 0 |",
            "## VI. Icon Usage Specification\n- **Primary bundled library**: tabler-outline",
            "## VII. Visualization Reference List\n| Page | Family | Template |\n| P03 | chart | line_chart |",
        ):
            with self.subTest(body=body):
                text = MINIMAL.replace("Page Count | unrestricted", "Page Count | 1-2") + "\n" + body
                self.assertTrue(validate_markdown_text(
                    text, SCHEMA_DIR / "design_spec.schema.json", markdown_path=self.design,
                ))

    def test_blank_sections_and_user_prohibitions(self) -> None:
        optional = """
## III. Visual Theme
unrestricted
## IV. Typography System
## V. Layout Principles
unrestricted
## VI. Icon Usage Specification
## VII. Visualization Reference List
unrestricted
## VIII. Image Resource List
## IX. Content Outline
- **Outline Mode**: unrestricted
## X. Speaker Notes
unrestricted
"""
        for section in ("Forbidden", "XI. Prohibitions"):
            bans = f"## {section}\n- Avoid: shadows (user)\n- Avoid: glows (user)\n"
            self.design.write_text(MINIMAL + optional + bans, encoding="utf-8")
            compile_lock(self.project)
            self.assertIn(bans.split("\n", 1)[1], self.lock.read_text(encoding="utf-8"))
            self.assertNotIn("icons", parse_spec_lock(self.lock))
            self.assertEqual(validate_project_artifacts(self.project)[0], [])

    def test_planned_and_legacy_default_require_a_roster_without_inventing_rhythm(self) -> None:
        for text in (PLANNED, PLANNED.replace("| Outline Mode | planned |\n", "")):
            self.design.write_text(text, encoding="utf-8")
            compile_lock(self.project)
            self.assertEqual(parse_spec_lock(self.lock)["project"]["outline_mode"], "planned")
            self.assertNotIn("page_rhythm", parse_spec_lock(self.lock))
            self.assertEqual(validate_project_artifacts(self.project)[0], [])

    def test_conflicts_and_invalid_fields_leave_existing_lock_untouched(self) -> None:
        compile_lock(self.project)
        saved = self.lock.read_bytes()
        invalid = [
            MINIMAL + OUTLINE, MINIMAL.replace("continuous", "split"),
            MINIMAL.replace("Spec Refinement | disabled", "Spec Refinement | enabled"),
            MINIMAL.replace("Spec Refinement | disabled", "refine_spec | true"),
            MINIMAL.replace("Design Style | unrestricted", "PPTX Structure | structured"),
            MINIMAL.replace("Design Style | unrestricted", "Template Reuse Scope | mirror"),
            MINIMAL.replace("Reading Mode | unrestricted", "Reading Mode | video"),
            MINIMAL.replace("Page Count | unrestricted", "Page Count | 5-3"),
            MINIMAL.replace("Page Count | unrestricted", "Page Count | 0"),
            MINIMAL.replace("Outline Mode | unrestricted", "Outline Mode | unknown"),
            PLANNED.replace("Page Count | 2", "Page Count | 1-2"),
            PLANNED.replace("Page Count | 2", "Page Count | 3"),
            PLANNED.replace("| Page Count | 2 |", ""),
            PLANNED.replace(OUTLINE, ""),
            PLANNED.replace("Slide 02", "Slide 01"),
            PLANNED.replace("Slide 01", "Slide 00"),
            PLANNED.replace("Slide 02", "Slide 03"),
            PLANNED.replace("Learn the scope.", "   "),
            PLANNED.replace("contrast", ""),
        ]
        for candidate in invalid:
            with self.subTest(spec=candidate):
                self.assertTrue(validate_markdown_text(candidate, SCHEMA_DIR / "design_spec.schema.json"))
                self.design.write_text(candidate, encoding="utf-8")
                with self.assertRaises(ValueError):
                    compile_lock(self.project)
                self.assertEqual(self.lock.read_bytes(), saved)
        error = json.loads(_cli("project_manager.py", "compile-lock", self.project, "--json", status=1))
        self.assertIn("Relationships", error["error"])

    def test_update_spec_recompiles_exact_constraints_and_preserves_other_roles(self) -> None:
        from project_management.compile_lock import render_lock

        text = MINIMAL + PALETTE.replace("#315578", "#A64620") + """
## IV. Typography System
- **Title stack**: Georgia, serif
| Purpose | Font Family | Anchor Size (px) |
| --- | --- | --- |
| Body | Arial, sans-serif | 28 |
| Caption | unrestricted | 17 |
"""
        self.design.write_text(text, encoding="utf-8")
        (self.project / "build_slides.py").write_text("# Original values", encoding="utf-8")
        compile_lock(self.project)
        before = {path: path.read_bytes() for path in (self.design, self.lock, self.svg)}
        _cli("update_spec.py", self.project, "accent=#AA3344", "--dry-run")
        self.assertEqual(before, {path: path.read_bytes() for path in before})
        self.assertIn("build_slides.py", _cli("update_spec.py", self.project, "accent=#AA3344"))
        _cli("update_spec.py", self.project, "typography.font_family=Verdana")
        revised = self.design.read_text(encoding="utf-8")
        self.assertIn("| Primary | #A64620 |", revised)
        self.assertIn("| Accent | #AA3344 |", revised)
        self.assertIn("Title stack**: Verdana", revised)
        self.assertIn("| Body | Verdana | 28 |", revised)
        self.assertIn("| Caption | unrestricted |", revised)
        self.assertEqual(self.lock.read_text(encoding="utf-8"), render_lock(revised, self.project))
        self.assertIn("#AA3344", self.svg.read_text(encoding="utf-8"))
        self.assertIn('font-family="Verdana"', self.svg.read_text(encoding="utf-8"))
        self.assertEqual(validate_project_artifacts(self.project), ([], []))

    def test_update_unrestricted_and_failed_publication_leave_inputs_intact(self) -> None:
        import os
        import update_spec

        compile_lock(self.project)
        result = subprocess.run(
            [sys.executable, SCRIPTS_DIR / "update_spec.py", self.project, "accent=#AABBCC"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("unrestricted", result.stderr)
        self.assertIn("compile-lock", result.stderr)
        self.design.write_text(MINIMAL + PALETTE, encoding="utf-8")
        compile_lock(self.project)
        before = {path: path.read_bytes() for path in (self.design, self.lock, self.svg)}
        replace = os.replace

        def fail_last(src, dst):
            if dst == self.lock:
                raise OSError("busy")
            return replace(src, dst)

        with patch("update_spec.os.replace", side_effect=fail_last), patch.object(
            sys, "argv", ["update_spec.py", str(self.project), "accent=#AABBCC"],
        ):
            self.assertEqual(update_spec.main(), 2)
        self.assertEqual(before, {path: path.read_bytes() for path in before})

    def test_page_context_and_batch_validate_detect_compiled_drift(self) -> None:
        from batch_validate import BatchValidator
        from project_management.page_context import PageContextError, build_page_context

        self.design.write_text(MINIMAL.replace("Page Count | unrestricted", "Page Count | 1"), encoding="utf-8")
        brand = self.project / "templates/design_spec.brand.acme.md"
        brand.parent.mkdir()
        brand.write_text("---\nkind: brand\nbrand_id: acme\n---\n", encoding="utf-8")
        compile_lock(self.project)
        self.assertIn(brand, build_page_context(self.project, "P01").inputs)
        with self.assertRaisesRegex(PageContextError, "Page Count"):
            build_page_context(self.project, "P05")
        self.design.write_text(self.design.read_text(encoding="utf-8") + PALETTE, encoding="utf-8")
        with self.assertRaisesRegex(PageContextError, "compile-lock"):
            build_page_context(self.project, "P01")
        result = BatchValidator().validate_project(str(self.project))
        self.assertIn("compile-lock", " ".join(result["errors"]))
        self.assertFalse(result["is_valid"])

    def test_validate_catches_lock_drift(self) -> None:
        compile_lock(self.project)
        self.design.write_text(MINIMAL + PALETTE, encoding="utf-8")
        self.assertIn("colors", " ".join(validate_project_artifacts(self.project)[0]))
        compile_lock(self.project)
        self.lock.write_text(self.lock.read_text(encoding="utf-8").replace("zh-CN", "ja-JP"), encoding="utf-8")
        self.assertIn("communication", " ".join(validate_project_artifacts(self.project)[0]))


class UnrestrictedConsumerTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        self.spec = self.project / "design_spec.md"
        self.spec.write_text(MINIMAL, encoding="utf-8")
        self.pages = self.project / "svg_output"
        self.pages.mkdir()
        self.images = self.project / "images"
        self.images.mkdir()

    def test_final_roster_requires_continuity_and_unique_pages_under_each_policy(self) -> None:
        from project_utils import validate_outline_roster

        def check(count: str, *, partial: bool = False) -> list[str]:
            text = MINIMAL.replace("| Page Count | unrestricted |", f"| Page Count | {count} |")
            self.spec.write_text(text, encoding="utf-8")
            return validate_outline_roster(self.project, partial_roster=partial)

        self.assertTrue(check("unrestricted"))
        (self.pages / "01.svg").touch()
        self.assertEqual(check("unrestricted"), [])
        self.assertTrue(check("2"))
        self.assertTrue(check("2-3"))
        (self.pages / "02_a.svg").touch()
        for count in ("2", "2-3", "unrestricted"):
            self.assertEqual(check(count), [])
        (self.pages / "04_oops.svg").touch()
        self.assertEqual(check("2-4", partial=True), [])
        self.assertTrue(check("2-3", partial=True))
        for count in ("3", "2-4", "unrestricted"):
            self.assertIn("Slide 03", " ".join(check(count)))
        (self.pages / "03.svg").touch()
        self.assertTrue(check("2-3"))
        self.assertEqual(check("4"), [])
        (self.pages / "02_b.svg").touch()
        for count in ("4", "2-4", "unrestricted"):
            self.assertIn("duplicate", " ".join(check(count)))
            self.assertIn("duplicate", " ".join(check(count, partial=True)))

    def test_planned_roster_checks_names_before_outline_matching(self) -> None:
        from project_utils import validate_outline_roster

        self.spec.write_text(PLANNED, encoding="utf-8")
        (self.pages / "01_a.svg").touch()
        for name, reason in (("01_b.svg", "duplicate"), ("03.svg", "Slide 02"), ("cover.svg", "prefix")):
            path = self.pages / name
            path.touch()
            self.assertIn(reason, " ".join(validate_outline_roster(self.project)))
            path.rename(self.project / name)

    def test_early_checker_rejects_illegal_numbers_without_requiring_last_page(self) -> None:
        from svg_quality.checker import SVGQualityChecker

        compile_lock(self.project)
        for name in ("00.svg", "cover.svg", "02_a.svg", "02_b.svg"):
            (self.pages / name).write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720"/>', encoding="utf-8",
            )
        checker = SVGQualityChecker()
        checker.partial_roster = True
        with redirect_stdout(io.StringIO()):
            checker.check_directory(str(self.pages / "02_a.svg"))
        issues = " ".join(message for _, message in checker._communication_trace_issues)
        for name in ("00.svg", "cover.svg", "02_a.svg", "02_b.svg"):
            self.assertIn(name, issues)
        self.assertIsNone(checker._carrier_receipt_summary()["relationship_pages"])

    def test_binding_cannot_be_satisfied_by_another_slide(self) -> None:
        from PIL import Image
        from svg_quality.checker import SVGQualityChecker

        planned = MINIMAL.replace("| Outline Mode | unrestricted |", "| Outline Mode | planned |")
        planned = planned.replace("| Page Count | unrestricted |", "| Page Count | 2 |")
        planned += """
## VIII. Image Resource List
| Filename | Content | Crop Policy | Acquire Via | Status |
| --- | --- | --- | --- | --- |
| proof.png | Evidence | adaptive | user | Existing |
## IX. Content Outline
### Slide 01
- Audience move: Inspect
- Relationships: none
- **Images (binding)**: images/proof.png
### Slide 02
- Audience move: Decide
- Relationships: none
"""
        self.spec.write_text(planned, encoding="utf-8")
        compile_lock(self.project)
        with Image.new("RGB", (40, 40), "orange") as photo:
            photo.save(self.images / "proof.png")
        empty = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720"></svg>'
        placed = empty.replace("</svg>", '<image href="../images/proof.png" width="40" height="40"/></svg>')
        (self.pages / "02.svg").write_text(placed, encoding="utf-8")
        for first in (empty, placed):
            (self.pages / "01.svg").write_text(first, encoding="utf-8")
            checker = SVGQualityChecker()
            checker._check_illustration_resource_contract(self.project)
            issues = checker._illustration_issues
            if first == empty:
                self.assertEqual(len(issues), 1, issues)
                self.assertIn("Slide 01", issues[0][2])
                self.assertIn("proof.png", issues[0][2])
            else:
                self.assertEqual(issues, [])

    def test_binding_uses_longest_registered_filename_with_exact_boundaries(self) -> None:
        from PIL import Image
        from svg_quality.checker import SVGQualityChecker

        names = ["team photo.png", "demo (2).png", "产品 样图.png"]
        pool = "\n## VIII. Image Resource List\n| Filename | Content | Crop Policy | Acquire Via | Status |\n"
        pool += "| --- | --- | --- | --- | --- |\n"
        pool += "".join(f"| {name} | Sample | adaptive | user | Existing |\n" for name in [*names, "photo.png"])
        binding = "- Images (binding): images/team photo.png, demo (2).png, 产品 样图.png, photo.png.bak"
        outline = OUTLINE.replace("- **Relationships**: none", binding + "\n- **Relationships**: none")
        design = PLANNED.replace(OUTLINE, pool + outline)
        for name in [*names, "photo.png"]:
            Image.new("RGB", (40, 40), "red").save(self.images / name)
        pictures = "".join(f'<image href="../images/{name}" width="40" height="40"/>' for name in names)
        (self.pages / "01.svg").write_text(PAGE.replace("</svg>", pictures + "</svg>"), encoding="utf-8")
        for extra in ("", ", xphoto.png"):
            with self.subTest(extra=extra):
                spec = design.replace(binding, binding + extra)
                self.assertEqual(SVGQualityChecker._extract_binding_outline_images(spec), {1: set(names)})
                self.spec.write_text(spec, encoding="utf-8")
                compile_lock(self.project)
                checker = SVGQualityChecker()
                checker._check_illustration_resource_contract(self.project)
                if not extra:
                    self.assertEqual(checker._illustration_issues, [])
                    continue
                self.assertEqual(len(checker._illustration_issues), 1)
                issue = checker._illustration_issues[0]
                self.assertEqual(issue[:2], ("error", "binding_image_unregistered"))
                self.assertIn("Slide 01", issue[2])
                self.assertIn("xphoto.png", issue[2])

    def test_unregistered_bindings_are_reported_once_per_slide_without_a_pool(self) -> None:
        from svg_quality.checker import SVGQualityChecker

        self.assertEqual(SVGQualityChecker._extract_binding_outline_images(
            "## IX. Content Outline\n### Slide 01\n- Images (binding): images/old.jpg, legacy.tif, photo.png.bak",
        ), {1: {"old.jpg", "legacy.tif"}})
        names = [
            "old.jpg", "miss (2).PNG", "图.jpeg", "a@2x.webp", "b.svg", "c.gif", "d.bmp", "e.emf", "f.wmf",
        ]
        spec = PLANNED.replace("- **Relationships**: none", "- Images: optional.png\n- **Relationships**: none")
        spec += "- **Images (binding)**: " + ", ".join(f"`images/{name}`" for name in names) + "\n"
        spec += "- Image (binding)：old.jpg, photo.png.bak, notes.txt\n"
        self.spec.write_text(spec, encoding="utf-8")
        compile_lock(self.project)
        checker = SVGQualityChecker()
        checker._check_illustration_resource_contract(self.project)
        self.assertEqual(len(checker._illustration_issues), len(names))
        for issue, filename in zip(checker._illustration_issues, sorted(names)):
            self.assertEqual(issue[:2], ("error", "binding_image_unregistered"))
            self.assertIn("Slide 02", issue[2])
            self.assertIn(filename, issue[2])

    def test_registered_and_on_demand_maps_share_the_same_permission(self) -> None:
        from PIL import Image
        from svg_quality.checker import SVGQualityChecker

        Image.new("RGB", (40, 40), "orange").save(self.images / "map.png")
        manifest = {"items": [{"filename": "map.png", "provider": "geo_map", "generated_by": "geo_map.py"}]}
        (self.images / "image_sources.json").write_text(json.dumps(manifest), encoding="utf-8")
        placed = '<image href="../images/map.png" width="40" height="40"/></svg>'
        (self.pages / "01.svg").write_text(PAGE.replace("</svg>", placed), encoding="utf-8")
        pool = """
## VIII. Image Resource List
| Filename | Content | Crop Policy | Acquire Via | Status |
| --- | --- | --- | --- | --- |
| map.png | Location | adaptive | script | Rendered |
"""
        for usage in ("provided", "none", "web"):
            permitted = usage == "provided"
            design = MINIMAL.replace("| Reading Mode", f"| Image Usage | {usage} |\n| Reading Mode")
            for registered in (False, True):
                with self.subTest(usage=usage, registered=registered):
                    self.spec.write_text(design, encoding="utf-8")
                    compile_lock(self.project)
                    if registered:
                        self.spec.write_text(design + pool, encoding="utf-8")
                        if permitted:
                            compile_lock(self.project)
                        else:
                            with self.assertRaisesRegex(ValueError, "Image Usage"):
                                compile_lock(self.project)
                    checker = SVGQualityChecker()
                    checker._check_illustration_resource_contract(self.project)
                    if permitted:
                        self.assertEqual(checker._illustration_issues, [])
                    else:
                        self.assertIn("image_usage_conflict", [item[1] for item in checker._illustration_issues])

    def test_mixed_pool_and_manual_release_requirement(self) -> None:
        from project_management.page_context import _page_image_filenames
        from svg_quality.checker import SVGQualityChecker

        pool = r"""
## VIII. Image Resource List
| Filename | Content | Crop Policy | Acquire Via | Status |
| --- | --- | --- | --- | --- |
| original.png | A \| B | adaptive | user | Existing |

### Planned
| Filename | Content | Reference | Purpose | Crop Policy | Acquire Via | Status |
| --- | --- | --- | --- | --- | --- | --- |
| logo.png | C \| D | Profile | P01 | no-crop | ai | Needs-Manual |
"""
        self.spec.write_text(MINIMAL + pool, encoding="utf-8")
        (self.images / "original.png").touch()
        compile_lock(self.project)
        self.assertEqual(len(parse_spec_lock(self.project / "spec_lock.md")["images"]), 2)
        rows = SVGQualityChecker._extract_image_resource_rows(MINIMAL + pool)
        self.assertEqual([row["Content"] for row in rows], ["A | B", "C | D"])
        (self.pages / "01_page.svg").write_text(PAGE, encoding="utf-8")
        self.assertEqual(_page_image_filenames([{"heading": "VIII. Image Resource List", "body": pool}], 1),
                         ({"logo.png"}, {"logo.png"}))
        for partial in (True, False):
            checker = SVGQualityChecker()
            checker.partial_roster = partial
            checker._check_illustration_resource_contract(self.project)
            errors = [code for severity, code, _ in checker._illustration_issues if severity == "error"]
            self.assertEqual(errors, [] if partial else ["locked_image_file_missing"])

    def test_image_usage_and_path_are_jointly_validated(self) -> None:
        import image_gen
        from project_management.image_policy import AI_IMAGE_PATHS

        schema = json.loads((SCHEMA_DIR / "design_spec.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(schema["x-markdown"]["sections"][0]["field_enums"]["AI Image Acquisition Path"],
                         [*AI_IMAGE_PATHS, "none"])
        pool = """
## VIII. Image Resource List
| Filename | Content | Crop Policy | Acquire Via | Status |
| --- | --- | --- | --- | --- |
| logo.png | Brand | no-crop | ai | Generated |
"""
        for usage in ("none", "provided", "provided, web", "ai", '["provided", "ai"]', "unrestricted"):
            design = MINIMAL.replace("| Reading Mode", f"| Image Usage | {usage} |\n| Reading Mode")
            for path in (*AI_IMAGE_PATHS, "none", "host_native"):
                with self.subTest(usage=usage, path=path):
                    text = design.replace("Path | manual", f"Path | {path}")
                    self.spec.write_text(text, encoding="utf-8")
                    allows_ai = usage == "unrestricted" or "ai" in usage
                    if path == "host_native" or (path == "none" and allows_ai):
                        with self.assertRaisesRegex(ValueError, "AI Image Acquisition Path"):
                            compile_lock(self.project)
                        continue
                    receipt = compile_lock(self.project)
                    if usage == "none":
                        self.assertNotIn("images", receipt["unrestricted"])
                    else:
                        self.assertIn("images", receipt["unrestricted"])
                    self.spec.write_text(text + pool, encoding="utf-8")
                    if allows_ai:
                        compile_lock(self.project)
                    else:
                        with self.assertRaisesRegex(ValueError, "Image Usage"):
                            compile_lock(self.project)
                        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                            image_gen._guard_confirmed_non_api_path(str(self.images / "image_prompts.json"))

    def test_manifest_requires_unambiguous_api_consent_in_section_i(self) -> None:
        import image_gen

        manifest = str(self.images / "image_prompts.json")
        row = "| AI Image Acquisition Path | manual |"
        for path in ("api", "auto", "host-native", "manual", "api / manual", "other", "", None):
            with self.subTest(path=path), redirect_stdout(io.StringIO()):
                replacement = row.replace("manual", path) if path is not None else ""
                text = MINIMAL.replace(row, replacement) + "\n## Other\n| AI Image Acquisition Path | api |\n"
                self.spec.write_text(text, encoding="utf-8")
                if path in ("api", "auto"):
                    image_gen._guard_confirmed_non_api_path(manifest)
                else:
                    with self.assertRaises(SystemExit):
                        image_gen._guard_confirmed_non_api_path(manifest)
        api = row.replace("manual", "api")
        for replacement in (row + "\n" + api, api.replace("api", "api | manual"), f"~~~\n{api}\n~~~"):
            self.spec.write_text(MINIMAL.replace(row, replacement), encoding="utf-8")
            with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                image_gen._guard_confirmed_non_api_path(manifest)

    def test_promote_batch_only_requires_filename_candidate_and_purpose(self) -> None:
        import image_search

        item = {"filename": "lake.jpg", "candidate": "candidate_03.jpg", "purpose": "Landscape"}
        source = self.project / "selections.json"
        for key in (None, *item):
            row = {**item, key: " "} if key else item
            source.write_text(json.dumps([row]), encoding="utf-8")
            with patch.object(image_search, "_promote_candidate") as promote, redirect_stdout(io.StringIO()):
                code = image_search.main(["--promote-batch", str(source), "-o", str(self.images)])
                if key:
                    self.assertEqual(code, 1)
                    promote.assert_not_called()
                else:
                    self.assertEqual(code, 0)
                    self.assertEqual(promote.call_args.kwargs["slide"], "")

    def test_context_and_calibration_do_not_invent_roles_or_rhythm(self) -> None:
        import text_measure
        from project_management.page_context import build_page_context

        compile_lock(self.project)
        context = build_page_context(self.project, "P01").context
        self.assertEqual(context["global"]["required_coverage"], "Report the survey results.")
        self.assertNotIn("rhythm", context["page_context"])
        self.assertFalse(context["page_context"]["brief_markdown"])
        self.assertNotIn("colors", context["global"])
        self.assertNotIn("typography", context["global"])
        for roles in ([], ["--role", "body:Arial:20"]):
            with redirect_stdout(io.StringIO()) as output:
                result = text_measure.main(["calibrate", str(self.project), "--outline", "--json", *roles])
            self.assertEqual(result, 0)
            measured = json.loads(output.getvalue())["roles"]
            if roles:
                self.assertIsNone(measured["body"]["longest_planned_line"])
            else:
                self.assertEqual(measured, {})


class RuntimeMarkerTests(unittest.TestCase):
    def _errors(self, kind, metadata, fallback=""):
        from svg_to_pptx.native_objects.marker_status import reconcile_design_spec_native_ready

        spec = "## I. Project Information\n- **Outline Mode**: unrestricted\n"
        authority = '' if fallback else ' data-pptx-native-authority="json"'
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "01_runtime.svg"
            page.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
                f'<g id="runtime" data-pptx-replace-with="{kind}"{authority}>'
                f'<metadata type="application/json">{metadata}</metadata>{fallback}</g></svg>',
                encoding="utf-8",
            )
            return reconcile_design_spec_native_ready(spec, [page])

    def test_runtime_marker_identity_metadata_and_payload(self) -> None:
        for kind, data in (
            ("chart", {"type": "column", "categories": ["A"], "series": [{"name": "S", "values": [1]}]}),
            ("table", {"schema": "ppt-master.semantic-table.v2", "rows": [["A", "1"]]}),
        ):
            with self.subTest(kind=kind):
                bounds = {"name": "runtime", "x": 0, "y": 0, "width": 400, "height": 200}
                payload = {**bounds, **data}
                self.assertEqual(self._errors(kind, json.dumps(payload)), [])
                self.assertIn("metadata", " ".join(self._errors(kind, "{")))
                mismatch = self._errors(kind, json.dumps({**payload, "name": "other"}))
                self.assertIn("identity disagrees", " ".join(mismatch))
                self.assertTrue(self._errors(kind, json.dumps(bounds)))

    def test_runtime_table_projection_requires_matching_fallback(self) -> None:
        payload = {
            "name": "runtime", "schema": "ppt-master.semantic-table.v2",
            "x": 0, "y": 100, "width": 400, "height": 100,
            "rows": [["A", "10"], ["B", "20"]], "column_widths": [1, 1], "row_heights": [1, 1],
        }
        fallback = (
            '<rect x="0" y="100" width="400" height="100" fill="#FFFFFF"/>'
            '<text x="10" y="130">A</text><text x="210" y="130">10</text>'
            '<text x="10" y="180">B</text><text x="210" y="180">20</text>'
        )
        self.assertEqual(self._errors("table", json.dumps(payload), fallback), [])
        payload["rows"] = [["A", "20"], ["B", "10"]]
        self.assertIn("projection", " ".join(self._errors("table", json.dumps(payload), fallback)))


class FullLockProjectionTests(unittest.TestCase):
    """Exercise historical v1 and template projections independently of the CLI."""

    design = """<!-- ppt-master-schema: design-spec/v1 -->
# Review - Design Spec
## I. Project Information
| Item | Value |
| --- | --- |
| Page Count | 1 |
| Primary Language | en-US |
| Target Audience | Managers |
| Communication Intent | Review |
| Desired Audience Outcome | Decide |
| Core Message / Ask / Action | Continue |
| Reading Mode | balanced |
| AI Image Acquisition Path | manual |
## II. Canvas Specification
| Property | Value |
| --- | --- |
| Format | PPT 16:9 |
| viewBox | `0 0 1280 720` |
## III. Visual Theme
### Theme Style
- **Mode**: custom
- **Mode References**: pyramid, narrative
- **Mode Behavior**: Start with the result.
- **Visual style**: editorial
### Color Scheme
| Role | HEX | Purpose |
| --- | --- | --- |
| Background | #FFFFFC | Base |
| Body text | #231F20 | Copy |
### AI Image Strategy
- **Image Rendering**: flat
## IV. Typography System
- **Title stack**: Georgia, serif
- **Body stack**: Arial, sans-serif
- **Code stack**: Consolas
### Font Size Hierarchy
| Purpose | Anchor Size (px) |
| --- | ---: |
| Page title | 36px |
| Body | 21.5 |
## V. Layout Principles
Wide margins.
## VI. Icon Usage Specification
- **Primary bundled library**: tabler-outline
- **Stroke Width**: 2

| Icon Path | Meaning |
| --- | --- |
| tabler-outline/home | Home |
## VII. Visualization Reference List
| Page | Family | Template | Usage |
| --- | --- | --- | --- |
| P01 | chart | line_chart | Sales |
## VIII. Image Resource List
| Filename | Content | Crop Policy | Acquire Via | Status | Type |
| --- | --- | --- | --- | --- | --- |
| input.png | Source | no-crop | user | Existing | Source |
| parent.png | Sheet | no-crop | ai | Pending | Illustration Sheet |
| chart.png | Chart | no-crop | user | Existing | |
| photo.jpg | Project | adaptive | web | Pending | |
## IX. Content Outline
#### Slide 01 - Sales
- **Audience move**: Decide.
- **Relationships**: none
- **Rhythm**: anchor
## X. Speaker Notes Requirements
- **Generation**: disabled
## XI. Prohibitions
- Avoid: shadows (user)
- Avoid: gradients (user)
"""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.source = self.project / "design_spec.md"
        self.source.write_text(self.design, encoding="utf-8")
        self.target = self.project / "spec_lock.md"

    def test_legacy_v1_and_full_compilation(self) -> None:
        self.target.write_text("""<!-- ppt-master-schema: spec-lock/v1 -->
## canvas
- format: PPT 16:9
- viewBox: 0 0 1280 720
## communication
- audience: Managers
- objective: Review for a decision
- core_message: Continue
## mode
- mode: narrative
## visual_style
- visual_style: editorial
## colors
- bg: #FFFFFC
## typography
- font_family: Arial
- title: 36
- body: 21.5
## icons
- library: none
- inventory: none
## page_rhythm
- P01: anchor
## pptx_structure
- mode: flat
## forbidden
- Mixing icon libraries
""", encoding="utf-8")
        self.assertEqual(validate_project_artifacts(self.project), ([], []))
        receipt = compile_lock(self.project)
        self.assertEqual(receipt["unrestricted"], [])
        self.assertEqual(validate_project_artifacts(self.project), ([], []))
        lock = parse_spec_lock(self.target)
        self.assertEqual(lock["project"], {"outline_mode": "planned", "page_count": "1"})
        self.assertEqual(lock["mode"]["mode_references"], "pyramid, narrative")
        self.assertEqual(lock["communication"]["consumption_mode"], "balanced")
        self.assertEqual(lock["colors"], {"bg": "#FFFFFC", "text": "#231F20", "image_rendering": "flat"})
        self.assertEqual(lock["typography"], {
            "title_family": "Georgia, serif", "font_family": "Arial, sans-serif",
            "body_family": "Arial, sans-serif", "code_family": "Consolas", "title": "36", "body": "21.5",
        })
        self.assertEqual(lock["icons"], {
            "library": "tabler-outline", "inventory": "tabler-outline/home", "stroke_width": "2",
        })
        self.assertEqual(list(lock["images"].values()), [
            "images/chart.png | source=user | crop=no-crop", "images/photo.jpg | source=web | crop=adaptive",
        ])
        self.assertEqual(lock["page_visualizations"], {"P01": "chart/line_chart"})
        self.assertEqual(lock["page_rhythm"], {"P01": "anchor"})
        self.assertIn("- Avoid: shadows (user)\n- Avoid: gradients (user)", self.target.read_text(encoding="utf-8"))

    def test_structure_from_installed_prototypes_without_rhythm(self) -> None:
        templates = self.project / "templates"
        templates.mkdir()
        (templates / "design_spec.layout.demo.md").write_text(
            "---\nkind: layout\nreplication_mode: mirror\n---\n", encoding="utf-8",
        )
        (templates / "01_cover.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            'data-pptx-master="base" data-pptx-master-name="Base" '
            'data-pptx-layout="title" data-pptx-layout-name="Title"/>', encoding="utf-8",
        )
        design = self.design.replace("- **Rhythm**: anchor", "")
        self.source.write_text(design, encoding="utf-8")
        compile_lock(self.project)
        lock = parse_spec_lock(self.target)
        self.assertNotIn("page_rhythm", lock)
        self.assertEqual(lock["pptx_structure"], {
            "mode": "structured", "template_reuse_scope": "mirror", "template_adherence": "strict",
        })
        self.assertEqual(lock["pptx_masters"], {"base": "Base"})
        self.assertEqual(lock["pptx_layouts"], {"title": "base | Title | template:01_cover"})
        self.assertEqual(lock["page_pptx_layouts"], {"P01": "title"})
        self.assertEqual(lock["page_layouts"], {"P01": "01_cover"})
        self.assertEqual(validate_project_artifacts(self.project), ([], []))
        self.source.write_text(design + "\n## pptx_masters\n- base: Wrong\n", encoding="utf-8")
        before = self.target.read_bytes()
        with self.assertRaisesRegex(ValueError, "Master"):
            compile_lock(self.project)
        self.assertEqual(self.target.read_bytes(), before)

    def test_nonmatching_roster_adaptive_mapping_and_visual_only(self) -> None:
        templates = self.project / "templates"
        templates.mkdir()
        (templates / "01_cover.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            'data-pptx-master="base" data-pptx-master-name="Base" '
            'data-pptx-layout="title" data-pptx-layout-name="Title"/>', encoding="utf-8",
        )
        design = PLANNED.replace(
            "| Reading Mode", "| Template Reuse Scope | layout |\n| Template Adherence | adaptive |\n| Reading Mode",
        ).replace("## IX.", "## IV. Typography System\n| Purpose | Size |\n| Title | 36 |\n| Body | 22 |\n## IX.")
        design = design.replace("- **Audience move**", "- **Prototype**: `templates/01_cover.svg`\n- **Audience move**")
        self.source.write_text(design + """
## pptx_layouts
- detail: base | Detail | P02
## page_pptx_layouts
- P02: detail
""", encoding="utf-8")
        compile_lock(self.project)
        lock = parse_spec_lock(self.target)
        self.assertEqual(lock["page_layouts"], {"P01": "01_cover", "P02": "01_cover"})
        self.assertEqual(lock["page_pptx_layouts"], {"P01": "title", "P02": "detail"})
        self.assertEqual(lock["pptx_structure"]["template_adherence"], "adaptive")
        (templates / "design_spec.layout.demo.md").write_text(
            "---\nkind: layout\nreplication_mode: mirror\n---\n", encoding="utf-8",
        )
        for scope in ("visual-only", "style"):
            self.source.write_text(
                MINIMAL.replace("| Reading Mode", f"| Template Reuse Scope | {scope} |\n| Reading Mode"),
                encoding="utf-8",
            )
            compile_lock(self.project)
            lock = parse_spec_lock(self.target)
            self.assertEqual(lock["pptx_structure"], {"mode": "flat", "template_reuse_scope": "style"})
            self.assertNotIn("page_layouts", lock)

    def test_declared_constraints_are_checked_before_replace(self) -> None:
        self.target.write_bytes(b"prior lock")
        for old, new in (
            ("#FFFFFC", "red"), ("36px", "36pt"), ("anchor", "guess"),
            ("pyramid, narrative", "pyramid, pyramid"), ("Stroke Width**: 2", "Stroke Width**: 5"),
            ("line_chart", "unknown_chart"), ("photo.jpg", "../photo.jpg"),
        ):
            with self.subTest(new=new):
                self.source.write_text(self.design.replace(old, new), encoding="utf-8")
                with self.assertRaises(ValueError):
                    compile_lock(self.project)
                self.assertEqual(self.target.read_bytes(), b"prior lock")
