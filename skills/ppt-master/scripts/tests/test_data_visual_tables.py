#!/usr/bin/env python3
"""
PPT Master - Data Visual Table Regression Tests

Exercise measured table fragments and their native DrawingML conversion.

Usage:
    python3 -m unittest tests.test_data_visual_tables

Examples:
    Run the module with the scripts directory on the Python import path.

Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from semantic_table import SEMANTIC_TABLE_SCHEMA, compact_semantic_table_payload, expand_semantic_table_payload
from stamp_native_fallbacks import prepare_native_fallback_baselines
from svg_quality_checker import SVGQualityChecker
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes
from svg_to_pptx.drawingml.utils import px_to_emu
from svg_to_pptx.native_objects import validate_native_object_marker_with_warnings
from text_measure import measure_text, wrap_text
from visualization_layout import render
from visualization_layout.spec import LayoutError


class DataVisualTableTests(unittest.TestCase):
    def setUp(self) -> None:
        self.spec = {
            "type": "record_table", "key": "sales",
            "frame": {"x": 40, "y": 140, "width": 560, "height": 280},
            "headers": ["Channel", "Sales", "Growth"],
            "rows": [["Retail & Online", 28, "+3.2%"], ["Stores", 13.5, "−2%"], ["Orders", -7, "0%"]],
        }

    def _render(self, **changes):
        root = ET.fromstring(render({**self.spec, **changes}))
        self.assertEqual(root.get("data-pptx-replace-with"), "table")
        self.assertRegex(root.get("data-pptx-fallback-sha256"), "^[0-9a-f]{64}$")
        payload = json.loads(root.findtext("metadata"))
        self.assertEqual(payload["schema"], SEMANTIC_TABLE_SCHEMA)
        return root, expand_semantic_table_payload(payload)

    def test_record_alignment_banding_and_highlight(self) -> None:
        root, payload = self._render(highlight_row=2)
        header, rows = payload["columns"], payload["rows"]
        self.assertEqual([cell["align"] for cell in header], ["l", "r", "r"])
        self.assertNotEqual(rows[0][0]["fill"], rows[1][0]["fill"])
        self.assertEqual(len({cell["fill"] for cell in rows[2]}), 1)
        self.assertTrue(all(cell["bold"] for cell in rows[2]))
        self.assertEqual([cell["align"] for cell in rows[2]], ["l", "r", "r"])
        self.assertEqual([line.get("y1") for line in root.findall("line")],
                         [line.get("y2") for line in root.findall("line")])
        numbers = [text for text in root.findall("text") if text.text in {"28", "13.5", "-7"}]
        self.assertEqual(len(numbers), 3)
        self.assertEqual({text.get("text-anchor") for text in numbers}, {"end"})
        self.assertEqual(len({text.get("x") for text in numbers}), 1)

    def _table_source(self, root):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        source = Path(directory.name) / "sales.svg"
        svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox="0 0 1280 720")
        svg.append(root)
        source.write_bytes(ET.tostring(svg, encoding="utf-8"))
        self.assertEqual(prepare_native_fallback_baselines(source.read_bytes(), source)[1:], (1, 0, 0))
        self.assertEqual(validate_native_object_marker_with_warnings(root, document_root=svg), [])
        return source

    def test_alignment_is_shared_by_body_column_in_svg_and_powerpoint(self) -> None:
        for kind in ("record_table", "comparison_matrix", "hierarchical_table"):
            with self.subTest(kind=kind):
                root, payload = self._render(
                    type=kind, headers=["Opened", "Sales", "Notes"],
                    rows=[["Date", "USD", "Detail"], ["2026.04", "¥120", ""],
                          ["预计 2026 开幕", "", ""], ["2026.05.12", -7, ""]],
                    header_rows=2, highlight_row=0,
                )
                for row in payload["rows"][1:]:
                    self.assertEqual([cell["align"] for cell in row], ["l", "r", "l"])
                texts = {node.text: node.get("text-anchor", "start") for node in root.findall("text")}
                self.assertEqual(texts["2026.04"], "start")
                self.assertEqual(texts["¥120"], "end")
                native = self._native_table(root)
                for row in native.findall("{*}tr")[2:]:
                    for cell, expected in zip(row.findall("{*}tc"), ("l", "r", "l")):
                        for para in cell.findall("{*}txBody/{*}p"):
                            if para.find(".//{*}t") is not None:
                                self.assertEqual(para.find("{*}pPr").get("algn", "l"), expected)

    def test_checker_flags_existing_mixed_cells_but_skips_header_rows_and_blanks(self) -> None:
        root, data = self._render(
            headers=["Opened", "Sales"], header_rows=2,
            rows=[["Date", "USD"], ["2026.04", 12], ["Next year", ""], ["Spring", 32]],
        )
        data["rows"][0][0]["align"] = "ctr"
        data["rows"][2][1]["align"] = "l"

        def check():
            root.find("metadata").text = json.dumps(compact_semantic_table_payload(data))
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "01.svg"
                svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox="0 0 1280 720",
                                 lang="en-US", **{"data-pptx-page-role": "content", "font-family": "Arial"})
                svg.append(root)
                path.write_bytes(ET.tostring(svg, encoding="utf-8"))
                result = SVGQualityChecker(canonical_authoring=True).check_file(str(path))
            self.assertEqual(result["errors"], [])
            return [d for d in result["diagnostics"] if d["rule"] == "table_column_alignment"]

        self.assertEqual(check(), [])
        data["rows"][1][0]["align"] = "r"
        hit, = check()
        self.assertEqual(hit["severity"], "warning")
        self.assertEqual(hit["metrics"]["column"], 1)
        self.assertEqual(hit["group_id"], "sales")

    def _native_table(self, root):
        source = self._table_source(root)
        xml, *_ = convert_svg_to_slide_shapes(source, resource_root=source.parent, native_objects=True)
        return ET.fromstring(xml).find(".//{*}tbl")

    def test_comparison_keeps_cjk_and_latin_soft_wraps_in_one_native_paragraph(self) -> None:
        prose = ["Remote office hours for regional teams", "现场培训与远程专属服务按月安排"]
        header = ["2026 目标", "销量(万辆)"]
        root, payload = self._render(
            type="comparison_matrix", headers=["Plan", "\n".join(header), "Cost"],
            rows=[["Plus", prose[0], 28], ["Pro", prose[1], 60]],
            column_widths=[1, 2, 1], highlight_column=1, theme={"surface": "#FFFFFF"},
            frame={"x": 30, "y": 100, "width": 380, "height": 290},
        )
        self.assertEqual(payload["column_widths"], [95, 190, 95])
        self.assertEqual([p["text"] for p in payload["columns"][1]["paragraphs"]], header)
        visible = [node for node in root.findall("text") if node.find("tspan[@dy]") is not None]
        self.assertEqual(["".join(node.itertext()) for node in visible], prose)
        for row, source in zip(payload["rows"], prose):
            self.assertEqual(row[1]["text"], source)
            self.assertNotIn("paragraphs", row[1])
            self.assertNotEqual(row[1]["fill"], row[0]["fill"])
            self.assertTrue(row[1]["bold"])
        self.assertAlmostEqual(sum(payload["row_heights"]), 290, places=3)
        self.assertGreater(payload["row_heights"][1], payload["row_heights"][0])
        table = self._native_table(root)
        cells = [row.findall("{*}tc")[1] for row in table.findall("{*}tr")]
        self.assertEqual([[p.findtext(".//{*}t") for p in cell.findall(".//{*}p")] for cell in cells],
                         [header, [prose[0]], [prose[1]]])
        self.assertIsNone(table.find(".//{*}br"))

    def test_auto_widths_finish_han_labels_using_only_spare_word_space(self) -> None:
        latin = "February data collected"
        for kind in ("record_table", "comparison_matrix"):
            for label, width in (("倾转旋翼有人", 310), ("低空文旅 · 城内短途", 350), ("低空文旅线路推荐", 330)):
                with self.subTest(kind=kind, label=label):
                    root, payload = self._render(
                        type=kind, headers=["方向", "备注"], rows=[[label, latin]], frame=[40, 100, width, 190],
                    )
                    left, right = payload["column_widths"]
                    self.assertAlmostEqual(left + right, width)
                    self.assertAlmostEqual(sum(payload["row_heights"]), 190)
                    padding = 2 * payload["style"]["padding"]["left"]
                    font = dict(size=16, family=root.get("font-family"))
                    self.assertGreaterEqual(left - padding, 1.05 * measure_text(
                        label, weight="bold" if kind == "comparison_matrix" else "normal", **font,
                    ))
                    label_node, note = root.findall("text")[-2:]
                    self.assertEqual(list(label_node.itertext()), [label])
                    self.assertEqual(list(note.itertext()), ["February data ", "collected"])
                    for line in note.itertext():
                        self.assertLessEqual(1.05 * measure_text(line.strip(), **font), right - padding)
                    native = self._native_table(root)
                    columns = native.findall("{*}tblGrid/{*}gridCol")
                    self.assertEqual([int(col.get("w")) for col in columns], [px_to_emu(left), px_to_emu(right)])
                    self.assertEqual([t.text for t in native.findall("{*}tr")[-1].findall(".//{*}t")],
                                     [label, latin])

    def test_short_han_tails_balance_without_changing_cell_or_paragraph_geometry(self) -> None:
        for width, source, expected in (
            (120, "倾转旋翼有人", ["倾转旋翼", "有人"]),
            (80, "甲乙丙丁", ["甲乙", "丙丁"]),
            (90, "甲乙 丙丁", ["甲乙 ", "丙丁"]),
            (98, "甲乙丙丁戊己庚辛壬", ["甲乙丙丁", "戊己庚", "辛壬"]),
            (66, "甲乙丙", ["甲乙", "丙"]),  # Moving one merely strands the first character.
            (118, "甲乙丙（丁）戊", ["甲乙丙", "（丁）戊"]),
            (115, "甲乙丙\u00a0丁戊", ["甲乙丙\u00a0丁", "戊"]),
        ):
            with self.subTest(source=source):
                root, payload = self._render(
                    headers=["方向", "备注"], rows=[[source + "\n人", "A"]],
                    frame=[40, 100, 3 * width, 220], column_widths=[1, 2],
                )
                self.assertEqual(payload["column_widths"], [width, 2 * width])
                first, second = root.findall("text")[2:4]
                self.assertEqual(list(first.itertext()), expected)
                self.assertEqual(first.find("tspan").get("data-paragraph-join-space"),
                                 str(int(expected[0].endswith(" "))))
                self.assertEqual(second.text, "人")
                font = dict(size=16, family=root.get("font-family"))
                limit = (width - 2 * payload["style"]["padding"]["left"]) / 1.05
                prose, _, _ = wrap_text(source, max_width=limit, **font)
                self.assertEqual(len(expected), len(prose))
                if source == "倾转旋翼有人":
                    self.assertEqual(prose, ["倾转旋翼有", "人"])
                self.assertTrue(all(measure_text(line, **font) <= limit for line in expected))
                native = self._native_table(root)
                cell = native.findall("{*}tr")[-1].find("{*}tc")
                self.assertEqual([p.findtext(".//{*}t") for p in cell.findall(".//{*}p")], [source, "人"])
                self.assertIsNone(cell.find(".//{*}br"))

    def test_auto_widths_keep_wrapped_lines_when_both_columns_need_the_space(self) -> None:
        labels = ["倾转旋翼有人", "低空文旅 · 城内短途"]
        root, payload = self._render(headers=["方向", "备注"], rows=[labels], frame=[40, 100, 280, 180])
        self.assertAlmostEqual(sum(payload["column_widths"]), 280)
        for label, node, width in zip(labels, root.findall("text")[-2:], payload["column_widths"]):
            lines = list(node.itertext())
            self.assertEqual("".join(lines), label)
            self.assertEqual(len(lines), 2)
            self.assertGreaterEqual(len(lines[-1]), 2)
            limit = (width - 2 * payload["style"]["padding"]["left"]) / 1.05
            self.assertTrue(all(measure_text(line, size=16, family=root.get("font-family")) <= limit
                                for line in lines))
        self._native_table(root)

    def test_wrapped_headers_preserve_mixed_spacing_in_both_exports(self) -> None:
        labels = ["系统集成方案页面主标题 Wi-Fi", "系统集成方案页面主标题Wi-Fi"]
        header = "\n".join(labels)
        root, _ = self._render(
            headers=[header, header, header, ""], rows=[["A", 1, "B", "C"]],
            column_widths=[2, 2, 1, 1], merges=[{"row": 0, "col": 2, "col_span": 2}],
            frame={"x": 40, "y": 140, "width": 690, "height": 280},
        )
        wrapped = [node for node in root.findall("text") if node.find("tspan") is not None]
        anchors = [node.get("text-anchor") for node in wrapped[::2]]
        self.assertEqual(anchors, [None, "end", "middle"])
        self.assertEqual(["".join(node.itertext()) for node in wrapped], labels * 3)
        joins = [t.get("data-paragraph-join-space") for t in root.findall("text/tspan")]
        self.assertEqual(joins, ["1", "0"] * 3)
        source = self._table_source(root)
        xml, *_ = convert_svg_to_slide_shapes(
            source, resource_root=source.parent, native_objects=True, text_flow="reflow",
        )
        header = ET.fromstring(xml).find(".//{*}tbl/{*}tr")
        self.assertEqual([t.text for t in header.findall(".//{*}t") if t.text], labels * 3)
        xml, *_ = convert_svg_to_slide_shapes(source, resource_root=source.parent, text_flow="reflow")
        bodies = ET.fromstring(xml).findall(".//{*}txBody")
        values = ["".join(t.text for t in b.findall(".//{*}t")) for b in bodies[:6]]
        self.assertEqual(values, labels * 3)

    def test_merged_headers_and_indents_survive_native_export(self) -> None:
        root, payload = self._render(
            type="hierarchical_table", headers=["Region", "Revenue", ""],
            rows=[["", "2025", "2026"], ["East", 28, 34], ["Shanghai", 13, 16]],
            header_rows=2, indents=[0, 1],
            merges=[{"row": 0, "col": 0, "row_span": 2}, {"row": 0, "col": 1, "col_span": 2}],
        )
        self.assertTrue(payload["columns"][2]["merge_continuation"])
        self.assertTrue(payload["rows"][0][0]["merge_continuation"])
        self.assertEqual(payload["columns"][0]["borders"]["bottom"],
                         payload["rows"][1][0]["borders"]["top"])
        self.assertEqual(payload["columns"][1]["align"], "ctr")
        self.assertGreater(payload["rows"][2][0]["padding_left"], payload["style"]["padding"]["left"])
        table = self._native_table(root)
        rows = [row.findall("{*}tc") for row in table.findall("{*}tr")]
        self.assertEqual(rows[0][0].get("rowSpan"), "2")
        self.assertEqual(rows[0][1].get("gridSpan"), "2")
        self.assertEqual(rows[0][2].get("hMerge"), "1")
        self.assertEqual(rows[1][0].get("vMerge"), "1")
        margins = [int(row[0].find("{*}tcPr").get("marL")) for row in rows]
        self.assertGreater(margins[3], margins[2])

    def test_shape_only_keeps_identical_visible_grid(self) -> None:
        marked, _ = self._render()
        shapes = ET.fromstring(render({**self.spec, "native": False}))
        self.assertIsNone(shapes.find("metadata"))
        self.assertIsNone(shapes.get("data-pptx-replace-with"))
        self.assertIsNone(shapes.get("data-pptx-fallback-sha256"))
        marked.remove(marked.find("metadata"))
        self.assertEqual([ET.tostring(node) for node in marked], [ET.tostring(node) for node in shapes])

    def test_bad_grid_merge_and_weights_rejected(self) -> None:
        for changes in (
            {"rows": [["short"]]}, {"rows": [["A", True, 3]]}, {"column_widths": [1, 2]},
            {"column_widths": [1, 0, 1]}, {"highlight_row": 3}, {"highlight_column": -1},
            {"indents": [2]}, {"indents": [1, 0, -1]}, {"header_rows": 4},
            {"merges": [{"row": 0, "col": 0, "col_span": 2}]},
            {"merges": [{"row": 0, "col": 2, "col_span": 2}]},
            {"merges": [{"row": 0, "col": 1, "row_span": 1}]},
            {"headers": ["A", "", ""], "merges": [
                {"row": 0, "col": 0, "col_span": 2}, {"row": 0, "col": 1, "col_span": 2},
            ]},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                render({**self.spec, **changes})

    def test_minimum_frame_is_retryable_with_fixed_weights(self) -> None:
        spec = {**self.spec, "column_widths": [2, 1, 1], "frame": {"x": 0, "y": 0, "width": 120, "height": 80}}
        with self.assertRaisesRegex(LayoutError, "Remove column_widths.*auto-size") as failure:
            render(spec)
        required = failure.exception.min_required
        self.assertGreater(required["width"], 120)
        self.assertGreater(required["height"], 80)
        spec["frame"].update(required)
        self.assertEqual(ET.fromstring(render(spec)).get("id"), "sales")

    def test_auto_size_hint_only_for_manual_width_overflow(self) -> None:
        with self.assertRaisesRegex(ValueError, "remaining page space.*Remove column_widths"):
            self._render(column_widths=[100, 1, 1])
        self._render()
        for changes in (dict(frame=[40, 100, 120, 280]),
                        dict(frame=[40, 100, 560, 50], column_widths=[2, 1, 1])):
            with self.subTest(changes=changes), self.assertRaises(LayoutError) as failure:
                self._render(**changes)
            self.assertNotIn("Remove column_widths", str(failure.exception))
