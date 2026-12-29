#!/usr/bin/env python3
"""
PPT Master - Visualization Recall Regression Tests

Check bilingual intent ranking, diagnostic output and strict reference validation.

Usage:
    python3 -m unittest tests.test_visualization_recall

Examples:
    python3 -m unittest tests.test_visualization_recall.VisualizationRecallTests

Dependencies:
    Standard library and local PPT Master scripts.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import visualization_recall as recall  # noqa: E402
from visualization_matching import score_candidate  # noqa: E402


_MAIN_CASES = (
    ("季度趋势/柱状图/折线图", "chart/line_chart"),
    ("双轴/成本/出货量", "chart/dual_axis_line_chart"),
    ("对比/套餐/价格表", "table/comparison_matrix"),
    ("漏斗/转化/流失", "chart/funnel_chart"),
    ("占比/分布/饼图", "chart/pie_chart"),
    ("时间线/甘特图/工期", "chart/gantt_chart"),
    ("财务/指标/评分表", "table/metric_table"),
    ("dual axis/cost/shipments", "chart/dual_axis_line_chart"),
    ("comparison/plans/pricing table", "table/comparison_matrix"),
    ("funnel/conversion/drop-off", "chart/funnel_chart"),
    ("share/distribution/pie", "chart/pie_chart"),
    ("timeline/gantt/duration", "chart/gantt_chart"),
    ("financial/scorecard/table", "table/metric_table"),
    ("dumbbell/comparison/before vs after", "chart/dumbbell_chart"),
    ("grouped bar/quarterly/sales", "chart/grouped_bar_chart"),
)


def _invoke(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = recall.main(list(args))
    return code, out.getvalue(), err.getvalue()


def _args(query: str) -> list[str]:
    return ["recall", "--page", "P04", *(v for tag in query.split("/") for v in ("--tag", tag))]


class VisualizationRecallTests(unittest.TestCase):
    def _recall(self, query: str, *flags: str) -> dict:
        code, out, err = _invoke(*_args(query), *flags)
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)

    def test_bilingual_queries(self) -> None:
        for query, expected in _MAIN_CASES:
            with self.subTest(query=query):
                result = self._recall(query)
                self.assertEqual(result["candidates"][0]["reference"], expected)
        dual = self._recall("dual axis/cost/shipments")["candidates"][0]
        self.assertEqual(dual["matched_tags"], ["dual axis", "cost", "shipments"])
        metric = self._recall("financial/scorecard/table")["candidates"][0]
        self.assertEqual(metric["matched_tags"], ["financial", "scorecard"])

    def test_business_terms_and_ordinary_trends(self) -> None:
        for query, expected in (
            ("pricing/subscription/plans", "table/comparison_matrix"),
            ("monthly/revenue/trend", "chart/line_chart"),
            ("clustered/columns/sales", "chart/grouped_bar_chart"),
            ("bar/line/combo", "chart/dual_axis_line_chart"),
            ("line/trend/quarterly", "chart/line_chart"),
            ("trend", "chart/line_chart"),
        ):
            with self.subTest(query=query):
                top, *others = self._recall(query)["candidates"]
                self.assertEqual(top["reference"], expected)
                self.assertTrue(all(top["score"] > item["score"] for item in others))
        annual = self._recall("annual/report/table")
        self.assertEqual((annual["confidence"], annual["candidates"]), ("none", []))

    def test_mixed_language_and_normalized_duplicates(self) -> None:
        result = self._recall("conversion/销售转化漏斗/流失/ＣＯＮＶＥＲＳＩＯＮ")
        self.assertEqual(result["semantic_tags"], ["conversion", "销售转化漏斗", "流失"])
        self.assertEqual(result["candidates"][0]["reference"], "chart/funnel_chart")
        full = self._recall("ＤＵＡＬ－ＡＸＩＳ/成本")
        self.assertEqual(full["candidates"][0]["reference"], "chart/dual_axis_line_chart")
        self.assertEqual(self._recall("trend/ＴＲＥＮＤ"), self._recall("trend"))

    def test_compound_structures_and_business_phrases(self) -> None:
        for query, expected in (
            ("bar/grouped/sales", "grouped_bar_chart"),
            ("stacked/bar/composition", "stacked_bar_chart"),
            ("stacked/area/chart", "stacked_area_chart"),
            ("box/plot/distribution", "box_plot_chart"),
            ("monthly revenue", "line_chart"),
            ("compare/prices/subscriptions", "comparison_matrix"),
        ):
            with self.subTest(query=query):
                self.assertEqual(self._recall(query)["candidates"][0]["key"], expected)

    def test_dual_axis_line_outranks_an_embedded_line_match(self) -> None:
        candidates = self._recall("双轴折线图")["candidates"]
        scores = {item["key"]: item["score"] for item in candidates}
        self.assertEqual(candidates[0]["key"], "dual_axis_line_chart")
        self.assertGreater(scores["dual_axis_line_chart"], scores["line_chart"])
        self.assertEqual(self._recall("折线图")["candidates"][0]["key"], "line_chart")

    def test_chart_and_table_intents_beyond_the_main_queries(self) -> None:
        cases = {
            "面积图": "area_chart", "堆叠面积图": "stacked_area_chart",
            "柱状图": "column_chart", "横条图": "horizontal_bar_chart",
            "分组柱状图": "grouped_bar_chart", "堆叠条形图": "stacked_bar_chart",
            "环形图": "donut_chart", "环状图": "donut_chart", "复合饼图": "pie_of_pie_chart",
            "复合条饼图": "bar_of_pie_chart", "瀑布图": "waterfall_chart",
            "雷达图": "radar_chart", "散点图": "scatter_chart", "气泡图": "bubble_chart",
            "热力图": "heatmap_chart", "桑基图": "sankey_chart", "矩形树图": "treemap_chart",
            "旭日图": "sunburst_chart", "箱线图": "box_plot_chart", "直方图": "histogram_chart",
            "帕累托图": "pareto_chart", "子弹图": "bullet_chart", "蝴蝶图": "butterfly_chart",
            "仪表盘": "gauge_chart", "进度条": "progress_bar_chart", "Ｋ线图": "stock_chart",
            "词云": "word_cloud", "四象限": "matrix_2x2", "明细表": "record_table",
            "财务报表": "hierarchical_table", "功能对比": "feature_matrix", "评分矩阵": "rating_matrix",
        }
        for query, key in cases.items():
            with self.subTest(query=query):
                self.assertEqual(self._recall(query)["candidates"][0]["key"], key)
        for reference, entry in recall.load_catalog().items():
            with self.subTest(reference=reference):
                self.assertEqual(self._recall(entry.key)["candidates"][0]["reference"], reference)

    def test_tag_bounds_and_unrelated_words(self) -> None:
        self.assertEqual(len(self._recall("图/表/pick/matrix/chart/table/diagram/图表")["semantic_tags"]), 8)
        for query in ("", "trend/ ", "???", "a/b/c/d/e/f/g/h/i"):
            with self.subTest(query=query):
                code, out, err = _invoke(*_args(query))
                self.assertEqual((code, out), (2, ""))
                self.assertIn("1-8", err)
        for query in ("chart/table/pick/matrix/diagram/图/表", "airline/bargain/piece", "无关词语", "mask 线"):
            with self.subTest(query=query):
                self.assertEqual(self._recall(query)["candidates"], [])

    def test_skip_excludes_conflicts_without_penalizing_alternative_names(self) -> None:
        summary = "Pick for continuous values. Skip if different units (use dual_axis_line_chart)."
        positive = score_candidate("line_chart", summary, ["line"])
        self.assertEqual(positive, score_candidate("line_chart", "Pick for continuous values.", ["line"]))
        self.assertEqual(score_candidate("line_chart", summary, ["dual axis"]), (0, []))
        score, tags = score_candidate("line_chart", summary, ["line", "different units"])
        self.assertLess(score, positive[0])
        self.assertEqual(tags, ["line"])
        score, tags = score_candidate("example", "Pick for series and values.", ["series", "value", "sery", "valu"])
        self.assertEqual(tags, ["series", "value"])

    def test_skip_phrase_outweighs_signals_but_preserves_pick_evidence(self) -> None:
        condition = "milestones without duration"
        result = self._recall(condition, "--brief")
        self.assertEqual(result, {"confidence": "none", "candidates": []})
        gantt = self._recall("project schedule/duration/" + condition)["candidates"][0]
        self.assertEqual(gantt["reference"], "chart/gantt_chart")
        self.assertEqual(gantt["matched_tags"], ["project schedule", "duration"])
        baseline = self._recall("project schedule/duration")["candidates"][0]
        self.assertLess(gantt["score"], baseline["score"])
        self.assertEqual(self._recall("running total")["candidates"][0]["key"], "waterfall_chart")
        self.assertNotIn("waterfall_chart", [c["key"] for c in self._recall("no running total")["candidates"]])
        shared = "Pick for duration and dependencies. Skip if duration or milestones."
        self.assertEqual(score_candidate("gantt_chart", shared, ["duration"]), (10, ["duration"]))

    def test_ambiguous_matches_and_fallback(self) -> None:
        self.assertEqual(self._recall("line")["confidence"], "high")
        self.assertEqual(self._recall("line/pie")["confidence"], "low")
        self.assertFalse(self._recall("unknown")["no_template_match"]["allowed"])
        review = self._recall("unknown", "--family", "table", "--semantic-fallback")
        self.assertTrue(review["no_template_match"]["allowed"])
        catalog = review["semantic_fallback"]["catalog"]
        self.assertEqual(len(catalog), 6)
        self.assertEqual(set(catalog["table/metric_table"]), {"family", "key", "path", "summary"})
        self.assertEqual(set(catalog["table/record_table"]), {
            "family", "key", "kind", "generator", "summary",
        })

    def test_brief_matches_default_ranking_and_reduces_output(self) -> None:
        verbose_size = brief_size = 0
        for query, _ in _MAIN_CASES:
            with self.subTest(query=query):
                args = _args(query)
                _, verbose, _ = _invoke(*args)
                _, brief, _ = _invoke(*args, "--brief")
                verbose_size += len(verbose)
                brief_size += len(brief)
                default = json.loads(verbose)
                self.assertEqual(set(default), {
                    "page", "family_filter", "semantic_tags", "confidence", "candidates", "no_template_match",
                })
                for item in default["candidates"]:
                    resolution = {"kind", "generator"} if "generator" in item else {"path"}
                    self.assertEqual(set(item), resolution | {
                        "family", "key", "reference", "summary", "score", "matched_tags",
                    })
                self.assertEqual(json.loads(brief), {
                    "confidence": default["confidence"],
                    "candidates": [
                        [item["reference"], item["score"], item.get("kind", "visualization-svg")]
                        for item in default["candidates"]
                    ],
                })
        self.assertLess(brief_size, verbose_size * 0.15)

    def test_validate_bare_key_reports_family_grammar_and_examples(self) -> None:
        code, out, err = _invoke("validate", "column_chart")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), {"valid": [], "invalid": ["column_chart"]})
        self.assertIn("'column_chart' must use canonical family/key grammar", err)
        self.assertIn("chart/column_chart", err)
        self.assertIn("table/record_table", err)
        self.assertNotIn("no-template-match", err)
        self.assertIn("no-template-match", _invoke("validate", "column_chart", "chart/unknown")[2])
        self.assertEqual(_invoke("validate", "--family", "chart", "column_chart"),
                         _invoke("validate", "chart/column_chart"))

    def test_validate_never_discards_invalid_identifiers(self) -> None:
        code, out, err = _invoke("validate", "中文")
        self.assertEqual(code, 1)
        self.assertTrue(err)
        self.assertEqual(json.loads(out), {"valid": [], "invalid": ["中文"]})
        code, out, _ = _invoke("validate", "chart/line_chart", "chart/line-chart", "中文")
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertEqual(result["invalid"], ["chart/line-chart", "中文"])
        self.assertEqual([item["reference"] for item in result["valid"]], ["chart/line_chart"])
        code, out, _ = _invoke("validate", "", "!!!", "ｃｈａｒｔ/line_chart")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["invalid"], ["", "!!!", "ｃｈａｒｔ/line_chart"])

    def test_validate_deduplicates_only_equivalent_identifiers(self) -> None:
        code, out, _ = _invoke(
            "validate", "chart/stock_chart", "CHART/STOCK_CHART", " chart/stock_chart ",
            "chart/ſtock_chart", "chart/stocK_chart",
        )
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertEqual([entry["key"] for entry in result["valid"]], ["stock_chart"])
        self.assertCountEqual(result["invalid"], ["chart/ſtock_chart", "chart/stocK_chart"])

    def test_legacy_bare_and_wrapper(self) -> None:
        inputs = ["comparison_table", "process_flow", "project_schedule_table"]
        self.assertEqual(_invoke("validate", *inputs)[0], 1)
        code, out, _ = _invoke("validate", "--legacy-bare", *inputs)
        self.assertEqual(code, 0)
        self.assertEqual({v["key"] for v in json.loads(out)["valid"]},
                         {"comparison_matrix", "process_flow", "gantt_chart"})
        self.assertEqual(_invoke("validate", "--legacy-bare", "structure/process_flow")[0], 1)
        script = [sys.executable, str(SCRIPTS_DIR / "chart_recall.py")]
        check = subprocess.run([*script, "validate", *inputs], capture_output=True, check=True)
        validated = json.loads(check.stdout)
        self.assertEqual(validated["valid"], inputs)
        self.assertEqual(validated["resolved"][1], {
            "input": "process_flow", "key": "process_flow",
            "family": "structure", "kind": "legacy-structure-intent",
        })
        ranked = subprocess.run([*script, *_args("time series/revenue/trend")], capture_output=True, check=True)
        result = json.loads(ranked.stdout)
        self.assertNotIn("family_filter", result)
        self.assertEqual(result["candidates"][0]["key"], "line_chart")
        self.assertEqual(set(result["candidates"][0]), {
            "key", "summary", "kind", "generator", "score", "matched_tags",
        })

    def test_both_recall_clis_distinguish_generator_and_svg_candidates(self) -> None:
        for script in ("chart_recall.py", "visualization_recall.py"):
            with self.subTest(script=script):
                result = subprocess.run(
                    [sys.executable, str(SCRIPTS_DIR / script), "recall", "--page", "P03",
                     "--tag", "time series", "--tag", "three metrics", "--tag", "direction over time"],
                    capture_output=True, check=True,
                )
                candidates = json.loads(result.stdout)["candidates"]
                first = candidates[0]
                self.assertEqual(first["key"], "line_chart")
                self.assertEqual(first["kind"], "visualization-generator")
                self.assertEqual(first["generator"], {"tool": "data_visual_svg.py", "type": "line_chart"})
                self.assertNotIn("path", first)
                svg = next(candidate for candidate in candidates if "path" in candidate)
                self.assertNotIn("generator", svg)
                self.assertTrue((SCRIPTS_DIR.parent / svg["path"]).is_file())
