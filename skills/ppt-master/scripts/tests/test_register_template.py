#!/usr/bin/env python3
"""Exercise sparse template registration, installation and template-mode validation.

Usage:
    python3 -m unittest tests.test_register_template

Dependencies:
    Standard library and the template runtime dependencies.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import apply_template
import register_template as register


BRAND = """---
kind: brand
brand_id: sample
summary: Editorial identity
---
# Sample
## I. Brand Overview
Reports
"""
PALETTE = """## II. Color Scheme
| Role | HEX | Provenance |
|---|---|---|
| primary | `#194F43` | user |
| accent | #123456 | approx |
"""
STYLE = """---
kind: style
style_id: sample
summary: Evidence reviews
keywords: [review, evidence, report]
---
# Sample
## I. Style Overview
- **Style Name**: Sample
- **Best Fit**: Reports
- **Reusable Intent**: State the evidence
- **Sources**: Editorial guide
"""
METHOD = "## II. Communication Method\n- **Argument Flow**: Evidence first\n"
MARKER = "<!-- visual-review-trigger: explicit-user-only -->"
REVIEW = f"## VII. Review Focus\n{MARKER}\n- Check the evidence.\n"
DECK = """---
kind: deck
deck_id: sample
summary: Report
primary_color: "#194F43"
canvas_format: ppt169
canvas_width: 1280
canvas_height: 720
canvas_viewbox: "0 0 1280 720"
native_structure_mode: structured
replication_mode: standard
page_count: 1
---
# Report
## I. Template Overview
Use for reports.
## IV. Signature Design Elements
Keep the horizontal rule.
## V. Page Roster
- `01_report.svg`
"""
SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720"
    data-pptx-master="m" data-pptx-master-name="Report"
    data-pptx-layout="l" data-pptx-layout-name="Summary">
    <rect id="rule" x="40" y="40" width="200" height="4" fill="#194F43"/>
</svg>"""


class TemplateContractTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.templates = self.root / "sample" / "templates"
        self.templates.mkdir(parents=True)
        self.spec = self.templates / "design_spec.md"

    def _brand(self, text: str) -> dict:
        self.spec.write_text(text, encoding="utf-8")
        return register.validate_brand_workspace(self.templates.parent)["entry"]

    def _style(self, text: str) -> dict:
        self.spec.write_text(text, encoding="utf-8")
        return register.validate_style_workspace(self.templates.parent)["entry"]

    def test_single_brand_lock_registers_and_installs_without_color(self) -> None:
        text = BRAND + "## II. Color Scheme\n`Unrestricted`\n## IV. Logo\n- Use the wordmark.\n"
        self.assertEqual(self._brand(text)["primary_color"], "")
        index = self.root / "brands_index.json"
        with patch.dict(register.KIND_CONFIG["brand"], dir=self.root, index=index):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(register.main(["sample", "--kind", "brand", "--builtin"]), 0)
        self.assertEqual(json.loads(index.read_text(encoding="utf-8"))["sample"]["primary_color"], "")
        project = self.root / "project"
        project.mkdir()
        apply_template.apply_templates(project, [str(self.templates.parent)])
        self.assertEqual(register.validate_brand_workspace(project)["entry"]["primary_color"], "")

    def test_brand_needs_overview_and_a_concrete_identity_section(self) -> None:
        for heading in ("III. Typography", "IV. Logo", "V. Voice & Tone", "VI. Icon Style"):
            with self.subTest(heading=heading):
                self._brand(f"{BRAND}## {heading}\n- Follow the manual.\n")
        for text in (
            BRAND, BRAND + "## III. Typography\n", BRAND + "## IV. Logo\n- unrestricted\n",
            BRAND + "## V. Voice & Tone\n- Person: unrestricted\n## VI. Icon Style\n<!-- example -->",
            BRAND.replace("## I. Brand Overview", "") + "## IV. Logo\nUse a wordmark.",
        ):
            with self.subTest(text=text), self.assertRaises(register.SpecParseError):
                self._brand(text)

    def test_explicit_brand_palette_keeps_primary_and_provenance_checks(self) -> None:
        locked = BRAND.replace("kind: brand", 'kind: brand\nprimary_color: "#194f43"')
        self.assertEqual(self._brand(locked + PALETTE)["primary_color"], "#194f43")
        for text in (
            BRAND + PALETTE, locked + PALETTE.replace("194F43", "194F44"),
            locked + PALETTE.replace("approx", "invented"), locked + PALETTE.replace(" | approx", ""),
            locked + PALETTE.replace("#123456", "#123"), locked + PALETTE.replace("accent", "primary"),
            locked + PALETTE + PALETTE, locked + PALETTE.replace("II. Color Scheme", "V. Color Scheme"),
            locked.replace("#194f43", "#GGGGGG") + "## IV. Logo\nWordmark",
        ):
            with self.subTest(text=text), self.assertRaises(register.SpecParseError):
                self._brand(text)

    def test_sparse_brand_rejects_structure_pages_and_unsafe_assets(self) -> None:
        text = BRAND + "## IV. Logo\nUse a wordmark.\n"
        for extra in (
            "## V. Page Roster", "## IV. Signature Design Elements", "- **Layout**: cover",
            "- canvas_width: 1280", "`../images/missing.png`", "`../../images/escaped.png`",
        ):
            with self.subTest(extra=extra), self.assertRaises(register.SpecParseError):
                self._brand(text + extra)
        with self.assertRaises(register.SpecParseError):
            self._brand(text.replace("kind: brand", "kind: brand\nnative_structure_mode: structured"))
        (self.templates / "page.svg").write_text(SVG, encoding="utf-8")
        with self.assertRaisesRegex(register.SpecParseError, "page SVGs"):
            self._brand(text)

    def test_single_style_rule_suffices_in_any_guidance_section(self) -> None:
        for guidance in (
            METHOD, "## III. Page Role Vocabulary\n| Role | Job |\n|---|---|\n| Lead | Set context |",
            "## IV. Evidence & Data Expression\nCite every estimate.",
            "## V. Visual System Defaults\n- **Density**: Sparse",
            "## VI. Image & Icon Direction\n- Use line drawings.",
        ):
            with self.subTest(guidance=guidance):
                self._style(STYLE + guidance)
        project = self.root / "project"
        project.mkdir()
        apply_template.apply_templates(project, [str(self.templates.parent)])
        register.validate_style_workspace(project)

    def test_style_needs_complete_overview_and_substantive_guidance(self) -> None:
        for text in (
            STYLE, STYLE + REVIEW, STYLE + "## II. Communication Method\n<!-- example -->",
            STYLE + METHOD + "## III. Page Role Vocabulary\n| Role | Job |\n|---|---|",
            STYLE + METHOD + "## V. Visual System Defaults\n- **Density**: ",
            STYLE + METHOD + "## VI. Image & Icon Direction\n- unrestricted",
            STYLE + METHOD + METHOD, STYLE + REVIEW + METHOD,
            STYLE.replace("## I. Style Overview", "") + METHOD,
            STYLE.replace("**Best Fit**: Reports", "**Best Fit**:") + METHOD,
            STYLE.replace("- **Sources**: Editorial guide", "") + METHOD,
        ):
            with self.subTest(text=text), self.assertRaises(register.SpecParseError):
                self._style(text)

    def test_review_focus_is_optional_but_has_a_strict_trigger_and_check(self) -> None:
        self._style(STYLE + METHOD + REVIEW)
        for review in (REVIEW.replace(MARKER, ""), REVIEW.replace(MARKER, MARKER * 2),
                       REVIEW.partition("- Check")[0], REVIEW.replace("Check the evidence.", "TBD")):
            with self.subTest(review=review), self.assertRaisesRegex(register.SpecParseError, "Review Focus"):
                self._style(STYLE + METHOD + review)

    def test_style_catalog_and_custom_fields_are_conditional(self) -> None:
        for heading, label, prefix, preset in (
            ("II. Communication Method", "Preferred Mode", "Mode", "briefing"),
            ("V. Visual System Defaults", "Preferred Visual Style", "Visual Style", "swiss-minimal"),
            ("VI. Image & Icon Direction", "Preferred Image Rendering", "Image Rendering", "digital-dashboard"),
        ):
            base = f"{STYLE}## {heading}\n- **{label}**: "
            custom = f"custom\n- {prefix} Behavior: Emphasize evidence.\n- {prefix} References: "
            self._style(base + preset)
            self._style(base + custom + preset)
            for value in ("missing-id", "custom", custom + "bad-ref", f"{preset}\n- {label}: bogus"):
                with self.subTest(label=label, value=value), self.assertRaises(register.SpecParseError):
                    self._style(base + value)

    def test_style_fallback_and_scope_checks_survive_omissions(self) -> None:
        colors = "### Fallback Color Scheme\n| Field | `#123456` | Paper |\n"
        fonts = "### Fallback Typography\n| Title | Arial | sans-serif | Clear |\n"
        visual = STYLE + "## V. Visual System Defaults\n"
        self._style(visual + colors + fonts)
        for text in (
            visual + colors.replace("#123456", "#123"), visual + fonts.replace(" | Clear", ""),
            STYLE + METHOD + colors, STYLE + METHOD + "- **Preferred Visual Style**: bogus",
            visual + "- Fallback Color Scheme: #123",
            STYLE.replace("kind: style", "kind: style\npage_count: 3") + METHOD,
        ):
            with self.subTest(text=text), self.assertRaises(register.SpecParseError):
                self._style(text)
        for label in register._STYLE_FORBIDDEN_FIELDS:
            with self.subTest(label=label), self.assertRaisesRegex(register.SpecParseError, "declare field"):
                self._style(f"{STYLE}{METHOD}- **{label}**: forbidden")
        for title in register._STYLE_FORBIDDEN_SECTIONS:
            with self.subTest(title=title), self.assertRaisesRegex(register.SpecParseError, "declare section"):
                self._style(f"{STYLE}{METHOD}## {title}\nForbidden")

    def test_registered_canvas_alias_matches_metadata_and_svg(self) -> None:
        (self.templates / "01_report.svg").write_text(SVG, encoding="utf-8")
        layout = DECK.replace("deck", "layout").replace("page_count: 1", "page_count: 1\npage_types: [report]")
        for kind, spec in (("deck", DECK), ("layout", layout)):
            with self.subTest(kind=kind):
                self.spec.write_text(spec.replace("ppt169", "16x9"), encoding="utf-8")
                entry = register._extract_entry(kind, "sample", self.templates.parent)["entry"]
                self.assertEqual(entry["canvas_format"], "ppt169")
                self.spec.write_text(spec.replace("ppt169", "yt_banner"), encoding="utf-8")
                with self.assertRaisesRegex(register.SpecParseError, "canvas_viewbox.*2560 1440"):
                    register._extract_entry(kind, "sample", self.templates.parent)

    def test_deck_sections_and_palette_apply_to_active_and_shadowed_rosters(self) -> None:
        (self.templates / "01_report.svg").write_text(SVG, encoding="utf-8")
        spec = self.templates / "design_spec.deck.sample.md"
        project = self.root / "project"
        project.mkdir()
        palette = DECK.replace("## IV.", PALETTE + "## IV.")
        bullets = DECK.replace("## IV.", "## II. Color Scheme\n- Primary: #194F43\n## IV.")
        for text in (DECK, bullets, palette, palette.replace("| primary |", "| Report green |")):
            spec.write_text(text, encoding="utf-8")
            register.validate_shadowed_deck_spec(spec, ["01_report"])
        apply_template.apply_templates(project, [str(self.templates.parent)], dry_run=True)
        for text in (
            DECK.replace("## I.", "## IX."), DECK.replace("## IV.", "## IX."),
            DECK.replace("## V.", "## IX."), palette.replace("#123456", "#123"),
            palette.replace("`#194F43`", "`#444444`"),
        ):
            spec.write_text(text, encoding="utf-8")
            with self.subTest(text=text), self.assertRaises(register.SpecParseError):
                register.validate_shadowed_deck_spec(spec, ["01_report"])
        with self.assertRaisesRegex(apply_template.ApplyTemplateError, "primary_color"):
            apply_template.apply_templates(project, [str(self.templates.parent)])
