#!/usr/bin/env python3
"""PPT Master - As-built Design Spec CLI tests.

Usage:
    python3 -m unittest tests.test_reconstruct_spec

Examples:
    python3 -m unittest tests.test_reconstruct_spec.ReconstructSpecTests

Dependencies:
    Standard library and local project and SVG readers.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import project_manager  # noqa: E402
from project_management.spec_blocks import project_information, split_spec_blocks  # noqa: E402


class ReconstructSpecTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "Survey project"
        self.svg = self.project / "svg_output"
        self.svg.mkdir(parents=True)
        self.target = self.project / "analysis" / "design_spec.as-built.md"

    def _write(self, name: str, data: str | dict) -> None:
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data) if isinstance(data, dict) else data, encoding="utf-8")

    def _page(self, name: str, body: str) -> None:
        self._write(f"svg_output/{name}.svg", f"""<svg xmlns="http://www.w3.org/2000/svg"
          xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1280 720" lang="zh-CN"
          data-pptx-page-role="content" font-family="Arial, sans-serif">
          {body}
        </svg>""")

    def _run(self, *args: str | Path, status: int = 0) -> dict:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = project_manager.main(["reconstruct-spec", str(self.project), "--json", *map(str, args)])
        self.assertEqual(code, status, out.getvalue() + err.getvalue())
        return json.loads(out.getvalue())

    def _snapshot(self) -> dict:
        return {path.relative_to(self.project): (path.stat().st_mtime_ns, path.read_bytes())
                for path in self.project.rglob("*") if path.is_file() and path != self.target}

    def test_unplanned_default_archives_observations_and_protects_project(self) -> None:
        self._write("design_spec.md", """## I. Project Information
| Outline Mode | unrestricted |
| Required Coverage | Delivery times |
| Page Count | 1-5 |
""")
        self._write("spec_lock.md", "unchanged\n")
        self._write("validation/svg_quality_report.json", {"status": "passed"})
        self._write("confirm_ui/result.json", {
            "stage": "final", "status": "confirmed", "audience": "Executive team",
            "image_ai_path": "manual", "content_divergence": "Preserve terms",
            "reference_doc": "docs/acme.md", "custom_requirements": "Preserve title colors",
            "design_direction_mode": "unrestricted", "restricted_fields": ["color"],
            "unrestricted_fields": ["mode", "visual_style", "typography", "icons", "image_strategy"],
            "color": {"palette": {"primary": "#345677"}}, "proactive_speaker_notes": False,
        })
        self._page("02_result", """
          <text x="45" y="48" font-size="108px">32%</text>
          <text x="64" y="92" font-size="34px" fill="#123456">交付<tspan>周期</tspan>缩短</text>
          <text x="40" y="480">Before <tspan opacity="0">hidden</tspan>after</text>
        """)
        before = self._snapshot()
        receipt = self._run()
        self.assertEqual(receipt["path"], str(self.target))
        self.assertEqual(receipt["page_count"], 1)
        self.assertEqual(before, self._snapshot())
        text = self.target.read_text(encoding="utf-8")
        fields = project_information(text)
        self.assertEqual(fields["Page Count"], "1")
        self.assertEqual(fields["Original Outline Mode"], "unrestricted")
        self.assertEqual(fields["Outline Mode"], "planned")
        self.assertEqual(fields["AI Image Acquisition Path"], "manual")
        self.assertEqual(fields["Content Strategy"], "Preserve terms")
        self.assertEqual(fields["reference_doc"], "docs/acme.md")
        self.assertEqual(fields["custom_requirements"], "Preserve title colors")
        self.assertEqual(fields["Confirmed UI receipt"], "confirm_ui/result.json")
        self.assertLess(text.index("obtain approval"), text.index("project_manager.py compile-lock"))
        self.assertLess(text.index("project_manager.py compile-lock"), text.index("project_manager.py validate"))
        self.assertEqual(fields["Speaker Notes"], "disabled")
        for value in ("#### Slide 01 - 交付周期缩短", "**Observed text**", "32%", "Before after", "34px",
                      "#123456", "Arial", "zh-CN", "0 0 1280 720", "Executive team", "#345677",
                      "Delivery times", "restricted_fields", "design_direction_mode"):
            self.assertIn(value, text)
        self.assertNotIn("hidden", text)
        self.assertNotIn("**Title**: 32%", text)
        self.assertNotIn("AI Image Acquisition Path", receipt["unknown_fields"])
        self.assertEqual(self._run(), receipt)
        self.assertEqual(self.target.read_text(encoding="utf-8"), text)

    def test_quick_numeric_order_unknowns_and_promotion(self) -> None:
        self._page("10_fallback", '<text font-size="90">100%</text>')
        self._page("2_start", '<text y="100">Start here</text>')
        receipt = self._run()
        text = self.target.read_text(encoding="utf-8")
        self.assertEqual(receipt["page_count"], 2)
        self.assertLess(text.index("Slide 01 - Start here"), text.index("Slide 02 - 10_fallback"))
        self.assertEqual([block.key for block in split_spec_blocks(text).blocks if block.kind == "slide"],
                         ["slide:01", "slide:02"])
        summary = text.split("## Unknown / Unrecoverable Fields")[1]
        for key in ("Audience move", "Relationships", "Fact IDs", "Images (binding)", "content_divergence"):
            self.assertIn(f"**{key}**: Unknown", text)
            self.assertIn(key, summary)
            self.assertIn(key, receipt["unknown_fields"])
        self.assertIn("| AI Image Acquisition Path | Unknown |", text)
        self.assertIn("AI Image Acquisition Path", summary)
        for step in ("design_spec.md", "spec_review", "project_manager.py compile-lock", "project_manager.py validate",
                     "svg_quality_checker.py", "Never reuse an old quality report"):
            self.assertIn(step, summary)
        self.assertEqual(set(self.project.iterdir()), {self.svg, self.target.parent})
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_planned_outline_title_precedence_and_notes(self) -> None:
        self._page("01_cover", """<g data-pptx-placeholder="title"><g><text>Actual title</text></g></g>""")
        self._page("02_notes", '<text id="page-title">SVG title</text>')
        self._page("03_plan", '<text y="90">Small top line</text>')
        self._page("04_semantic", '<text y="30">Label</text><g id="slide-title"><text y="400">Headline</text></g>')
        self._write("notes/total.md", "# Slide 01 - Notes cover\nOpening\n# Slide 02 - Note title\nSpeaker copy")
        self._write("notes/03_plan.md", "Split notes")
        self._write("design_spec.md", """## IX. Content Outline
#### Slide 01 - Old title
#### Slide 02 - Outline backup
#### Slide 03 - Plan
- **Title**: Outline title
""")
        self._run()
        text = self.target.read_text(encoding="utf-8")
        for i, title in enumerate(("Actual title", "Note title", "Outline title", "Headline"), 1):
            self.assertIn(f"#### Slide {i:02d} - {title}", text)
        for phrase in ("Opening", "Speaker copy", "Split notes", "SVG title", "3 of 4 slides"):
            self.assertIn(phrase, text)

    def test_number_only_notes_and_positioned_spans_do_not_hide_titles(self) -> None:
        self._page("01_intro", """
          <text><tspan y="550">Footnote</tspan></text>
          <text y="75"><tspan>Sign</tspan> <tspan>up</tspan></text>""")
        self._page("02_results", "<text>Label</text>")
        self._page("03_交付周期缩短", "<text>Label</text>")
        self._page("Unknown", "<text>38%</text>")
        self._write("notes/total.md", "# 第1页\nFirst\n# 第2页：Results\nSecond\n# 03_交付周期缩短\nThird")
        self._run()
        text = self.target.read_text(encoding="utf-8")
        for i, title in enumerate(("Sign up", "Results", "交付周期缩短", "Unknown"), 1):
            self.assertIn(f"#### Slide {i:02d} - {title}", text)

    def test_spec_revisions_and_unrestricted_fields_override_stale_ui_values(self) -> None:
        self._page("01_start", "<text>Report</text>")
        self._write("design_spec.md", """## I. Project Information
| Speaker Notes | enabled — Narration Audio dependency |
| Content Strategy | none |
| AI Image Acquisition Path | manual |
| Target Audience | [fill] |
""")
        self._write("confirm_ui/result.json", {
            "stage": "final", "status": "confirmed", "image_ai_path": "api",
            "proactive_speaker_notes": False, "visual_style": "custom", "visual_style_behavior": "stale",
            "unrestricted_fields": ["visual_style"],
        })
        receipt = self._run()
        text = self.target.read_text(encoding="utf-8")
        fields = project_information(text)
        self.assertEqual(fields["Speaker Notes"], "enabled — Narration Audio dependency")
        for name in ("Content Strategy", "AI Image Acquisition Path", "Target Audience", "Design Style"):
            self.assertEqual(fields[name], "Unknown")
            self.assertIn(name, receipt["unknown_fields"])
        self.assertNotIn("stale", text)

    def test_chat_image_constraints_and_inactive_path_survive_reconstruction(self) -> None:
        self._page("01_cover", "<text>Report</text>")
        for usage in ("provided", "none"):
            with self.subTest(usage=usage):
                self._write("design_spec.md", f"""## I. Project Information
| Image Usage | {usage} |
| AI Image Acquisition Path | none |
| Content Strategy | none |
""")
                receipt = self._run()
                fields = project_information(self.target.read_text(encoding="utf-8"))
                self.assertEqual(fields["Image Usage"], usage)
                self.assertEqual(fields["AI Image Acquisition Path"], "none")
                self.assertNotIn("Image Usage", receipt["unknown_fields"])
                self.assertNotIn("AI Image Acquisition Path", receipt["unknown_fields"])
                self.assertIn("Content Strategy", receipt["unknown_fields"])
        self._write("confirm_ui/result.json", {
            "stage": "final", "status": "confirmed", "image_usage": ["ai"], "image_ai_path": "api",
        })
        self._run()
        fields = project_information(self.target.read_text(encoding="utf-8"))
        self.assertEqual(fields["Image Usage"], "none")
        self.assertEqual(fields["AI Image Acquisition Path"], "none")

    def test_assets_native_markers_formulas_links_and_animations(self) -> None:
        self._write("images/image_sources.json", {"items": [
            {"filename": "scene.jpg", "author": "Ada", "provider": "Archive", "license_name": "CC BY",
             "attribution_text": "Credit Ada", "source_page_url": "https://example.org/source"},
            {"filename": "local.jpg", "author": "Misleading credit"},
        ]})
        self._write("images/scene.jpg", "asset")
        self._write("sources/scene.jpg", "source")
        self._write("sources/local.jpg", "source")
        self._page("01_detail", """
          <defs><image id="asset" href="../images/scene.jpg" width="12" height="12"/></defs>
          <use href="#asset"/>
          <use data-icon="tabler-outline/clock"/>
          <image xlink:href="../sources/scene.jpg"/>
          <image href="../sources/local.jpg"/>
          <g id="sales" data-pptx-replace-with="chart">
            <metadata type="application/json">{"name":"Sales trend"}</metadata></g>
          <g id="costs" data-pptx-native="table"><rect width="10" height="10"/></g>
          <g data-pptx-replace-with="formula">
            <metadata type="application/json">{"latex":"E=mc^2"}</metadata></g>
          <text y="48">Time <tspan data-pptx-inline-formula="t_i">t</tspan></text>
          <a href="https://example.org/page"><text>Link</text></a>
          <g data-pptx-shape-hyperlink="#slide-1"><rect width="10" height="10"/></g>
          <g display="none"><image href="../images/hidden.png"/><use data-icon="hidden"/>
            <g data-pptx-replace-with="table" id="hidden-table"/></g>
        """)
        self._write("animations.json", {"version": 1, "defaults": {"transition": {"effect": "fade"}},
                                        "slides": {"01_detail": {"groups": {"sales": {"effect": "entrance_wipe"}}}}})
        self._run()
        text = self.target.read_text(encoding="utf-8")
        for value in ("tabler-outline/clock", "images/scene.jpg", "sources/scene.jpg", "Archive",
                      "Credit Ada", "CC BY", "https://example.org/source", "chart sales Sales trend", "table costs",
                      "E=mc^2", "t_i", "https://example.org/page", "#slide-1", "fade", "entrance_wipe"):
            self.assertIn(value, text)
        self.assertIn("Unresolved asset: sources/scene.jpg", text)
        self.assertIn("| Filename | Content | Crop Policy | Acquire Via | Status |", text)
        from project_management.compile_lock import _images

        pool = text.split("## VIII. Image Resource List")[1].split("## IX.")[0]
        self.assertEqual(_images(pool, ["provided"]), {"image_01": "images/scene.jpg | source=user | crop=adaptive"})
        self.assertNotIn("Misleading credit", text)
        self.assertNotIn("hidden", text)
        self.assertIn("| AI Image Acquisition Path | Unknown |", text)
        self.assertIn("**Images (binding)**: Unknown", text)

    def test_unconfirmed_records_are_ignored_and_output_can_be_redirected(self) -> None:
        self._page("01_cover", "<text>Report</text>")
        directory = self.project.parent / "archive"
        for stage, status in (("stage1", "confirmed"), ("final", "draft"), ("final", ""), ("", "confirmed")):
            with self.subTest(stage=stage, status=status):
                self._write("confirm_ui/result.json", {"stage": stage, "status": status,
                            "image_ai_path": "api", "content_divergence": "never consume this draft"})
                receipt = self._run("--output-dir", directory)
                path = directory / self.target.name
                self.assertEqual(receipt["path"], str(path))
                text = path.read_text(encoding="utf-8")
                self.assertIn("| AI Image Acquisition Path | Unknown |", text)
                self.assertNotIn("never consume", text)
                self.assertFalse(self.target.parent.exists())

    def test_failed_read_and_unsafe_output_leave_existing_files_alone(self) -> None:
        self.assertIn("svg_output", self._run(status=1)["error"])
        self.assertFalse(self.target.parent.exists())
        self._write("analysis/design_spec.as-built.md", "Previous report")
        self._write("svg_output/01.svg", "<svg>")
        self.assertIn("01.svg", self._run(status=1)["error"])
        self.assertEqual(self.target.read_text(encoding="utf-8"), "Previous report")
        self._page("01", "<text>Valid</text>")
        self.assertIn("svg_output", self._run("--output-dir", self.svg, status=1)["error"])
        self.assertEqual(list(self.svg.iterdir()), [self.svg / "01.svg"])
        self._write("confirm_ui/result.json", {
            "stage": "final", "status": "confirmed", "unrestricted_fields": None,
        })
        self.assertIn("unrestricted_fields", self._run(status=1)["error"])
        self.assertEqual(self.target.read_text(encoding="utf-8"), "Previous report")
