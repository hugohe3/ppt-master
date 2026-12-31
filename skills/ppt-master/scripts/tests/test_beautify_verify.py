#!/usr/bin/env python3
"""Verify Beautify's per-slide text and chart values through the API and CLI.

Usage:
    python3 -m unittest tests.test_beautify_verify

Dependencies:
    python-pptx and the script runtime dependencies.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pptx import Presentation
from pptx.chart.data import BubbleChartData, ChartData, XyChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import beautify_inventory  # noqa: E402
from pptx_ooxml.analyzer import analyze_pptx  # noqa: E402


def _text(shapes, text: str, x: float = 1, y: float = 1) -> None:
    shapes.add_textbox(Inches(x), Inches(y), Inches(3), Inches(1)).text = text


def _chart(shapes, title: str, series: dict[str, list[float]], categories=("Jan", "Feb")) -> None:
    data = ChartData()
    data.categories = categories
    for name, values in series.items():
        data.add_series(name, values)
    chart = shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(7), Inches(4), data,
    ).chart
    if title:
        chart.has_title = True
        chart.chart_title.text_frame.text = title


class BeautifyVerifyTests(unittest.TestCase):
    @staticmethod
    def _table(shapes, rows):
        table = shapes.add_table(
            len(rows), len(rows[0]), Inches(1), Inches(1), Inches(5), Inches(2),
        ).table
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                table.cell(r, c).text = text
        return table

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = Presentation()
        self.export = Presentation()
        self.before = self.source.slides.add_slide(self.source.slide_layouts[6]).shapes
        self.after = self.export.slides.add_slide(self.export.slide_layouts[6]).shapes

    def _inventory(self) -> dict:
        source = self.root / "source.pptx"
        self.source.save(source)
        return beautify_inventory.build_inventory(analyze_pptx(source), {})

    def _verify(self, expected: bool, inventory: dict | None = None) -> tuple[dict, str]:
        if inventory is None:
            inventory = self._inventory()
        inventory_path = self.root / "inventory.json"
        inventory_path.write_text(json.dumps(inventory), encoding="utf-8")
        exported = self.root / "export.pptx"
        self.export.save(exported)
        rows, clean = beautify_inventory.verify_against_export(inventory, exported)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exit_code = beautify_inventory.main([str(inventory_path), "--verify", str(exported)])
        self.assertEqual(clean, expected, output.getvalue())
        self.assertEqual(exit_code, 0 if expected else 1, output.getvalue())
        return rows[0], output.getvalue()

    def test_changed_native_value_reports_source_and_export_values(self) -> None:
        _chart(self.before, "Budget", {"Sales": [314, 10]})
        _chart(self.after, "Budget", {"Sales": [315, 10]})
        row, output = self._verify(False)
        self.assertEqual(row["added_chars"], 0)
        self.assertTrue(row["chart_value_mismatches"])
        for value in ("314", "315"):
            self.assertIn(value, " ".join(row["chart_value_mismatches"]))
            self.assertIn(value, output)

    def test_numeric_equivalence_and_reordered_charts_and_series(self) -> None:
        _chart(self.before, "North", {"Sales": [314, 10], "Cost": [8, 9]})
        _chart(self.before, "South", {"Sales": [7, 6]})
        _chart(self.after, "South", {"Sales": [7, 6]})
        _chart(self.after, "North", {"Cost": [8, 9], "Sales": [314, 10]})
        inventory = self._inventory()
        inventory["slides"][0]["charts"][0]["series"][0]["values"] = ["314", 10.0]
        row, _ = self._verify(True, inventory)
        self.assertEqual(row["chart_value_mismatches"], [])
        self.assertEqual(row["unverified_chart_values"], 0)

    def test_mixed_shape_chart_and_native_chart_are_checked_individually(self) -> None:
        _chart(self.before, "North", {"Sales": [1, 2]})
        _chart(self.before, "South", {"Sales": [1, 2]})
        _chart(self.after, "North", {"Sales": [1, 2]})
        shape_chart = self.after.add_group_shape()
        for label in ("South", "Sales", "Jan", "Feb", "100"):
            _text(shape_chart.shapes, label)
        row, _ = self._verify(True)
        self.assertEqual(row["missing"], [])
        self.assertEqual(row["chart_value_mismatches"], [])
        self.assertEqual(row["unverified_chart_values"], 1)
        inventory = self._inventory()
        inventory["slides"][0]["charts"][0]["series"][0]["values"][0] = 99
        row, output = self._verify(False, inventory)
        self.assertIn("expected 99, got 1", output)
        self.assertEqual(row["unverified_chart_values"], 1)

    def test_missing_shape_chart_cannot_borrow_native_chart_labels(self) -> None:
        _chart(self.before, "North", {"Sales": [1, 2]})
        _chart(self.before, "South", {"Sales": [1, 2]})
        _chart(self.after, "North", {"Sales": [1, 2]})
        _text(self.after, "South")
        row, output = self._verify(False)
        self.assertEqual(row["unverified_chart_values"], 0)
        self.assertIn("missing shape text", output)

    def test_mixed_charts_with_identical_points_use_the_surviving_axis_title(self) -> None:
        for shapes, title, unit in ((self.before, "South", "Units"), (self.before, "North", "USD"),
                                    (self.after, "", "USD")):
            _chart(shapes, title, {"Sales": [1, 2]})
            axis = shapes[-1].chart.value_axis
            axis.has_title = True
            axis.axis_title.text_frame.text = unit
        _text(self.after, "North")
        for label in ("South", "Units", "Jan", "Feb", "Sales"):
            _text(self.after, label)
        row, _ = self._verify(True)
        self.assertEqual(row["unverified_chart_values"], 1)

    def test_extra_native_chart_fails_even_if_its_labels_exist_in_source_shapes(self) -> None:
        _chart(self.before, "North", {"Sales": [1, 2]})
        for label in ("South", "Sales", "Jan", "Feb"):
            _text(self.before, label)
        _chart(self.after, "South", {"Sales": [1, 2]})
        _chart(self.after, "North", {"Sales": [1, 2]})
        row, output = self._verify(False)
        self.assertEqual(row["added_chars"], 0)
        self.assertIn("native chart count: expected 1, got 2", output)

    def test_native_chart_category_order_is_frozen(self) -> None:
        _chart(self.before, "Budget", {"Sales": [1, 9]})
        _chart(self.after, "Budget", {"Sales": [1, 9]}, categories=["Feb", "Jan"])
        row, output = self._verify(False)
        self.assertEqual(row["missing"], [])
        self.assertEqual(row["added_chars"], 0)
        self.assertIn("category 1: expected 'Jan', got 'Feb'", output)

    def test_companion_titles_identify_reordered_native_charts(self) -> None:
        _chart(self.before, "North", {"Sales": [1, 9]})
        _chart(self.before, "South", {"Sales": [5, 3]})
        groups = []
        for title, values in (("South", [5, 3]), ("North", [1, 9])):
            group = self.after.add_group_shape()
            _chart(group.shapes, "", {"Sales": values})
            _text(group.shapes, title)
            groups.append(group)
        self._verify(True)
        groups[0].shapes[1].text = "North"
        groups[1].shapes[1].text = "South"
        row, _ = self._verify(False)
        self.assertTrue(row["chart_value_mismatches"])

    def test_separate_companion_titles_allow_exact_data_matches_across_draw_order(self) -> None:
        _chart(self.before, "North", {"Sales": [1, 9]})
        _chart(self.before, "South", {"Sales": [5, 3]})
        for title, values in (("South", [5, 3]), ("North", [1, 9])):
            _chart(self.after, "", {"Sales": values})
            _text(self.after, title)
        self._verify(True)
        inventory = self._inventory()
        inventory["slides"][0]["charts"][0]["series"][0]["values"][1] = 4
        row, _ = self._verify(False, inventory)
        self.assertTrue(row["chart_value_mismatches"])

    def test_series_value_count_and_order_must_survive(self) -> None:
        _chart(self.before, "Budget", {"Sales": [314, 10]})
        _chart(self.after, "Budget", {"Sales": [314, 10]})
        inventory = self._inventory()
        for frozen_values in ([10, 314], [314]):
            with self.subTest(frozen_values=frozen_values):
                inventory["slides"][0]["charts"][0]["series"][0]["values"] = frozen_values
                row, _ = self._verify(False, inventory)
                self.assertTrue(row["chart_value_mismatches"])

    def test_series_with_identical_global_values_cannot_exchange_data(self) -> None:
        _chart(self.before, "Budget", {"Sales": [314, 10], "Cost": [8, 9]})
        _chart(self.after, "Budget", {"Sales": [8, 9], "Cost": [314, 10]})
        row, _ = self._verify(False)
        self.assertTrue(row["chart_value_mismatches"])

    def test_shape_chart_ticks_and_data_labels_are_scoped_to_the_chart(self) -> None:
        _chart(self.before, "Budget", {"Sales": [314, 0.2]})
        chart = self.after.add_group_shape()
        chart.name = "p01-budget-chart"
        for i, label in enumerate(("Budget", "Jan", "Feb", "Sales", "0", "100", "314", "20%")):
            _text(chart.shapes, label, x=1 + i % 4, y=1 + i // 4)
        row, output = self._verify(True)
        self.assertEqual(row["unverified_chart_values"], 1)
        self.assertEqual(row["chart_value_mismatches"], [])
        self.assertEqual(row["added_chars"], 0)
        self.assertIn("--native-charts-and-tables", output)
        self.assertIn("[VERIFY] passed (shape chart values unverified)", output)

        # The same number copied into an unrelated page footer is added content.
        _text(self.after, "100", x=2, y=1)
        row, _ = self._verify(False)
        self.assertEqual(row["added_chars"], 3)

    def test_ungrouped_chart_labels_keep_numeric_source_text_and_exclude_a_footer(self) -> None:
        _chart(self.before, "Budget", {"Sales": [314, 0.2]})
        _text(self.before, "7")
        for label, x, y in (("Budget", 0, 1), ("Sales", 6, 1), ("Jan", 1, 5), ("Feb", 5, 5),
                            ("0", 1, 4), ("100", 1, 2), ("$314.00", 2, 3), ("20%", 5, 3), ("7", 4, 4)):
            _text(self.after, label, x, y)
        row, _ = self._verify(True)
        self.assertEqual(row["unverified_chart_values"], 1)
        _text(self.after, "1", x=8, y=7)
        row, _ = self._verify(False)
        self.assertEqual(row["added_sample"], "1")

    def test_missing_series_name_does_not_turn_rendered_labels_into_added_text(self) -> None:
        _chart(self.before, "Budget", {"1956 sales": [5.83, 0.16]})
        chart = self.after.add_group_shape()
        for text in ("Budget", "Jan", "Feb", "$5.83", "$0.16", "0", "2", "4", "6"):
            _text(chart.shapes, text)
        row, _ = self._verify(False)
        self.assertEqual(row["missing"], ["1956 sales"])
        self.assertEqual(row["added_chars"], 0)

    def test_rewrapped_numeric_text_inside_a_chart_is_still_frozen(self) -> None:
        _chart(self.before, "Budget", {"Sales": [314, 10]})
        _text(self.before, "Fiscal year 2025")
        group = self.after.add_group_shape()
        group.name = "budget-chart"
        for text in ("Budget", "Jan", "Feb", "Sales", "314", "Fiscal year", "2025", "100"):
            _text(group.shapes, text)
        row, _ = self._verify(True)
        self.assertEqual(row["unverified_chart_values"], 1)

    def test_donut_cache_and_positioned_legend_count_once(self) -> None:
        from svg_to_pptx.pptx_package.cli import main as export_main
        from visualization_layout import render

        data = ChartData()
        data.categories = ["Retail", "Online"]
        data.add_series("Orders", [22, 78])
        self.before.add_chart(XL_CHART_TYPE.DOUGHNUT, Inches(1), Inches(1), Inches(7), Inches(4), data)
        fragment = render(dict(
            key="share", type="donut_chart", frame=[70, 120, 700, 440],
            categories=["Retail", "Online"], series=[dict(name="Orders", values=[22, 78])],
            center="100", center_title="Orders",
        ))
        page = self.root / "input" / "01.svg"
        page.parent.mkdir()
        page.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{fragment}</svg>',
                        encoding="utf-8")
        output = self.root / "native.pptx"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
            status = export_main([str(self.root), "--source", "input", "--quiet", "--primary-language", "en-US",
                                  "--native-charts-and-tables", "-o", str(output)])
        self.assertEqual(status, 0, errors.getvalue())
        self.export = Presentation(output)
        group = self.export.slides[0].shapes[0]
        self.assertFalse(group.shapes[0].chart.has_legend)
        self.assertEqual([s.text for s in group.shapes if s.has_text_frame].count("Retail"), 1)
        self._verify(True)

        group.shapes[0].chart.has_legend = True
        self._verify(False)
        group.shapes[0].chart.has_legend = False
        _text(group.shapes, "Retail")
        extra = group.shapes[-1]
        extra.name = f"Chart Note {extra.shape_id}"
        row, _ = self._verify(False)
        self.assertEqual(row["added_chars"], len("Retail"))
        _text(self.export.slides[0].shapes, "Online")
        row, _ = self._verify(False)
        self.assertEqual(row["added_chars"], len("RetailOnline"))

    def test_native_chart_companion_label_and_unrelated_page_number(self) -> None:
        _chart(self.before, "Budget", {"Sales": [314, 0.2]})
        group = self.after.add_group_shape()
        _chart(group.shapes, "Budget", {"Sales": [314, 0.2]})
        _text(group.shapes, "20%")
        row, _ = self._verify(True)
        self.assertEqual(row["unverified_chart_values"], 0)
        _text(self.after, "20%")
        row, _ = self._verify(False)
        self.assertEqual(row["added_chars"], 3)

    def test_native_chart_numeric_companions_exclude_sibling_subgroups(self) -> None:
        _chart(self.before, "Budget", {"Sales": [314, 10]})
        outer = self.after.add_group_shape()
        _chart(outer.shapes, "Budget", {"Sales": [314, 10]})
        _text(outer.shapes, "314")
        sidebar = outer.shapes.add_group_shape()
        _text(sidebar.shapes, "999")
        row, _ = self._verify(False)
        self.assertEqual(row["added_chars"], 3)
        self.assertEqual(row["added_sample"], "999")

    def test_appended_punctuation_fails_even_with_a_native_chart(self) -> None:
        for shapes in (self.before, self.after):
            _chart(shapes, "Budget", {"Sales": [314, 10]})
        _text(self.before, "Summary")
        _text(self.after, "Summary!")
        row, output = self._verify(False)
        self.assertEqual(row["missing"], [])
        self.assertEqual(row["added_chars"], 1)
        self.assertEqual(row["added_sample"], "!")
        self.assertIn("FAILED", output)

    def test_collapsed_duplicate_cannot_borrow_a_substring(self) -> None:
        for label in ("Net", "Net profit", "Net"):
            _text(self.before, label)
        for label in ("Net profit", "Net"):
            _text(self.after, label)
        row, _ = self._verify(False)
        self.assertEqual(row["missing"], ["Net"])

    def test_reposition_and_rewrap_preserve_ambiguous_substrings(self) -> None:
        for label in ("ab", "aba", "ab", "Line one and two"):
            _text(self.before, label)
        _text(self.after, "Line\none", x=3, y=4)
        _text(self.after, "and two", x=3, y=5)
        # The first "aba" overlaps the first "ab". All three pieces still fit.
        _text(self.after, "ababaab", x=2, y=3)
        row, _ = self._verify(True)
        self.assertEqual(row["missing"], [])
        self.assertEqual(row["added_chars"], 0)

    def test_independent_candidate_spans_do_not_multiply_search_states(self) -> None:
        # Each single-letter label occurs twice, on both sides of a bad tail.
        # The choices are independent even though their first/last spans interleave.
        labels = list("ABCDEFGHIJKLMN")
        for label in [*labels, "ab", "bc"]:
            _text(self.before, label)
        _text(self.after, "".join(labels) + "abcb" + "".join(labels))
        with patch.object(beautify_inventory, "_TEXT_PLACEMENT_STATE_LIMIT", 8):
            row, _ = self._verify(False)
        self.assertFalse(row["unverified_text_placement"])
        self.assertTrue(row["missing"])

    def test_ambiguous_text_placement_exhausting_budget_fails_explicitly(self) -> None:
        labels = ["a" * k for k in range(1, 7) for _ in range(2)] + ["aaaaaaa", "aX", "Xa"]
        for label in labels:
            _text(self.before, label)
        # Equal character counts and individual occurrences, but the last two
        # labels compete for the only "a" between the two "X" characters.
        _text(self.after, "a" * (sum(map(len, labels)) - 3) + "XaX")
        with patch.object(beautify_inventory, "_TEXT_PLACEMENT_STATE_LIMIT", 16):
            row, output = self._verify(False)
        self.assertTrue(row["unverified_text_placement"])
        self.assertEqual(row["missing"], [])
        self.assertEqual(row["added_chars"], 0)
        self.assertIn("ambiguous text placement: search limit reached", output)

    def test_native_table_cell_swap_reports_both_coordinates(self) -> None:
        self._table(self.before, [["Item", "Amount"], ["A", "10"], ["B", "20"]])
        self._table(self.after, [["Item", "Amount"], ["A", "20"], ["B", "10"]])
        row, output = self._verify(False)
        self.assertEqual(row["missing"], [])
        self.assertEqual(row["added_chars"], 0)
        self.assertEqual(len(row["table_mismatches"]), 2)
        self.assertIn("row 2, column 2: expected '10', got '20'", output)
        self.assertIn("row 3, column 2: expected '20', got '10'", output)

    def test_native_table_grid_shape_preserves_empty_cells(self) -> None:
        self._table(self.before, [["A", ""], ["", "B"]])
        self._table(self.after, [["A", "", "", "B"]])
        row, output = self._verify(False)
        self.assertEqual(row["missing"], [])
        self.assertEqual(row["added_chars"], 0)
        self.assertTrue(row["table_mismatches"])
        self.assertIn("row count: expected 2, got 1", output)
        self.assertIn("column count: expected 2, got 4", output)

    def test_reordered_native_tables_with_identical_headers_and_rewrapped_cell(self) -> None:
        self._table(self.before, [["Item", "Amount"], ["North", "10"]])
        self._table(self.before, [["Item", "Amount"], ["South East", "20"]])
        self._table(self.after, [["Item", "Amount"], ["South\nEast", "20"]])
        self._table(self.after, [["Item", "Amount"], ["North", "10"]])
        row, _ = self._verify(True)
        self.assertEqual(row["table_mismatches"], [])
        self.assertEqual(row["unverified_table_grids"], 0)

    def test_mixed_native_and_shape_tables_verify_native_and_count_shape_grid(self) -> None:
        redrawn = [["Sector", "Total"], ["Sales", "20"]]
        native = [["Sector", "Total"], ["Cost", "10"]]
        self._table(self.before, redrawn)
        self._table(self.before, native)
        exported = self._table(self.after, native)
        for line in redrawn:
            for cell in line:
                _text(self.after, cell)
        row, _ = self._verify(True)
        self.assertEqual(row["table_mismatches"], [])
        self.assertEqual(row["unverified_table_grids"], 1)

        exported.cell(1, 0).text, exported.cell(1, 1).text = "10", "Cost"
        row, _ = self._verify(False)
        self.assertEqual(len(row["table_mismatches"]), 2)
        self.assertEqual(row["unverified_table_grids"], 1)

    def test_unmatched_table_cannot_borrow_cells_from_another_native_table(self) -> None:
        cells = [["Amount", "Total"], ["Sales", "20"]]
        self._table(self.before, cells)
        self._table(self.before, cells)
        self._table(self.after, cells)
        row, _ = self._verify(False)
        self.assertEqual(row["unverified_table_grids"], 0)
        self.assertIn("missing shape text", " ".join(row["table_mismatches"]))

    def test_extra_native_table_is_reported_even_if_its_cells_are_empty(self) -> None:
        for shapes in (self.before, self.after):
            self._table(shapes, [["Amount"]])
        self._table(self.after, [[""]])
        row, _ = self._verify(False)
        self.assertTrue(any("native table count" in error for error in row["table_mismatches"]))

    def test_table_frame_and_its_cells_count_once_in_both_directions(self) -> None:
        table = self.before.add_table(1, 2, Inches(1), Inches(1), Inches(5), Inches(1)).table
        for column, label in enumerate(("Amount", "Amount")):
            table.cell(0, column).text = label
            _text(self.after, label)
        self._verify(True)
        self.source, self.export = self.export, self.source
        self._verify(True)

    def test_scatter_and_bubble_verify_each_dimension(self) -> None:
        for shapes in (self.before, self.after):
            for kind, data, points in (
                (XL_CHART_TYPE.XY_SCATTER, XyChartData(), [(1, 20), (2, 40)]),
                (XL_CHART_TYPE.BUBBLE, BubbleChartData(), [(1, 20, 3), (2, 40, 5)]),
            ):
                series = data.add_series(kind.name)
                for point in points:
                    series.add_data_point(*point)
                shapes.add_chart(kind, Inches(1), Inches(1), Inches(4), Inches(3), data)
        inventory = self._inventory()
        scatter, bubble = (chart["series"][0] for chart in inventory["slides"][0]["charts"])
        self.assertNotIn("categories", scatter)
        self.assertNotIn("categories", bubble)
        self.assertEqual((scatter["x"], scatter["y"]), ([1, 2], [20, 40]))
        self.assertEqual((bubble["x"], bubble["y"], bubble["sizes"]), ([1, 2], [20, 40], [3, 5]))
        row, _ = self._verify(True, inventory)
        self.assertEqual(row["unverified_chart_values"], 0)
        for index, dimensions in ((0, ("xVal", "yVal")), (1, ("xVal", "yVal", "bubbleSize"))):
            for dimension in dimensions:
                with self.subTest(index=index, dimension=dimension):
                    chart = self.after[index].chart._chartSpace
                    point = chart.xpath(f".//c:ser/c:{dimension}//c:pt[@idx='1']/c:v")[0]
                    original = point.text
                    point.text = "999"
                    row, output = self._verify(False, inventory)
                    self.assertTrue(row["chart_value_mismatches"])
                    self.assertIn("999", output)
                    point.text = original

    def test_sparse_chart_keeps_internal_and_trailing_gaps(self) -> None:
        for shapes, values in ((self.before, [5, None, 42]), (self.after, [5, 42, None])):
            data = ChartData()
            data.categories = ["Jan", "Feb", "Mar"]
            data.add_series("Sales", values)
            shapes.add_chart(XL_CHART_TYPE.LINE, Inches(1), Inches(1), Inches(4), Inches(3), data)
        inventory = self._inventory()
        self.assertEqual(inventory["slides"][0]["charts"][0]["series"][0]["values"], [5, None, 42])
        row, output = self._verify(False, inventory)
        self.assertTrue(row["chart_value_mismatches"])
        self.assertIn("42", output)
        self.assertIn("None", output)
        exported = analyze_pptx(self.root / "export.pptx")["slides"][0]["charts"][0]
        self.assertEqual(exported["series"][0]["values"], [5, 42, None])
        # Physical point order has no meaning. Move 42 before 5, at its correct slot.
        cache = self.after[0].chart._chartSpace.xpath(".//c:ser/c:val//c:numCache")[0]
        first, last = cache.findall("{*}pt")
        last.set("idx", "2")
        first.addprevious(last)
        self._verify(True, inventory)

    def test_native_chart_with_empty_cache_is_unverified(self) -> None:
        for shapes in (self.before, self.after):
            _chart(shapes, "Budget", {"Sales": [None, None]})
        row, output = self._verify(True)
        self.assertEqual(row["unverified_chart_values"], 1)
        self.assertIn("no point values extracted", " ".join(row["chart_value_notes"]))
        self.assertIn("no point values extracted", output)

    def test_other_dimensions_cannot_certify_a_missing_scatter_y_cache(self) -> None:
        for shapes in (self.before, self.after):
            data = XyChartData()
            series = data.add_series("Measurements")
            series.add_data_point(1, 40)
            frame = shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, Inches(1), Inches(1), Inches(4), Inches(3), data)
            cache = frame.chart._chartSpace.xpath(".//c:yVal//c:numCache")[0]
            cache.getparent().remove(cache)
        row, output = self._verify(True)
        self.assertEqual(row["unverified_chart_values"], 1)
        self.assertIn("source ('Measurements'.y) and export ('Measurements'.y)", output)

    def test_secondary_series_categories_keep_their_order_and_sparse_slots(self) -> None:
        for shapes in (self.before, self.after):
            _chart(shapes, "Budget", {"Sales": [1, 2], "Cost": [3, 4]})
        shared = self._inventory()
        for series in shared["slides"][0]["charts"][0]["series"]:
            self.assertNotIn("categories", series)

        def cost_cache(shapes):
            return shapes[0].chart._chartSpace.xpath(".//c:ser[2]/c:cat//c:strCache")[0]

        cache = cost_cache(self.after)
        jan, feb = cache.findall("{*}pt")
        jan.set("idx", "1")
        feb.set("idx", "0")
        row, output = self._verify(False, shared)
        self.assertTrue(row["chart_value_mismatches"])
        self.assertIn("Cost", output)

        # The next two caches have the same labels in the same order. Only
        # their missing category moves from the middle to the final slot.
        jan.set("idx", "0")
        feb.set("idx", "1")
        cache.find("{*}ptCount").set("val", "3")
        original = cost_cache(self.before)
        original.find("{*}ptCount").set("val", "3")
        original.findall("{*}pt")[1].set("idx", "2")
        sparse = self._inventory()
        chart = sparse["slides"][0]["charts"][0]
        self.assertEqual(chart["categories"], ["Jan", "Feb"])
        self.assertEqual(chart["series"][1]["categories"], ["Jan", None, "Feb"])
        row, _ = self._verify(False, sparse)
        self.assertTrue(row["chart_value_mismatches"])
        feb.set("idx", "2")
        self._verify(True, sparse)

    def test_chartex_without_extracted_values_is_unverified(self) -> None:
        from svg_to_pptx.pptx_package.builder import create_pptx_with_native_svg

        svg = self.root / "slide.svg"
        payload = {
            "type": "waterfall", "x": 50, "y": 50, "width": 500, "height": 240,
            "categories": ["Start", "End"], "values": [25, 10],
        }
        svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 720">'
            '<g id="chart" data-pptx-replace-with="chart" data-pptx-native-authority="json">'
            f'<metadata type="application/json">{json.dumps(payload)}</metadata></g></svg>',
            encoding="utf-8",
        )
        deck = self.root / "chartex.pptx"
        self.assertTrue(create_pptx_with_native_svg(
            [svg], deck, resource_root=self.root, native_objects=True, pptx_structure="flat",
            use_compat_mode=False, workers=1, transition=None, verbose=False,
        ))
        inventory = beautify_inventory.build_inventory(analyze_pptx(deck), {})
        self.assertEqual(inventory["slides"][0]["charts"][0]["chart_type"], "chartEx")
        self.export = Presentation(deck)
        row, output = self._verify(True, inventory)
        self.assertEqual(row["unverified_chart_values"], 1)
        self.assertIn("no point values extracted", " ".join(row["chart_value_notes"]))
        self.assertIn("chartEx", output)

    def test_native_axis_titles_are_frozen_on_native_and_shape_exports(self) -> None:
        for shapes in (self.before, self.after):
            _chart(shapes, "Budget", {"Sales": [1, 2]})
            chart = shapes[-1].chart
            for axis, title in ((chart.category_axis, "Month"), (chart.value_axis, "USD")):
                axis.has_title = True
                axis.axis_title.text_frame.text = title
        inventory = self._inventory()
        self.assertEqual(inventory["slides"][0]["charts"][0]["axis_titles"], ["Month", "USD"])
        self._verify(True, inventory)
        self.after[-1].chart.value_axis.has_title = False
        row, _ = self._verify(False, inventory)
        self.assertIn("USD", row["missing"])

        self.export = Presentation()
        shapes = self.export.slides.add_slide(self.export.slide_layouts[6]).shapes
        for label in ("Budget", "Month", "Sales", "Jan", "Feb"):
            _text(shapes, label)
        row, _ = self._verify(False, inventory)
        self.assertIn("USD", row["missing"])
        _text(shapes, "USD")
        row, _ = self._verify(True, inventory)
        self.assertEqual(row["added_chars"], 0)
        self.assertEqual(row["unverified_chart_values"], 1)
        self.before[-1].chart.value_axis.visible = False
        self.assertEqual(self._inventory()["slides"][0]["charts"][0]["axis_titles"], ["Month"])

    def test_swapped_axis_titles_fail_native_verification(self) -> None:
        for shapes, pair in ((self.before, ("Month", "USD")), (self.after, ("USD", "Month"))):
            _chart(shapes, "Budget", {"Sales": [1, 2]})
            chart = shapes[-1].chart
            for axis, title in ((chart.category_axis, pair[0]), (chart.value_axis, pair[1])):
                axis.has_title = True
                axis.axis_title.text_frame.text = title
        row, output = self._verify(False)
        self.assertTrue(any("axis titles" in item for item in row["chart_value_mismatches"]))
        self.assertIn("axis titles", output)

    def test_multilevel_category_cache_order_swap_fails(self) -> None:
        from lxml import etree

        def replace_with_multilevel(frame, regions: tuple[str, str]) -> None:
            ns = "http://schemas.openxmlformats.org/drawingml/2006/chart"
            cat = frame.chart._chartSpace.xpath(".//c:ser/c:cat")[0]
            cat.clear()
            ref = etree.SubElement(cat, f"{{{ns}}}multiLvlStrRef")
            cache = etree.SubElement(ref, f"{{{ns}}}multiLvlStrCache")
            etree.SubElement(cache, f"{{{ns}}}ptCount", val="2")
            inner = etree.SubElement(cache, f"{{{ns}}}lvl")
            for idx in ("0", "1"):
                pt = etree.SubElement(inner, f"{{{ns}}}pt", idx=idx)
                etree.SubElement(pt, f"{{{ns}}}v").text = "Same"
            outer = etree.SubElement(cache, f"{{{ns}}}lvl")
            for idx, region in enumerate(regions):
                pt = etree.SubElement(outer, f"{{{ns}}}pt", idx=str(idx))
                etree.SubElement(pt, f"{{{ns}}}v").text = region

        for shapes, regions in ((self.before, ("North", "South")), (self.after, ("South", "North"))):
            _chart(shapes, "Regional", {"Sales": [1, 9]})
            replace_with_multilevel(shapes[-1], regions)
        inventory = self._inventory()
        self.assertEqual(inventory["slides"][0]["charts"][0]["categories"], ["North Same", "South Same"])
        row, _ = self._verify(False, inventory)
        self.assertTrue(row["chart_value_mismatches"])

    def test_legacy_v1_scatter_inventory_without_xy_marks_unverified_not_mismatch(self) -> None:
        for shapes in (self.before, self.after):
            data = XyChartData()
            series = data.add_series("Measurements")
            series.add_data_point(1, 40)
            shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, Inches(1), Inches(1), Inches(4), Inches(3), data)
        inventory = self._inventory()
        series = inventory["slides"][0]["charts"][0]["series"][0]
        series.pop("x", None)
        series.pop("y", None)
        row, _ = self._verify(True, inventory)
        self.assertEqual(row["chart_value_mismatches"], [])
        self.assertEqual(row["unverified_chart_values"], 1)

    def test_empty_chart_title_cell_reference_does_not_crash_ppt_to_md(self) -> None:
        import importlib.util
        from lxml import etree

        module_path = Path(__file__).resolve().parents[1] / "source_to_md" / "ppt_to_md.py"
        spec = importlib.util.spec_from_file_location("test_ppt_to_md_empty_title", module_path)
        assert spec is not None and spec.loader is not None
        ppt_to_md = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = ppt_to_md
        self.addCleanup(sys.modules.pop, spec.name, None)
        with patch.object(sys, "path", [str(module_path.parent), *sys.path]):
            spec.loader.exec_module(ppt_to_md)

        _chart(self.before, "Budget", {"Sales": [1, 2]})
        chart = self.before[-1].chart
        ns = "http://schemas.openxmlformats.org/drawingml/2006/chart"
        tx = chart._chartSpace.xpath(".//c:chart/c:title/c:tx")[0]
        tx.clear()
        ref = etree.SubElement(tx, f"{{{ns}}}strRef")
        cache = etree.SubElement(ref, f"{{{ns}}}strCache")
        etree.SubElement(cache, f"{{{ns}}}ptCount", val="1")
        self.assertEqual(ppt_to_md._chart_title_text(chart), "")
