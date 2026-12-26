#!/usr/bin/env python3
"""PPT Master - Slide Text and Paint Tests

Exercise native text paint, spacing and channel alpha through a packaged slide.

Usage:
    python3 -m unittest tests.test_svg_slide_text

Examples:
    python3 -m unittest tests.test_svg_slide_text.SlideTextTests

Dependencies:
    Pillow and the local PPT Master scripts.
"""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from svg_slide import Slide  # noqa: E402
from tests.test_svg_slide import _run_cli  # noqa: E402

_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


class SlideTextTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name) / "text_ppt169_20261222"
        images = self.project / "images"
        images.mkdir(parents=True)
        Image.new("RGB", (80, 40), "#205570").save(images / "texture.png")
        self.slide = Slide(project_path=self.project)
        self.group = self.slide.group("overview")

    def test_text_and_paint_channels_in_native_package(self) -> None:
        s, g = self.slide, self.group
        tile = s.picture_fill(Path("texture.png"), fit="tile")
        g.text(90, 90, 990, stroke="#332211", stroke_width=2, stroke_opacity=0.4, opacity=0.3,
               preserve_space=True, spans=[
                   ("Dark    blue", {"fill": tile, "fill_opacity": 0.6, "stroke": "#554433",
                                     "stroke_width": 3, "stroke_opacity": 0.7}),
                   ("Lake", {"dx": -2, "stroke": "none"}), ("hue", {}),
               ])
        bottom = g.picture_text(90, 180, "Water survey", image="texture.png", w=180,
                                size=42, font="Calibri", leading=1.5, letter_spacing=1,
                                stroke="#004499", stroke_width=1, stroke_opacity=0.4, opacity=0.6,
                                rotate=8, filter=s.glow(), container=(40, 130, 430, 250))
        self.assertAlmostEqual(bottom, 180 + 42 * (1.2 + 1.5))
        captions = g.subgroup("captions")
        captions.text(400, 220, 500, "Tile", fill=tile, fill_opacity=0.3)
        captions.text(400, 260, 500, "Texture", color=tile)
        gradient = s.linear_gradient([(0, "#123456"), (1, "#000088")])
        pattern = s.pattern("smGrid", "#005588", "#EEEEFF")
        g.rect(70, 420, 240, 80, fill=(pattern, 0.6), stroke=(gradient, 0.4), stroke_width=4, opacity=0.5)
        outlines = g.subgroup("outlines")
        outlines.rect(470, 420, 240, 80, fill=(gradient, 0.8), stroke=(pattern, 0.3), stroke_width=4, opacity=0.5)
        outlines.rect(770, 420, 240, 80, stroke=(pattern, 0.15), stroke_width=4)
        path = s.save(self.project / "svg_output" / "01.svg")
        svg = ET.parse(path)
        self.assertEqual(svg.find(".//{*}text").get(_SPACE), "preserve")
        self.assertEqual(svg.find(".//{*}tspan[@dx='-2']").text, "Lake")
        receipt = json.loads(_run_cli("svg_quality_checker.py", self.project, "--quick-generate",
                                      "--canonical-authoring", "--stage", "final", "--receipt", "json"))
        self.assertEqual((receipt["blocking_count"], receipt["warning_count"]), (0, 0), receipt)
        log = _run_cli("svg_to_pptx.py", self.project, "--quick-generate", "--draft")
        self.assertIn("warning_categories=0", log)
        with ZipFile(self.project / "validation" / "preview" / "draft.pptx") as deck:
            slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
        runs = {r.findtext("{*}t"): r.find("{*}rPr") for r in slide.findall(".//{*}r")}
        local = runs["Dark    blue"]
        self.assertEqual(local.find("{*}ln").get("w"), "28575")
        self.assertEqual(local.find("{*}ln//{*}alphaMod").get("val"), "70000")
        self.assertEqual(local.find("{*}blipFill//{*}alphaModFix").get("amt"), "60000")
        self.assertIsNotNone(local.find("{*}blipFill/{*}tile"))
        self.assertEqual(runs["Tile"].find("{*}blipFill//{*}alphaModFix").get("amt"), "30000")
        self.assertIsNotNone(runs["Texture"].find("{*}blipFill/{*}tile"))
        self.assertLess(int(runs["\u00a0"].get("spc")), 0)
        self.assertIsNone(runs["Lake"].find("{*}ln"))
        self.assertEqual(runs["hue"].find("{*}ln//{*}alphaMod").get("val"), "40000")
        self.assertEqual(runs["hue"].find("{*}solidFill//{*}alphaMod").get("val"), "30000")
        self.assertIsNotNone(slide.find(".//{*}xfrm[@rot='480000']"))
        for word in ("Water", "survey"):
            self.assertIsNotNone(runs[word].find("{*}blipFill/{*}stretch"))
            self.assertIsNotNone(runs[word].find("{*}effectLst/{*}glow"))
            self.assertEqual(runs[word].get("spc"), "75")
        for key, alpha, count in (("pattFill", "30000", 2), ("ln/{*}gradFill", "20000", 2),
                                  ("gradFill", "40000", 2), ("ln/{*}pattFill", "15000", 4)):
            nodes = slide.findall(f".//{{*}}spPr/{{*}}{key}//{{*}}alpha")
            self.assertEqual([node.get("val") for node in nodes], [alpha] * count)

    def test_space_measurement_and_wrapped_span_ownership(self) -> None:
        s, g = self.slide, self.group
        compact = s.measure_text("Dark blue", 500)
        self.assertEqual(s.measure_text("Dark    blue", 500), compact)
        preserved = s.measure_text("Dark    blue", 500, preserve_space=True)
        self.assertGreater(preserved["width"], compact["width"])
        width = (compact["width"] + preserved["width"]) / 2
        spans = [("Dark  ", {}), ("  blue", {"fill": "#ABCDEF"}), ("\nA\t\tB", {})]
        metrics = s.measure_text(width=width, spans=spans, preserve_space=True)
        self.assertEqual(metrics["lines"], 3)
        bottom = g.text(100, 80, width, spans=spans, preserve_space=True)
        self.assertEqual(bottom, 80 + metrics["height"])
        g.text(100, 300, width, "Dark    blue")
        first, second = ET.fromstring(s.render()).findall(".//{*}text")
        self.assertEqual(first.find(".//{*}tspan[@fill='#ABCDEF']").text, "blue")
        self.assertEqual(first[-1][0].text, "A  B")
        self.assertIsNone(second.get(_SPACE))
        self.assertEqual(second.text, "Dark blue")
        tight = s.measure_text(width=500, spans=[("Dark", {}), ("blue", {"dx": -2})])
        unshifted = s.measure_text(width=500, spans=[("Dark", {}), ("blue", {})])
        self.assertAlmostEqual(tight["width"], unshifted["width"] - 2)

    def test_rebalanced_han_ending_keeps_inline_style_and_explicit_break(self) -> None:
        spans = [('自然通风，摆脱对传统空调的', {}), ('依赖。', {'fill': '#224466'})]
        self.group.text(80, 50, 296, size=18, spans=spans)
        self.group.text(80, 140, 296, '自然通风，摆脱对传统空调的依\n赖。', size=18)
        first, second = ET.fromstring(self.slide.render()).findall('.//{*}text')
        self.assertEqual(''.join(first.itertext()), ''.join(text for text, _ in spans))
        self.assertEqual(first[-1].get('data-paragraph-join-space'), '0')
        self.assertEqual(first[-1][-1].text, '依赖。')
        self.assertEqual(first[-1][-1].get('fill'), '#224466')
        self.assertEqual(second[-1].text, '赖。')
        self.assertEqual(second[-1].get('data-paragraph-line-break'), '1')

    def test_preserved_first_line_indent_roundtrips_through_svg_slide(self) -> None:
        self.group.text(
            60, 60, 500, "    return x\n    return y\n        nested",
            size=24, font="Consolas", preserve_space=True,
        )
        self.group.text(
            60, 220, 140, "\u3000\u3000系统支持多种格式与导出路径。",
            size=20, preserve_space=True,
        )
        page = self.slide.save(self.project / "svg_output" / "01.svg")
        receipt = json.loads(_run_cli(
            "svg_quality_checker.py", self.project, "--quick-generate",
            "--canonical-authoring", "--stage", "final", "--receipt", "json",
        ))
        self.assertEqual((receipt["blocking_count"], receipt["warning_count"]), (0, 0), receipt)
        ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        for flags, expected_code in (
            ((), ["    return x    return y        nested"]),
            (("--reflow-text",), ["    return x", "    return y", "        nested"]),
        ):
            with self.subTest(flags=flags):
                _run_cli("svg_to_pptx.py", self.project, "--quick-generate", "--draft", *flags)
                with ZipFile(self.project / "validation" / "preview" / "draft.pptx") as deck:
                    slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
                shapes = slide.findall(".//{*}sp")
                code_paragraphs = [
                    "".join(t.text or "" for t in p.findall(".//a:t", ns))
                    for p in shapes[0].findall(".//a:p", ns)
                ]
                cjk_text = "".join(t.text or "" for t in shapes[1].findall(".//a:t", ns))
                self.assertEqual(code_paragraphs, expected_code)
                self.assertTrue(cjk_text.startswith("\u3000\u3000系统"), cjk_text)
        self.assertTrue(page.is_file())

    def test_preserve_space_soft_wrap_keeps_multiple_spaces_on_reflow(self) -> None:
        s = Slide(project_path=self.project, lang="en-US", font="Arial")
        with s.group("spaced") as g:
            g.text(60, 100, 90, "Dark    blue", size=20, preserve_space=True)
            g.text(60, 240, 100, "   Alpha   Beta  ", size=20, preserve_space=True)
            g.text(60, 420, 400, "   Solo   line  ", size=20, preserve_space=True)
            g.text(60, 500, 90, size=20, preserve_space=True, spans=[
                ("Dark  ", {}), ("  blue", {"fill": "#224466"}),
            ])
        page = s.save(self.project / "svg_output" / "01.svg")
        root = ET.parse(page).getroot()
        texts = root.findall(".//{*}text")
        self.assertEqual(texts[0].find("{*}tspan").get("data-paragraph-join-space"), "4")
        self.assertEqual(texts[1].find("{*}tspan").get("data-paragraph-join-space"), "3")
        self.assertEqual(texts[3].findall("{*}tspan")[1].get("data-paragraph-join-space"), "4")

        receipt = json.loads(_run_cli(
            "svg_quality_checker.py", self.project, "--quick-generate",
            "--canonical-authoring", "--stage", "final", "--receipt", "json",
        ))
        self.assertEqual((receipt["blocking_count"], receipt["warning_count"]), (0, 0), receipt)
        _run_cli("svg_to_pptx.py", self.project, "--quick-generate", "--draft", "--reflow-text")
        ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        with ZipFile(self.project / "validation" / "preview" / "draft.pptx") as deck:
            slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
        paragraphs = [
            "".join(t.text or "" for t in p.findall(".//a:t", ns))
            for p in slide.findall(".//a:p", ns)
        ]
        self.assertEqual(paragraphs, [
            "Dark    blue",
            "   Alpha   Beta  ",
            "   Solo   line  ",
            "Dark    blue",
        ])

    def test_text_paint_and_spacing_guards(self) -> None:
        s, g = self.slide, self.group
        with self.assertRaises(ValueError):
            s.picture_fill("texture.png", fit="contain")
        tile = s.picture_fill("texture.png")
        for style in ({"fill": s.pattern("smGrid")}, {"stroke": tile}, {"stroke_width": 0},
                      {"stroke_width": math.inf}, {"stroke_opacity": -0.01}, {"fill_opacity": 2},
                      {"stroke_miterlimit": 4}, {"dx": math.nan}, {"dx": True}, {"size": -2},
                      {"formula": "x", "fill": tile}, {"formula": "x", "fill_opacity": 0}):
            with self.subTest(style=style):
                with self.assertRaises(ValueError):
                    s.measure_text(width=300, spans=[("x", style)])
                with self.assertRaises(ValueError):
                    g.text(100, 70, 300, spans=[("x", style)])
        for params in ({"stroke": tile}, {"stroke_opacity": math.nan}, {"fill_opacity": -1},
                       {"fill": (tile, 1.1)}, {"color": "url(#foreign)"}, {"preserve_space": "false"}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                g.text(100, 70, 300, "x", **params)
        g.text(100, 70, 300, color=tile, spans=[("x", {"formula": "x", "fill": "#003366"})])
        s.render()
        g.text(100, 180, 300, fill=tile, spans=[("x", {"formula": "x"})])
        with self.assertRaisesRegex(ValueError, "visible solid"):
            s.render()
