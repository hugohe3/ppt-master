#!/usr/bin/env python3
"""
PPT Master - Visualization Catalog Regression Tests

Exercise visualization resolution through recall, lock and page consumers.

Usage:
    python3 -m unittest tests.test_visualization_catalog

Examples:
    python3 -m unittest tests.test_visualization_catalog.GeneratorCatalogTests

Dependencies:
    Standard library and local PPT Master scripts.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import visualization_catalog as catalog  # noqa: E402
import visualization_recall  # noqa: E402
from project_management import page_context, project_specs  # noqa: E402
from visualization_catalog import (  # noqa: E402
    VisualizationCatalogError,
    resolve_visualization_reference,
    visualization_resolution_payload,
)
from visualization_layout.spec import CHARTS, TABLES  # noqa: E402


def _write_project(project: Path, mapping: str) -> None:
    forbidden = "\n".join(f"- {row}" for row in sorted(project_specs.default_spec_lock_forbidden()))
    (project / "spec_lock.md").write_text(
        f"""<!-- ppt-master-schema: spec-lock/v1 -->
## canvas
- viewBox: 0 0 1280 720
- format: PPT 16:9
## communication
- audience: Engineers
- objective: Compare results
- core_message: Results improved
## mode
- mode: briefing
## visual_style
- visual_style: editorial
## colors
- bg: #FFFFFF
## typography
- font_family: Arial
- body: 24
- title: 36
## icons
- library: none
- inventory: none
## page_rhythm
- P01: dense
{mapping}
## forbidden
{forbidden}
""",
        encoding="utf-8",
    )
    (project / "design_spec.md").write_text(
        "## IX. Content Outline\n### Slide 01 - Results\nMonthly results\n", encoding="utf-8"
    )


class VisualizationCatalogTests(unittest.TestCase):
    def test_live_assets_and_aliases(self) -> None:
        current = catalog.load_visualization_catalog()
        self.assertEqual(len(current.entries), 39)
        self.assertEqual(len(current.aliases), 7)
        self.assertEqual((len(CHARTS), len(TABLES)), (22, 3))
        generated = set()
        for reference in current.entries:
            with self.subTest(reference=reference):
                entry = resolve_visualization_reference(reference)
                self.assertEqual(entry.reference, reference)
                if entry.kind == "visualization-generator":
                    generated.add(reference)
                    self.assertIsNone(entry.path)
                    self.assertNotIn("path", visualization_resolution_payload(entry))
                    self.assertEqual(entry.generator, (
                        {"tool": "diagram_fragment_svg.py", "kind": "wordcloud"}
                        if reference == "chart/word_cloud"
                        else {"tool": "data_visual_svg.py", "type": entry.key}
                    ))
                    self.assertTrue((SCRIPTS_DIR / entry.generator["tool"]).is_file())
                    continue
                self.assertEqual(entry.kind, "visualization-svg")
                self.assertTrue(entry.path.is_file())
                self.assertIsNone(entry.generator)
                self.assertNotIn("generator", visualization_resolution_payload(entry))
        self.assertEqual(generated, (
            {f"chart/{key}" for key in CHARTS}
            | {f"table/{key}" for key in TABLES}
            | {"chart/word_cloud"}
        ))
        remaining = current.entries.keys() - generated
        self.assertEqual(sum(ref.startswith("chart/") for ref in remaining), 10)
        self.assertEqual(sum(ref.startswith("table/") for ref in remaining), 3)
        for alias, target in current.aliases.items():
            with self.subTest(alias=alias):
                bare = alias.split("/")[1]
                entry = resolve_visualization_reference(bare, allow_legacy_bare=True)
                self.assertEqual(entry.reference, target)
                with self.assertRaises(VisualizationCatalogError):
                    resolve_visualization_reference(alias, allow_legacy_bare=True)

    def test_structure_intents_only_resolve_as_legacy_bare_keys(self) -> None:
        keys = catalog.legacy_structure_intent_keys()
        self.assertEqual(len(keys), 36)
        for key in keys:
            with self.subTest(key=key):
                entry = resolve_visualization_reference(key, allow_legacy_bare=True)
                self.assertEqual(visualization_resolution_payload(entry), {
                    "family": "structure", "key": key, "kind": "legacy-structure-intent",
                })
                self.assertIsNone(entry.path)
                self.assertIsNone(entry.generator)
                with self.assertRaises(VisualizationCatalogError):
                    resolve_visualization_reference(key)
                with self.assertRaises(VisualizationCatalogError):
                    resolve_visualization_reference(f"structure/{key}", allow_legacy_bare=True)

    def test_page_context_keeps_svg_file_tracking_separate_from_intent(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            _write_project(project, "## page_visualizations\n- P01: chart/box_plot_chart")
            result = page_context.build_page_context(project, "P01")
            ref = result.context["reference_set"][-1]
            self.assertEqual(ref["path"], "templates/charts/box_plot_chart.svg")
            self.assertEqual(len(ref["sha256"]), 64)
            self.assertIn(SCRIPTS_DIR.parent / ref["path"], result.inputs)

            _write_project(project, "## page_visualizations\n- P01: chart/word_cloud")
            result = page_context.build_page_context(project, "P01")
            self.assertEqual(result.context["reference_set"][-1]["generator"], {
                "tool": "diagram_fragment_svg.py", "kind": "wordcloud",
            })
            self.assertEqual({p.name for p in result.inputs}, {"spec_lock.md", "design_spec.md"})

            _write_project(project, "## page_charts\n- P01: process_flow")
            result = page_context.build_page_context(project, "P01")
            self.assertEqual(result.context["page_context"]["structure_intent"], "process_flow")
            self.assertNotIn("visualization", result.context["page_context"])
            self.assertEqual(len(result.context["reference_set"]), 1)


class GeneratorCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        self.generator = {"capability": "line", "axes": ["x", "y"]}
        for family in ("charts", "tables"):
            (self.project / family).mkdir()
        self._write_chart(kind="visualization-generator", generator=self.generator)
        table = {"summary": "Pick for records.", "generator": {"capability": "grid"}}
        (self.project / "tables/tables_index.json").write_text(
            json.dumps({"tables": {"record_table": table}}), encoding="utf-8"
        )
        templates = patch.object(catalog, "_TEMPLATES_DIR", self.project)
        templates.start()
        self.addCleanup(templates.stop)

    def _write_chart(self, **fields: object) -> None:
        payload = {
            "charts": {"line_chart": {"summary": "Pick for trend over time.", **fields}},
            "aliases": {"old_line": "line_chart", "record_table": "line_chart"},
        }
        (self.project / "charts/charts_index.json").write_text(
            json.dumps(payload), encoding="utf-8"
        )

    def test_generator_resolution_and_legacy_alias(self) -> None:
        self.assertFalse((self.project / "charts/line_chart.svg").exists())
        entry = resolve_visualization_reference("chart/line_chart")
        self.assertEqual(entry.kind, "visualization-generator")
        self.assertEqual(entry.generator, self.generator)
        self.assertIsNone(entry.path)
        self.assertEqual(entry, resolve_visualization_reference("old_line", allow_legacy_bare=True))
        table = resolve_visualization_reference("table/record_table")
        self.assertEqual(table.kind, "visualization-generator")
        self.assertIsNone(table.path)
        with self.assertRaisesRegex(VisualizationCatalogError, "ambiguous"):
            resolve_visualization_reference("record_table", allow_legacy_bare=True)

    def test_recall_validate_brief_and_semantic_fallback(self) -> None:
        reference = "chart/line_chart"
        stream = io.StringIO()
        with redirect_stdout(stream):
            self.assertEqual(visualization_recall.main(["validate", reference]), 0)
        valid = json.loads(stream.getvalue())["valid"][0]
        result = visualization_recall.recall_candidates(
            "P01", ["line"], 3, force_semantic_fallback=True,
        )
        candidate = result["candidates"][0]
        fallback = result["semantic_fallback"]["catalog"][reference]
        for payload in (valid, candidate, fallback):
            self.assertEqual(payload["kind"], "visualization-generator")
            self.assertEqual(payload["generator"], self.generator)
            self.assertNotIn("path", payload)
        brief = visualization_recall.recall_candidates("P01", ["line"], 3, brief=True)
        self.assertEqual(brief["candidates"][0], [reference, candidate["score"], valid["kind"]])

    def test_lock_and_context_project_generator_without_a_file(self) -> None:
        for section, value, reference in (
            ("page_visualizations", "chart/line_chart", "chart/line_chart"),
            ("page_visualizations", "table/record_table", "table/record_table"),
            ("page_charts", "old_line", "chart/line_chart"),
        ):
            with self.subTest(value=value):
                _write_project(self.project, f"## {section}\n- P01: {value}")
                errors, _ = project_specs.validate_project_artifacts(
                    self.project, include_design=False
                )
                self.assertEqual(errors, [])
                result = page_context.build_page_context(self.project, "P01")
                output, _ = page_context.render_page_context(result)
                context = json.loads(output)
                self.assertEqual(context["page_context"]["visualization"], reference)
                family, key = reference.split("/")
                self.assertEqual(context["reference_set"][-1], {
                    "family": family, "key": key, "kind": "visualization-generator",
                    "reference": reference,
                    "generator": self.generator if family == "chart" else {"capability": "grid"},
                })
                self.assertEqual(
                    {p.name for p in result.inputs}, {"spec_lock.md", "design_spec.md"}
                )

    def test_lock_rejects_overlapping_mappings(self) -> None:
        _write_project(self.project, (
            "## page_visualizations\n- P01: chart/line_chart\n## page_charts\n- P01: old_line"
        ))
        with self.assertRaisesRegex(page_context.PageContextError, "declared in both"):
            page_context.build_page_context(self.project, "P01")

    def test_missing_svg_still_fails_lock_validation(self) -> None:
        self._write_chart()
        _write_project(self.project, "## page_visualizations\n- P01: chart/line_chart")
        errors, _ = project_specs.validate_project_artifacts(self.project, include_design=False)
        self.assertTrue(any("has no SVG asset" in error for error in errors), errors)

    def test_corrupt_builtin_generators_fail_validate_lock_and_page_context(self) -> None:
        data = {"tool": "data_visual_svg.py"}
        diagram = {"tool": "diagram_fragment_svg.py"}
        for reference, generator in (
            ("chart/line_chart", {"type": "line_chart"}),
            ("chart/word_cloud", {"kind": "wordcloud"}),
            ("chart/line_chart", data),
            ("chart/line_chart", dict(data, type="line_chrat")),
            ("chart/line_chart", dict(data, type="record_table")),
            ("chart/line_chart", dict(data, type="area_chart")),
            ("chart/word_cloud", diagram),
            ("chart/word_cloud", dict(diagram, kind="wordclod")),
            ("chart/word_cloud", dict(diagram, kind="cycle")),
            ("table/record_table", dict(diagram, kind="wordcloud")),
            ("table/record_table", dict(data, type="line_chart")),
        ):
            with self.subTest(reference=reference, generator=generator):
                family, key = reference.split("/")
                index = self.project / f"{family}s/{family}s_index.json"
                original = index.read_text(encoding="utf-8")
                entry = {"summary": "Pick for testing.", "generator": generator}
                index.write_text(json.dumps({f"{family}s": {key: entry}}), encoding="utf-8")
                stream = io.StringIO()
                with redirect_stdout(stream), redirect_stderr(io.StringIO()):
                    self.assertEqual(visualization_recall.main(["validate", reference]), 1)
                self.assertEqual(json.loads(stream.getvalue()), {"valid": [], "invalid": [reference]})
                _write_project(self.project, f"## page_visualizations\n- P01: {reference}")
                errors, _ = project_specs.validate_project_artifacts(self.project, include_design=False)
                self.assertTrue(any("generator" in error and reference in error for error in errors), errors)
                with self.assertRaisesRegex(page_context.PageContextError, "generator"):
                    page_context.build_page_context(self.project, "P01")
                index.write_text(original, encoding="utf-8")

    def test_registry_rejects_invalid_or_conflicting_kinds(self) -> None:
        for fields in (
            {"kind": "legacy-structure-intent"},
            {"kind": "visualization-generator"},
            {"kind": "visualization-svg", "generator": self.generator},
            {"generator": self.generator, "path": "line_chart.svg"},
            {"generator": {}},
            {"generator": "line"},
        ):
            with self.subTest(fields=fields), self.assertRaises(VisualizationCatalogError):
                self._write_chart(**fields)
                catalog.load_visualization_catalog()
