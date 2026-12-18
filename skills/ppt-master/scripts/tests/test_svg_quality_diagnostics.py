#!/usr/bin/env python3
"""PPT Master - Quality diagnostics and mechanical repair regressions

Exercise the public checker and compare pre- and post-repair receipts.

Usage:
    python3 -m unittest tests.test_svg_quality_diagnostics

Examples:
    python3 -m unittest tests.test_svg_quality_diagnostics.QualityDiagnosticsTests

Dependencies:
    Standard library and the local checker.
"""

import hashlib
import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_quality_checker import main  # noqa: E402
from svg_to_pptx.drawingml.text_properties import resolve_project_font_sizes  # noqa: E402


_LABELS = (
    '<g id="lead" data-pptx-bounds="10 10 60 12" font-size="24" fill="#112233">'
    '<text id="one" x="15" y="42" font-size="24" fill="#112233">Growth &amp; costs</text>'
    '<text id="two" x="16" y="43" font-size="24" fill="#112233">Second line</text></g>'
    '<g id="end" data-pptx-bounds="1200 650 80 70">'
    '<text id="off" x="1260" y="700" font-size="24">Outside</text></g>'
)
_TABLE = (
    '<g id="grid" data-pptx-replace-with="table" data-pptx-bounds="0 100 200 80" '
    'data-pptx-fallback-sha256="' + '0' * 64 + '">'
    '<metadata type="application/json"><![CDATA[{"schema":"ppt-master.semantic-table.v2",'
    '"x":0,"y":100,"width":200,"height":80,"column_widths":[1,1],"rows":[["A","B"]]}]]></metadata>'
    '<text x="10" y="140">B</text><text x="110" y="140">A</text></g>'
)
_CHART = (
    '<g id="sales" data-pptx-replace-with="chart" data-pptx-bounds="300 200 400 200" '
    'data-pptx-fallback-sha256="' + '1' * 64 + '">'
    '<metadata type="application/json">{"type":"bar","categories":["A","B"],'
    '"series":[{"name":"Sales","values":[1]}]}</metadata>'
    '<rect x="320" y="250" width="100" height="50"/></g>'
)


class QualityDiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        self.page = self.project / "svg_output" / "01.svg"
        self.page.parent.mkdir()

    def _write(self, body, name="01.svg"):
        path = self.page.with_name(name)
        path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            f'lang="en-US" font-family="Arial">{body}</svg>', encoding="utf-8",
        )
        return path

    def _run(self, *options, expected=1):
        log = io.StringIO()
        args = ["svg_quality_checker.py", str(self.project), *options]
        with patch.object(sys, "argv", args), redirect_stdout(log), redirect_stderr(log):
            with self.assertRaises(SystemExit) as exit_code:
                main()
        self.assertEqual(exit_code.exception.code, expected, log.getvalue())
        return log.getvalue()

    def _report(self, *options, expected=1):
        log = self._run("--canonical-authoring", "--json", *options, expected=expected)
        report = self.project / "validation" / "svg_quality_report.json"
        data = json.loads(report.read_text(encoding="utf-8"))
        for name, severity in (("blocking", "error"), ("introduced", "warning")):
            self.assertCountEqual(
                [f["message"] for f in data["diagnostics"] if f["severity"] == severity],
                [f["message"] for f in data["categories"][name]["issues"]],
            )
        for item in data["diagnostics"]:
            self.assertIn(item["severity"], {"error", "warning"})
            self.assertIn(item["repair_kind"], {"mechanical_auto", "layout_decision", "semantic_decision"})
            self.assertIsInstance(item["metrics"], dict)
            self.assertEqual(len(item["fix_hint"].splitlines()), 1)
            self.assertTrue({"page", "element_id", "group_id", "rule", "message"} <= item.keys())
        return data, log

    def test_geometry_metrics_and_marker_locations(self) -> None:
        self._write(
            _LABELS + '<g id="links" data-pptx-bounds="10 100 200 50">'
            '<line id="edge" x1="10" y1="110" x2="190" y2="120" '
            'stroke="#112233" marker-end="url(#missing)"/></g>'
        )
        data, log = self._report()
        findings = {item["rule"]: item for item in data["diagnostics"]}
        overflow = findings["text_bounds_overflow"]
        self.assertEqual(overflow["group_id"], "lead")
        self.assertIn(overflow["element_id"], ("one", "two"))
        self.assertEqual(overflow["page"], self.page.name)
        self.assertIn("data-pptx-bounds", overflow["fix_hint"])
        metrics = overflow["metrics"]
        self.assertEqual((metrics["declared_right"], metrics["declared_bottom"]), (70, 22))
        self.assertGreater(metrics["actual_right"], 70)
        self.assertGreater(metrics["actual_bottom"], 22)
        self.assertEqual(metrics["minimum_required_width"], math.ceil(metrics["actual_right"] - 10))
        self.assertEqual(metrics["minimum_required_height"], math.ceil(metrics["actual_bottom"] - 10))
        collision = findings["text_overlap"]
        self.assertGreater(collision["metrics"]["overlap_px"], 0)
        self.assertIn("x/y", collision["fix_hint"])
        self.assertIn("[text_overlap|layout_decision]", log)
        canvas = findings["text_canvas_overflow"]
        self.assertEqual((canvas["element_id"], canvas["group_id"]), ("off", "end"))
        self.assertEqual(canvas["metrics"]["declared_right"], 1280)
        marker = findings["line_end_marker"]
        self.assertEqual((marker["element_id"], marker["group_id"]), ("edge", "links"))
        self.assertIn("url(#id)", marker["fix_hint"])
        self.assertIn('orient="auto-start-reverse"', marker["fix_hint"])
        self.assertIn("[line_end_marker|semantic_decision]", self._run())

    def test_source_is_a_derivation_parent_not_a_placed_resource(self) -> None:
        self._write('<image href="../images/base.png" width="100" height="100"/>')
        (self.project / "design_spec.md").write_text(
            "## VIII. Image Resource List\n| Filename | Type | Acquire Via | Status | Reference |\n"
            "|---|---|---|---|---|\n| base.png | Source | web | Downloaded | original |\n",
            encoding="utf-8",
        )
        (self.project / "spec_lock.md").write_text(
            "## images\n- source: images/base.png | source=web | crop=adaptive\n", encoding="utf-8",
        )
        data, log = self._report("--fix-mechanical")
        findings = {item["rule"]: item for item in data["diagnostics"]}
        self.assertIn("spec_lock.md", findings["source_in_lock"]["fix_hint"])
        self.assertIn("href", findings["source_referenced"]["fix_hint"])
        self.assertIn("Derived from", findings["source_without_derivative"]["fix_hint"])
        self.assertIn("[source_in_lock|semantic_decision]", log)

    def test_anonymous_elements_do_not_claim_a_container_or_missing_reference_id(self) -> None:
        self._write(
            '<g id="heading" data-pptx-bounds="10 10 40 20">'
            '<text x="35" y="39" font-size="24">This is text</text>'
            '<line x2="190" y2="120" stroke="#112233" marker-end="url(#missing)"/></g>'
        )
        data, _ = self._report("--quick-generate")
        findings = {d["rule"]: d for d in data["diagnostics"]}
        self.assertIsNone(findings["text_bounds_overflow"]["element_id"])
        self.assertEqual(findings["text_bounds_overflow"]["group_id"], "heading")
        self.assertIsNone(findings["line_end_marker"]["element_id"])

    def test_fix_preserves_real_failures_text_geometry_fonts_and_native_data(self) -> None:
        self._write(_LABELS + _TABLE + _CHART)
        original = self.page.read_bytes()
        before, _ = self._report("--quick-generate")
        self.assertEqual(self.page.read_bytes(), original)
        styles = next(d for d in before["diagnostics"] if d["rule"] == "redundant_inherited_styles")
        self.assertEqual(styles["repair_kind"], "mechanical_auto")
        self.assertIn("--fix-mechanical", styles["fix_hint"])
        after, log = self._report("--quick-generate", "--fix-mechanical")
        self.assertIn("1/1 SVG file(s) changed", log)
        updated = self.page.read_bytes()
        self.assertNotEqual(updated, original)
        self.assertIn((_TABLE + _CHART).encode(), updated)
        self.assertEqual(after["files"][0]["source_sha256"], hashlib.sha256(updated).hexdigest())
        self.assertEqual(before["categories"]["blocking"], after["categories"]["blocking"])
        findings = {item["rule"]: item for item in after["diagnostics"]}
        errors = [d for d in after["diagnostics"] if d["severity"] == "error"]
        for rule in ("native_chart_metadata", "native_table_metadata", "text_overlap", "text_bounds_overflow"):
            self.assertIn(rule, {d["rule"] for d in errors})
        mismatch = next(d for d in errors if "series values must match categories" in d["message"])
        self.assertEqual(mismatch["metrics"], {"series_index": 0, "actual_count": 1, "expected_count": 2})
        self.assertIn("series", findings["native_chart_metadata"]["fix_hint"])
        cell = findings["native_table_cell_attribution"]
        self.assertEqual(cell["group_id"], "grid")
        self.assertEqual(cell["severity"], "warning")
        self.assertEqual(cell["metrics"], {"row": 1, "column": 1})
        self.assertIn("column_widths", cell["fix_hint"])
        self.assertIn("text-anchor", cell["fix_hint"])

        def content(payload):
            root = ET.fromstring(payload)
            sizes = resolve_project_font_sizes(root)
            geometry = ("x", "y", "dx", "dy", "width", "height", "transform", "data-pptx-bounds")
            return [(node.tag, node.text, node.tail, sizes.get(id(node)),
                     tuple(node.get(name) for name in geometry)) for node in root.iter()]

        self.assertEqual(content(original), content(updated))
        self.assertIn("0/1 SVG file(s) changed", self._run("--fix-mechanical", "--canonical-authoring"))
        self.assertEqual(self.page.read_bytes(), updated)

    def test_fix_obeys_selected_roster_and_keeps_final_receipt_separate(self) -> None:
        body = (
            '<g id="heading" data-pptx-bounds="0 0 300 100" fill="#123456">'
            '<text x="10" y="60" font-size="24" fill="#123456">Text</text></g>'
        )
        self._write(body)
        second = self._write(body, "02.svg")
        original = second.read_bytes()
        for flag in ("--roundtrip", "--template-mode"):
            self._run("--fix-mechanical", flag)
        self._run("--fix-mechanical", "--json-output", expected=2)
        self._run("--fix-mechanical", "--json-output", str(self.page))
        self._run("--fix-mechanical", "--typo", expected=2)
        self._run("--fix-mechanical", "--help", expected=0)
        self.assertEqual(self.page.read_bytes(), original)
        self._run("--quick-generate", "--stage", "page", "--page", second.name,
                  "--json", "--fix-mechanical", expected=0)
        self.assertEqual(self.page.read_bytes(), original)
        self.assertEqual(second.read_bytes().count(b'fill="#123456"'), 1)
        self.assertTrue((self.project / "validation/svg_quality_page_report.json").exists())
        self.assertFalse((self.project / "validation/svg_quality_report.json").exists())
        report, _ = self._report("--quick-generate", "--fix-mechanical", expected=0)
        self.assertFalse(any(d["repair_kind"] == "mechanical_auto" for d in report["diagnostics"]))

    def test_first_page_and_early_never_overwrite_final_or_follow_symlinks(self) -> None:
        body = '<g id="title" fill="#112233"><text x="50" y="50" fill="#112233">Text</text></g>'
        self._write(body)
        second = self._write(body, "02.svg")
        original = self.page.read_bytes()
        flags = ("--fix-mechanical", "--quick-generate", "--json")
        log = self._run(*flags, "--stage=first-page", expected=0)
        self.assertIn("1/1 SVG file(s) changed", log)
        self.assertEqual(second.read_bytes(), original)
        log = self._run(*flags, "--stage", "early", expected=0)
        self.assertIn("1/2 SVG file(s) changed", log)
        self.assertEqual(second.read_bytes(), self.page.read_bytes())
        reports = self.project / "validation"
        self.assertFalse((reports / "svg_quality_report.json").exists())
        try:
            (reports / "svg_quality_report.json").symlink_to(self.page)
        except OSError as exc:
            self.skipTest(str(exc))
        self._write(body)
        self._run(*flags)
        self.assertEqual(self.page.read_bytes(), original)
