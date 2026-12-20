#!/usr/bin/env python3
"""PPT Master - SVG Slide Composer Tests

Exercise the standalone composer and the Quick SVG-to-PPTX pipeline.

Usage:
    python3 -m unittest tests.test_svg_slide

Examples:
    python3 -m unittest tests.test_svg_slide.SlidePipelineTests

Dependencies:
    Pillow, skia-pathops and the local PPT Master scripts.
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from pptx_to_svg.preset_authoring import validate_authored_preset_tree  # noqa: E402
from svg_draft import Draft  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_slide import Grid, Rect, Slide  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from text_measure import measure_text, wrap_text  # noqa: E402


def _run_cli(script: str, *args: str | Path) -> str:
    result = subprocess.run(
        [sys.executable, _SCRIPTS_DIR / script, *args],
        capture_output=True, encoding="utf-8",
    )
    if result.returncode:
        raise AssertionError(f"{script} exited {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result.stdout


class SlidePipelineTests(unittest.TestCase):
    def test_quick_project_exports_native_objects_without_warnings(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        project = Path(temporary.name) / "survey_ppt169_20261220"
        output = project / "svg_output"
        output.mkdir(parents=True)
        (project / "images").mkdir()
        Image.new("RGB", (1600, 900), "#257580").save(project / "images" / "lake.png")
        _run_cli("icon_sync.py", project, "chunk-filled/route")

        cover = Slide(project_path=project, role="cover")
        cover.bg_photo(0, 0, 1280, 720, "lake.png")
        cover.scrim(0, 0, 1280, 720)
        with cover.group("hero-copy") as hero:
            hero.icon("chunk-filled/route", 72, 200, 48, fill="#FFFFFF")
            hero.text(72, 264, 600, "湖区调查", size=56, weight="bold", color="#FFFFFF")
            hero.text(72, 346, 600, "2026 · Lake survey", size=24, color="#FFFFFF",
                      spans=[("2026", {"fill": "#AAFFEE", "font-weight": "bold"}), (" · Lake survey", {})])
        cover.save(output / "01_cover.svg")

        survey = Slide(project_path=project)
        survey.group("lake").photo(72, 100, 512, 512, "lake.png", focal=(0.8, 0.2), clip="snip1Rect")
        summary = survey.group("summary")
        summary.picture_text(672, 154, "路线", image="lake.png", size=64)
        summary.preset("chevron", 672, 280, 72, 64, fill="#22778A")
        survey.preset("hexagon", 780, 280, 72, 64, fill="#22778A")
        summary.boolean("subtract", [
            {"type": "rect", "frame": [888, 280, 72, 64]},
            {"type": "circle", "cx": 924, "cy": 312, "r": 18},
        ], fill="#22778A")
        survey.save(output / "02_survey.svg")

        data = Slide(project_path=project)
        data.group("title").text(64, 52, 600, "采样数据", size=40)
        data.chart("survey-chart", {
            "type": "column_chart", "frame": [64, 132, 640, 380],
            "categories": ["Q1", "Q2", "Q3"], "series": [{"name": "R&D", "values": [12, 20, 30]}],
        })
        data.table("survey-table", {
            "type": "record_table", "frame": [742, 132, 474, 280],
            "headers": ["Region", "Net"], "rows": [["East", 20], ["North", 10]],
        })
        data.formula("ratio", r"\frac{a}{b}", 742, 464, 474, 128, size=32, preview_text="a / b")
        data.save(output / "03_data.svg")

        expansion = json.loads(_run_cli("data_visual_svg.py", "expand", project))
        self.assertEqual(expansion["expanded"], 2)
        quality = json.loads(_run_cli(
            "svg_quality_checker.py", project, "--quick-generate", "--canonical-authoring",
            "--stage", "final", "--receipt", "json",
        ))
        self.assertEqual(quality["files_checked"], 3)
        self._assert_clean(quality)

        _run_cli("svg_to_pptx.py", project, "--quick-generate", "--draft", "--native-charts-and-tables")
        draft = project / "validation" / "preview" / "draft.pptx"
        self._assert_clean(json.loads(_run_cli("pptx_delivery_check.py", draft, "--json")))
        report = json.loads(draft.with_suffix(".report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "passed", report["checks"])
        package = report["package"]
        self.assertEqual((package["slides"], package["charts"], package["tables"], package["workbooks"]),
                         (3, 1, 1, 1))

        with zipfile.ZipFile(draft) as archive:
            cover_xml = ET.fromstring(archive.read("ppt/slides/slide1.xml"))
            survey_xml = ET.fromstring(archive.read("ppt/slides/slide2.xml"))
            data_xml = ET.fromstring(archive.read("ppt/slides/slide3.xml"))
        self.assertIsNotNone(cover_xml.find("./{*}cSld/{*}bg"))
        self.assertIsNotNone(survey_xml.find(".//{*}pic/{*}spPr/{*}custGeom"))
        crop = survey_xml.find(".//{*}pic/{*}blipFill/{*}srcRect")
        self.assertEqual(crop.attrib, {"l": "35000", "t": "0", "r": "8750", "b": "0"})
        self.assertIsNotNone(survey_xml.find(".//{*}rPr/{*}blipFill/{*}blip"))
        presets = {node.get("prst") for node in survey_xml.iterfind(".//{*}prstGeom")}
        self.assertTrue({"chevron", "hexagon"} <= presets, presets)
        math = {"m": "http://schemas.openxmlformats.org/officeDocument/2006/math"}
        fraction = data_xml.find(".//m:oMath/m:f", math)
        self.assertIsNotNone(fraction)
        self.assertEqual(fraction.findtext("m:num/m:r/m:t", namespaces=math), "a")
        self.assertEqual(fraction.findtext("m:den/m:r/m:t", namespaces=math), "b")

    def _assert_clean(self, receipt: dict) -> None:
        self.assertEqual(receipt["status"], "passed", receipt)
        self.assertEqual(receipt["blocking_count"], 0, receipt)
        self.assertEqual(receipt["warning_count"], 0, receipt)


class GeometryTests(unittest.TestCase):
    def test_rect_and_weighted_splits(self) -> None:
        r = Rect(10, 20, 340, 220)
        self.assertEqual((r.right, r.bottom, r.cx, r.cy, r.size), (350, 240, 180, 130, (340, 220)))
        self.assertEqual(r.inset(10), Rect(20, 30, 320, 200))
        self.assertEqual(r.inset(10, 20), Rect(20, 40, 320, 180))
        self.assertEqual(r.split_h(3, gap=20), [Rect(x, 20, 100, 220) for x in (10, 130, 250)])
        self.assertEqual(r.split_h([2, 1], gap=10), [Rect(10, 20, 220, 220), Rect(240, 20, 110, 220)])
        self.assertEqual(r.split_v([1, 2], gap=10), [Rect(10, 20, 340, 70), Rect(10, 100, 340, 140)])
        self.assertEqual(r.split_v(2)[1], Rect(10, 130, 340, 110))
        self.assertEqual(r.cells(2, 3, gap=20)[1][1], Rect(130, 140, 100, 100))
        self.assertEqual(r.cells(2, 3, gap=20, gap_x=5, gap_y=0)[1][2], Rect(240, 130, 110, 110))

    def test_grid_coordinates_and_bottom_anchor(self) -> None:
        grid = Grid()
        self.assertEqual(grid.content, Rect(72, 56, 1136, 608))
        self.assertEqual(grid.span(1, 12), grid.content)
        self.assertAlmostEqual(grid.col(12).right, 1208)
        grid = Grid(660, 360, margin_x=20, margin_y=30, cols=3, gutter=10)
        self.assertEqual(grid.col(2, 2, top=60, bottom=300), Rect(230, 60, 410, 240))
        self.assertEqual(grid.span(2, 3, bottom=300, height=240), grid.col(2, 2, top=60, height=240))
        self.assertEqual(grid.col(1, height=25), Rect(20, 30, 200, 25))

    def test_invalid_frames_splits_and_spans(self) -> None:
        g = Grid()
        r = g.content
        cases = [
            lambda: Rect(0, 0, 0, 1), lambda: Rect(math.inf, 0, 1, 1),
            lambda: r.inset(r.w / 2), lambda: r.split_h(0), lambda: r.split_h(3, gap=600),
            lambda: r.split_v([]), lambda: r.split_v([1, -1]), lambda: r.split_h([1, math.nan]),
            lambda: r.cells(-1, 2), lambda: r.cells(1, 2, gap=-1),
            lambda: Grid(margin_x=-1), lambda: Grid(cols=0), lambda: Grid(gutter=130),
            lambda: g.col(0), lambda: g.col(12, 2), lambda: g.span(3, 2),
            lambda: g.col(2, top=70, bottom=30), lambda: g.span(2, 3, top=10, bottom=30, height=10),
            lambda: g.col(1, bottom=750), lambda: g.col(1, height=0),
        ]
        for i, case in enumerate(cases):
            with self.subTest(case=i), self.assertRaises(ValueError):
                case()


class PageTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        self.output = self.project / "svg_output"
        self.images = self.project / "images"
        self.images.mkdir()
        self.slide = Slide(project_path=self.project)
        self.page = self.output / "01.svg"

    def check_page(self) -> ET.Element:
        self.slide.save(self.page)
        self.check_written_page()
        return ET.parse(self.page).getroot()

    def check_written_page(self) -> None:
        checker = SVGQualityChecker(quick_generate=True, canonical_authoring=True)
        result = checker.check_file(str(self.page))
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        xml, *_ = convert_svg_to_slide_shapes(self.page, resource_root=self.project, native_objects=True)
        self.assertTrue(ET.fromstring(xml).tag.endswith("}sld"))

    def test_root_defaults_roles_and_input_validation(self) -> None:
        root = ET.fromstring(self.slide.render())
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertEqual(root.attrib, {"lang": "zh-CN", "viewBox": "0 0 1280 720",
                                      "font-family": "Microsoft YaHei, Segoe UI, sans-serif",
                                      "data-pptx-page-role": "content"})
        self.assertEqual(root[0].attrib, {"width": "1280", "height": "720", "fill": "#FFFFFF"})
        for role in ("cover", "section", "toc", "closing"):
            root = ET.fromstring(Slide(role=role, bg="#ddeeff").render())
            self.assertEqual(root.get("data-pptx-page-role"), "ending" if role == "closing" else role)
            self.assertEqual(root[0].get("fill"), "#DDEEFF")
        for kwargs in (dict(role="slide"), dict(width=-1), dict(height=math.nan), dict(font=" "),
                       dict(lang=""), dict(bg="#FFF"), dict(bg="red"), dict(bg="#11XXFF")):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Slide(**kwargs)

    def test_ids_empty_groups_and_explicit_bounds(self) -> None:
        for key in ("", " ", "bad id", "3d", "a/b", None):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.slide.group(key)
        hero = self.slide.group("hero", bounds=(8, 10, 320, 80))
        with self.assertRaisesRegex(ValueError, "Empty group"):
            self.slide.render()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.slide.group("hero")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.slide.rule(1, 2, 20, 2, id="hero")
        hero.text(12, 14, 250, "研报 · April")
        self.slide.group("detail", bounds=Rect(10, 120, 400, 50)).text(12, 121, 300, "Detail")
        root = self.check_page()
        self.assertEqual(root[1].get("data-pptx-bounds"), "8 10 320 80")
        self.assertEqual(root[2].get("data-pptx-bounds"), "10 120 400 50")
        self.assertEqual(self.slide.render(), self.page.read_text(encoding="utf-8"))

    def test_morph_and_clamped_visual_bounds(self) -> None:
        self.slide.group("edge").rect(-10, -10, 1300, 100, fill="#11AABB")
        self.slide.group("next", morph_staging=True).text(1300, 190, 200, "Next")
        root = self.check_page()
        self.assertEqual(root[1].get("data-pptx-bounds"), "0 0 1280 90")
        self.assertEqual(root[2].get("data-pptx-morph-staging"), "true")
        self.assertTrue(root[2].get("data-pptx-bounds").startswith("1300 190 "))
        self.slide.group("bad", morph_staging=True).text(100, 100, 200, "Visible")
        with self.assertRaisesRegex(ValueError, "off-canvas"):
            self.slide.render()

    def test_body_wrapping_bounds_and_stacking(self) -> None:
        content = "年报摘要 · China & Asia — 2026 市场调研与展望\n第二部分 <Summary>"
        with self.slide.group("body") as g:
            bottom = g.text(80, 72, 214, content, size=20)
        lines = []
        for paragraph in content.split("\n"):
            lines.extend(wrap_text(paragraph, size=20, max_width=214, family=self.slide.font)[0])
        self.assertGreater(len(lines), 2)
        self.assertEqual(bottom, 72 + 24 + (len(lines) - 1) * 30)
        self.assertEqual(self.slide.group("next").text(80, bottom, 400, "Heading\n标题", size=32),
                         bottom + 40 + 38.4)
        root = self.check_page()
        text = root[1][0]
        self.assertEqual(text.get("y"), "89")
        self.assertEqual([text.text] + [row.text for row in text], lines)
        self.assertTrue(all(t.attrib == {"x": "80", "dy": "30"} for t in text))
        left, top, width, height = map(float, root[1].get("data-pptx-bounds").split())
        self.assertEqual((left, top, height), (80, 72, bottom - 72))
        expected = max(measure_text(line, size=20, family=self.slide.font) for line in lines)
        self.assertGreaterEqual(width, expected - 1e-8)
        self.assertAlmostEqual(width, expected, delta=0.01)
        self.assertAlmostEqual(float(root[2][0].get("y")), bottom + 0.85 * 32)
        self.assertEqual(root[2][0][0].get("dy"), "40")
        self.assertIn("—", self.slide.render())

    def test_inline_runs_across_wrapped_lines_and_blank_paragraph(self) -> None:
        spans = [("第一章 ", {}), ("Research & 发展方向与数据来源", {"color": "#ff3322", "weight": "bold"}),
                 ("\n\nEnglish  notes", {"font-style": "italic"})]
        g = self.slide.group("story")
        bottom = g.text(500, 80, 200, "", spans=spans, align="middle", leading=1.6, letter_spacing=0.2)
        root = self.check_page()
        text = root[1][0]
        self.assertEqual(text.get("text-anchor"), "middle")
        self.assertEqual(text[0].attrib, {"x": "500", "dy": "0"})
        self.assertEqual(text[-1].get("dy"), "64")
        self.assertGreaterEqual(len(text), 3)
        self.assertEqual(bottom, 104 + sum(float(row.get("dy")) for row in text))
        self.assertEqual("".join(text.itertext()).replace(" ", ""), "第一章Research&发展方向与数据来源Englishnotes")
        self.assertTrue(all("text-anchor" not in n.attrib for n in text.iterfind(".//{*}tspan")))
        styled = text.findall(".//{*}tspan[@fill='#FF3322']")
        self.assertTrue(styled and all(run.get("font-weight") == "bold" for run in styled))
        self.assertTrue(all("x" not in run.attrib and "dy" not in run.attrib for run in styled))
        with self.assertRaises(ValueError):
            g.text(10, 20, 120, "A", spans=[("B", {})])
        with self.assertRaises(ValueError):
            g.text(10, 20, 120, "A", spans=[("A", {"x": 10})])

    def test_effects_and_primitive_bounds(self) -> None:
        stops = [(0, "#FFAA00"), (1, ("#000000", 0.75))]
        linear = self.slide.linear_gradient(stops, angle=30, id="slope")
        radial = self.slide.radial_gradient(stops, id="light")
        shadow = self.slide.drop_shadow("shade", dx=2, dy=4, blur=3)
        self.assertEqual((linear, radial, shadow), ("url(#slope)", "url(#light)", "url(#shade)"))
        self.slide.rule(60, 55, 280, 55, dash=[4, 4], opacity=0.7)
        g = self.slide.group("art")
        self.assertIs(g.rect(60, 80, 100, 110, fill=linear, filter=shadow), g)
        g.circle(200, 110, 24, fill=radial).ellipse(300, 115, 40, 20, fill="#BB8822")
        g.polygon([(300, 180), (360, 170), (372, 230)], fill="#FEAB10")
        g.path("M 380 90 Q 390 120 420 100 Z", fill="#123456")
        g.line(40, 250, 480, 250, stroke_width=4).rule(40, 290, 480, 290, width=2)
        root = self.check_page()
        self.assertEqual(root.find("./{*}defs/{*}filter/{*}feDropShadow").get("stdDeviation"), "3")
        self.assertEqual(root.find("./{*}line").get("data-pptx-role"), "decoration")
        self.assertEqual(root.find("./{*}line").get("stroke-dasharray"), "4 4")
        self.assertEqual(root.find("./{*}g").get("data-pptx-bounds"), "38 80 444 211")
        with self.assertRaises(ValueError):
            self.slide.group("light")
        with self.assertRaises(ValueError):
            self.slide.linear_gradient([(1, "#FFFFFF"), (0, "#AAAAAA")])

    def test_scrim_is_directional_and_ends_at_zero(self) -> None:
        for side, axis in {"left": (0, 0.5, 1, 0.5), "right": (1, 0.5, 0, 0.5),
                           "top": (0.5, 0, 0.5, 1), "bottom": (0.5, 1, 0.5, 0)}.items():
            with self.subTest(side=side):
                self.slide = Slide()
                self.slide.scrim(0, 0, 1280, 720, side=side)
                root = self.check_page()
                gradient = root.find("./{*}defs/{*}linearGradient")
                self.assertEqual(tuple(float(gradient.get(k)) for k in ("x1", "y1", "x2", "y2")), axis)
                self.assertEqual([stop.get("offset") for stop in gradient],
                                 ["0%", "16%", "34%", "52%", "70%", "86%", "100%"])
                self.assertEqual([stop.get("stop-opacity") for stop in gradient],
                                 ["0.8", "0.72", "0.576", "0.384", "0.2", "0.064", "0"])
                self.assertEqual(root[-1].get("fill"), f"url(#{gradient.get('id')})")
                self.assertTrue(root[-1].get("id"))
                self.assertEqual(root[-1].get("data-pptx-role"), "decoration")

    def test_text_align_accepts_css_aliases(self) -> None:
        with self.slide.group("aligned") as g:
            g.text(80, 60, 200, "Left", align="left")
            g.text(640, 140, 200, "Center", align="center")
            g.text(1200, 220, 200, "Right", align="right")
        root = self.check_page()
        anchors = [node.get("text-anchor") for node in root.findall("./{*}g/{*}text")]
        self.assertEqual(anchors, ["start", "middle", "end"])
        with self.assertRaises(ValueError):
            self.slide.group("bad-align").text(80, 300, 200, "Oops", align="justify")

    def test_inline_diagram_fragment_lifts_defs_and_validates(self) -> None:
        theme = {
            "surface": "#F5F2EB", "border": "#D5CEC1",
            "text": "#1A1917", "secondary_text": "#55524B",
            "accent": "#22778A", "connector": "#22778A",
            "title_size": 20, "body_size": 15,
        }
        self.slide.diagram("steps", {
            "kind": "sequence", "item_style": "card", "connector": "arrow",
            "frame": [80, 120, 1120, 220], "theme": theme,
            "nodes": [
                {"id": "n1", "title": "Intake", "body": "Collect sources"},
                {"id": "n2", "title": "Compose", "body": "Build native SVG"},
                {"id": "n3", "title": "Publish", "body": "Verify and ship"},
            ],
        })
        root = self.check_page()
        self.assertIsNotNone(root.find("./{*}defs/{*}marker[@id='steps--arrow']"))
        diag_group = root.find("./{*}g[@id='steps']")
        self.assertIsNotNone(diag_group)
        self.assertIsNone(diag_group.find("./{*}defs"))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.slide.group("steps")

    def test_preset_atoms_boolean_and_icons(self) -> None:
        self.slide.preset("hexagon", 80, 88, 140, 112, fill="#FFFFFF", stroke="#AAAABB", id="hex")
        g = self.slide.group("row")
        g.preset("chevron", 300, 88, 160, 112, fill="#DD1122", opacity=0.8,
                 adjustments={"adj": "20%"}, rotate=12)
        g.boolean("subtract", [{"type": "rect", "frame": [500, 88, 140, 112]},
                               {"type": "circle", "cx": 570, "cy": 144, "r": 14}], fill="#CC4411")
        root = self.check_page()
        self.assertEqual(validate_authored_preset_tree(root), [])
        for atom in (root[1], root[2][0]):
            self.assertEqual(atom.get("data-pptx-authoring"), "preset")
            self.assertIn("data-pptx-frame", atom.attrib)
            self.assertNotIn("data-pptx-bounds", atom.attrib)
        self.assertEqual(root[2][0].get("fill-opacity"), "0.8")
        self.assertEqual(root[2][1].get("d").count("M"), 2)
        g.icon("tabler-outline/home", 720, 88, 32).icon("custom/art", 820, 88, preserve_color=True)
        icons = ET.fromstring(self.slide.render()).findall(".//{*}use")
        self.assertEqual(icons[0].get("stroke-width"), "2")
        self.assertEqual(icons[1].get("data-icon-style"), "preserve-color")
        self.assertNotIn("fill", icons[1].attrib)


    def test_italic_reflows_and_matches_drawingml_bounds(self) -> None:
        self.slide.group("italic").text(320, 80, 100, "One two three four five six", style="italic")
        root = self.check_page()
        self.assertLessEqual(float(root[1].get("data-pptx-bounds").split()[2]), 100)

    def test_invalid_text_and_unresolved_paint(self) -> None:
        self.slide.group("text").text(30, 100, 300, "Bad\x07text")
        with self.assertRaises(ValueError):
            self.slide.save(self.page)
        self.assertFalse(self.page.exists())
        slide = Slide()
        slide.group("shape").rect(40, 40, 200, 120, fill="url(#missing)")
        with self.assertRaises(ValueError):
            slide.render()

    def test_focal_crop_and_centered_fit_modes(self) -> None:
        Image.new("RGB", (800, 400)).save(self.images / "source.png")
        g = self.slide.group("windows")
        frame = g.photo(80, 100, 200, 200, "source.png", focal=(0.8, 0.2), alt="City & lake")
        self.assertEqual(frame, Rect(80, 100, 200, 200))
        g.photo(320, 100, 200, 200, self.images / "source.png")
        g.photo(560, 100, 200, 200, "../images/source.png", fit="contain")
        g.photo(800, 100, 400, 200, "source.png", focal=(0.8, 0.2))
        g.photo(80, 320, 719.9958, 360, "source.png", focal=(0.5, 0.1))
        root = self.check_page()
        crop, center, contain, same, near = root.find("./{*}g")
        self.assertEqual(crop.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertEqual(crop.get("viewBox"), "0.4 0 0.5 1")
        self.assertEqual(crop.get("overflow"), "hidden")
        self.assertEqual(crop.get("preserveAspectRatio"), "none")
        self.assertNotIn("data-pptx-crop", crop.attrib)
        self.assertEqual(crop[0].attrib, {"href": "../images/source.png", "x": "0", "y": "0",
                                          "width": "1", "height": "1", "preserveAspectRatio": "none",
                                          "data-pptx-alt": "City & lake"})
        for node in (center, same, near):
            self.assertEqual(node.get("preserveAspectRatio"), "xMidYMid slice")
        self.assertEqual(contain.get("preserveAspectRatio"), "xMidYMid meet")
        self.assertNotIn("clip-path", contain.attrib)
        with self.assertRaises(ValueError):
            g.photo(0, 0, 200, 200, "source.png", fit="contain", clip="circle")
        with self.assertRaises(ValueError):
            g.photo(0, 0, 200, 200, "source.png", focal=(-0.1, 0.5))

    def test_exif_rotation_changes_the_cropped_axis(self) -> None:
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (800, 400)).save(self.images / "rotated.jpg", exif=exif)
        self.slide.group("oriented").photo(120, 60, 320, 180, "rotated.jpg", focal=(0.8, 0.2))
        crop = self.check_page().find("./{*}g/{*}svg")
        u, v, uw, uh = map(float, crop.get("viewBox").split())
        self.assertEqual((u, v, uw, uh), (0, 0.14375, 1, 0.28125))
        self.assertAlmostEqual(400 * uw / (800 * uh), 320 / 180)

    def test_photo_clips_preserve_contours_and_border_coordinates(self) -> None:
        Image.new("RGB", (800, 400)).save(self.images / "lake.png")
        self.slide.bg_photo(0, 0, 1280, 720, "lake.png", focal=(0.8, 0.2))
        g = self.slide.group("images")
        g.photo(20, 40, 180, 180, "lake.png", clip="snip1Rect")
        g.photo(220, 40, 180, 180, "lake.png", clip="snip1Rect", clip_adjustments={"adj": "20%"},
                focal=(0.8, 0.2), border="#FF3300", border_width=2)
        g.photo(420, 40, 180, 180, "lake.png", clip=[(420, 40), (600, 40), (420, 220)])
        g.photo(620, 40, 180, 180, "lake.png", rx=12)
        g.photo(820, 40, 180, 180, "lake.png", clip="roundRect", rx=18, focal=(0.8, 0.2))
        g.photo(1020, 40, 180, 180, "lake.png", clip="M1020 40H1200V220Z", focal=(0.8, 0.2))
        root = self.check_page()
        bg = root.find("./{*}image")
        self.assertEqual(bg.get("data-pptx-role"), "background")
        self.assertEqual((bg.get("x"), bg.get("width")), ("-128", "1440"))
        self.assertTrue(bg.get("id"))
        defs = {node.get("id"): node for node in root[0]}
        center, crop, border, poly, rounded, unit_round, custom = root.find("./{*}g")

        def contour(node):
            definition = defs[node.get("clip-path")[5:-1]]
            self.assertEqual(definition.get("clipPathUnits"), "userSpaceOnUse")
            self.assertEqual(len(definition), 1)
            self.assertNotIn("transform", definition[0].attrib)
            return definition[0]

        self.assertEqual(contour(bg).get("width"), "1280")
        self.assertEqual(center.get("preserveAspectRatio"), "xMidYMid slice")
        self.assertIn("M 20 40", contour(center).get("d"))
        self.assertEqual(crop.get("data-pptx-crop"), "1")
        self.assertNotIn("clip-path", crop.attrib)
        self.assertEqual(crop.get("viewBox"), "0.4 0 0.5 1")
        self.assertEqual(contour(crop[0]).get("d"), "M 0.4 0 L 0.8 0 L 0.9 0.2 L 0.9 1 L 0.4 1 Z")
        self.assertEqual(border.get("stroke"), "#FF3300")
        self.assertIn("M 220 40 L 364 40", border.get("d"))
        self.assertEqual(contour(poly).get("points"), "420,40 600,40 420,220")
        self.assertEqual(contour(rounded).get("rx"), "12")
        self.assertEqual(contour(unit_round[0]).attrib, {
            "x": "0.4", "y": "0", "width": "0.5", "height": "1", "rx": "0.05", "ry": "0.1",
        })
        self.assertEqual(contour(custom[0]).get("d"), "M 0.4 0 L 0.9 0 L 0.9 1 Z")

    def test_shaped_crops_and_rejection_of_multiple_contours(self) -> None:
        Image.new("RGB", (800, 400)).save(self.images / "source.png")
        g = self.slide.group("shaped")
        for n, clip in enumerate(("circle", "ellipse", "roundRect", "snip2DiagRect", "parallelogram",
                                  "trapezoid", "hexagon", "octagon", "chevron", "homePlate", "arch")):
            g.photo(40 + n % 4 * 300, 40 + n // 4 * 220, 270, 168, "source.png", clip=clip, focal=(0.8, 0.2))
        root = self.check_page()
        self.assertEqual(len(root.findall(".//{*}svg[@data-pptx-crop='1']")), 11)
        for clip in ("donut", "M0 0L50 50", "M0 0H80V80ZM10 10H40V40Z", "bogus"):
            with self.subTest(clip=clip), self.assertRaises(ValueError):
                g.photo(0, 0, 100, 100, "source.png", clip=clip)

    def test_picture_text_and_external_file(self) -> None:
        with tempfile.TemporaryDirectory() as source:
            path = Path(source) / "texture.png"
            Image.new("RGB", (80, 40)).save(path)
            g = self.slide.group("texture")
            bottom = g.picture_text(100, 200, "Title", image=path, size=80, opacity=0.85)
            root = self.check_page()
        self.assertEqual(bottom, 296)
        pattern = root.find("./{*}defs/{*}pattern")
        self.assertEqual(pattern.get("data-pptx-text-image-fill"), "stretch")
        for key in ("patternUnits", "patternContentUnits"):
            self.assertEqual(pattern.get(key), "objectBoundingBox")
        self.assertEqual((pattern.get("width"), pattern.get("height")), ("1", "1"))
        self.assertEqual(pattern[0].get("preserveAspectRatio"), "none")
        self.assertTrue(pattern[0].get("href").startswith("data:image/png;base64,"))
        text = root.find("./{*}g/{*}text")
        self.assertEqual((text.get("y"), text.get("fill-opacity")), ("268", "0.85"))
        self.assertEqual(text.get("fill"), f"url(#{pattern.get('id')})")

    def test_visual_declarations_and_formula_preview(self) -> None:
        spec = {"type": "column_chart", "frame": [40, 80, 560, 320], "categories": ["A&B", "<C>"]}
        self.slide.chart("trend", spec).table("data", {"type": "record_table"})
        self.slide.formula("fraction", r"\frac{x}{\sqrt{y}}", 680, 80, 500, 200)
        root = ET.fromstring(self.slide.render())
        chart, table, formula = root.findall("./{*}g")
        for stub in (chart, table):
            self.assertEqual(set(stub.attrib), {"id", "data-pptx-visual-spec"})
            self.assertEqual(stub.get("data-pptx-visual-spec"), "1")
            self.assertEqual(stub[0].get("type"), "application/json")
        self.assertEqual(json.loads(chart[0].text), spec)
        self.assertEqual(formula.get("data-pptx-bounds"), "680 80 500 200")
        self.assertEqual(formula.get("data-pptx-replace-with"), "formula")
        self.assertEqual(json.loads(formula[0].text)["latex"], r"\frac{x}{\sqrt{y}}")
        self.assertEqual(formula[1].text, "(x)/(√(y))")
        self.assertEqual(formula[1].get("text-anchor"), "middle")

    def test_fragment_and_mermaid_expansion(self) -> None:
        draft = Draft("map", 100, 100)
        draft.rect(0, 0, 100, 100, fill="#112244")
        draft.save(self.project / "fragments/map.svg")
        manifest = {"components": {"map": {"file": "fragments/map.svg"}}}
        (self.project / "svg_components.json").write_text(json.dumps(manifest), encoding="utf-8")
        self.slide.component("map", 20, 40, width=100, height=100, id="local")
        self.slide.mermaid("flow", {"frame": [240, 40, 960, 480], "code": "flowchart LR\nA --> B"})
        self.slide.save(self.page)
        root = ET.parse(self.page).getroot()
        self.assertEqual(root[1].get("data-pptx-component"), "map")
        self.assertEqual(root[2].get("data-pptx-mermaid"), "1")
        _run_cli("svg_components.py", "expand", self.project)
        _run_cli("mermaid_to_svg.py", "expand", self.project)
        root = ET.parse(self.page).getroot()
        local = root.find("./{*}g[@id='local']")
        self.assertEqual(local.get("transform"), "translate(20 40)")
        self.assertEqual(local.get("data-pptx-bounds"), "20 40 100 100")
        self.assertEqual(root.find("./{*}g[@id='flow']").get("data-pptx-mermaid-expanded"), "flowchart")
        self.check_written_page()
        with self.assertRaises(FileExistsError):
            self.slide.save(self.page)

    def test_guard_tracks_multiple_files_and_rejects_unknown_edits(self) -> None:
        slide = Slide()
        slide.group("intro").text(50, 50, 500, "Before")
        self.assertEqual(slide.save(self.page), self.page)
        slide.group("more").text(50, 160, 500, "After")
        slide.save(self.page)
        expected = self.page.read_bytes()
        self.assertIn(b"After", expected)
        other = self.slide.save(self.output / "02.svg")
        manifest = self.project / "validation/svg_slide_hashes.json"
        original = manifest.read_bytes()
        self.assertEqual(json.loads(original), {"schema_version": 1, "hashes": {
            "svg_output/01.svg": hashlib.sha256(expected).hexdigest(),
            "svg_output/02.svg": hashlib.sha256(other.read_bytes()).hexdigest(),
        }})
        self.page.write_bytes(b"outside edit")
        with self.assertRaisesRegex(FileExistsError, "Modified outside svg_slide.py; pass force=True to overwrite"):
            slide.save(self.page)
        self.assertEqual(self.page.read_bytes(), b"outside edit")
        self.assertEqual(manifest.read_bytes(), original)
        slide.save(self.page, force=True)
        self.assertEqual(self.page.read_bytes(), expected)
        slide.save(self.page)
        unknown = self.output / "03.svg"
        unknown.write_bytes(expected)
        with self.assertRaises(FileExistsError):
            slide.save(unknown)
        self.assertFalse(list(self.output.glob("*.tmp")))

    def test_symlinks_are_never_followed_even_with_force(self) -> None:
        self.output.mkdir()
        victim = self.project / "existing.svg"
        victim.write_text("preserve", encoding="utf-8")
        self.page.symlink_to(victim)
        alias = self.project / "alias"
        alias.symlink_to(self.output, target_is_directory=True)
        for path in (self.page, alias / "02.svg"):
            with self.assertRaisesRegex(ValueError, "symlink"):
                self.slide.save(path, force=True)
        manifest = self.project / "validation/svg_slide_hashes.json"
        manifest.parent.mkdir()
        manifest.symlink_to(victim)
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.slide.save(self.output / "02.svg", force=True)
        self.assertFalse((self.output / "02.svg").exists())
        self.assertEqual(victim.read_text(encoding="utf-8"), "preserve")

    def test_concurrent_writes_update_one_manifest_across_directories(self) -> None:
        def save_page(i):
            slide = Slide(project_path=self.project)
            slide.group("label").text(50, 50, 400, f"Page {i}")
            return slide.save(self.project / f"unit{i}" / "01.svg")

        with ThreadPoolExecutor(max_workers=4) as pool:
            paths = list(pool.map(save_page, range(8)))
        manifest = self.project / "validation/svg_slide_hashes.json"
        hashes = json.loads(manifest.read_text(encoding="utf-8"))["hashes"]
        self.assertEqual(hashes, {
            p.relative_to(self.project).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths
        })

    def test_describe_cli(self) -> None:
        card = _run_cli("svg_slide.py", "describe")
        self.assertLess(len(card), 5000)
        for word in ("Rect", "Grid", "Slide", "Group", "top-of-box", "bottom_y", "text(", "photo(",
                     "picture_text(", "scrim(", "preset(", "boolean(", "chart(", "table(", "mermaid(",
                     "component(", "icon(", "formula(", "save(", "force=True"):
            self.assertIn(word, card)
        compile(card, "describe", "exec")
