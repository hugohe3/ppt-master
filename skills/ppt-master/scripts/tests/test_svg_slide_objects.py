#!/usr/bin/env python3
"""PPT Master - Slide Component and Boolean Tests

Check expanded local instances and independently editable Boolean pieces.

Usage:
    python3 -m unittest tests.test_svg_slide_objects

Examples:
    python3 -m unittest tests.test_svg_slide_objects.SlideObjectTests

Dependencies:
    skia-pathops and the local PPT Master scripts.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from svg_components import expand  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_slide import Slide  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402


class SlideObjectTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        self.page = self.project / "svg_output/01.svg"
        self.slide = Slide(project_path=self.project)

    def _export(self) -> ET.Element:
        checker = SVGQualityChecker(quick_generate=True, canonical_authoring=True)
        result = checker.check_file(str(self.page))
        self.assertEqual(result["errors"] + result["warnings"], [])
        xml, *_ = convert_svg_to_slide_shapes(self.page, resource_root=self.project, native_objects=True)
        return ET.fromstring(xml)

    def _declare_label(self) -> None:
        spec = {
            "template": (
                '<rect width="200" height="52" fill="#122344"/>'
                '<text x="10" y="32" font-size="{{size}}" fill="#FFFFFF">{{caption}}</text>'
            ),
            "params": {"caption": {"type": "string", "required": True},
                       "size": {"type": "number", "default": 20}},
        }
        manifest = self.project / "svg_components.json"
        manifest.write_text(json.dumps({"components": {"label": spec}}), encoding="utf-8")

    def test_component_parameters_expand_into_native_runs(self) -> None:
        self._declare_label()
        params = {"caption": 'R&D <"A">', "size": 22}
        self.slide.component("label", 50, 80, width=200, height=52, params=params)
        self.slide.component("label", 300, 80, width=200, height=52, params={"caption": "Beta"})
        self.slide.save(self.page)
        stub = ET.parse(self.page).find("./{*}g")
        self.assertEqual(json.loads(stub.get("data-pptx-component-params")), params)
        self.assertEqual(expand(self.project)["expanded"], 2)
        first, second = ET.parse(self.page).findall("./{*}g")
        self.assertEqual(first.get("transform"), "translate(50 80)")
        self.assertNotIn("data-pptx-component-params", first.attrib)
        self.assertEqual(second.find("{*}text").get("font-size"), "20")
        runs = self._export().findall(".//{*}r")
        self.assertEqual([r.findtext("{*}t") for r in runs], [params["caption"], "Beta"])
        self.assertEqual([r.find("{*}rPr").get("sz") for r in runs], ["1650", "1500"])

    def test_component_validation_before_and_after_manifest(self) -> None:
        for params in ([], {"x": 2}, {"y": 3}, {1: "bad"}, {"bad key": 7}, {"size": True},
                       {"size": float("inf")}, {"size": float("nan")}, {"caption": []}, {"size": None}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                self.slide.component("label", 10, 20, params=params)
        self._declare_label()
        for params in (None, {}, {"caption": 3}, {"caption": "A", "size": "20"},
                       {"caption": "A", "unknown": "field"}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                self.slide.component("label", 10, 20, id="badge", params=params)
        self.slide.component("label", 10, 20, id="badge", params={"caption": "A"})
        self.assertEqual(len(ET.fromstring(self.slide.render()).findall("./{*}g")), 1)

    def test_partition_and_fragment_export_ordered_pieces_with_independent_paint(self) -> None:
        gradient = self.slide.linear_gradient([(0, "#CCDDEE"), (1, "#334455")])
        palette = [("#bb2200", 0.4), (gradient, 0.75)]
        cases = [("partition", True, 2), ("partition", False, 3), ("fragment", False, 5)]
        for y, (operation, exclude, _) in zip((100, 280, 460), cases):
            operands = [{"type": "rect", "frame": [100, y, 240, 90]},
                        {"type": "rect", "frame": [200, y - 20, 20, 130]}]
            group = self.slide.group(f"pieces-{y}")
            self.assertIs(group.boolean(operation, operands, piece_fills=palette,
                                        opacity=0.8, exclude_cutters=exclude), group)
        self.slide.save(self.page)
        groups = self._export().findall(".//{*}grpSp")
        self.assertEqual(len(groups), len(cases))
        for group, (_, _, count) in zip(groups, cases):
            pieces = group.findall("{*}sp/{*}spPr")
            self.assertEqual(len(pieces), count)
            for index, piece in enumerate(pieces):
                self.assertIsNotNone(piece.find("{*}custGeom"))
                if index % 2:
                    colors = piece.findall("{*}gradFill/{*}gsLst/{*}gs/{*}srgbClr")
                    self.assertEqual([c.get("val") for c in colors], ["CCDDEE", "334455"])
                    self.assertEqual([c.find("{*}alpha").get("val") for c in colors], ["60000"] * 2)
                else:
                    color = piece.find("{*}solidFill/{*}srgbClr")
                    self.assertEqual((color.get("val"), color.find("{*}alpha").get("val")), ("BB2200", "32000"))
        left, right = groups[0].findall("{*}sp/{*}spPr/{*}xfrm")
        gap = (int(right.find("{*}off").get("x")) - int(left.find("{*}off").get("x"))
               - int(left.find("{*}ext").get("cx")))
        self.assertEqual(gap, 20 * 9525)

    def test_invalid_palette_or_cutter_option_never_adds_partial_geometry(self) -> None:
        group = self.slide.group("pieces").rect(20, 20, 40, 40, fill="#112244")
        before = self.slide.render()
        operands = [{"type": "rect", "frame": [x, 100, 100, 80]} for x in (100, 150)]
        for palette in ([], "#ABCDEF", {"color": "#ABCDEF"}, ["none"], [("#112233", 0)],
                        ["#112233", "bad"], ["url(#missing)"], ["#112233", ("#AABBCC", 1.1)]):
            with self.subTest(palette=palette), self.assertRaises(ValueError):
                group.boolean("fragment", operands, piece_fills=palette)
        with self.assertRaisesRegex(ValueError, "piece_fills"):
            group.boolean("union", operands, piece_fills=["#ABCDEF"])
        for operation, exclude in (("fragment", True), ("partition", 1)):
            with self.subTest(operation=operation), self.assertRaisesRegex(ValueError, "exclude_cutters"):
                group.boolean(operation, operands, fill="#112233", exclude_cutters=exclude)
        self.assertEqual(self.slide.render(), before)
