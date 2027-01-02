#!/usr/bin/env python3
"""
PPT Master - Quick and Guided Mode Verification Tests

Check the project CLI against real draft publication and isolated step failures.

Usage:
    python3 -m unittest tests.test_project_manager_quick_verify

Examples:
    python3 -m unittest tests.test_project_manager_quick_verify.QuickVerifyTests

Dependencies:
    The bundled Quick Mode tools. Tests do not require LibreOffice.
"""

from __future__ import annotations

import io
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

_SCRIPTS = Path(__file__).resolve().parents[1]
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import project_manager  # noqa: E402
from pptx_delivery import renderers  # noqa: E402
from project_management.compile_lock import compile_lock  # noqa: E402
from project_management.image_policy import quick_image_task_errors  # noqa: E402
from project_management.quick_verify import _compact_typography  # noqa: E402

_DESIGN = """<!-- ppt-master-schema: design-spec/v1 -->
# Sales - Design Spec

## I. Project Information
| Item | Value |
| --- | --- |
| Project Name | Sales |
| Primary Language | en-US |
| Outline Mode | unrestricted |
| Required Coverage | Compare regional sales. |
| Page Count | 1 |
| Reading Mode | unrestricted |
| Reference Document | docs/brand.md |
| Image Usage | unrestricted |
| AI Image Acquisition Path | auto |
| Generation Mode | continuous |
| Spec Refinement | disabled |
| Speaker Notes | enabled |
| Custom Animations | enabled |
| Narration Audio | disabled |

## II. Canvas Specification
| Property | Value |
| --- | --- |
| Format | PPT 16:9 |
| Dimensions | 1280 × 720 |
| viewBox | `0 0 1280 720` |
"""
_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
    'data-pptx-page-role="cover" font-family="Arial, sans-serif">'
    '<g id="title" data-pptx-bounds="80 60 600 100">'
    '<text x="80" y="120" font-size="40" fill="#182F42">Sales by region</text></g>'
    '<!-- <g data-pptx-component="unused"/> --></svg>'
)
_EXPANDERS = [
    "svg_components", "shape_boolean_svg", "preset_shape_svg",
    "mermaid_to_svg", "diagram_fragment_svg", "data_visual_svg",
]
_STEPS = {
    "expand": "preset_shape_svg", "checker": "svg_quality_checker", "notes": "total_md_split",
    "animations": "animation_config", "draft": "svg_to_pptx", "preview": "pptx_preview",
    "delivery": "pptx_delivery_check",
}


class QuickVerifyTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve() / "team's review_ppt169_20261221"
        self.slide = self.project / "svg_output/01_sales.svg"
        self.slide.parent.mkdir(parents=True)
        self.slide.write_text(_SVG, encoding="utf-8")
        self.preview = self.project / "validation/preview"
        self.preview.mkdir(parents=True)
        self.draft = self.preview / "draft.pptx"
        self.receipt = self.preview / "delivery_receipt.json"
        self.notes = self.project / "notes/total.md"
        self.notes.parent.mkdir()
        self.notes.write_text("# Slide 1\nRegional results.\n", encoding="utf-8")
        (self.project / "animations.json").write_text(
            '{"defaults":{"transition":{"effect":"fade"}}}', encoding="utf-8",
        )

    def _cli(self, *flags: str, expected: int = 0) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = project_manager.main(["quick-verify", str(self.project), *flags])
        self.assertEqual(code, expected, out.getvalue() + err.getvalue())
        self.assertEqual(err.getvalue(), "")
        self.assertLessEqual(len(out.getvalue().splitlines()), 20)
        return out.getvalue()

    def _json(self, *flags: str, expected: int = 0) -> dict:
        output = self._cli(*flags, "--json", expected=expected)
        self.assertEqual(len(output.splitlines()), 1)
        self.assertLess(len(output.encode("utf-8")), 2400)
        result = json.loads(output)
        self.assertEqual(result["status"], "failed" if expected else "passed")
        return result

    def _publish(self, summary: dict, *flags: str) -> Path:
        self.assertIsNone(summary["failed_step"])
        self.assertEqual(Path(summary["draft_pptx"]), self.draft)
        self.assertFalse((self.project / "exports").exists())
        command = shlex.split(summary["publish_command"])
        self.assertEqual(command[1:], [
            (_SCRIPTS / "svg_to_pptx.py").as_posix(), self.project.as_posix(), "--publish-draft", *flags,
        ])
        verified = self.draft.read_bytes()
        result = subprocess.run([sys.executable, *command[1:]], capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        published, = (self.project / "exports").glob("*.pptx")
        self.assertEqual(published.read_bytes(), verified)
        self.assertFalse(self.draft.exists())
        self.assertTrue(self.receipt.is_file())
        return published

    def test_font_modes_and_offline_flag_reach_draft_and_matching_publication(self) -> None:
        self.failure = None
        for mode in ("subset", "editable", "full", "none"):
            with self.subTest(mode=mode), patch("subprocess.run", side_effect=self._simulate) as child:
                summary = self._json("--skip-preview", "--font-embed", mode, "--no-font-download")
                draft, = [call.args[0] for call in child.call_args_list if "--draft" in call.args[0]]
                self.assertEqual(draft[draft.index("--font-embed") + 1], mode)
                self.assertIn("--no-font-download", draft)
                publish = shlex.split(summary["publish_command"])
                flags = [] if mode == "subset" else ["--font-embed", mode]
                self.assertEqual(publish[2:], [self.project.as_posix(), "--publish-draft", *flags])

    def test_real_nondefault_font_mode_survives_receipt_and_publication(self) -> None:
        flags = ("--font-embed", "editable")
        result = self._json("--skip-preview", "--no-font-download", *flags)
        self.assertEqual(result["delivery"]["fonts"], {"mode": "editable", "families": 0, "parts": 0, "kb": 0})
        self._publish(result, *flags)

    def test_native_effects_by_page_survive_skip_expand_and_no_preview(self) -> None:
        from PIL import Image

        from svg_slide import Slide

        images = self.project / "images"
        images.mkdir()
        Image.new("RGB", (320, 240), "#284654").save(images / "view.png")
        cover = Slide(project_path=self.project, role="cover")
        group = cover.group("show")
        group.text(140, 30, 1000, "Regional sales", warp="textArchUp", box_h=120, size=34)
        group.photo(80, 200, 480, 360, "view.png", effects={"camera": "perspectiveLeft", "reflection": .25})
        group.photo(720, 200, 480, 360, "view.png", effects={"camera": "perspectiveRight", "bevel": 2})
        cover.save(self.slide, force=True)
        detail = Slide(project_path=self.project)
        detail.group("detail").photo(80, 80, 720, 540, "view.png", effects={
            "reflection": {"start_alpha": .35}, "soft_edge": 2, "inner_shadow": 5, "bevel": 0,
        })
        detail.save(self.slide.with_name("02_detail.svg"))
        result = self._json("--skip-expand", "--skip-preview", "--no-notes", "--no-animations")
        effects = result["unpreviewed_effects"]
        self.assertEqual(effects["pages"], {
            "camera": [1], "reflection": [1, 2], "bevel": [1], "soft_edge": [2], "warp": [1],
        })
        self.assertIn("LibreOffice", effects["note"])
        self.assertIn("PowerPoint", effects["note"])
        with zipfile.ZipFile(self.draft) as archive:
            first = archive.read("ppt/slides/slide1.xml")
            for tag in (b"<a:camera", b"<a:reflection", b"<a:bevelT", b"<a:prstTxWarp"):
                self.assertIn(tag, first)
            self.assertIn(b"<a:softEdge", archive.read("ppt/slides/slide2.xml"))

    def test_real_check_notes_motion_and_publish_without_libreoffice(self) -> None:
        for name in ("draft.pdf", "draft.odp", "contact_sheet.png"):
            (self.preview / name).write_bytes(b"stale")
        with patch.object(renderers, "probe_preview_capabilities", return_value=renderers.PreviewCapabilities("linux")):
            result = self._json("--animation-effect", "none", "-t", "fade", "--image-sizing", "display")
        self.assertEqual(result["mode"], "quick")
        self.assertEqual(result["svg_final"], "skipped")
        self.assertEqual(result["expanded"], [])
        self.assertEqual(result["slide_count"], 1)
        self.assertEqual(result["checker"]["passed"], 1)
        self.assertEqual(result["checker"]["errors"], 0)
        self.assertEqual(result["checker"]["carriers"]["text_elements"], 1)
        self.assertEqual(result["checker"]["p50_pt"], 30.0)
        self.assertEqual(result["checker"]["typography"], {
            "p10_pt": 30.0, "p50_pt": 30.0, "p90_pt": 30.0,
            "pct_below_11pt": 0.0, "pct_below_12pt": 0.0,
            "by_category": {"body": {"pct_chars": 100.0, "p50_pt": 30.0}},
        })
        self.assertEqual(result["notes"], {"status": "split", "pages": 1})
        self.assertEqual(result["animations"], "passed")
        self.assertEqual(result["preview_status"], "skipped_no_renderer")
        self.assertIn("Install LibreOffice", result["preview_reason"])
        self.assertIsNone(result["contact_sheet"])
        receipt = json.loads(self.receipt.read_text(encoding="utf-8"))
        self.assertFalse(receipt["pdf_checked"])
        self.assertFalse(receipt["odp_checked"])
        self.assertEqual(result["delivery"]["blockers"], 0)
        report = json.loads((self.preview / "draft.report.json").read_bytes())
        self.assertEqual(result["postflight"]["status"], report["status"])
        self.assertEqual(result["postflight"]["warnings"], report["warning_summaries"])
        with zipfile.ZipFile(self._publish(result)) as archive:
            self.assertIn(b"Regional results.", archive.read("ppt/notesSlides/notesSlide1.xml"))

    def test_receipt_counts_page_notes_embedded_without_total(self) -> None:
        self.notes.unlink()
        self.slide.with_name("02_costs.svg").write_text(_SVG, encoding="utf-8")
        page_note = self.notes.with_name("01_sales.md")
        for text, expected in (
            (None, {"status": "absent", "pages": 0}),
            ("#", {"status": "absent", "pages": 0}),
            ("Earlier split.", {"status": "embedded", "pages": 1}),
        ):
            with self.subTest(expected=expected):
                if text:
                    page_note.write_text(text, encoding="utf-8")
                receipt = self._json("--skip-preview", "--no-animations")
                self.assertEqual(receipt["slide_count"], 2)
                self.assertEqual(receipt["notes"], expected)
                with zipfile.ZipFile(self.draft) as archive:
                    embedded = [name for name in archive.namelist() if name.startswith("ppt/notesSlides/notesSlide")]
                self.assertEqual(len(embedded), expected["pages"])

        # Reconcile split page count when one slide's note strips to empty Markdown.
        page_note.unlink()
        self.notes.write_text("# 01_sales\nRegional results.\n\n---\n\n# 02_costs\n#\n", encoding="utf-8")
        receipt = self._json("--skip-preview", "--no-animations")
        self.assertEqual(receipt["notes"], {"status": "split", "pages": 1})
        with zipfile.ZipFile(self.draft) as archive:
            embedded = [name for name in archive.namelist() if name.startswith("ppt/notesSlides/notesSlide")]
        self.assertEqual(len(embedded), 1)

    def _compile(self, design: str = _DESIGN) -> None:
        (self.project / "design_spec.md").write_text(design, encoding="utf-8")
        compile_lock(self.project)

    def test_real_locked_project_verifies_and_publishes_in_each_mode(self) -> None:
        self._compile()
        for mode in ("auto", "guided", "quick"):
            with self.subTest(mode=mode):
                result = self._json("--mode", mode, "--skip-preview")
                guided = mode != "quick"
                self.assertEqual(result["mode"], "guided" if guided else "quick")
                self.assertEqual(result["svg_final"], "generated" if guided else "skipped")
                if guided:
                    self.assertTrue((self.project / "svg_final" / self.slide.name).is_file())
                self.assertEqual(result["notes"]["status"], "split")
                self.assertEqual(result["animations"], "passed")
                self.assertEqual(result["delivery"]["blockers"], 0)
                self._publish(result)
                (self.project / "exports").rename(self.project / f"published-{mode}")

    def test_auto_uses_guided_roster_guard_before_drafting(self) -> None:
        self._compile(_DESIGN.replace("Page Count | 1", "Page Count | 2"))
        result = self._json("--skip-preview", expected=1)
        self.assertEqual(result["mode"], "guided")
        self.assertEqual(result["failed_step"], "checker")
        self.assertIn("Page Count", result["error"])
        self.assertFalse(self.draft.exists())

    def test_versioned_missing_and_stale_lock_stop_auto_but_not_explicit_quick(self) -> None:
        design = self.project / "design_spec.md"
        design.write_text(_DESIGN.replace("Page Count | 1", "Page Count | 8"), encoding="utf-8")
        result = self._json("--skip-preview", expected=1)
        self.assertEqual(result["mode"], "guided")
        self.assertIn("compile-lock", result["error"])
        self.assertFalse(self.draft.exists())
        self.assertEqual(self._json("--mode", "quick", "--skip-preview")["mode"], "quick")
        self._compile()
        design.write_text(_DESIGN + "\n## III. Visual Theme\n### Color Scheme\n- Accent: #AB1133\n", encoding="utf-8")
        result = self._json("--skip-preview", expected=1)
        self.assertEqual(result["failed_step"], "checker")
        self.assertIn("compile-lock", result["error"])

    def test_notes_and_animation_switches_are_effective_before_drafting(self) -> None:
        self._compile(_DESIGN.replace("enabled |", "enabled — default |"))
        self.notes.rename(self.project / "saved.md")
        result = self._json("--skip-preview", expected=1)
        self.assertEqual(result["failed_step"], "notes")
        self.assertIn("notes/total.md", result["error"])
        self.notes.write_text("# Slide 1\n   \n---\n", encoding="utf-8")
        result = self._json("--skip-preview", expected=1)
        self.assertEqual(result["failed_step"], "notes")
        self.assertIn("01_sales", result["error"])
        (self.project / "animations.json").rename(self.project / "saved.json")
        result = self._json("--skip-preview", "--no-notes", expected=1)
        self.assertEqual(result["failed_step"], "animations")
        self.assertIn("animations.json", result["error"])
        self.assertFalse(self.draft.exists())

    def test_quick_image_tasks_block_only_the_final_gate(self) -> None:
        images = self.project / "images"
        images.mkdir()
        for manifest, status in (("image_queries.json", "Needs-Selection"), ("image_prompts.json", "Needs-Manual")):
            (images / manifest).write_text(json.dumps({"items": [{"filename": "team.png", "status": status}]}),
                                           encoding="utf-8")
        (images / "team.png").touch()
        for stage in ("early", "final"):
            result = subprocess.run([
                sys.executable, _SCRIPTS / "svg_quality_checker.py", self.project, "--quick-generate",
                "--stage", stage, "--receipt", "json",
            ], capture_output=True, encoding="utf-8")
            self.assertEqual(result.returncode, int(stage == "final"), result.stdout + result.stderr)
            self.assertEqual(json.loads(result.stdout)["blocking_count"], 2 if stage == "final" else 0)
        blocked = self._json("--skip-preview", expected=1)
        self.assertEqual(blocked["checker"]["unfinished_image_tasks"], 2)
        for name in ("Needs-Manual", "Needs-Selection"):
            self.assertIn(name, blocked["error"])
        self.assertFalse(self.draft.exists())
        for status in ("Pending", "Failed"):
            tasks = [{"filename": "team.png", "status": status}]
            (images / "image_queries.json").write_text(json.dumps({"items": tasks}), encoding="utf-8")
            self.assertIn(status, " ".join(quick_image_task_errors(self.project)))
        ignored = [{"status": status} for status in ("skipped", "cancelled", "replanned", "Generated", "Sourced")]
        ignored.extend({"status": "Needs-Manual", **flag} for flag in (
            {"active": False}, {"required": False}, {"optional": True},
            {"skipped": True}, {"cancelled": True}, {"replanned": True},
        ))
        for path in images.glob("*.json"):
            path.write_text(json.dumps({"items": ignored}), encoding="utf-8")
        self._json("--skip-preview")

    def test_disabled_proactive_motion_keeps_existing_config_or_default_transition(self) -> None:
        self._compile(_DESIGN.replace("enabled |", "disabled — by request |"))
        sidecar = self.project / "animations.json"
        sidecar.write_text('{"defaults":{"transition":{"effect":"push"}}}', encoding="utf-8")
        self.assertEqual(self._json("--skip-preview")["animations"], "passed")
        with zipfile.ZipFile(self.draft) as archive:
            self.assertIn(b"<p:push", archive.read("ppt/slides/slide1.xml"))
        sidecar.unlink()
        self.assertEqual(self._json("--skip-preview")["animations"], "disabled")
        with zipfile.ZipFile(self.draft) as archive:
            page = archive.read("ppt/slides/slide1.xml")
            self.assertIn(b"<p:fade", page)
            self.assertNotIn(b"<p:timing", page)
        self._json("--no-animations", "--skip-preview")
        with zipfile.ZipFile(self.draft) as archive:
            self.assertNotIn(b"<p:transition", archive.read("ppt/slides/slide1.xml"))

    def test_explicit_none_allows_transitions_without_required_default_sidecar(self) -> None:
        (self.project / "animations.json").unlink()
        required = self._json("--skip-preview", "--with-animations", expected=1)
        self.assertEqual(required["failed_step"], "animations")
        for flag in ("--with-animations", "-a none", "--no-animations"):
            self.assertIn(flag, required["error"])
        self._compile(_DESIGN)
        for flags in (("--mode", "quick", "--with-animations"), ("--mode", "guided")):
            with self.subTest(flags=flags):
                result = self._json("--skip-preview", *flags, "-a", "none")
                self.assertEqual(result["animations"], "disabled")
                with zipfile.ZipFile(self.draft) as archive:
                    slide = archive.read("ppt/slides/slide1.xml")
                    self.assertIn(b"<p:fade", slide)
                    self.assertNotIn(b"<p:timing", slide)
        result = self._json("--skip-preview", "-a", "none", "--animation-config", "missing.json", expected=1)
        self.assertIn("missing.json", result["error"])

    def test_help_distinguishes_custom_transition_only_and_static_modes(self) -> None:
        with redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as exit_code:
            project_manager.main(["quick-verify", "--help"])
        self.assertEqual(exit_code.exception.code, 0)
        help_text = " ".join(out.getvalue().split())
        self.assertIn("--with-animations Require animations.json", help_text)
        self.assertIn("-a none for transitions only", help_text)
        self.assertIn("--no-animations Export fully static slides", help_text)

    def test_static_guided_keeps_timing_but_ignores_deleted_group(self) -> None:
        sidecar = self.project / "animations.json"
        config = {"slides": {"01_sales": {
            "groups": {"deleted": {"effect": "entrance_fade"}}, "transition": {"auto_advance": 4},
        }}}
        sidecar.write_text(json.dumps(config), encoding="utf-8")
        self._compile()
        self.assertIn("deleted", self._json("--skip-preview", expected=1)["error"])
        self._json("--no-animations", "--skip-preview")
        self._compile(_DESIGN.replace("enabled |", "disabled — by request |"))
        self.assertIn("deleted", self._json("--skip-preview", expected=1)["error"])
        result = self._json("--no-animations", "--skip-preview")
        self.assertEqual(result["notes"]["status"], "disabled")
        self.assertEqual(result["animations"], "disabled")
        with zipfile.ZipFile(self.draft) as archive:
            self.assertNotIn("ppt/notesSlides/notesSlide1.xml", archive.namelist())
            self.assertIn(b'advTm="4000"', archive.read("ppt/slides/slide1.xml"))
        config["slides"]["01_sales"]["transition"]["auto_advance"] = -1
        for bad in (json.dumps(config), "{"):
            sidecar.write_text(bad, encoding="utf-8")
            result = self._json("--skip-preview", expected=1)
            self.assertEqual(result["failed_step"], "checker")
            self.assertIn("animations.json", result["error"])

    def test_playback_and_conversion_trace_reach_real_draft(self) -> None:
        self._json("--transition", "fade", "--transition-duration", "0.6", "--auto-advance", "3",
                   "--kiosk", "--conversion-trace", "--animation", "none", "--animation-duration", "0.5",
                   "--animation-trigger", "after-previous", "--animation-stagger", "0", "--skip-preview")
        with zipfile.ZipFile(self.draft) as archive:
            self.assertIn(b'advTm="3000"', archive.read("ppt/slides/slide1.xml"))
            self.assertIn(b"kiosk", archive.read("ppt/presProps.xml"))
        self.assertTrue((self.preview / "draft.trace.json").is_file())
        for flag, value in (("--transition-duration", "nan"), ("--animation-duration", "0"),
                            ("--animation-stagger", "-1"), ("--animation-trigger", "bad"),
                            ("--auto-advance", "-3"), ("-t", "bad"), ("-a", "unknown")):
            with self.subTest(flag=flag), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                project_manager.build_parser().parse_args(["quick-verify", str(self.project), flag, value])

    def test_quick_requires_numeric_unique_and_complete_roster(self) -> None:
        for name, reason in (("01_other.svg", "duplicate"), ("03_gap.svg", "Slide 02"), ("cover.svg", "prefix")):
            with self.subTest(name=name):
                other = self.slide.with_name(name)
                other.write_text(_SVG, encoding="utf-8")
                self.assertIn(reason, self._json("--skip-preview", expected=1)["error"])
                other.rename(self.project / name)

    def test_real_native_expansion_and_static_publication(self) -> None:
        chart = (
            '<g id="sales" data-pptx-visual-spec="1"><metadata type="application/json">'
            '{"type":"column_chart","frame":{"x":80,"y":200,"width":800,"height":400},'
            '"categories":["East","West"],"series":[{"name":"Sales","values":[10,20]}]}'
            '</metadata></g>'
        )
        self.slide.write_text(_SVG.replace("</svg>", chart + "</svg>"), encoding="utf-8")
        from visualization_layout.verify_charts import verify_charts

        report = verify_charts(self.slide, 1.0)
        self.assertFalse(report["ok"])
        self.assertIn("data_visual_svg.py expand", report["results"][0]["error"])
        with patch.object(renderers, "probe_preview_capabilities", side_effect=AssertionError("unexpected probe")):
            result = self._json("--skip-preview", "--native-charts-and-tables", "--no-notes", "--no-animations")
        self.assertEqual(result["expanded"], ["data_visual_svg"])
        self.assertEqual(result["checker"]["carriers"]["chart"], 1)
        self.assertEqual(result["notes"]["status"], "disabled")
        self.assertFalse(self.notes.with_name("01_sales.md").exists())
        self.assertEqual(result["animations"], "disabled")
        self.assertEqual(result["preview_status"], "skipped")
        published = self._publish(result)
        self.assertTrue(published.name.endswith("_native_charts_tables.pptx"))
        with zipfile.ZipFile(published) as archive:
            self.assertTrue(any(name.startswith("ppt/charts/chart") for name in archive.namelist()))
            self.assertNotIn("ppt/notesSlides/notesSlide1.xml", archive.namelist())
            self.assertNotIn(b"<p:transition", archive.read("ppt/slides/slide1.xml"))

    def test_real_inline_diagram_and_handwritten_icons_reach_drawingml(self) -> None:
        icon = Path("icons/tabler-outline/compass.svg")
        (self.project / icon).parent.mkdir(parents=True)
        (self.project / icon).write_bytes((_SCRIPTS.parent / "templates" / icon).read_bytes())
        body = (
            '<g id="direction" data-pptx-bounds="850 60 60 60">'
            '<use data-icon="tabler-outline/compass" x="850" y="60" width="60" height="60" '
            'fill="#182F42" stroke-width="2"/></g>'
            '<g id="flow" data-pptx-diagram="1" data-pptx-bounds="80 200 1000 360">'
            '<metadata type="application/json">{"kind":"sequence","item_style":"card",'
            '"theme":{"font_family":"Arial, sans-serif","title_size":24,"body_size":18,'
            '"surface":"#F1F5F8","text":"#103145","accent":"#097E74",'
            '"secondary_text":"#475568","border":"#557180"},'
            '"nodes":[{"id":"east","title":"East","icon":"tabler-outline/compass"},'
            '{"id":"west","title":"West"}]}</metadata></g>'
        )
        self.slide.write_text(_SVG.replace("</svg>", body + "</svg>"), encoding="utf-8")
        result = self._json("--skip-preview", "--no-notes", "--no-animations")
        self.assertEqual(result["expanded"], ["diagram_fragment_svg"])
        self.assertEqual(result["checker"]["carriers"]["icons"], 2)
        self.assertEqual(result["checker"]["framing"]["content_pages"], 0)
        self.assertNotIn('data-pptx-diagram="1"', self.slide.read_text(encoding="utf-8"))
        with zipfile.ZipFile(self.draft) as archive:
            page = archive.read("ppt/slides/slide1.xml")
            self.assertIn(b">East<", page)
            self.assertIn(b">West<", page)
            self.assertIn(b"<a:custGeom", page)
            self.assertNotIn(b"<p:pic>", page)

    def test_real_checker_reports_blocker_and_never_exports(self) -> None:
        source = _SVG.replace('x="80"', 'x="1800"').replace('id="title"', 'id="title" fill="#182F42"')
        self.slide.write_text(source, encoding="utf-8")
        result = self._json(expected=1)
        self.assertEqual(result["failed_step"], "checker")
        self.assertGreater(result["checker"]["errors"], 0)
        self.assertIn(self.slide.name, result["error"])
        report = json.loads((self.project / "validation/svg_quality_report.json").read_text(encoding="utf-8"))
        first = next(row for row in report["diagnostics"] if row["severity"] == "error")
        self.assertEqual(result["checker"]["fix_hint"], first["fix_hint"])
        command = shlex.split(result["checker"]["mechanical_fix_cmd"])
        self.assertEqual(command[2:], [
            str(self.project), "--quick-generate", "--canonical-authoring", "--stage", "final",
            "--receipt", "json", "--fix-mechanical",
        ])
        self.assertEqual(self.slide.read_text(encoding="utf-8"), source)
        self.assertFalse(self.draft.exists())
        self.assertIsNone(result["publish_command"])

    def test_first_nonempty_hint_survives_long_blockers_and_oversize_command(self) -> None:
        report = {
            "summary": {"passed": 0, "total": 1, "errors": 1, "warnings": 0},
            "carrier_receipt": {"totals": {}},
        }
        (self.project / "validation/svg_quality_report.json").write_text(json.dumps(report), encoding="utf-8")
        receipt = {
            "status": "failed",
            "blocking": [
                {"file": self.slide.name, "rule": "text", "message": "错" * 400, "fix_hint": hint}
                for hint in (None, "", "  ", "Reflow the text.", "Other fix.")
            ],
            "mechanical_fix_cmd": "python3 checker.py " + "长" * 900 + " --fix-mechanical",
        }
        with patch("project_management.quick_verify._run", return_value=receipt) as run:
            result = self._json(expected=1)
        run.assert_called_once()
        self.assertTrue(result["truncated"])
        self.assertEqual(result["checker"]["fix_hint"], "Reflow the text.")
        self.assertNotIn("mechanical_fix_cmd", result["checker"])
        self.assertIn(self.slide.name, result["error"])

    def _simulate(self, argv, **kwargs):
        """Model only the subprocess boundary, including separate stdout and stderr."""
        self.assertEqual(argv[0], sys.executable)
        self.assertTrue(kwargs["capture_output"])
        script = Path(argv[1]).stem
        failed = script == self.failure
        data = {}
        if script == "svg_quality_checker":
            report = {
                "summary": {"passed": 1, "total": 1, "errors": 0, "warnings": 2},
                "typography": {"p50_pt": 18}, "carrier_receipt": {"totals": {"icons": 3}},
            }
            (self.preview.parent / "svg_quality_report.json").write_text(json.dumps(report), encoding="utf-8")
            data = {"status": "passed"}
        elif script == "svg_to_pptx":
            self.draft.touch()
            report = {
                "status": "passed-with-warnings", "checks": {"quality_gate": "passed"}, "package": {"slides": 1},
                "warning_summaries": ["quality_introduced_warnings=2", "generic_only_font_stacks=1"],
            }
            (self.preview / "draft.report.json").write_text(json.dumps(report), encoding="utf-8")
        elif script == "pptx_preview":
            data = {"status": "passed", "backend": argv[argv.index("--backend") + 1],
                    "page_scope": "visible", "rasterizer": "pdftoppm"}
            for key, name in (("contact_sheet", "contact_sheet.png"), ("odp", "draft.odp"), ("pdf", "draft.pdf")):
                if key == "odp" and "--odp" not in argv:
                    continue
                (self.preview / name).touch()
                data[key] = str(self.preview / name)
        elif script == "pptx_delivery_check":
            if "--odp" in argv:
                self.assertTrue(Path(argv[argv.index("--odp") + 1]).is_file())
            data = {
                "status": "failed" if failed else "passed-with-advisories",
                "blocking_count": int(failed), "warning_count": 1,
                "pdf_checked": "--pdf" in argv, "odp_checked": "--odp" in argv,
                "issues": [{"severity": "error", "code": "slide_error", "message": "broken slide"}] if failed else [],
            }
            self.receipt.write_text(json.dumps(data), encoding="utf-8")
        stderr = "progress\n" * 500 + "Error: deliberate failure" if failed else ""
        return subprocess.CompletedProcess(argv, int(failed), json.dumps(data), stderr)

    def test_conflicting_text_modes_fail_before_verification(self) -> None:
        err = io.StringIO()
        with redirect_stderr(err), patch("subprocess.run") as child, self.assertRaises(SystemExit) as error:
            project_manager.main(["quick-verify", str(self.project), "--reflow-text", "--no-merge"])
        self.assertEqual(error.exception.code, 2)
        self.assertIn("--no-merge", err.getvalue())
        self.assertIn("--reflow-text", err.getvalue())
        child.assert_not_called()

    def test_order_forwarding_and_preview_delivery(self) -> None:
        self.failure = None
        self.slide.write_text(
            '<svg><g data-pptx-visual-spec="1" data-pptx-boolean="x" data-pptx-component="x"/>'
            '<g data-pptx-diagram="1"/>'
            '<image data-pptx-camera="perspectiveLeft"/>'
            '<g data-pptx-mermaid="1" data-pptx-preset="x" data-pptx-component="y"/></svg>', encoding="utf-8",
        )
        with patch.object(renderers, "find_soffice", return_value="soffice"), \
                patch("subprocess.run", side_effect=self._simulate) as child:
            result = self._json("-a", "auto", "--transition", "push", "--reflow-text",
                                "--image-sizing", "display", "--native-charts-and-tables")
        calls = [call.args[0] for call in child.call_args_list]
        self.assertEqual([Path(c[1]).stem for c in calls], _EXPANDERS + list(_STEPS.values())[1:])
        self.assertEqual(result["expanded"], _EXPANDERS)
        project = str(self.project)
        for call in calls[:len(_EXPANDERS)]:
            self.assertEqual(call[2:], ["expand", project])
        checker, notes, motion, draft, preview, delivery = (call[2:] for call in calls[len(_EXPANDERS):])
        self.assertEqual(checker, [project, "--quick-generate", "--canonical-authoring",
                                   "--stage", "final", "--receipt", "json"])
        self.assertEqual(notes, [project])
        self.assertEqual(motion, ["validate", project])
        self.assertEqual(draft, [project, "--quick-generate", "--draft", "--native-charts-and-tables",
                                 "--reflow-text", "-a", "auto", "-t", "push", "--image-sizing", "display"])
        self.assertEqual(preview, [str(self.draft), "--backend", "libreoffice", "--odp", "--json"])
        self.assertEqual(delivery, [str(self.draft), "--receipt-out", str(self.receipt), "--json",
                                    "--source-report", str(self.preview / "draft.report.json"),
                                    "--pdf-page-scope", "visible",
                                    "--pdf", str(self.preview / "draft.pdf"),
                                    "--odp", str(self.preview / "draft.odp")])
        self.assertEqual(result["checker"]["warnings"], 2)
        self.assertEqual(result["postflight"]["status"], "passed-with-warnings")
        self.assertEqual(result["postflight"]["warning_categories"],
                         ["quality_introduced_warnings", "generic_only_font_stacks"])
        self.assertEqual(result["contact_sheet"], str(self.preview / "contact_sheet.png"))
        self.assertEqual(result["unpreviewed_effects"]["pages"], {"camera": [1]})
        self.assertEqual(result["delivery"], {
            "status": "passed-with-advisories", "blockers": 0, "warnings": 1, "pdf_checked": True, "odp_checked": True,
        })
        self.assertEqual(result["odp_status"], "checked")

    def test_compact_warning_preserves_advisory_page_count_when_files_are_trimmed(self) -> None:
        from project_management.quick_verify import _compact_warnings

        entry = {
            "rule": "backdrop_contrast", "advisory": True, "count": 12, "page_count": 6,
            "files": [f"{i:02}.svg" for i in range(1, 7)], "sample": "Advisory on 6 pages, e.g. 01.svg",
        }
        compact, = _compact_warnings({"warning_summary": [entry]}, {})
        self.assertEqual(compact, {**entry, "files": entry["files"][:4]})

    def test_round_trip_is_temporary_and_only_requested_for_motion(self) -> None:
        (self.project / "animations.json").unlink()
        for flags, motion in (
            (("--no-animations",), False), ((), True), (("-a", "none"), True),
            (("-a", "none", "-t", "none"), False), (("-t", "none", "-a", "auto"), True),
        ):
            self.failure = None
            with self.subTest(flags=flags), patch.object(renderers, "find_soffice", return_value="soffice"), \
                    patch("subprocess.run", side_effect=self._simulate) as child:
                self._json(*flags)
                calls = {Path(c.args[0][1]).stem: c.args[0] for c in child.call_args_list}
                for stage in ("pptx_preview", "pptx_delivery_check"):
                    self.assertEqual("--odp" in calls[stage], motion)
                self.assertIn("--pdf", calls["pptx_delivery_check"])
                self.assertFalse(self.draft.with_suffix(".odp").exists())
                self.assertTrue(self.draft.with_suffix(".pdf").is_file())
        self.failure = "pptx_delivery_check"
        with patch.object(renderers, "find_soffice", return_value="soffice"), \
                patch("subprocess.run", side_effect=self._simulate):
            self.assertEqual(self._json(expected=1)["failed_step"], "delivery")
        self.assertFalse(self.draft.with_suffix(".odp").exists())
        self.assertTrue(self.draft.is_file())

    def test_chartex_references_pass_through_without_changing_delivery_inputs(self) -> None:
        self.failure = None
        reference = self.preview / "chartex_svg/slide-01.png"
        note = "LibreOffice Impress cannot render Office 2016+ ChartEx (cx:chart). See chartex_svg/slide-NN.png."
        fields = {"chartex_slides": [1], "chartex_svg_previews": [str(reference)], "chartex_preview_note": note}

        def simulate(argv, **kwargs):
            result = self._simulate(argv, **kwargs)
            if Path(argv[1]).stem == "pptx_preview":
                result.stdout = json.dumps({**json.loads(result.stdout), **fields})
            if Path(argv[1]).stem == "pptx_delivery_check":
                self.assertEqual(argv[-4:], ["--pdf", str(self.preview / "draft.pdf"),
                                             "--odp", str(self.preview / "draft.odp")])
            return result

        with patch.object(renderers, "find_soffice", return_value="soffice"), \
                patch("subprocess.run", side_effect=simulate):
            result = self._json()
            self.assertEqual({key: result[key] for key in fields}, fields)
            self.assertIn(f"Slides [1]: {note}", self._cli())

    def test_windows_preview_still_checks_native_motion_without_impress_or_stale_odp(self) -> None:
        self.failure = None
        self.slide.write_text('<svg><image data-pptx-camera="perspectiveLeft"/></svg>', encoding="utf-8")
        stale = self.draft.with_suffix(".odp")
        stale.write_bytes(b"previous")
        windows = renderers.PreviewCapabilities("win32", powerpoint=True, powershell="powershell.exe", pdftoppm="pop")

        def simulate(argv, **kwargs):
            result = self._simulate(argv, **kwargs)
            script = Path(argv[1]).stem
            if script == "pptx_preview":
                result.stdout = json.dumps({**json.loads(result.stdout), "chartex_slides": [1]})
            elif script == "pptx_delivery_check":
                result.stdout = json.dumps({**json.loads(result.stdout), "pdf_checked": False})
            return result

        for flags in ((), ("--preview-backend", "powerpoint")):
            with (
                self.subTest(flags=flags),
                patch.object(renderers, "probe_preview_capabilities", return_value=windows),
                patch("subprocess.run", side_effect=simulate) as child,
            ):
                result = self._json(*flags)
                calls = {Path(c.args[0][1]).stem: c.args[0] for c in child.call_args_list}
                self.assertIn("animation_config", calls)
                self.assertEqual(result["animations"], "passed")
                self.assertEqual(calls["pptx_preview"][3:], ["--backend", "powerpoint", "--json"])
                self.assertNotIn("--odp", calls["pptx_delivery_check"])
                self.assertIn("--pdf", calls["pptx_delivery_check"])
                self.assertEqual(result["preview_backend"], "powerpoint")
                self.assertEqual(result["preview_status"], "passed")
                self.assertEqual(result["odp_status"], "skipped_backend_unsupported")
                self.assertFalse(result["delivery"]["odp_checked"])
                self.assertFalse(result["delivery"]["pdf_checked"])
                self.assertEqual(result["chartex_slides"], [1])
                self.assertNotIn("unpreviewed_effects", result)
                self.assertNotIn("chartex_preview_note", result)
                self.assertEqual(stale.read_bytes(), b"previous")

    def test_required_or_explicit_missing_renderer_blocks_before_delivery(self) -> None:
        self.failure = None
        linux = renderers.PreviewCapabilities("linux")
        for flags in (("--require-preview",), ("--preview-backend", "powerpoint"),
                      ("--preview-backend", "libreoffice")):
            with self.subTest(flags=flags), patch.object(renderers, "probe_preview_capabilities", return_value=linux), \
                    patch("subprocess.run", side_effect=self._simulate) as child:
                result = self._json(*flags, expected=1)
                self.assertEqual((result["failed_step"], result["preview_status"]), ("preview", "failed"))
                self.assertIsNone(result["publish_command"])
                self.assertEqual(Path(child.call_args.args[0][1]).stem, "svg_to_pptx")

    def test_long_chartex_receipt_preserves_review_note_and_publish_command(self) -> None:
        from project_management.quick_verify import _json_receipt

        pages = list(range(1, 801))
        receipt = _json_receipt({
            "chartex_slides": pages,
            "chartex_svg_previews": [str(self.preview / f"chartex_svg/slide-{i:02d}.png") for i in pages],
            "chartex_preview_note": "Check chartex_svg/slide-NN.png.", "publish_command": "publish",
        })
        self.assertLess(len(receipt.encode("utf-8")) + 1, 2400)
        compact = json.loads(receipt)
        self.assertTrue(compact["truncated"])
        self.assertEqual(compact["chartex_slides"], pages[:4] + pages[-4:])
        self.assertIn("chartex_svg", compact["chartex_preview_note"])
        self.assertEqual(compact["publish_command"], "publish")

    def test_each_hard_failure_stops_the_sequence_and_bounds_errors(self) -> None:
        self.slide.write_text('<svg><g data-pptx-preset="x"/></svg>', encoding="utf-8")
        for index, (step, script) in enumerate(_STEPS.items(), 1):
            self.failure = script
            with self.subTest(step=step), patch.object(renderers, "find_soffice", return_value="soffice"), \
                    patch("subprocess.run", side_effect=self._simulate) as child:
                result = self._json(expected=1)
                self.assertEqual(result["failed_step"], step)
                self.assertIsNone(result["publish_command"])
                self.assertIn("broken slide" if step == "delivery" else "deliberate failure", result["error"])
                self.assertEqual(child.call_count, index)
                self.assertEqual(Path(child.call_args.args[0][1]).stem, script)

    def test_explicit_guided_overrides_follow_the_selected_sidecar_and_trace(self) -> None:
        self._compile(_DESIGN.replace("enabled", "disabled"))
        self.failure = None
        (self.project / "custom.json").write_text("{}", encoding="utf-8")
        with patch("subprocess.run", side_effect=self._simulate) as child:
            result = self._json("--skip-preview", "--with-notes", "--animation-config", "custom.json",
                                "--conversion-trace", "validation/custom.trace.json", "--auto-advance", "0")
        self.assertEqual(result["notes"]["status"], "split")
        self.assertEqual(result["animations"], "passed")
        calls = {Path(c.args[0][1]).stem: c.args[0] for c in child.call_args_list}
        self.assertIn("custom.json", calls["svg_quality_checker"])
        self.assertEqual(calls["animation_config"][-2:], ["-c", "custom.json"])
        export = calls["svg_to_pptx"]
        self.assertEqual(export[export.index("--auto-advance") + 1], "0.0")
        self.assertEqual(export[export.index("--animation-config") + 1], "custom.json")
        self.assertEqual(export[export.index("--conversion-trace") + 1], "validation/custom.trace.json")
        self.assertIn("--with-notes", export)

    def test_disabled_motion_forwards_only_the_object_animation_default(self) -> None:
        self.failure = None
        self._compile(_DESIGN.replace("enabled", "disabled"))
        (self.project / "animations.json").unlink()
        for args, expected in (((), ["-a", "none"]), (("-a", "auto"), ["-a", "auto"]),
                               (("--no-animations",), ["--no-animations"])):
            with self.subTest(args=args), patch("subprocess.run", side_effect=self._simulate) as child:
                self._json("--skip-preview", *args)
                export = next(
                    call.args[0] for call in child.call_args_list if Path(call.args[0][1]).stem == "svg_to_pptx"
                )
                self.assertEqual(export[3:], ["--draft", "--no-notes", *expected])

    def test_guided_flags_and_optional_finalize_failure(self) -> None:
        self.failure = "finalize_svg"
        with patch("subprocess.run", side_effect=self._simulate) as child:
            result = self._json("--mode", "guided", "--skip-preview", "--no-merge")
        calls = [call.args[0] for call in child.call_args_list]
        self.assertEqual([Path(c[1]).stem for c in calls], [
            "svg_quality_checker", "total_md_split", "animation_config", "finalize_svg",
            "svg_to_pptx", "pptx_delivery_check",
        ])
        project = str(self.project)
        self.assertEqual(calls[0][2:], [project, "--canonical-authoring", "--stage", "final", "--receipt", "json"])
        self.assertEqual(calls[3][2:], [project])
        self.assertEqual(calls[4][2:], [project, "--draft", "--no-merge"])
        self.assertEqual(result["mode"], "guided")
        self.assertEqual(result["svg_final"], "skipped")
        self.assertIn("--publish-draft", result["publish_command"])

    def test_skip_expand_and_absent_sidecars_in_text_mode(self) -> None:
        self.failure = None
        self.slide.write_text('<svg data-pptx-mermaid="1"/>', encoding="utf-8")
        self.notes.rename(self.notes.with_suffix(".txt"))
        (self.project / "animations.json").rename(self.project / "other.json")
        with patch("subprocess.run", side_effect=self._simulate) as child:
            out = self._cli("--skip-expand", "--skip-preview")
        self.assertEqual(child.call_count, 3)
        self.assertIn("expanded: []", out)
        self.assertIn("animations: absent", out)
        self.assertIn("[POSTFLIGHT] status=passed-with-warnings", out)
        self.assertIn("warning_categories=2", out)
        self.assertIn("generic_only_font_stacks=1", out)
        self.assertIn("--publish-draft", out)

    def test_one_read_per_page_and_no_expanders_for_comments_or_provenance(self) -> None:
        self.failure = None
        second = self.slide.with_name("02_extra.svg")
        second.write_text(
            '<svg><g data-pptx-component-source="badge" data-pptx-preset-expanded="rect"/>'
            '<g data-pptx-diagram-expanded="sequence"/>'
            '<!-- <image data-pptx-reflection=".2"/> --><image data-pptx-inner-shadow="1"/>'
            '<text>data-pptx-boolean="union" data-pptx-camera</text></svg>', encoding="utf-8",
        )
        read_bytes = Path.read_bytes
        with patch.object(Path, "read_bytes", autospec=True, side_effect=read_bytes) as read, \
                patch("subprocess.run", side_effect=self._simulate) as child:
            result = self._json("--skip-preview", "--no-notes", "--no-animations")
        reads = [call.args[0] for call in read.call_args_list if call.args[0].suffix == ".svg"]
        self.assertEqual(reads, [self.slide, second])
        self.assertEqual(result["expanded"], [])
        self.assertNotIn("unpreviewed_effects", result)
        self.assertEqual(child.call_count, 3)
        draft_args = child.call_args_list[1].args[0]
        self.assertEqual(draft_args[3:], ["--quick-generate", "--draft", "--no-notes", "--no-animations"])

    def test_container_warning_names_slide_and_group_without_blocking_export(self) -> None:
        self.slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
            'data-pptx-page-role="content" font-family="Arial, sans-serif">'
            '<g id="thesis-outcome-bar" data-pptx-bounds="526 600.4 690 49.15">'
            '<rect x="526" y="600.4" width="690" height="38" rx="5" fill="#E3EFF4"/>'
            '<text x="568" y="622.725" font-size="14.5" fill="#09435C">Costs'
            '<tspan x="568" dy="21.75">and demand</tspan></text></g></svg>',
            encoding="utf-8",
        )
        result = self._json("--skip-preview", "--no-notes", "--no-animations")
        self.assertTrue(self.draft.is_file())
        self.assertEqual(result["checker"]["errors"], 0)
        finding = result["checker"]["warning_summary"][0]
        self.assertEqual(finding["rule"], "text_container_overflow")
        self.assertEqual(finding["files"], [self.slide.name])
        self.assertEqual(finding["count"], 1)
        for value in (self.slide.name, "thesis-outcome-bar", "11.15px"):
            self.assertIn(value, finding["sample"])

    def test_panel_spacing_is_advisory_in_draft_and_delivery(self) -> None:
        self.slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
            'data-pptx-page-role="content" font-family="Arial, sans-serif">'
            '<g id="overview" data-pptx-bounds="72 80 600 200">'
            '<rect x="72" y="80" width="600" height="200" fill="#EEF2FE"/>'
            '<text x="100" y="125" font-size="24" fill="#182F42">Regional sales</text></g>'
            '<g id="conclusion" data-pptx-bounds="72 286 600 80">'
            '<rect x="72" y="286" width="600" height="80" fill="#182F42"/>'
            '<text x="100" y="330" font-size="24" fill="#FFFFFF">North leads</text></g></svg>',
            encoding="utf-8",
        )
        result = self._json("--skip-preview", "--no-notes", "--no-animations")
        self.assertTrue(self.draft.is_file())
        self.assertEqual(result["delivery"]["blockers"], 0)
        self.assertEqual(result["checker"]["errors"], 0)
        finding = result["checker"]["warning_summary"][0]
        self.assertEqual(finding["rule"], "crowded_sibling_panels")
        self.assertEqual(finding["files"], [self.slide.name])
        for value in ("6.0px", "overview", "conclusion"):
            self.assertIn(value, finding["sample"])

    def test_image_over_text_keeps_the_label_and_file_ahead_of_spacing(self) -> None:
        from project_management.quick_verify import _compact_warnings

        items = [
            {"rule": "crowded_sibling_panels", "count": 3},
            {"rule": "image_over_text", "count": 1, "files": ["02.svg"],
             "sample": "Foreground image 'shed' may cover '03' (16.6px). Move the label."},
            {"rule": "text_container_overflow", "count": 2},
        ]
        warnings = _compact_warnings({"warning_summary": items}, {})
        self.assertEqual([w["rule"] for w in warnings], [
            "text_container_overflow", "image_over_text", "crowded_sibling_panels",
        ])
        self.assertEqual(warnings[1]["files"], ["02.svg"])
        self.assertEqual(warnings[1]["sample"], "Foreground image 'shed' may cover '03' (16.6px)")

    def test_crop_distortion_stays_visible_before_file_size_suggestions(self) -> None:
        from project_management.quick_verify import _compact_warnings

        items = [{"rule": "image_downsize", "count": 24},
                 {"rule": "image_stretch", "count": 1, "files": ["03.svg"]}]
        finding = _compact_warnings({"warning_summary": items}, {})[0]
        self.assertEqual((finding["rule"], finding["files"]), ("image_stretch", ["03.svg"]))

    def test_spacing_and_alignment_survive_frequent_advisories(self) -> None:
        from project_management.quick_verify import _compact_warnings

        other = [{"rule": f"other_{i}", "count": 10} for i in range(5)]
        rules = [
            "misaligned_accent_bar", "crowded_text_blocks", "dangling_accent_bar",
            "top_heavy_box_content", "table_column_alignment",
        ]
        local = [{"rule": rule, "count": 1, "sample": "Gap 2.5px. Inspect."} for rule in rules]
        rows = _compact_warnings({"warning_summary": other + local}, {})
        self.assertEqual([row["rule"] for row in rows], rules)
        self.assertEqual(rows[1]["sample"], "Gap 2.5px")

    def test_font_receipt_combines_embedded_parts_warnings_and_glyph_counts(self) -> None:
        from project_management.quick_verify import _delivery

        receipt = {"font_embed": "subset", "embedded_fonts": {
            "families": ["Inter", "IBM Plex Mono"], "part_count": 3, "bytes": 343836,
        }}
        self.receipt.write_text(json.dumps(receipt), encoding="utf-8")
        result = {"status": "passed", "blocking_count": 0, "warning_count": 0, "issues": []}
        summary = {}
        with patch("project_management.quick_verify._run", return_value=result):
            _delivery(self.draft, [], summary)
            self.assertEqual(summary["delivery"]["fonts"], {"mode": "subset", "families": 2, "parts": 3, "kb": 336})
            receipt["font_warnings"] = ["font_embedding=No verified font for noto-serif-sc"]
            self.receipt.write_text(json.dumps(receipt), encoding="utf-8")
            result.update(status="passed-with-advisories", warning_count=2, issues=[
                {"code": "font_glyph_coverage", "family": "IBM Plex Mono", "slot": "bold",
                 "count": 2, "sample": "⌊⌋", "pages": [10, 11]},
                {"code": "font_glyph_coverage", "family": "Inter", "slot": "regular",
                 "count": 1, "sample": "✕", "pages": [3]},
            ])
            _delivery(self.draft, [], summary)
        fonts = summary["delivery"]["fonts"]
        self.assertEqual((fonts["warnings"], fonts["missing_glyphs"]), (1, 3))
        self.assertEqual(fonts["sample"], "p10,11 IBM Plex Mono (bold): ⌊⌋")
        with patch("project_management.quick_verify._verify", return_value={"status": "passed", **summary}):
            output = self._cli()
        self.assertEqual(output.count("[FONTS]"), 1)
        self.assertEqual(output.count("⌊⌋"), 1)
        self.assertIn("missing_glyphs=3", output)

    def test_offline_font_warning_without_embedded_parts_is_visible(self) -> None:
        from project_management.quick_verify import _delivery

        self.receipt.write_text('{"font_warnings":["font_embedding=No verified font for inter"]}', encoding="utf-8")
        result = {"status": "passed", "blocking_count": 0, "warning_count": 0}
        summary = {}
        with patch("project_management.quick_verify._run", return_value=result):
            _delivery(self.draft, [], summary)
        fonts = summary["delivery"]["fonts"]
        self.assertEqual((fonts["parts"], fonts["warnings"], fonts["sample"]), (0, 1, "No verified font for inter"))

    def test_long_font_details_yield_to_counts_and_complete_publish_command(self) -> None:
        from project_management.quick_verify import _json_receipt

        command = "python3 export.py --publish-draft --font-embed full"
        fonts = {"mode": "full", "families": 4, "parts": 7, "kb": 336, "warnings": 2, "missing_glyphs": 17}
        for detail in ("", "長" * 1500):
            summary = {
                "status": "passed", "publish_command": command,
                "delivery": {"blockers": 0, "fonts": {**fonts, "sample": "字\x01" * 500},
                             "source_reconciliation": {"details": detail}},
            }
            output = _json_receipt(summary)
            self.assertLess(len(output.encode("utf-8")) + 1, 2400)
            result = json.loads(output)
            self.assertTrue(result["truncated"])
            self.assertEqual(result["publish_command"], command)
            self.assertEqual(result["delivery"]["fonts"], fonts)

    def test_rendered_wraps_surface_with_pages_in_bounded_receipts(self) -> None:
        from project_management.quick_verify import _delivery, _json_receipt

        self.preview.mkdir(parents=True, exist_ok=True)
        self.receipt.touch()
        rows = [{"code": "pdf_figure_wrap", "page": 3, "samples": ["95%", "42 人次"]}]
        rows += [{"code": "pdf_cjk_orphan_wrap", "page": i, "samples": ["末" * 60]}
                 for i in range(5, 12)]
        rows.append({"code": "pdf_outlined_arch", "page": 8})
        result = {"status": "passed-with-advisories", "blocking_count": 0,
                  "warning_count": len(rows), "issues": rows}
        summary = {}
        with patch("project_management.quick_verify._run", return_value=result):
            _delivery(self.draft, [], summary)
        wraps = summary["delivery"]["wraps"]
        self.assertEqual(len(wraps), 3)
        self.assertEqual(wraps[0], {"page": 3, "sample": "95% / 42 人次", "rule": "pdf_figure_wrap"})
        self.assertLessEqual(len(wraps[1]["sample"]), 48)
        self.assertTrue(summary["truncated"])
        summary["draft_pptx"] = "a" * 2100
        receipt = _json_receipt(summary)
        self.assertLess(len(receipt.encode("utf-8")) + 1, 2400)
        self.assertEqual(json.loads(receipt)["delivery"]["wraps"], wraps[:1])

    def test_long_native_effect_lists_preserve_the_note_and_publish_command(self) -> None:
        from project_management.quick_verify import _json_receipt

        pages = {"camera": list(range(1, 1001)), "warp": [9]}
        summary = {"unpreviewed_effects": {"pages": pages, "note": "PowerPoint"}, "publish_command": "publish"}
        receipt = _json_receipt(summary)
        self.assertLess(len(receipt.encode("utf-8")) + 1, 2400)
        compact = json.loads(receipt)
        self.assertEqual(compact["publish_command"], "publish")
        self.assertEqual(compact["unpreviewed_effects"], {
            "pages": {"camera": [1, 2, 3, 4, 997, 998, 999, 1000], "warp": [9]},
            "note": "PowerPoint", "truncated": True,
        })

    def test_priority_and_byte_budget_with_many_warning_rules(self) -> None:
        from project_management.quick_verify import _compact_warnings, _json_receipt

        other = [
            {"rule": f"rule_{i}", "count": 8, "files": ["01.svg"], "sample": "长" * 140}
            for i in range(7)
        ]
        overflow = {
            "rule": "text_container_overflow", "count": 1, "files": ["02.svg"],
            "sample": "02.svg [insight] text exceeds rect bottom by 5.04px",
        }
        gap = {
            "rule": "crowded_sibling_panels", "count": 4,
            "files": [f"0{i}_{'间距' * 30}.svg" for i in range(4)],
            "sample": "Independent panels separated by 6.0px (matrix -> note). Aim for 16-20px.",
        }
        warnings = _compact_warnings({"warning_summary": [*other, gap, overflow]}, {})
        self.assertEqual(len(warnings), 5)
        checker = {"warning_summary": warnings, "warnings": 61}
        receipt = _json_receipt({"checker": checker, "draft_pptx": "a" * 460})
        self.assertLess(len(receipt.encode("utf-8")) + 1, 2400)
        compact_root = json.loads(receipt)
        self.assertTrue(compact_root["truncated"])
        compact = compact_root["checker"]
        self.assertEqual(compact["warnings"], 61)
        self.assertEqual(compact["warning_summary"][0], overflow)
        second = compact["warning_summary"][1]
        self.assertEqual(second["rule"], gap["rule"])
        self.assertEqual(second["count"], 4)
        self.assertEqual(second["files"], gap["files"][:1])
        self.assertIn("6.0px (matrix -> note)", second["sample"])

    def test_font_notes_only_probe_painted_stacks_and_leave_export_unchanged(self) -> None:
        svg = _SVG.replace("Arial, sans-serif", "Georgia, Microsoft YaHei").replace(
            "Sales by region", 'Sales <tspan font-family="georgia,Microsoft YaHei">2026</tspan>',
        ).replace(
            "</svg>", '<g id="source" data-pptx-bounds="80 620 600 60">'
            '<text x="80" y="660" font-size="16" fill="#182F42">来源</text></g></svg>',
        )
        self.slide.write_text(svg, encoding="utf-8")
        with patch("text_measure._preview_face") as probe:
            probe.side_effect = lambda target, weight, characters, *, env=None: {
                "substituted": target == "Microsoft YaHei", "preview": "Local Substitute",
            }
            checker = self._json("--skip-preview", "--no-notes", "--no-animations")["checker"]
        self.assertEqual([call.args[0] for call in probe.call_args_list], ["Georgia", "Microsoft YaHei"])
        self.assertEqual(checker["font_notes"], [
            "Georgia uses old-style numerals", "Local preview substitutes Local Substitute for Microsoft YaHei",
        ])
        self.assertEqual(checker["typography"]["by_category"], {
            "body": {"pct_chars": 81.8, "p50_pt": 30.0},
            "footer_source": {"pct_chars": 18.2, "p50_pt": 12.0},
        })
        with zipfile.ZipFile(self.draft) as draft:
            theme = draft.read("ppt/theme/theme1.xml")
            self.assertIn(b'Microsoft YaHei', theme)
            self.assertNotIn(b'Local Substitute', theme)

    def test_preview_unavailable_or_no_digits_does_not_create_notes(self) -> None:
        from project_management.quick_verify import _font_notes

        usage = [{"family": "Georgia", "slots": ["latin"], "digits": False}]
        with patch("text_measure.subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(_font_notes({"font_usage": usage}), [])
            usage[0]["digits"] = True
            self.assertEqual(_font_notes({"font_usage": usage}), ["Georgia uses old-style numerals"])

    def test_multibyte_receipt_keeps_category_metrics_and_a_preview_note(self) -> None:
        from project_management.quick_verify import _json_receipt

        categories = {key: {"p50_pt": 12, "pct_chars": pct} for key, pct in (
            ("body", 75), ("table", 15), ("footer_source", 10),
        )}
        summary = {
            "status": "failed", "error": "错" * 700,
            "checker": {
                "errors": 1, "font_notes": ["替代字体" * 20] * 3,
                "typography": {"p50_pt": 12, "by_category": categories},
                "warning_summary": [{"files": ["字" * 80], "sample": "警" * 140}],
            },
        }
        receipt = _json_receipt(summary)
        self.assertLess(len(receipt.encode("utf-8")) + 1, 2400)
        compact = json.loads(receipt)
        self.assertEqual(compact["status"], "failed")
        self.assertTrue(compact["error"])
        self.assertTrue(compact["checker"]["font_notes"])
        self.assertEqual(compact["checker"]["typography"]["by_category"], categories)

    def test_receipt_bounds_escaped_errors_and_never_cuts_a_command_in_half(self) -> None:
        from project_management.quick_verify import _json_receipt

        summary = {
            "status": "failed", "failed_step": "delivery", "error": "\x01" * 700,
            "checker": {"carriers": {f"carrier_{i}": 100 for i in range(70)}, "errors": 1},
            "draft_pptx": "字" * 800,
        }
        receipt = _json_receipt(summary)
        self.assertLess(len(receipt.encode("utf-8")) + 1, 2400)
        self.assertEqual(json.loads(receipt)["failed_step"], "delivery")
        publish = "python3 " + "字" * 500
        receipt = _json_receipt({"status": "passed", "draft_pptx": "字" * 500, "publish_command": publish})
        self.assertLess(len(receipt.encode("utf-8")) + 1, 2400)
        self.assertEqual(json.loads(receipt)["publish_command"], publish)

    def test_large_utf8_locations_preserve_both_layout_rules_before_typography_samples(self) -> None:
        from project_management.quick_verify import _compact_warnings, _json_receipt

        page = f"01_{'长' * 80}.svg"
        diagnostics = [
            {"rule": rule, "severity": "warning", "page": page, "message": message}
            for rule, message in (
                ("crowded_sibling_panels", "Independent panels separated by 6.0px (grid -> note)."),
                ("text_container_overflow", f"{page} [note] text exceeds rect bottom by 5.04px"),
            )
        ]
        typography = {"p50_pt": 10.1, "densest_slides": [{"slide": page}], "smallest_slides": [{"slide": page}]}
        checker = {
            "typography": typography, "warnings": 2,
            "warning_summary": _compact_warnings({}, {"diagnostics": diagnostics}),
        }
        receipt = _json_receipt({"checker": checker, "draft_pptx": "长" * 410})
        self.assertLess(len(receipt.encode("utf-8")) + 1, 2400)
        compact = json.loads(receipt)["checker"]
        self.assertEqual(compact["typography"]["p50_pt"], 10.1)
        first, second = compact["warning_summary"]
        self.assertEqual(first["rule"], "text_container_overflow")
        self.assertEqual(second["rule"], "crowded_sibling_panels")
        self.assertEqual(first["files"], [page])
        self.assertIn("6.0px", second["sample"])

    def test_only_readability_signals_include_page_lists(self) -> None:
        metrics = {"p50_pt": 11.5, "pct_below_11pt": 35.0, "pct_below_12pt": 45.0}
        pages = {"smallest_slides": [{"slide": "01.svg"}], "densest_slides": [{"slide": "02.svg"}]}
        report = {"typography": metrics | pages}
        unrelated = {"severity": "warning", "rule": "font_family"}
        self.assertEqual(_compact_typography(dict(report, diagnostics=[unrelated])), metrics)
        self.assertEqual(_compact_typography({"typography": pages | {"p50_pt": None}}), {})
        for change in ({"p50_pt": 11.4}, {"pct_below_11pt": 35.1}, {"pct_below_12pt": 45.1}):
            with self.subTest(change=change):
                typo = metrics | pages | change
                self.assertEqual(_compact_typography({"typography": typo}), typo)
        for rule in ("readability_small_text_ratio", "native_table_small_font", "readability_body_small_text"):
            with self.subTest(rule=rule):
                report["diagnostics"] = [{"severity": "warning", "rule": rule}]
                self.assertEqual(_compact_typography(report), metrics | pages)
        report["diagnostics"] = [{"severity": "error", "rule": "readability_body_too_small"}]
        self.assertEqual(_compact_typography(report), metrics | pages)

    def test_body_floor_stops_quick_verify_and_keeps_page_warnings(self) -> None:
        small_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
            'data-pptx-page-role="content" font-family="Arial, sans-serif">'
            '<g id="body" data-pptx-bounds="80 80 800 200">'
            '<text x="80" y="120" font-size="11" fill="#182F42">'
            'Small body paragraph repeated enough times to trigger the readability floor.'
            '</text></g></svg>'
        )
        self.slide.write_text(small_svg, encoding="utf-8")
        result = self._json("--skip-preview", "--no-notes", "--no-animations", expected=1)
        self.assertEqual(result["failed_step"], "checker")
        self.assertIn("[readability_body_too_small]", result["error"])
        self.assertFalse(self.draft.exists())
        checker = result["checker"]
        self.assertEqual(checker["errors"], 1)
        # Page counts are exclusive. The failed page still contributes a warning summary.
        self.assertEqual(checker["warnings"], 0)
        self.assertEqual(checker["warning_diagnostics"], 1)
        typo = checker["typography"]
        self.assertEqual(checker["p50_pt"], typo["p50_pt"])
        self.assertLess(typo["p50_pt"], 10.0)
        self.assertEqual(typo["pct_below_11pt"], 100.0)
        self.assertEqual(typo["pct_below_12pt"], 100.0)
        self.assertEqual(typo["smallest_slides"][0]["slide"], self.slide.name)
        self.assertEqual(typo["densest_slides"][0]["slide"], self.slide.name)
        rules = {item["rule"]: item for item in checker["warning_summary"]}
        self.assertIn("readability_small_text_ratio", rules)
        self.assertEqual(rules["readability_small_text_ratio"]["count"], 1)
        self.assertEqual(rules["readability_small_text_ratio"]["files"], [self.slide.name])
        self.assertIn("below 11 pt", rules["readability_small_text_ratio"]["sample"])
        self.assertNotIn("readability_body_small_text", rules)

    def test_body_advisory_surfaces_in_quick_verify_without_blocking(self) -> None:
        self.slide.write_text(
            _SVG.replace('font-size="40"', 'font-size="17"').replace(
                "Sales by region", "Regional sales increased throughout the final quarter."
            ), encoding="utf-8",
        )
        result = self._json("--skip-preview", "--no-notes", "--no-animations")
        self.assertEqual(result["checker"]["errors"], 0)
        warning, = result["checker"]["warning_summary"]
        self.assertEqual(warning["rule"], "readability_body_small_text")
        self.assertEqual(warning["files"], [self.slide.name])
        self.assertIn("median 12.75 pt (balanced, target 13.5 pt)", warning["sample"])
        self.assertEqual(result["checker"]["warning_diagnostics"], 1)
        self.assertNotIn("truncated", result)
        self.assertTrue(self.draft.is_file())

    def test_truncate_text_avoids_mid_number_slicing(self) -> None:
        from project_management.quick_verify import _compact_warnings_detail, _truncate_text

        trimmed = _truncate_text("01.svg text exceeds rect bottom by 15.04px", 38)
        self.assertLessEqual(len(trimmed), 38)
        self.assertTrue(trimmed.endswith("…"))
        self.assertNotIn("15.", trimmed)

        long_msg = "01_" + "a" * 90 + ".svg [stats-card] text exceeds rect bottom by 15.04px"
        compact, truncated = _compact_warnings_detail(
            {},
            {"diagnostics": [{"rule": "text_container_overflow", "severity": "warning", "page": "01.svg", "message": long_msg}]},
        )
        self.assertTrue(truncated)
        self.assertTrue(compact[0]["sample"].endswith("…"))
        self.assertNotIn("15.", compact[0]["sample"])

    def test_shortening_warning_at_sentence_or_dash_sets_truncated(self) -> None:
        from project_management.quick_verify import _compact_warnings_detail

        for rule, separator in (("chamfered_top_rect_band", ". "), ("text_container_overflow", " — ")):
            with self.subTest(rule=rule):
                warning = {"rule": rule, "sample": "Conflict" + separator + "Move the bar."}
                compact, truncated = _compact_warnings_detail({"warning_summary": [warning]}, {})
                self.assertEqual(compact[0]["sample"], "Conflict")
                self.assertTrue(truncated)

    def test_real_template_warning_keeps_the_visual_only_exception_and_priority(self) -> None:
        from project_management.quick_verify import _compact_warnings_detail

        (self.project / "template_install.json").write_text(json.dumps({
            "schema_version": 1, "active_roster": {"kind": "layout", "files": ["templates/cover.svg"]},
        }), encoding="utf-8")
        result = self._json("--skip-preview", "--no-notes", "--no-animations")
        warning = next(w for w in result["checker"]["warning_summary"] if w["rule"] == "pptx_structure")
        self.assertIn("visual-only", warning["sample"])
        self.assertIn("structured layout", warning["sample"])
        self.assertLessEqual(len(warning["sample"]), 140)
        other = [{"rule": rule, "count": 8} for rule in (
            "text_container_overflow", "image_over_text", "image_stretch", "crowded_text_blocks", "map_callout",
        )]
        rows, truncated = _compact_warnings_detail({"warning_summary": other + [warning]}, {})
        self.assertEqual(rows[0], warning)
        self.assertTrue(truncated)

    def test_checker_summary_uses_file_counts_and_propagates_pre_budget_truncation(self) -> None:
        from project_management.quick_verify import _check

        (self.project / "validation").mkdir(exist_ok=True)
        long_sample = "01_" + "a" * 90 + ".svg [stats-card] text exceeds rect bottom by 15.04px"
        report = {
            "summary": {
                "passed": 8, "total": 8, "errors": 0, "warnings": 1,
                "file_errors": 0, "file_warnings": 0, "project_warnings": 1,
            },
            "carrier_receipt": {"totals": {}},
            "typography": {"p50_pt": 18.0},
            "diagnostics": [{"rule": "deck_table_overuse", "severity": "warning", "page": None, "message": long_sample}],
        }
        (self.project / "validation/svg_quality_report.json").write_text(json.dumps(report), encoding="utf-8")
        receipt = {
            "status": "passed",
            "warning_summary": [{"rule": "deck_table_overuse", "count": 1, "files": [], "sample": long_sample}],
        }
        summary: dict = {}
        with patch("project_management.quick_verify._run", return_value=receipt):
            _check(self.project, summary, ())
        self.assertEqual(summary["checker"]["warnings"], 0)
        self.assertEqual(summary["checker"]["warning_diagnostics"], 1)
        self.assertTrue(summary.get("truncated"))
        self.assertTrue(summary["checker"]["warning_summary"][0]["sample"].endswith("…"))

    def test_recall_previews_without_studies_are_only_informational(self) -> None:
        analysis = self.project / "analysis"
        analysis.mkdir()
        for name in ("recall_cover.png", "SECTION_RECALL.SVG", "composition-preview.png",
                     "image_analysis.csv", "source_profile.json", "recall.json", "photo.png"):
            (analysis / name).touch()
        (analysis / "recall_folder.png").mkdir()
        summary = self._json("--skip-preview")
        self.assertEqual(summary["studies"]["recall_previews"], 3)
        self.assertEqual(summary["studies"]["pages"], 0)
        self.assertEqual(summary["studies"]["handles"], [])
        self.assertIn("content or fidelity", summary["studies"]["advisory"])
        self.assertEqual(summary["checker"]["warnings"], 0)
        self.assertEqual(summary["checker"]["errors"], 0)
        self.assertEqual(summary["delivery"]["blockers"], 0)
        with patch("project_management.quick_verify._verify", return_value=summary):
            text = self._cli("--skip-preview")
        self.assertIn("[STUDIES] pages=0 recall_previews=3", text)
        self.assertIn(summary["studies"]["advisory"], text)

    def test_study_receipt_tracks_root_handles_without_draft_warnings(self) -> None:
        analysis = self.project / "analysis"
        analysis.mkdir()
        (analysis / "recall_toc.svg").touch()
        self.slide.write_text(
            _SVG.replace("<svg ", '<svg data-pptx-studies="studio:145,C077,studio:145" '), encoding="utf-8",
        )
        summary = self._json("--skip-preview")
        self.assertEqual(summary["studies"], {"pages": 1, "handles": ["studio:145", "C077"], "recall_previews": 1})
        self.assertEqual(summary["checker"]["warnings"], 0)
        self.assertEqual(summary["checker"]["errors"], 0)
        self.assertEqual(summary["postflight"]["warnings"], [])
        self.assertEqual(summary["delivery"]["blockers"], 0)
        with patch("project_management.quick_verify._verify", return_value=summary):
            self.assertIn("[STUDIES] pages=1 recall_previews=1 handles=studio:145, C077", self._cli("--skip-preview"))

    def test_study_samples_yield_to_diagnostics_and_delivery_under_utf8_budget(self) -> None:
        from project_management.quick_verify import _json_receipt

        handles = [f"研究資料:{i}" for i in range(500)]
        for studies in ({"pages": 10, "handles": handles}, {"pages": 0, "handles": [], "advisory": "提" * 900}):
            summary = {
                "status": "passed", "publish_command": "--publish-draft", "studies": dict(studies, recall_previews=4),
                "checker": {"warning_summary": [{"rule": "layout", "files": ["01.svg", "02.svg"]}]},
                "delivery": {"fonts": {"sample": "missing glyphs"}},
            }
            raw = _json_receipt(summary)
            self.assertLess(len(raw.encode("utf-8")) + 1, 2400)
            result = json.loads(raw)
            self.assertTrue(result["truncated"])
            self.assertEqual(result["studies"]["pages"], studies["pages"])
            self.assertEqual(result["studies"]["recall_previews"], 4)
            self.assertNotIn("advisory", result["studies"])
            kept = result["studies"]["handles"]
            self.assertLess(len(kept), len(handles))
            self.assertEqual(kept, handles[:len(kept)])
            self.assertEqual(result["checker"]["warning_summary"][0]["files"], ["01.svg", "02.svg"])
            self.assertEqual(result["delivery"]["fonts"]["sample"], "missing glyphs")
            self.assertEqual(result["publish_command"], "--publish-draft")

    def test_compact_study_handles_survive_optional_framing_trim(self) -> None:
        from project_management.quick_verify import _json_receipt

        handles = ["C116", "C018", "studio:145", "B449"]
        summary = {
            "status": "passed",
            "publish_command": "python3 skills/ppt-master/scripts/svg_to_pptx.py projects/demo --publish-draft",
            "draft_pptx": "/root/ppt-master/projects/demo/exports/demo_draft.pptx",
            "contact_sheet": "/root/ppt-master/projects/demo/validation/preview/contact_sheet.png",
            "studies": {"pages": 4, "handles": list(handles), "recall_previews": 7},
            "checker": {
                "passed": 15,
                "total": 15,
                "errors": 0,
                "warnings": 0,
                "framing": {
                    "content_panels": 12,
                    "stroked_panels": 2,
                    "stroked_per_slide": 0.13,
                    "enclosed_text_pct": 18.9,
                    "shared_rules": 71,
                    "edge_bleed_photos": 3,
                    "content_pages": 13,
                    "shared_top_header_pages": 12,
                    "non_rect_visual_pages": 4,
                    "repeated_panel_pages": [f"{i:02d}_slide.svg" for i in range(1, 7)],
                },
                "typography": {
                    "p10_pt": 11.2,
                    "p50_pt": 13.5,
                    "p90_pt": 24.0,
                    "by_category": {"body": {"p50_pt": 13.5, "count": 120}, "title": {"p50_pt": 24.0, "count": 15}},
                },
                "carriers": {"text_elements": 340, "image_placements": 5, "icons": 24, "chart": 3, "table": 4},
            },
            "native_objects": {
                "declared": {"charts": 3, "tables": 4},
                "activated": True,
                "exported": {"charts": 3, "tables": 4, "workbooks": 3},
                "advisory": "x" * 1600,
            },
            "delivery": {"status": "passed", "blockers": 0, "warnings": 0, "pdf_checked": True, "odp_checked": True},
        }
        raw = _json_receipt(summary)
        self.assertLess(len(raw.encode("utf-8")) + 1, 2400)
        result = json.loads(raw)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["studies"]["pages"], 4)
        self.assertEqual(result["studies"]["handles"], handles[:3])
        self.assertNotIn("advisory", result["native_objects"])

    def test_check_surfaces_compact_framing_telemetry_when_present(self) -> None:
        from project_management.quick_verify import _check

        (self.project / "validation").mkdir(exist_ok=True)
        report = {
            "summary": {
                "passed": 12, "total": 12, "errors": 0, "warnings": 0,
                "file_errors": 0, "file_warnings": 0, "project_warnings": 0,
            },
            "carrier_receipt": {
                "totals": {"text_elements": 120},
                "framing": {
                    "pages": 12,
                    "content_panels": 41,
                    "content_per_slide": 3.42,
                    "stroked_panels": 41,
                    "stroked_per_slide": 3.42,
                    "repeated_panel_pages": ["05_canon.svg", "08_turning.svg"],
                    "enclosed_text_pct": 42.1,
                    "shared_rules": 6,
                    "edge_bleed_photos": 0,
                    "content_pages": 9,
                    "shared_top_header_pages": 5,
                    "non_rect_visual_pages": 4,
                },
            },
            "typography": {"p50_pt": 13.5},
            "diagnostics": [],
        }
        (self.project / "validation/svg_quality_report.json").write_text(json.dumps(report), encoding="utf-8")
        receipt = {"status": "passed", "warning_summary": []}
        summary: dict = {}
        with patch("project_management.quick_verify._run", return_value=receipt):
            _check(self.project, summary, ())
        framing = summary["checker"]["framing"]
        self.assertEqual(framing["stroked_panels"], 41)
        self.assertEqual(framing["stroked_per_slide"], 3.42)
        self.assertEqual(framing["enclosed_text_pct"], 42.1)
        self.assertEqual(framing["repeated_panel_pages"], ["05_canon.svg", "08_turning.svg"])
        self.assertEqual(framing["shared_rules"], 6)
        self.assertEqual(framing["edge_bleed_photos"], 0)
        self.assertEqual(framing["content_pages"], 9)
        self.assertEqual(framing["shared_top_header_pages"], 5)
        self.assertEqual(framing["non_rect_visual_pages"], 4)

    def test_framing_yields_to_all_warning_locations_before_samples_are_trimmed(self) -> None:
        from project_management.quick_verify import _json_receipt

        warnings = [{"rule": f"layout_{i}", "files": ["01.svg", "02.svg"]} for i in range(4)]
        summary = {
            "checker": {"warning_summary": warnings},
            "postflight": {"status": "passed"}, "draft_pptx": "draft.pptx",
            "contact_sheet": "contact.png", "publish_command": "--publish-draft",
        }
        summary["project"] = "长" * ((2360 - len(_json_receipt(summary))) // 3)
        summary["checker"]["framing"] = {
            "content_pages": 12, "shared_top_header_pages": 9, "non_rect_visual_pages": 4,
        }
        output = _json_receipt(summary)
        self.assertLess(len(output.encode("utf-8")) + 1, 2400)
        result = json.loads(output)
        self.assertNotIn("framing", result["checker"])
        self.assertEqual([len(w["files"]) for w in result["checker"]["warning_summary"]], [2] * 4)
        self.assertTrue(result["truncated"])

    def test_framing_long_filenames_trim_before_warnings_and_publish_fields(self) -> None:
        from project_management.quick_verify import _json_receipt

        long_pages = [f"0{i}_{'长' * 120}.svg" for i in range(1, 7)]
        summary = {
            "mode": "quick",
            "status": "passed",
            "slide_count": 12,
            "checker": {
                "passed": 10,
                "total": 12,
                "errors": 0,
                "warnings": 2,
                "p50_pt": 13.5,
                "carriers": {"text_elements": 120},
                "framing": {
                    "content_panels": 24,
                    "stroked_panels": 18,
                    "stroked_per_slide": 1.5,
                    "enclosed_text_pct": 38.0,
                    "shared_rules": 12,
                    "edge_bleed_photos": 2,
                    "repeated_panel_pages": long_pages,
                },
                "warning_summary": [
                    {"rule": "text_container_overflow", "count": 1, "files": ["02_a.svg"], "sample": "overflow"},
                    {"rule": "crowded_sibling_panels", "count": 1, "files": ["03_b.svg"], "sample": "crowded"},
                ],
            },
            "postflight": {"status": "passed", "quality_gate": "passed", "slides": 12},
            "preview_status": "passed",
            "contact_sheet": "validation/preview/contact_sheet.png",
            "draft_pptx": "validation/preview/draft.pptx",
            "publish_command": "python3 scripts/svg_to_pptx.py projects/demo --publish-draft",
        }
        raw = _json_receipt(summary)
        self.assertLess(len(raw.encode("utf-8")) + 1, 2400)
        parsed = json.loads(raw)
        self.assertTrue(parsed.get("truncated"))
        self.assertEqual(len(parsed["checker"]["warning_summary"]), 2)
        self.assertIsNotNone(parsed["postflight"])
        self.assertEqual(parsed["contact_sheet"], "validation/preview/contact_sheet.png")
        self.assertEqual(parsed["draft_pptx"], "validation/preview/draft.pptx")
        self.assertIn("--publish-draft", parsed["publish_command"])
        kept_pages = (parsed["checker"].get("framing") or {}).get("repeated_panel_pages", [])
        self.assertLess(len(kept_pages), 6)

    def test_delivery_error_surfaces_pdf_missing_text_tokens(self) -> None:
        from project_management.quick_verify import _delivery

        receipt = {
            "status": "failed",
            "blocking_count": 1,
            "warning_count": 0,
            "issues": [{
                "severity": "error",
                "code": "pdf_missing_text",
                "page": 14,
                "message": "PDF page 14 lacks extractable slide text.",
                "missing": ["Ⅶ-47", "序号 346"],
            }],
        }
        summary: dict = {}
        with patch("project_management.quick_verify._run", return_value=receipt):
            with self.assertRaises(RuntimeError) as ctx:
                _delivery(self.draft, [], summary)
        self.assertIn("[pdf_missing_text]", str(ctx.exception))
        self.assertIn("Ⅶ-47", str(ctx.exception))
        self.assertIn("序号 346", str(ctx.exception))
        self.assertNotIn("truncated", summary)

    def test_delivery_truncation_reaches_json_for_tokens_and_error_count(self) -> None:
        self.failure = None
        for missing, count in ((["1" * 240], 1), (list("abcde"), 1), (["abc"], 4)):
            with self.subTest(count=count, missing=missing):
                def simulate(argv, **kwargs):
                    if Path(argv[1]).stem != "pptx_delivery_check":
                        return self._simulate(argv, **kwargs)
                    issue = {"severity": "error", "code": "pdf_missing_text", "message": "Absent", "missing": missing}
                    receipt = {"status": "failed", "blocking_count": count, "warning_count": 0,
                               "issues": [issue] * count}
                    return subprocess.CompletedProcess(argv, 1, json.dumps(receipt), "")

                with patch("subprocess.run", side_effect=simulate):
                    result = self._json("--skip-preview", expected=1)
                self.assertEqual(result["failed_step"], "delivery")
                self.assertEqual(result["error"].count("[pdf_missing_text]"), min(count, 3))
                self.assertTrue(result["truncated"])
                if len(missing[0]) > 220:
                    self.assertTrue(result["error"].endswith("…"))

    def test_notes_receipt_matches_draft_and_ignores_backup_filenames(self) -> None:
        self.notes.unlink()
        notes_dir = self.project / "notes"
        (notes_dir / "archive_slide01_backup.md").write_text("STALE-BACKUP-NOTE", encoding="utf-8")

        result = self._json("--skip-preview", "--no-animations")
        self.assertEqual(result["notes"], {"status": "absent", "pages": 0})
        with zipfile.ZipFile(self.draft) as archive:
            self.assertEqual(
                [n for n in archive.namelist() if n.startswith("ppt/notesSlides/notesSlide") and n.endswith(".xml")],
                [],
            )

        # A heading-only markdown note strips to empty and produces no notesSlide.
        per_slide = notes_dir / "01_sales.md"
        per_slide.write_text("#\n", encoding="utf-8")
        result = self._json("--skip-preview", "--no-animations")
        self.assertEqual(result["notes"], {"status": "absent", "pages": 0})

        # Valid per-slide notes without total.md report embedded with actual page count.
        per_slide.write_text("Standalone per-slide note.", encoding="utf-8")
        result = self._json("--skip-preview", "--no-animations")
        self.assertEqual(result["notes"], {"status": "embedded", "pages": 1})
        with zipfile.ZipFile(self.draft) as archive:
            self.assertIn(b"Standalone per-slide note.", archive.read("ppt/notesSlides/notesSlide1.xml"))

        # Explicit --no-notes suppresses embedding and reports disabled.
        result = self._json("--skip-preview", "--no-animations", "--no-notes")
        self.assertEqual(result["notes"], {"status": "disabled", "pages": 0})
        with zipfile.ZipFile(self.draft) as archive:
            self.assertNotIn("ppt/notesSlides/notesSlide1.xml", archive.namelist())

    def test_native_objects_receipt_reconciles_declared_vs_exported_charts(self) -> None:
        # Plain shape slide emits no native_objects section, while retaining
        # key zero-count capability fields in checker.carriers for review.
        plain = self._json("--skip-preview", "--no-animations", "--no-notes")
        self.assertNotIn("native_objects", plain)
        for key in ("icons", "preset_shapes", "chart", "table"):
            self.assertEqual(plain["checker"]["carriers"][key], 0, key)
        self.assertNotIn("filter_uses", plain["checker"]["carriers"])
        self.assertNotIn("formula_block", plain["checker"]["carriers"])

        # Slide with a declared native chart stub expands and reconciles activation.
        chart_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
            'data-pptx-page-role="content" font-family="Arial, sans-serif">'
            '<g id="title" data-pptx-bounds="80 40 600 60">'
            '<text x="80" y="84" font-size="32" fill="#182F42">Quarterly Sales</text></g>'
            '<g id="sales-chart" data-pptx-visual-spec="1"><metadata type="application/json">'
            '{"type":"column_chart","frame":{"x":80,"y":140,"width":760,"height":420},'
            '"categories":["Q1","Q2","Q3"],"series":[{"name":"Sales","values":[12,18,25]}]}'
            '</metadata></g></svg>'
        )
        self.slide.write_text(chart_svg, encoding="utf-8")

        # Without --native-charts-and-tables, quick-verify reports declared=1c, activated=False, exported=0c + advisory.
        unactivated = self._json("--skip-preview", "--no-animations", "--no-notes")
        native_off = unactivated["native_objects"]
        self.assertEqual(native_off["declared"], {"charts": 1, "tables": 0})
        self.assertFalse(native_off["activated"])
        self.assertEqual(native_off["exported"], {"charts": 0, "tables": 0, "workbooks": 0})
        self.assertIn("--native-charts-and-tables", native_off["advisory"])

        # Text output also includes the compact [NATIVE] reconciliation line.
        text_out = self._cli("--skip-preview", "--no-animations", "--no-notes")
        self.assertIn("[NATIVE] declared=1c/0t activated=no exported=0c/0t/0w", text_out)

        # With --native-charts-and-tables, exported matches declared and no advisory is emitted.
        activated = self._json("--skip-preview", "--no-animations", "--no-notes", "--native-charts-and-tables")
        native_on = activated["native_objects"]
        self.assertEqual(native_on["declared"], {"charts": 1, "tables": 0})
        self.assertTrue(native_on["activated"])
        self.assertEqual(native_on["exported"], {"charts": 1, "tables": 0, "workbooks": 1})
        self.assertNotIn("advisory", native_on)
