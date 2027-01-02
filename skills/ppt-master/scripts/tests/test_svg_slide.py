#!/usr/bin/env python3
"""PPT Master - SVG Slide Composer Tests

Exercise the standalone composer and the SVG-to-PPTX pipeline in Quick Mode.

Usage:
    python3 -m unittest tests.test_svg_slide

Examples:
    python3 -m unittest tests.test_svg_slide.SlidePipelineTests

Dependencies:
    Pillow, skia-pathops and the local PPT Master scripts.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from composition_recall import CompositionStudy  # noqa: E402
from diagram_layout.colors import _luminance  # noqa: E402
from pptx_to_svg.preset_authoring import connector_target, validate_authored_preset_tree  # noqa: E402
from stamp_native_fallbacks import (  # noqa: E402
    NativeFallbackStampError,
    prepare_native_fallback_baselines,
    stamp_file,
)
from svg_draft import Draft  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_slide import Grid, Rect, Slide  # noqa: E402
from svg_to_pptx.animation_config import build_scaffold  # noqa: E402
from svg_to_pptx.drawingml.connectors import resolve_connector_targets  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.drawingml.elements import drawingml_text_frame_width_emu  # noqa: E402
from svg_to_pptx.drawingml.utils import px_to_emu  # noqa: E402
from svg_to_pptx.semantic_markers import STRUCTURAL_ROLES  # noqa: E402
from svg_write_guard import SvgWriteConflict, guarded_svg_batch, guarded_svg_replace  # noqa: E402
from text_measure import measure_text, wrap_text  # noqa: E402


def _run_cli(script: str, *args: str | Path) -> str:
    result = subprocess.run(
        [sys.executable, _SCRIPTS_DIR / script, *args],
        capture_output=True, encoding="utf-8",
    )
    if result.returncode:
        raise AssertionError(f"{script} exited {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def _effects_page(project: Path) -> Path:
    (project / "images").mkdir(parents=True)
    Image.new("RGB", (600, 400), "#205570").save(project / "images" / "lake.png")
    ink, sea, clay = "#162A39", "#137A83", "#CA5826"
    s = Slide(project_path=project, lang="en-US", font="Arial, sans-serif", bg="#F4F7F2")
    glow = s.glow()
    shadow = s.drop_shadow(blur=5, dy=4)
    pattern = s.pattern("smGrid", "#184960", "#D3EFE1", fg_opacity=0.65, bg_opacity=0.35)
    grad = s.linear_gradient([(0, sea), (1, clay)], angle=30)
    s.bg_photo(1020, 80, 140, 140, "lake.png", clip="circle", filter=glow)
    s.line(80, 164, 710, 164, stroke=sea, stroke_width=3, dash="lgDash", marker_end="arrow")
    s.rule(80, 600, 740, 600, stroke=clay, width=2, dash=(7, 3), marker_start="dot")
    with s.group("title") as g:
        g.text(80, 52, 780, "Lake survey", size=52, font="Georgia, serif", fill=grad,
               stroke=ink, stroke_width=1.5, rotate=-5, filter=glow)
    with s.group("sample") as g:
        g.text(80, 205, 660, "Surface area and samples", size=28, color=ink)
        g.text(80, 260, 660, "H2S per m2", size=28, color=ink, rotate=6, spans=[
            ("H", {}), ("2", {"sub": True}), ("S", {"underline": True, "strike": True}),
            (" per ", {"italic": True, "letter_spacing": 1, "opacity": 0.7}),
            ("m", {}), ("2", {"sup": True}),
        ])
    with s.group("symbols") as g:
        g.rect(80, 360, 120, 70, rx=12, fill=pattern, rotate=12)
        g.circle(262, 395, 35, fill=sea, rotate=20)
        g.ellipse(375, 395, 48, 30, fill=clay, rotate=-20)
        g.polygon([(480, 365), (550, 365), (515, 425)], fill=sea, rotate=15)
        g.preset("hexagon", 600, 360, 90, 70, fill=clay, rotate=10)
        g.line(80, 470, 670, 470, stroke=sea, stroke_width=3, dash="dashDot",
               marker_start="diamond", marker_end="stealth", marker_size="lg")
        g.path("M80 530 Q320 560 660 530", stroke=clay, stroke_width=3,
               dash="sysDashDotDot", marker_start="oval", marker_end="open_arrow", marker_size="sm")
        g.rule(80, 570, 660, 570, stroke=ink, dash="6,3")
    with s.group("gauge") as g:
        g.ring(940, 432, 130, 100, fill="#D7E0E5")
        g.ring(940, 432, 130, 100, sweep_deg=240, fill=sea, filter=shadow)
        g.ring(940, 432, 130, 100, sweep_deg=0)
        g.arc(940, 432, 154, sweep_deg=240, stroke=clay, dash="dot", marker_end="arrow")
    s.group("photo").photo(755, 55, 140, 140, "lake.png", clip="snip1Rect",
                           filter=shadow, rotate=12, border=ink)
    return s.save(project / "svg_output" / "01_effects.svg")


class SlidePipelineTests(unittest.TestCase):
    def test_effects_and_theme_in_one_quick_export(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        project = Path(temporary.name) / "effects_ppt169_20261221"
        page = _effects_page(project)
        quality = json.loads(_run_cli(
            "svg_quality_checker.py", project, "--quick-generate", "--canonical-authoring",
            "--stage", "final", "--receipt", "json",
        ))
        self.assertEqual(quality["files_checked"], 1)
        self._assert_clean(quality)
        log = _run_cli("svg_to_pptx.py", project, "--quick-generate")
        self.assertIn("skipped 0", log)
        self.assertIn("warning_categories=0", log)
        output, = (project / "exports").glob("*.pptx")
        self._assert_clean(json.loads(_run_cli("pptx_delivery_check.py", output, "--json")))
        with zipfile.ZipFile(output) as archive:
            slide = ET.fromstring(archive.read("ppt/slides/slide1.xml"))
            theme = ET.fromstring(archive.read("ppt/theme/theme1.xml"))
            master = ET.fromstring(archive.read("ppt/slideMasters/slideMaster1.xml"))
        self.assertFalse((project / "spec_lock.md").exists())
        for key, expected in (("lt1", "F4F7F2"), ("dk1", "162A39"), ("accent1", "137A83"), ("accent2", "CA5826")):
            self.assertEqual(theme.find(f".//{{*}}clrScheme/{{*}}{key}/{{*}}srgbClr").get("val"), expected)
        for key, family in (("majorFont", "Georgia"), ("minorFont", "Arial")):
            self.assertEqual(theme.find(f".//{{*}}{key}/{{*}}latin").get("typeface"), family)
        for role, size in (("titleStyle", "3900"), ("bodyStyle", "2100")):
            self.assertEqual(master.find(f".//{{*}}{role}/{{*}}lvl1pPr/{{*}}defRPr").get("sz"), size)

        svg = ET.parse(page).getroot()
        self._assert_native_pictures_and_paint(svg, slide)
        self._assert_native_text(svg, slide)
        self._assert_native_lines_and_gauge(slide)

    def _assert_native_pictures_and_paint(self, svg: ET.Element, slide: ET.Element) -> None:
        wrappers = svg.findall(".//{*}g[@filter]")
        self.assertEqual(len(wrappers), 2)
        for wrapper in wrappers:
            image, = wrapper
            self.assertTrue(image.tag.endswith("}image"))
            self.assertIn("clip-path", image.attrib)
            self.assertNotIn("filter", image.attrib)
        background, photo = slide.findall(".//{*}pic/{*}spPr")
        self.assertEqual(background.find("{*}prstGeom").get("prst"), "ellipse")
        self.assertEqual(background.find("{*}effectLst/{*}glow").get("rad"), "76200")
        self.assertIsNotNone(photo.find("{*}custGeom"))
        self.assertIsNotNone(photo.find("{*}effectLst/{*}outerShdw"))
        self.assertEqual(photo.find("{*}xfrm").get("rot"), "720000")
        pattern, = slide.findall(".//{*}pattFill")
        self.assertEqual(pattern.get("prst"), "smGrid")
        for tag, color, alpha in (("fgClr", "184960", "65000"), ("bgClr", "D3EFE1", "35000")):
            paint = pattern.find(f"{{*}}{tag}/{{*}}srgbClr")
            self.assertEqual((paint.get("val"), paint.find("{*}alpha").get("val")), (color, alpha))
        rect = slide.find(".//{*}spPr/{*}pattFill/..")
        self.assertEqual(rect.find("{*}prstGeom").get("prst"), "roundRect")
        self.assertEqual(rect.find("{*}xfrm").get("rot"), "720000")

    def _assert_native_text(self, svg: ET.Element, slide: ET.Element) -> None:
        title = svg.find("./{*}g[@id='title']/{*}text")
        self.assertRegex(title.get("transform"), r"^rotate\(-5 [\d.]+ [\d.]+\)$")
        shifts = svg.findall(".//{*}tspan[@baseline-shift]")
        self.assertEqual([(n.text, n.get("baseline-shift"), n.get("font-size")) for n in shifts],
                         [("2", "sub", "19.04"), ("2", "super", "19.04")])
        headline = slide.find(".//{*}sp/{*}spPr/{*}xfrm[@rot='-300000']/../..")
        run = headline.find(".//{*}rPr")
        self.assertEqual(run.find("{*}latin").get("typeface"), "+mj-lt")
        self.assertEqual(run.find("{*}ln").get("w"), "14288")
        self.assertEqual(run.find("{*}ln/{*}solidFill/{*}schemeClr").get("val"), "dk1")
        self.assertEqual(len(run.findall("{*}gradFill/{*}gsLst/{*}gs")), 2)
        self.assertEqual(run.find("{*}effectLst/{*}glow/{*}srgbClr/{*}alpha").get("val"), "45000")
        shifted = slide.findall(".//{*}rPr[@baseline]")
        self.assertEqual([(r.get("baseline"), r.get("sz")) for r in shifted],
                         [("-25000", "1430"), ("30000", "1430")])
        self.assertIsNotNone(slide.find(".//{*}rPr[@u='sng'][@strike='sngStrike']"))
        italic = slide.find(".//{*}rPr[@i='1'][@spc='75']")
        self.assertEqual(italic.find("{*}solidFill/{*}schemeClr/{*}alphaMod").get("val"), "70000")

    def _assert_native_lines_and_gauge(self, slide: ET.Element) -> None:
        lines = {dash.get("val"): line for line in slide.findall(".//{*}ln")
                 if (dash := line.find("{*}prstDash")) is not None}
        self.assertEqual(set(lines), {"lgDash", "dashDot", "sysDashDotDot", "dash", "dot"})
        self.assertEqual(slide.find(".//{*}custDash/{*}ds").attrib, {"d": "350000", "sp": "150000"})
        for dash, start, end, size in (("dashDot", "diamond", "stealth", "lg"),
                                       ("sysDashDotDot", "oval", "arrow", "sm")):
            for tag, kind in (("headEnd", start), ("tailEnd", end)):
                self.assertEqual(lines[dash].find(f"{{*}}{tag}").attrib, {"type": kind, "w": size, "len": size})
        self.assertEqual(lines["dot"].get("cap"), "rnd")
        self.assertEqual(lines["dot"].find("{*}tailEnd").attrib, {"type": "triangle", "w": "med", "len": "med"})
        paths = [[cmd.tag.split("}")[-1] for cmd in path]
                 for path in slide.findall(".//{*}custGeom/{*}pathLst/{*}path")]
        self.assertIn((["moveTo"] + ["cubicBezTo"] * 4 + ["close"]) * 2, paths)
        self.assertIn(["moveTo"] + ["cubicBezTo"] * 3 + ["lnTo"] + ["cubicBezTo"] * 3 + ["close"], paths)
        self.assertIn(["moveTo"] + ["cubicBezTo"] * 3, paths)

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

    def check_written_page(self) -> ET.Element:
        checker = SVGQualityChecker(quick_generate=True, canonical_authoring=True)
        result = checker.check_file(str(self.page))
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        xml, *_ = convert_svg_to_slide_shapes(self.page, resource_root=self.project, native_objects=True)
        slide = ET.fromstring(xml)
        self.assertTrue(slide.tag.endswith("}sld"))
        return slide

    def test_root_defaults_roles_and_input_validation(self) -> None:
        root = ET.fromstring(self.slide.render())
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertEqual(root.attrib, {"lang": "zh-CN", "viewBox": "0 0 1280 720",
                                      "font-family": "Arial, Microsoft YaHei",
                                      "data-pptx-page-role": "content"})
        self.assertEqual(root[0].attrib, {"width": "1280", "height": "720", "fill": "#FFFFFF"})
        for role in ("cover", "section", "toc", "closing", "ending"):
            root = ET.fromstring(Slide(role=role, bg="#ddeeff").render())
            self.assertEqual(root.get("data-pptx-page-role"), "ending" if role in ("closing", "ending") else role)
            self.assertEqual(root[0].get("fill"), "#DDEEFF")
        for kwargs in (dict(role="slide"), dict(width=-1), dict(height=math.nan), dict(font=" "),
                       dict(lang=""), dict(bg="#FFF"), dict(bg="red"), dict(bg="#11XXFF")):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Slide(**kwargs)

    def test_studies_record_placements_and_clips_in_first_use_order(self) -> None:
        Image.new("RGB", (800, 400)).save(self.images / "lake.png")
        creative = self.slide.study("creative.regions.json", page=77)
        studio = self.slide.study("studio:0145")
        self.assertNotIn("data-pptx-studies", ET.fromstring(self.slide.render()).attrib)

        studio.photos("lake.png", slots=[1], group="opening")
        self.assertEqual(ET.fromstring(self.slide.render()).get("data-pptx-studies"), "studio:145")
        _, frame = creative.photo("lake.png", group="detail", slot=2)
        self.assertEqual(frame, creative.slots["picture-2"].box)
        self.assertEqual(ET.fromstring(self.slide.render()).get("data-pptx-studies"), "studio:145,C077")
        self.assertTrue(self.slide.study("business:527").clip(1))
        self.assertTrue(self.slide.study("C77").clip("picture-2"))
        self.assertTrue(studio.clip(1))
        self.assertEqual(self.check_page().get("data-pptx-studies"), "studio:145,C077,B527")

    def test_custom_study_records_only_materialized_geometry(self) -> None:
        Image.new("RGB", (800, 400)).save(self.images / "lake.png")
        row = dict(page=9, job="overview", images=1, items=1, charts=0, objects={},
                   regions=[["picture", 100, 100, 800, 800]])
        path = self.project / "local.regions.json"
        path.write_text(json.dumps([row]), encoding="utf-8")
        study = self.slide.study(path, page=9)
        self.assertIsNone(study.clip(1))
        with self.assertRaises(ValueError):
            study.clip(2)
        self.assertNotIn("data-pptx-studies", ET.fromstring(self.slide.render()).attrib)
        study.photo("lake.png", group="scene")
        self.assertEqual(self.check_page().get("data-pptx-studies"), "local:9")
        extra = self.project / "detail,west.json"
        extra.write_text(json.dumps([dict(row, clips={"picture-1": "ellipse"})]), encoding="utf-8")
        self.assertEqual(self.slide.study(extra, page=9).clip(1), "ellipse")
        self.assertEqual(ET.fromstring(self.slide.render()).get("data-pptx-studies"), "local:9,detail%2Cwest:9")

    def test_failed_study_placement_preserves_existing_provenance(self) -> None:
        Image.new("RGB", (800, 400)).save(self.images / "lake.png")
        study = self.slide.study("studio:145")
        before = self.slide.render()
        with self.assertRaisesRegex(ValueError, "slot=N"):
            study.photo("lake.png", group="first")
        with self.assertRaises(FileNotFoundError):
            study.photos(["lake.png", "missing.png"], slots=[1, 2], ids=["first", "second"])
        self.assertEqual(self.slide.render(), before)
        self.slide.study("C077").photo("lake.png", slot=1, group="first")
        before = self.slide.render()
        with self.assertRaises(FileNotFoundError):
            study.photo("missing.png", group="second", slot=2)
        self.assertEqual(self.slide.render(), before)
        study.photo("lake.png", group="second", slot=2)
        self.assertEqual(ET.fromstring(self.slide.render()).get("data-pptx-studies"), "C077,studio:145")

    def test_study_cycle_records_only_on_successful_placement(self) -> None:
        Image.new("RGB", (800, 400)).save(self.images / "lake.png")
        study = self.slide.study("studio:453")
        items = [dict(id="left", file="lake.png"), dict(id="right", file="missing.png")]
        with self.assertRaises(FileNotFoundError):
            study.cycle(items)
        self.assertNotIn("data-pptx-studies", ET.fromstring(self.slide.render()).attrib)
        items[1]["file"] = "lake.png"
        study.cycle(items)
        self.assertEqual(ET.fromstring(self.slide.render()).get("data-pptx-studies"), "studio:453")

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

    def test_structural_roles_exclude_groups_from_automatic_animation(self) -> None:
        for role in ("", "content", "HEADER", " footer ", 1, []):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "role"):
                self.slide.group("analysis", role=role)
        self.slide.group("analysis", role=None).text(60, 80, 200, "Results")
        roles = sorted(STRUCTURAL_ROLES)
        for index, role in enumerate(roles):
            self.slide.group(f"unit-{index}", role=role).circle(100 + 50 * index, 200, 10, fill="#228844")
        self.slide.save(self.page)
        root = ET.parse(self.page).getroot()
        self.assertNotIn("data-pptx-role", root[1].attrib)
        self.assertEqual([node.get("data-pptx-role") for node in root[2:]], roles)
        plan = build_scaffold(self.project, auto_plan=True)
        self.assertEqual(list(plan["slides"]["01"]["groups"]), ["analysis"])
        for overrides, expected in (((), ["analysis"]), (("unit-2",), ["analysis", "unit-2"])):
            _, _, _, targets, *_ = convert_svg_to_slide_shapes(
                self.page, resource_root=self.project, animation_group_overrides=frozenset(overrides),
            )
            self.assertEqual([key for _, key in targets], expected)

    def test_nested_subgroups_share_root_bounds_and_preserve_native_names(self) -> None:
        with self.slide.group("comparison") as group:
            with group.subgroup("sample") as sample:
                sample.circle(90, 160, 20, fill="#228844")
                sample.rect(130, 100, 100, 80, fill="#448822")
            with group.subgroup("details") as details:
                details.subgroup("point").circle(400, 300, 30, fill="#114477")
        self.assertEqual(self.slide._groups, [group])
        self.slide.save(self.page)
        root = ET.parse(self.page).getroot().find("./{*}g")
        self.assertEqual(root.get("data-pptx-bounds"), "70 100 360 230")
        self.assertEqual([node.get("id") for node in root.findall(".//{*}g")], ["sample", "details", "point"])
        forbidden = {"data-pptx-bounds", "data-pptx-role", "data-pptx-morph-staging",
                     "href", "transform", "opacity", "filter"}
        for node in root.findall(".//{*}g"):
            self.assertFalse(forbidden.intersection(node.attrib))
        point = root.find("./{*}g[@id='details']/{*}g[@id='point']/{*}circle")
        self.assertEqual((point.get("cx"), point.get("cy")), ("400", "300"))
        slide = self.check_written_page()
        native = slide.find(".//{*}spTree/{*}grpSp")
        names = [g.find("{*}nvGrpSpPr/{*}cNvPr").get("name") for g in native.iterfind(".//{*}grpSp")]
        self.assertEqual(names, ["sample", "details", "point"])
        self.assertIsNotNone(native.find("./{*}grpSp/{*}grpSp/{*}sp"))
        self.assertEqual(list(build_scaffold(self.project, auto_plan=True)["slides"]["01"]["groups"]),
                         ["comparison"])

    def test_subgroup_ids_and_empty_groups(self) -> None:
        group = self.slide.group("unit")
        self.slide.drop_shadow("shade")
        group.subgroup("part").rect(80, 120, 120, 60, fill="#113355")
        for key in ("unit", "part", "shade", "bad id"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                group.subgroup(key)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.slide.group("part")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.slide.rule(20, 30, 40, 30, id="part")
        with self.assertRaisesRegex(ValueError, "Empty group 'blank'"):
            with group.subgroup("blank"):
                pass
        with self.assertRaisesRegex(ValueError, "Empty group 'blank'"):
            self.slide.render()

    def test_subgroup_inherits_root_limits_links_and_native_preview(self) -> None:
        link = self.slide.group("source", bounds=(40, 600, 300, 60), role="footer", href="https://example.com")
        child = link.subgroup("credit").subgroup("publisher")
        with self.assertRaisesRegex(ValueError, "href"):
            child.text(50, 610, 260, spans=[("Read", {"href": "#slide-1"})])
        with self.assertRaisesRegex(ValueError, "bounds"):
            child.text(50, 550, 260, "Outside")
        child.text(50, 610, 260, "Read the report")
        staged = self.slide.group("next", morph_staging=True, role="decoration")
        staged.subgroup("preview").text(1300, 120, 200, "Next")
        self.slide.save(self.page)
        root = ET.parse(self.page).getroot()
        source = root.find("./{*}a[@href='https://example.com']/{*}g[@id='source']")
        self.assertEqual(source.get("data-pptx-role"), "footer")
        self.assertEqual(source.get("data-pptx-bounds"), "40 600 300 60")
        self.assertEqual(root[-1].get("data-pptx-morph-staging"), "true")
        self.assertNotIn("data-pptx-morph-staging", root[-1][0].attrib)
        self.assertIsNotNone(self.check_written_page().find(".//{*}cNvPr/{*}hlinkClick"))
        table = {"schema": "ppt-master.semantic-table.v2", "rows": [["Value"]]}
        preview = self.slide.native_object("table", table).subgroup("cell")
        for fields in ({"formula": "v"}, {"href": "https://example.com"}):
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, "Native object"):
                preview.text(30, 30, 200, spans=[("Value", fields)])

    def test_native_object_shares_a_page_with_declared_visuals(self) -> None:
        custom_payload = {
            "schema": "ppt-master.semantic-table.v2",
            "rows": [["Value"]],
            "style": {"body_text": "#1A1917"},
        }
        chart_spec = {
            "type": "column_chart", "frame": [40, 160, 560, 320],
            "categories": ["A", "B"], "series": [{"name": "Data", "values": [5, 7]}],
        }
        table_spec = {
            "type": "record_table", "frame": [660, 160, 474, 280],
            "headers": ["Region", "Net"], "rows": [["East", 20], ["North", 10]],
        }

        # Page 1: native_object before declared chart (linked) and table.
        with self.slide.native_object("custom", custom_payload, bounds=(40, 60, 240, 60)) as g:
            g.text(50, 80, 200, "Value", size=18)
        self.slide.chart("sales", chart_spec, href="https://example.com")
        self.slide.table("totals", table_spec)
        self.slide.save(self.page)

        # Page 2: declared chart and table before native_object.
        page2 = self.output / "02.svg"
        slide2 = Slide(project_path=self.project)
        slide2.chart("sales", chart_spec)
        slide2.table("totals", table_spec)
        with slide2.native_object("custom", custom_payload, bounds=(40, 60, 240, 60)) as g:
            g.text(50, 80, 200, "Value", size=18)
        slide2.save(page2)

        signed_by_page = {}
        for path in (self.page, page2):
            root = ET.parse(path).getroot()
            custom = root.find("./{*}g[@id='custom']")
            self.assertIsNotNone(custom)
            signed = custom.get("data-pptx-fallback-sha256")
            self.assertTrue(signed)
            signed_by_page[path] = signed
            for stub_id in ("sales", "totals"):
                stub = root.find(f".//{{*}}g[@id='{stub_id}']")
                self.assertIsNotNone(stub)
                self.assertEqual(set(stub.attrib), {"id", "data-pptx-visual-spec"})
            # Tools that edit saved pages must still ask for expansion first.
            with self.assertRaisesRegex(NativeFallbackStampError, "data_visual_svg.py expand"):
                stamp_file(path, write=True)

        self.assertEqual(json.loads(_run_cli("data_visual_svg.py", "expand", self.project))["expanded"], 4)
        for path, signed in signed_by_page.items():
            self.assertEqual(stamp_file(path, write=False), (3, 0, False))
            self.assertEqual(ET.parse(path).getroot().find("./{*}g[@id='custom']")
                             .get("data-pptx-fallback-sha256"), signed)
            xml, *_ = convert_svg_to_slide_shapes(path, resource_root=self.project, native_objects=True)
            self.assertEqual(xml.count("<p:graphicFrame>"), 3)

        # Verify canonical checker (0 errors / 0 warnings) and full CLI native export preflight.
        quality = json.loads(_run_cli(
            "svg_quality_checker.py", self.project, "--quick-generate", "--canonical-authoring",
            "--stage", "final", "--receipt", "json",
        ))
        self.assertEqual((quality["status"], quality["blocking_count"], quality["warning_count"]), ("passed", 0, 0))
        _run_cli("svg_to_pptx.py", self.project, "--quick-generate", "--draft", "--native-charts-and-tables")
        draft = self.project / "validation" / "preview" / "draft.pptx"
        delivery = json.loads(_run_cli("pptx_delivery_check.py", draft, "--json"))
        self.assertEqual((delivery["status"], delivery["blocking_count"], delivery["warning_count"]), ("passed", 0, 0))
        report = json.loads(draft.with_suffix(".report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "passed", report["checks"])
        package = report["package"]
        self.assertEqual((package["slides"], package["charts"], package["tables"], package["workbooks"]), (2, 2, 4, 2))

        # Composition-time allow_pending_visuals must still reject malformed, conflicting, or nested stubs.
        stub = '<g id="sales" data-pptx-visual-spec="1"><metadata type="application/json">{}</metadata></g>'
        invalid_cases = [
            '<g id="sales" data-pptx-visual-spec=""><metadata type="application/json">{}</metadata></g>',
            '<g id="sales" data-pptx-visual-spec="1" data-pptx-native="formula"><metadata type="application/json">{}</metadata></g>',
            '<g id="sales" data-pptx-visual-spec="1" data-pptx-fallback-sha256="bad"><metadata type="application/json">{}</metadata></g>',
            '<g id="sales" data-pptx-visual-spec="1"><metadata type="application/json">{}</metadata><rect width="10" height="10"/></g>',
            f'<g id="outer" data-pptx-replace-with="table">{stub}</g>',
            f'<g id="outer" data-pptx-native="table">{stub}</g>',
        ]
        for body in invalid_cases:
            svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{body}</svg>'.encode("utf-8")
            with self.subTest(body=body), self.assertRaises(NativeFallbackStampError):
                prepare_native_fallback_baselines(svg, Path("slide.svg"), allow_pending_visuals=True)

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
        # Reserve a gutter between the two independent playback groups.
        next_y = bottom + 16
        self.assertEqual(self.slide.group("next").text(80, next_y, 400, "Heading\n标题", size=32),
                         next_y + 40 + 38.4)
        root = self.check_page()
        text = root[1][0]
        self.assertEqual(text.get("y"), "89")
        self.assertEqual([text.text] + [row.text for row in text], lines)
        self.assertEqual([t.attrib for t in text], [
            {"x": "80", "dy": "30", "data-paragraph-join-space": "1"},
            {"x": "80", "dy": "30", "data-paragraph-join-space": "0"},
            {"x": "80", "dy": "30", "data-paragraph-soft-break": "0", "data-paragraph-line-break": "1"},
        ])
        left, top, width, height = map(float, root[1].get("data-pptx-bounds").split())
        self.assertEqual((left, top, height), (80, 72, bottom - 72))
        expected = max(measure_text(line, size=20, family=self.slide.font) for line in lines)
        self.assertGreaterEqual(width, expected - 1e-8)
        self.assertAlmostEqual(width, expected, delta=0.01)
        self.assertAlmostEqual(float(root[2][0].get("y")), next_y + 0.85 * 32)
        self.assertEqual(root[2][0][0].get("dy"), "40")
        self.assertIn("—", self.slide.render())

    def test_reflow_card_preserves_mixed_text_and_uses_the_full_inner_width(self) -> None:
        content = (
            "系统支持 1–60 Hz 自适应刷新与局部更新：静止 3 秒后自动切换低功耗模式（0.05 W）；"
            "内置压缩缓存与按需传输，在 Wi-Fi 与 BLE 链路间平滑降级。"
        )
        for align, x, y in (("start", 14, 80), ("middle", 259, 240), ("end", 504, 400)):
            group = self.slide.group(align, bounds=(0, y - 14, 518, 112))
            group.rect(0, y - 14, 518, 112, fill="#EAF4FA")
            group.text(x, y, 490, content, align=align, size=17.5, container=(14, y, 490, 84))
        root = ET.parse(self.slide.save(self.page))
        texts = root.findall(".//{*}text")
        self.assertEqual(len(texts), 3)
        lines = [texts[0].text] + [row.text for row in texts[0]]
        self.assertEqual(len(lines), 3)
        self.assertNotIn("级。", lines)
        for text in texts:
            self.assertIsNone(text.get("data-pptx-frame"))
            self.assertEqual(text.get("data-pptx-reflow-width"), "490")
            self.assertEqual([text.text] + [row.text for row in text], lines)

        def export(flow):
            xml, *_ = convert_svg_to_slide_shapes(self.page, resource_root=self.project, text_flow=flow)
            return [sp for sp in ET.fromstring(xml).iterfind(".//{*}sp") if sp.find("{*}txBody") is not None]

        reflow, preserve, split = export("reflow"), export("preserve"), export("split")
        self.assertEqual((len(reflow), len(preserve), len(split)), (3, 3, 9))
        self.assertEqual([sp.findtext(".//{*}t") for sp in split], lines * 3)
        for sp, align, text in zip(reflow, ("l", "ctr", "r"), texts):
            frame = sp.find("{*}spPr/{*}xfrm")
            self.assertEqual(int(frame.find("{*}off").get("x")), px_to_emu(14))
            self.assertEqual(int(frame.find("{*}ext").get("cx")), px_to_emu(490))
            # The mixed first line has a 20px metrics-v1 baseline offset at 26.25px leading.
            self.assertEqual(int(frame.find("{*}off").get("y")), px_to_emu(float(text.get("y")) - 20))
            self.assertEqual(int(frame.find("{*}ext").get("cy")), px_to_emu(79.45))
            self.assertEqual(sp.find(".//{*}pPr").get("algn"), align)
            self.assertEqual(len(sp.findall(".//{*}p")), 1)
            self.assertIsNone(sp.find(".//{*}br"))
            self.assertEqual("".join(t.text for t in sp.findall(".//{*}t")), content)
            self.assertIsNotNone(sp.find(".//{*}bodyPr[@wrap='square']/{*}noAutofit"))
        for sp in preserve + split:
            self.assertIsNotNone(sp.find(".//{*}bodyPr[@wrap='none']/{*}spAutoFit"))
        widest = max(measure_text(line, size=17.5, family=self.slide.font) for line in lines)
        self.assertLessEqual(widest, 490)
        for sp in preserve:
            width = int(sp.find("{*}spPr/{*}xfrm/{*}ext").get("cx"))
            self.assertEqual(width, drawingml_text_frame_width_emu(widest, 17.5))
            self.assertEqual(len(sp.findall(".//{*}br")), 2)
            self.assertEqual([t.text for t in sp.findall(".//{*}t")], lines)

    def test_reflow_span_clips_to_explicit_limits_without_expanding_group_bounds(self) -> None:
        content = "conservative conservative"
        self.slide.group("edge").text(1120, 60, 200, content)
        root = self.slide.group("card", bounds=(80, 160, 220, 240))
        child = root.subgroup("copy")
        child.text(150, 170, 200, content)
        child.text(180, 240, 200, content, align="middle", container=(100, 240, 200, 60))
        child.text(260, 310, 200, content, align="end")
        self.slide.group("next", morph_staging=True).text(1350, 120, 200, content)
        svg = self.check_page()
        self.assertEqual([t.get("data-pptx-reflow-width") for t in svg.findall(".//{*}text")],
                         ["160", "150", "160", "180", "200"])
        self.assertLess(float(svg.find("{*}g").get("data-pptx-bounds").split()[2]), 160)

    def test_reflow_omits_width_for_unwrapped_and_rotated_text(self) -> None:
        group = self.slide.group("body")
        group.text(1120, 60, 490, "第一行\n第二行")
        group.text(100, 160, 490, "Single line")
        group.text(100, 260, 100, "连续多行自动换行", rotate=30)
        group.subgroup("turn", rotate=15).subgroup("nested").text(100, 410, 100, "连续多行自动换行")
        root = self.check_page()
        self.assertIsNone(root.find(".//{*}text[@data-pptx-reflow-width]"))
        xml, *_ = convert_svg_to_slide_shapes(self.page, resource_root=self.project, text_flow="reflow")
        edge = ET.fromstring(xml).find(".//{*}sp[{*}txBody]")
        frame = edge.find("{*}spPr/{*}xfrm")
        right = int(frame.find("{*}off").get("x")) + int(frame.find("{*}ext").get("cx"))
        self.assertLessEqual(right, px_to_emu(1280))
        self.assertEqual([p.findtext(".//{*}t") for p in edge.findall(".//{*}p")], ["第一行", "第二行"])

    def test_reflow_padding_does_not_push_narrow_text_past_the_canvas(self) -> None:
        self.slide.group("edge").text(1258.75, 100, 21.25, "甲乙")
        self.check_page()
        xml, *_ = convert_svg_to_slide_shapes(self.page, resource_root=self.project, text_flow="reflow")
        frame = ET.fromstring(xml).find(".//{*}sp[{*}txBody]/{*}spPr/{*}xfrm")
        right = int(frame.find("{*}off").get("x")) + int(frame.find("{*}ext").get("cx"))
        self.assertLessEqual(right, px_to_emu(1280))

    def test_reflow_restores_only_consumed_spaces_across_plain_and_styled_rows(self) -> None:
        group = self.slide.group("body")
        group.text(100, 60, 54, "Wi-Fi 与网络的最新版本", size=18)
        group.text(300, 60, 60, "平滑降级。\n系统100", size=18)
        group.text(500, 60, 60, size=18, spans=[
            ("Wi-Fi", {"weight": "bold"}), (" 与网络\nfirst\nsecond", {}),
        ])
        group.text(700, 60, 70, "first—second\nAlpha — beta", size=18)
        self.check_page()
        xml, *_ = convert_svg_to_slide_shapes(self.page, resource_root=self.project, text_flow="reflow")
        self.assertEqual([
            "".join(t.text for t in p.findall(".//{*}t"))
            for p in ET.fromstring(xml).findall(".//{*}txBody/{*}p")
        ], ["Wi-Fi 与网络的最新版本", "平滑降级。", "系统100", "Wi-Fi 与网络", "first", "second",
            "first—second", "Alpha — beta"])

    def test_measure_text_matches_wrapped_lines_and_bottom_without_drawing(self) -> None:
        cases = [
            ("One two three four five six", 100, {}, 30.0),
            ("年报摘要 · China & Asia — 2026 市场调研与展望", 174,
             {"font": "Microsoft YaHei", "letter_spacing": 0.2, "weight": "bold", "style": "italic"}, 30.0),
            ("First\nSecond", 300, {"size": 30}, 37.5),
            ("\nFirst\n\nSecond\n \n", 300, {"size": 19.5, "leading": 1.61}, 19.5 * 1.61),
        ]
        y = 31.7
        for index, (content, width, options, expected_dy) in enumerate(cases):
            with self.subTest(content=content):
                before = self.slide.render()
                metrics = self.slide.measure_text(content, width, **options)
                self.assertEqual(self.slide.render(), before)
                group = self.slide.group(f"copy-{index}")
                bottom = group.text(50, y, width, content, **options)
                self.assertEqual(y + metrics["height"], bottom)
                self.assertEqual(set(metrics), {"width", "height", "lines", "ascent", "descent", "dy"})
                self.assertEqual(metrics["dy"], expected_dy)
                self.assertGreater(metrics["lines"], 1)
                self.assertGreater(metrics["width"], 0)
                self.assertLessEqual(metrics["width"], width)
                text = ET.fromstring(self.slide.render())[-1][0]
                self.assertAlmostEqual(float(text.get("y")), y + metrics["ascent"], delta=0.01)
                advance = sum(float(row.get("dy")) for row in text)
                self.assertAlmostEqual(advance, (metrics["lines"] - 1) * metrics["dy"], delta=0.01)
        self.assertEqual(self.slide.measure_text("\nFirst\n\nSecond\n \n", 300), {
            "width": measure_text("Second", size=20, family=self.slide.font),
            "height": 114.0, "lines": 4, "ascent": 17.0, "descent": 7.0, "dy": 30.0,
        })

    def test_measure_styled_spans_expand_leading_and_match_bottom(self) -> None:
        spans = [
            ("H", {"size": 34}), ("2", {"sub": True}), ("O\nE = mc", {}),
            ("2", {"sup": True}), (" and ", {}), ("a/b", {"formula": r"\frac{a}{b}"}),
        ]
        metrics = self.slide.measure_text(width=240, leading=1.0, spans=spans)
        content = "".join(value for value, _ in spans)
        self.assertEqual(metrics, self.slide.measure_text(content, 240, leading=1.0, spans=spans))
        self.assertEqual(metrics["lines"], 2)
        self.assertGreater(metrics["dy"], 20)
        self.assertEqual(metrics["dy"], metrics["ascent"] + metrics["descent"])
        bottom = self.slide.group("formula").text(50, 31.7, 240, leading=1.0, spans=spans)
        self.assertEqual(31.7 + metrics["height"], bottom)

    def test_accent_bar_fits_only_enclosed_text_including_wrapped_lines(self) -> None:
        g = self.slide.group("copy")
        g.text(64, 40, 460, "Outside the bar", size=25)
        for index, copy in enumerate(("Short", "Two lines\nincluding the final row")):
            top = 120 + index * 180
            with g.accent_bar(64, width=3, fill="#225588"):
                bottom = g.text(88, top, 360, "Title", size=24, weight="bold")
                g.text(88, bottom + 14, 360, copy, size=18, leading=1.5)
        page = self.check_page()
        bars = page.findall(".//{*}g/{*}rect")
        self.assertEqual(len(bars), 2)
        for index, bar in enumerate(bars):
            self.assertEqual(float(bar.get("y")), 120 + index * 180)
            self.assertAlmostEqual(float(bar.get("height")), 24 * 1.2 + 14 + 18 * 0.95 + index * 27)

    def test_accent_bar_uses_placed_ink_and_recovers_from_empty_scope(self) -> None:
        g = self.slide.group("copy")
        with self.assertRaisesRegex(ValueError, "text"):
            with g.accent_bar(64, fill="#225588"):
                pass
        with g.accent_bar(64, fill="#225588"):
            g.text_box((88, 160, 400, 100), "Measured", size=20)
        bar = self.check_page().find(".//{*}g/{*}rect")
        self.assertAlmostEqual(float(bar.get("y")), 200.5)
        self.assertAlmostEqual(float(bar.get("height")), 19)

    def test_accent_bar_remeasures_automatic_wrap_and_rejects_ambiguous_scopes(self) -> None:
        g = self.slide.group("summary")
        copy = "Measured lines can wrap when the column narrows."
        with g.accent_bar(64, fill="#225588"):
            with self.assertRaisesRegex(ValueError, "current accent bar"):
                with g.accent_bar(80, fill="#225588"):
                    pass
            with self.assertRaisesRegex(ValueError, "unrotated"):
                g.text(90, 140, 190, copy, size=20, rotate=10)
            bottom = g.text(90, 140, 190, copy, size=20)
        page = self.check_page()
        self.assertGreater(len(page.findall(".//{*}tspan")), 0)
        bar = page.find(".//{*}g/{*}rect")
        self.assertAlmostEqual(float(bar.get("height")), bottom - 140 - 5)

    def test_valign_centers_ink_and_returns_the_full_placed_bottom(self) -> None:
        cases = [
            ("middle", "Label", 300, dict(size=22)),
            ("center", "One two three four five", 100, dict(size=19, leading=1.4)),
            ("middle", "", 300, dict(size=20, spans=[("A", {"size": 34}), ("\nB", {})])),
        ]
        for index, (valign, content, width, style) in enumerate(cases):
            with self.subTest(valign=valign, content=content):
                band = Rect(50 + 400 * index, 100, 350, 200)
                g = self.slide.group(f"band-{index}")
                g.rect(*band, fill="#FFFFFF")
                metrics = self.slide.measure_text(content, width, **style)
                bottom = g.text(band.cx, 10, width, content, align="middle", valign=valign,
                                container=tuple(band), **style)
                text = ET.fromstring(self.slide.render())[-1][-1]
                baseline = float(text.get("y"))
                top = baseline - metrics["ascent"]
                last = baseline + sum(float(row.get("dy")) for row in text)
                self.assertAlmostEqual((top + last + 0.10 * style["size"]) / 2, band.cy)
                self.assertAlmostEqual(bottom, last + metrics["descent"])
                self.assertEqual(text.get("text-anchor"), "middle")
        self.check_page()

    def test_valign_band_precedence_clamping_and_default_top(self) -> None:
        g = self.slide.group("labels")
        card = Rect(60, 80, 260, 260)
        for index, (options, top) in enumerate([
            ({}, 100), (dict(valign="top", box_h=1), 100),
            (dict(valign="middle", box_h=60), 120.5),
            (dict(valign="bottom", box_h=60), 136),
            (dict(valign="bottom", container=card), 316),
            (dict(valign="middle", container=card, box_h=26), 102),
            (dict(valign="middle", box_h=12), 100),
        ]):
            with self.subTest(options=options):
                bottom = g.text(80, 100, 200, "Label", **options)
                text = ET.fromstring(self.slide.render())[-1][index]
                self.assertEqual(float(text.get("y")), top + 17)
                self.assertEqual(bottom, top + 24)

    def test_valign_rejects_bad_inputs_and_preserves_container_checks(self) -> None:
        g = self.slide.group("label")
        g.rect(40, 100, 200, 20, fill="#FFFFFF")
        before = self.slide.render()
        for options in [dict(valign="baseline"), *(dict(box_h=h) for h in (0, -1, True, math.nan, math.inf))]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                g.text(60, 100, 100, "Label", **options)
        for valign in ("middle", "center", "bottom"):
            with self.subTest(valign=valign):
                with self.assertRaisesRegex(ValueError, "requires box_h or container"):
                    g.text(60, 100, 100, "Label", valign=valign)
                with self.assertRaisesRegex(ValueError, "bottom overflow 4.00px"):
                    g.text(60, 100, 100, "Label", valign=valign, container=(40, 100, 200, 20))
                with self.assertRaisesRegex(ValueError, "bottom overflow"):
                    g.text(60, 100, 100, "Label", valign=valign, container=(40, 100, 200, 40), box_h=80)
        self.assertEqual(self.slide.render(), before)

    def test_container_rejects_wrapped_copy_before_expanding_group_bounds(self) -> None:
        group = self.slide.group("insight")
        card = Rect(786, 516, 430, 68)
        group.rect(*card, fill="#EAF2F1")
        content = "全球数据中心用电 +17%；以 AI 为主的数据中心 +50%。"
        options = dict(size=15.2, font="Microsoft YaHei")
        metrics = self.slide.measure_text(content, 398, **options)
        before = self.slide.render()
        with self.assertRaises(ValueError) as caught:
            group.text(802, 548, 398, content, container=card, **options)
        for detail in ("'insight'", "2 lines", "required height 41.04px", "available 36.00px",
                       "bottom overflow 5.04px", "increase container height", "move text upward", "reflow"):
            self.assertIn(detail, str(caught.exception))
        self.assertEqual(before, self.slide.render())
        y = card.bottom - metrics["height"]
        bottom = group.text(802, y, 398, content, container=card.inset(16, 0), **options)
        self.assertAlmostEqual(bottom, card.bottom)
        self.assertEqual(self.check_page()[1].get("data-pptx-bounds"), "786 516 430 68")

    def test_container_uses_anchored_rotated_frame_and_keeps_group_limit(self) -> None:
        group = self.slide.group("label", bounds=(100, 100, 300, 80))
        width = self.slide.measure_text("Label", 250)["width"]
        card = (120, 120, width, 24)
        group.text(120 + width / 2, 120, 250, "Label", align="middle", container=card)
        for x, y, align, side in (
            (125, 120, "start", "right"), (115 + width, 120, "end", "left"),
            (120 + width / 2, 115, "middle", "top"),
        ):
            with self.subTest(side=side), self.assertRaises(ValueError) as caught:
                group.text(x, y, 250, "Label", align=align, container=card)
            message = str(caught.exception)
            self.assertIn(f"{side} overflow 5.00px", message)
            if side != "top":
                self.assertIn(f"required width {width:.2f}px, available {width - 5:.2f}px", message)
                self.assertIn("widen the container", message)
        with self.assertRaisesRegex(ValueError, "top overflow .*bottom overflow"):
            group.text(120, 120, 250, "Label", rotate=90, container=card)
        with self.assertRaisesRegex(ValueError, "group or canvas"):
            group.text(70, 120, 250, "Label", container=(60, 90, 260, 120))
        self.assertEqual(len(self.check_page()[1]), 1)

    def test_text_box_uses_rectangle_anchors_and_checks_ink(self) -> None:
        g = self.slide.group("badge")
        g.text_box((72, 52, 326, 38), "示意场景", size=16)
        g.text_box(Rect(72, 120, 326, 80), align="right", spans=[("Two", {"weight": "bold"})])
        g.text_box((72, 220, 326, 90), "Line 1\nLine 2", align="left", valign="top")
        g.text(235, 350, 326, "Legacy", align="middle")
        with self.assertRaisesRegex(ValueError, "bottom overflow"):
            g.text_box((72, 410, 160, 14), "Too\ntall", size=20)
        with self.assertRaisesRegex(ValueError, r"canvas.*badge.*left overflow.*text_box"):
            g.text(20, 52, 326, "示意场景", align="center", size=16)
        items = self.check_page().findall("./{*}g/{*}text")
        self.assertEqual([(el.get("x"), el.get("text-anchor")) for el in items],
                         [("235", "middle"), ("398", "end"), ("72", "start"), ("235", "middle")])

    def test_container_tolerates_only_roundoff_at_its_edges(self) -> None:
        group = self.slide.group("roundoff")
        card = Rect(20, 100, 250, 24)
        group.text(20 - 1e-6, 100 + 5e-7, 250, "OK", container=card)
        with self.assertRaisesRegex(ValueError, "bottom overflow 0.000002px"):
            group.text(100, 100 + 2e-6, 250, "OK", container=card)

    def test_unbreakable_token_checks_raw_run_width_in_measure_and_draw(self) -> None:
        token = "AAAABBBBCCCCDDDD"
        group = self.slide.group("token")
        for options in (dict(size=18, font="Microsoft YaHei"),
                        dict(size=12, font="Microsoft YaHei", spans=[
                            ("OK ", {}), ("AAAABBBB", {"size": 18}), ("CCCCDDDD", {"size": 18}),
                        ])):
            with self.subTest(options=options):
                with self.assertRaises(ValueError) as measured:
                    self.slide.measure_text("OK " + token, 60, **options)
                with self.assertRaises(ValueError) as drawn:
                    group.text(108, 104, 60, "OK " + token, **options)
                self.assertEqual(str(drawn.exception), str(measured.exception))
                for detail in ("Unbreakable token", token, "198.84px", "60.00px", "138.84px", "Widen"):
                    self.assertIn(detail, str(drawn.exception))
        with self.assertRaisesRegex(ValueError, "inline formula"):
            group.text(108, 104, 10, spans=[("a/b", {"formula": r"\frac{a}{b}"})])

    def test_unbreakable_width_tolerance_excludes_headroom(self) -> None:
        group = self.slide.group("headroom")
        for text in ("A", "wide"):
            raw = measure_text(text, size=20, family=self.slide.font, include_headroom=False)
            threshold = min(raw - 1, raw / 1.05)
            for width in (raw, threshold + 0.01):
                with self.subTest(text=text, width=width):
                    metrics = self.slide.measure_text(text, width)
                    self.assertGreater(metrics["width"], width)
                    self.assertEqual(group.text(100, 100, width, text), 100 + metrics["height"])
            with self.assertRaisesRegex(ValueError, "Unbreakable"):
                self.slide.measure_text(text, threshold - 0.01)

    def test_measure_and_draw_reject_the_same_invalid_text(self) -> None:
        group = self.slide.group("copy")
        for options in (
            {"spans": [("other", {})]}, {"spans": [("A", {"sub": True, "sup": True})]},
            {"spans": [("A", {"formula": ""})]}, {"font": " "}, {"weight": "invalid"}, {"leading": 0},
        ):
            with self.subTest(options=options):
                with self.assertRaises(ValueError) as measured:
                    self.slide.measure_text("A", 100, **options)
                with self.assertRaises(ValueError) as drawn:
                    group.text(50, 50, 100, "A", **options)
                self.assertEqual(str(measured.exception), str(drawn.exception))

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

    def test_inline_fonts_change_wrapping_and_export_each_run(self) -> None:
        family = "Consolas, monospace"
        content = "Test iiiiii iiiiii"
        spans = [("Test ", {}), ("iiiiii iiiiii", {"font": f"  {family} "})]
        plain = self.slide.measure_text(content, 175)
        self.assertEqual(plain["lines"], 1)
        wide = self.slide.measure_text(width=480, spans=spans)
        self.assertGreater(wide["width"], plain["width"])
        self.assertLess(wide["width"], self.slide.measure_text(content, 480, font=family)["width"])
        metrics = self.slide.measure_text(width=175, spans=spans)
        self.assertEqual(metrics["lines"], 2)
        alias = [("Test ", {}), ("iiiiii iiiiii", {"font-family": family})]
        self.assertEqual(self.slide.measure_text(width=175, spans=alias), metrics)
        bottom = self.slide.group("copy").text(50, 100, 175, spans=spans)
        self.assertEqual(bottom, 100 + metrics["height"])
        self.slide.save(self.page)
        group = ET.parse(self.page).getroot().find("./{*}g")
        self.assertAlmostEqual(float(group.get("data-pptx-bounds").split()[2]), metrics["width"], delta=0.01)
        self.assertEqual(["".join(row.itertext()) for row in group[0]], ["Test iiiiii", "iiiiii"])
        runs = group.findall(".//{*}tspan[@font-family]")
        self.assertEqual([r.get("font-family") for r in runs], [family, family])
        slide = self.check_written_page()
        fonts = [r.get("typeface") for r in slide.findall(".//{*}r/{*}rPr/{*}latin")]
        self.assertEqual(fonts, ["Arial", "Consolas", "Consolas"])

    def test_inline_gradients_and_fonts_combine_with_run_styles(self) -> None:
        stops = [(0, "#110099"), (1, "#990011")]
        linear = self.slide.linear_gradient(stops)
        radial = self.slide.radial_gradient(stops)
        spans = [
            ("Area", {"font": "Consolas", "fill": linear}),
            ("2", {"font": "Georgia", "sup": True}),
            ("Code", {"font-family": "Georgia", "fill": radial, "href": "https://example.com",
                      "size": 26, "italic": True, "weight": "bold", "letter_spacing": 1,
                      "underline": True, "strike": True}),
            ("n", {"font": "Calibri", "sub": True}),
            ("Series", {"dx": 5, "font": "Calibri", "fill": "#1133ee"}),
        ]
        metrics = self.slide.measure_text(width=600, spans=spans)
        bottom = self.slide.group("summary").text(60, 80, 600, spans=spans)
        self.assertEqual(bottom, 80 + metrics["height"])
        self.slide.save(self.page)
        slide = self.check_written_page()
        runs = {r.findtext("{*}t"): r.find("{*}rPr") for r in slide.findall(".//{*}r")}
        for name, kind in (("Area", "lin"), ("Code", "path")):
            gradient = runs[name].find("{*}gradFill")
            self.assertIsNotNone(gradient.find(f"{{*}}{kind}"))
            colors = gradient.findall("{*}gsLst/{*}gs/{*}srgbClr")
            self.assertEqual([n.get("val") for n in colors], ["110099", "990011"])
        code = runs["Code"]
        self.assertEqual(code.find("{*}latin").get("typeface"), "Georgia")
        self.assertIsNotNone(code.find("{*}hlinkClick"))
        self.assertEqual([code.get(k) for k in ("sz", "b", "i", "spc", "u", "strike")],
                         ["1950", "1", "1", "75", "sng", "sngStrike"])
        self.assertEqual((runs["2"].get("baseline"), runs["n"].get("baseline")), ("30000", "-25000"))
        self.assertEqual(runs["Series"].find("{*}solidFill/{*}srgbClr").get("val"), "1133EE")
        self.assertEqual(runs["Series"].find("{*}latin").get("typeface"), "Calibri")

    def test_inline_font_and_fill_validation_is_shared_by_measure_and_draw(self) -> None:
        group = self.slide.group("body")
        stops = [(0, "#110099"), (1, "#990011")]
        gradient = self.slide.linear_gradient(stops)
        other = Slide().linear_gradient(stops, id="foreign")
        invalid = self.slide.radial_gradient(stops, fx=1, fy=1)
        fills = ("none", "red", "#abc", None, ("#111111", 0.5), "url(#missing)", other, invalid,
                 gradient + " trailing", self.slide.pattern("smGrid"), self.slide.drop_shadow())
        cases = [{key: value} for key in ("font", "font-family") for value in ("", "  ", None, 3)]
        cases.extend({"fill": value} for value in fills)
        cases.extend([{"color": gradient}, {"formula": "x", "fill": gradient},
                      {"formula": "x", "opacity": 0}, {"formula": "x", "fill-opacity": 0}])
        for fields in cases:
            with self.subTest(fields=fields):
                with self.assertRaises(ValueError) as measured:
                    self.slide.measure_text(width=200, spans=[("x", fields)])
                with self.assertRaises(ValueError) as drawn:
                    group.text(60, 80, 200, spans=[("x", fields)])
                self.assertEqual(str(measured.exception), str(drawn.exception))

    def test_inline_formula_needs_a_visible_solid_fill_under_gradient_text(self) -> None:
        gradient = self.slide.linear_gradient([(0, "#110099"), (1, "#990011")])
        group = self.slide.group("equation")
        with self.assertRaisesRegex(ValueError, "visible solid"):
            group.text(50, 80, 300, opacity=0, spans=[("x", {"formula": "x"})])
        group.text(50, 80, 300, fill=gradient, spans=[("Value ", {}), ("x", {"formula": "x", "fill": "#003366"})])
        self.check_page()
        group.text(50, 160, 300, fill=gradient, spans=[("x", {"formula": "x"})])
        with self.assertRaisesRegex(ValueError, "visible solid"):
            self.slide.render()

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

    def test_shape_opacity_channels_and_line_width(self) -> None:
        g = self.slide.group("light")
        g.rect(40, 50, 150, 80, fill="#112233", fill_opacity=.25, stroke="#FFFFFF", stroke_opacity=.75)
        g.circle(300, 80, 30, fill=("#336699", .5), fill_opacity=.6, opacity=.5)
        g.line(40, 200, 420, 200, width=2)
        self.slide.line(40, 250, 420, 250, width=3)
        xml = self.check_page()
        rect = xml.find("./{*}g/{*}rect")
        self.assertEqual((rect.get("fill-opacity"), rect.get("stroke-opacity")), ("0.25", "0.75"))
        self.assertEqual(xml.find("./{*}g/{*}circle").get("fill-opacity"), "0.15")
        self.assertEqual(xml.find("./{*}g/{*}line").get("stroke-width"), "2")
        self.assertEqual(xml.find("./{*}line").get("stroke-width"), "3")
        for obj in (self.slide, g):
            with self.assertRaises(ValueError):
                obj.line(40, 50, 80, 50, width=1, stroke_width=5)
        for invalid in ({"fill_opacity": 1.5}, {"stroke_opacity": -1}):
            with self.assertRaises(ValueError):
                g.rect(0, 0, 80, 80, fill="#112233", **invalid)

    def test_leader_lines_share_stroke_opacity_with_shape_outlines(self) -> None:
        group = self.slide.group("guides")
        for index, draw in enumerate((group.line, group.rule, self.slide.line, self.slide.rule)):
            y = 80 + index * 50
            draw(100, y, 700, y, stroke=("#397C7B", .8), opacity=.5, stroke_opacity=.55,
                 width=2, cap="round", dash=(4, 6))
            with self.assertRaises(ValueError):
                draw(100, y, 700, y, stroke_opacity=-.1)
        self.slide.save(self.page)
        lines = self.check_written_page().findall(".//{*}ln[@cap='rnd']")
        self.assertEqual(len(lines), 4)
        for line in lines:
            self.assertEqual(line.find(".//{*}alpha").get("val"), "22000")

    def test_all_pattern_presets_and_transparent_background(self) -> None:
        presets = sorted(SVGQualityChecker._OOXML_PATTERN_PRESETS)
        self.assertEqual(len(presets), 54)
        g = self.slide.group("patterns")
        for index, name in enumerate(presets):
            paint = self.slide.pattern(name, fg_opacity=0.42)
            g.rect(80 + 120 * (index % 9), 60 + 100 * (index // 9), 92, 72, fill=paint)
        for name in ("ltGrid", "pct15", "pct100", "SmGrid", "wdHorz", "narUpDiag", "smGrid ", None):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.slide.pattern(name)
        for kwargs in (dict(fg="none"), dict(bg="red"), dict(fg_opacity=-1), dict(bg_opacity=1.1)):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.slide.pattern("wave", **kwargs)
        self.slide.save(self.page)
        patterns = ET.parse(self.page).findall("./{*}defs/{*}pattern")
        self.assertEqual([p.get("data-pptx-pattern") for p in patterns], presets)
        for pattern in patterns:
            self.assertNotIn("patternTransform", pattern.attrib)
            self.assertEqual(pattern.get("patternUnits"), "userSpaceOnUse")
            self.assertEqual((pattern.get("width"), pattern.get("height")), ("12", "12"))
            self.assertEqual(pattern[0].get("fill-opacity"), "0")
        native = self.check_written_page().findall(".//{*}pattFill")
        self.assertEqual([p.get("prst") for p in native], presets)
        for fill in native:
            self.assertEqual(fill.find("{*}fgClr/{*}srgbClr/{*}alpha").get("val"), "42000")
            self.assertEqual(fill.find("{*}bgClr/{*}srgbClr/{*}alpha").get("val"), "0")

    def test_dash_aliases_and_native_marker_vertices(self) -> None:
        g = self.slide.group("lines")
        presets = ["solid", "none", "dot", "dash", "lgDash", "dashDot", "lgDashDot", "lgDashDotDot",
                   "sysDot", "sysDash", "sysDashDot", "sysDashDotDot", "6,3", (6, 3)]
        markers = ("arrow", "open_arrow", "stealth", "diamond", "oval", "dot")
        for i, dash in enumerate(presets):
            y = 60 + 40 * i
            g.line(80, y, 800, y, stroke="#22778A", dash=dash, marker_start=markers[i % 6], marker_end="arrow")
        self.slide.rule(80, 640, 800, 640, dash=(5, 2, 1, 2))
        for kwargs in (dict(dash="long"), dict(dash=(2, 0)), dict(dash="-1,3"), dict(marker_end="bad"),
                       dict(marker_size="xl"), dict(marker_start="dot", stroke="none")):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                g.line(10, 20, 80, 20, **kwargs)
        self.slide.save(self.page)
        svg = ET.parse(self.page)
        self.assertEqual(svg.find("./{*}line").get("stroke-dasharray"), "5 2")
        definitions = svg.findall("./{*}defs/{*}marker")
        self.assertEqual(len(definitions), 5)
        for marker in definitions:
            shape, = marker
            self.assertEqual(marker.get("orient"), "auto-start-reverse")
            if shape.tag.endswith("}path"):
                self.assertRegex(shape.get("d"), r"^M [\d.]+ [\d.]+( L [\d.]+ [\d.]+){2,3}( [Zz])?$")
            else:
                self.assertTrue(shape.tag.endswith("}circle"))
            paint = "stroke" if shape.get("fill") == "none" else "fill"
            self.assertEqual(shape.get(paint), "#22778A")
        native = self.check_written_page()
        self.assertEqual([p.get("val") for p in native.findall(".//{*}prstDash")],
                         ["solid", "solid", *presets[2:-2], "dash", "dash"])
        self.assertEqual({n.get("type") for n in native.findall(".//{*}headEnd")},
                         {"triangle", "arrow", "stealth", "diamond", "oval"})
        self.assertEqual(len(native.findall(".//{*}tailEnd[@type='triangle']")), len(presets))

    def test_path_joins_export_independently_of_caps(self) -> None:
        group = self.slide.group("angles")
        joins = ["round", "bevel", "miter", None]
        for index, join in enumerate(joins):
            group.path(f"M{100 + 100 * index} 200 l30 -40 l30 40", stroke="#123456",
                       stroke_width=4, cap="round", join=join)
        for join in ("", "butt", "Round", "miter-clip", 1):
            with self.subTest(join=join), self.assertRaisesRegex(ValueError, "join"):
                group.path("M10 10 L20 20", stroke="#123456", join=join)
        self.slide.save(self.page)
        paths = ET.parse(self.page).findall("./{*}g/{*}path")
        self.assertEqual([node.get("stroke-linejoin") for node in paths], joins)
        lines = self.check_written_page().findall(".//{*}sp/{*}spPr/{*}ln")
        self.assertEqual(len(lines), len(joins))
        for line, join in zip(lines, joins):
            self.assertEqual(line.get("cap"), "rnd")
            if join:
                self.assertIsNotNone(line.find(f"{{*}}{join}"))

    def test_exact_gauge_paths_and_zero_sweep(self) -> None:
        g = self.slide.group("gauge")
        self.assertIsNone(g.ring(200, 200, 90, 70, sweep_deg=0))
        self.assertIsNone(g.ring(200, 200, 90, 70, sweep_deg=-10))
        self.assertIsNone(g.arc(200, 200, 95, sweep_deg=0))
        self.assertIs(g.ring(200, 200, 90, 70, sweep_deg=420, stroke="#123456", stroke_width=1), g)
        g.ring(200, 200, 90, 70, sweep_deg=240)
        g.arc(200, 200, 100, start_deg=0, sweep_deg=90, marker_end="open_arrow")
        g.arc(200, 200, 100, start_deg=0, sweep_deg=-90, stroke_width=6)
        g.rule(20, 320, 120, 320, stroke_width=3)
        self.slide.rule(20, 340, 120, 340, stroke_width=2.5)
        root = self.check_page()
        whole, segment, arc, ccw_arc = root.findall("./{*}g/{*}path")
        self.assertEqual(arc.get("stroke-width"), "4")
        self.assertEqual(ccw_arc.get("stroke-width"), "6")
        self.assertEqual(root.find("./{*}g/{*}line").get("stroke-width"), "3")
        self.assertEqual(root.find("./{*}line").get("stroke-width"), "2.5")
        with self.assertRaises(ValueError):
            g.arc(200, 200, 90, width=2, stroke_width=4)
        for obj in (self.slide, g):
            with self.assertRaises(ValueError):
                obj.rule(20, 360, 120, 360, width=1, stroke_width=2)
        self.assertNotIn("fill-rule", whole.attrib)
        self.assertEqual(whole.get("d").count("A"), 4)
        self.assertEqual(whole.get("d").count("Z"), 2)
        self.assertNotIn("L", whole.get("d"))
        self.assertTrue(segment.get("d").startswith("M 200 110 A 90 90 0 1 1 "))
        self.assertTrue(segment.get("d").endswith(" A 70 70 0 1 0 200 130 Z"))
        self.assertEqual(segment.get("d").count("M"), 1)
        self.assertEqual(arc.get("d"), "M 300 200 A 100 100 0 0 1 200 300")
        self.assertEqual(ccw_arc.get("d"), "M 300 200 A 100 100 0 0 0 200 100")
        self.assertEqual((arc.get("fill"), arc.get("stroke-linecap")), ("none", "round"))
        for r in (0, 90, 100):
            with self.assertRaises(ValueError):
                g.ring(200, 200, 90, r)
        with self.assertRaises(ValueError):
            g.arc(200, 200, 90, cap="flat")
        for bad_angle in (True, False):
            with self.subTest(bad_angle=bad_angle), self.assertRaises(ValueError):
                g.arc(200, 200, 90, start_deg=0, sweep_deg=bad_angle)
        g.preset("roundRect", 20, 40, 120, 40, fill="#1E293B", fill_opacity=0.84, stroke="#7CFF4F", stroke_opacity=0.5)
        rendered = self.check_page()
        preset_node = rendered.find(".//{*}g[@data-pptx-prst='roundRect']")
        self.assertEqual(preset_node.get("fill-opacity"), "0.84")
        self.assertEqual(preset_node.get("stroke-opacity"), "0.5")
        for bad_key in ("subsea_capex", "UpperCase", "bad--key", "-leading"):
            with self.subTest(bad_key=bad_key):
                with self.assertRaisesRegex(ValueError, "kebab-case"):
                    self.slide.chart(bad_key, {"type": "column_chart"})
                with self.assertRaisesRegex(ValueError, "kebab-case"):
                    self.slide.table(bad_key, {"type": "record_table"})

    def test_zero_value_in_its_own_group_can_be_drawn_later(self) -> None:
        self.slide.group("track").ring(200, 200, 90, 70, fill="#DDDDDD")
        value = self.slide.group("value")
        self.assertIsNone(value.ring(200, 200, 90, 70, sweep_deg=0))
        self.assertIsNone(self.check_page().find("./{*}g[@id='value']"))
        value.ring(200, 200, 90, 70, sweep_deg=90)
        self.assertIsNotNone(self.check_page().find("./{*}g[@id='value']/{*}path"))

    def test_rotations_keep_bounds_and_photo_border_in_page_space(self) -> None:
        Image.new("RGB", (800, 400)).save(self.images / "lake.png")
        s = self.slide
        shade, glow = s.drop_shadow(), s.glow()
        s.bg_photo(900, 50, 180, 180, "lake.png", rx=20, filter=shade)
        g = s.group("photos")
        g.photo(120, 100, 160, 120, "lake.png", focal=(0.8, 0.2), clip="ellipse",
                filter=glow, border="#BB5500", rotate=30)
        g.photo(420, 100, 160, 120, "lake.png", filter=shade, rotate=-15)
        g.photo(720, 100, 160, 120, "lake.png", focal=(0.8, 0.5), rotate=12)
        shapes = s.group("shapes")
        shapes.rect(100, 370, 160, 90, rx=8, fill="#222222", rotate=90)
        shapes.circle(360, 415, 30, fill="#222222", rotate=12)
        shapes.ellipse(520, 415, 60, 30, fill="#222222", rotate=15)
        shapes.polygon([(660, 370), (810, 370), (680, 460)], fill="#222222", rotate=-15)
        shapes.preset("chevron", 900, 370, 120, 90, fill="#222222", rotate=20)
        root = self.check_page()
        bg = root.find("./{*}g[@data-pptx-role='background']")
        self.assertEqual(bg.get("filter"), shade)
        self.assertIn("clip-path", bg[0].attrib)
        clipped, border, plain, nested = root.find("./{*}g[@id='photos']")
        self.assertEqual(clipped.get("filter"), glow)
        self.assertIn("clip-path", clipped[0].attrib)
        self.assertNotIn("filter", clipped[0].attrib)
        self.assertEqual(clipped[0].get("transform"), "rotate(30 200 160)")
        self.assertEqual(border.get("transform"), clipped[0].get("transform"))
        self.assertEqual(plain.get("filter"), shade)
        self.assertEqual(nested.get("transform"), "rotate(12 800 160)")
        self.assertEqual([node.get("transform") for node in root.find("./{*}g[@id='shapes']")], [
            "rotate(90 180 415)", "rotate(12 360 415)", "rotate(15 520 415)",
            "rotate(-15 735 415)", "rotate(20 960 415)",
        ])

    def test_rotated_rich_text_bounds_and_invalid_styles(self) -> None:
        g = self.slide.group("caption")
        g.text(400, 250, 480, "H2S", size=30, rotate=90, spans=[
            ("H", {}), ("2", {"sub": True}), ("S", {"letter_spacing": 0.5, "italic": True}),
        ])
        node = self.check_page().find("./{*}g")
        _, _, w, h = map(float, node.get("data-pptx-bounds").split())
        self.assertAlmostEqual(w, 36, delta=0.02)
        self.assertGreater(h, w)
        for kwargs in (dict(spans=[("A", {"sup": True, "sub": True})]), dict(stroke="url(#gradient)"),
                       dict(stroke="#111111", stroke_width=0), dict(rotate=math.nan)):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                g.text(40, 100, 140, "A", **kwargs)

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
            "title_size": 24, "body_size": 20,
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


    def test_non_square_icon_uses_longest_side_unless_both_dimensions_are_set(self) -> None:
        from svg_to_pptx.use_expander import expand_use_data_icons

        icons = self.project / "icons"
        (icons / "custom").mkdir(parents=True)
        (icons / "custom" / "wide.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 100">'
            '<rect width="300" height="100" fill="#AF2413"/></svg>', encoding="utf-8")
        self.slide.group("logo").icon("custom/wide", 20, 30, size=120, preserve_color=True)
        self.slide.group("mapped").icon("custom/wide", 200, 30, w=120, h=90, preserve_color=True)
        root = self.check_page()
        logo, mapped = root.findall("./{*}g")
        self.assertEqual(logo.get("data-pptx-bounds"), "20 30 120 40")
        self.assertEqual(logo[0].get("size"), "120")
        self.assertNotIn("width", logo[0].attrib)
        self.assertNotIn("height", logo[0].attrib)
        self.assertEqual(mapped.get("data-pptx-bounds"), "200 30 120 90")
        self.assertEqual(expand_use_data_icons(root, icons), 2)
        self.assertIn("scale(0.4)", logo[0].get("transform"))
        self.assertIn("scale(0.4, 0.9)", mapped[0].get("transform"))

    def test_recolored_tall_icon_matches_its_offset_viewbox(self) -> None:
        from svg_to_pptx.use_expander import expand_use_data_icons

        icons = self.project / "icons"
        (icons / "custom").mkdir(parents=True)
        (icons / "custom" / "tall.svg").write_text(
            '<svg viewBox="-5, 10, 100, 300"><path d="M-5 10H95V310H-5Z"/></svg>', encoding="utf-8")
        self.slide.group("logo").icon("custom/tall", 20, 30, size=120, fill="#AF2413")
        root = self.check_page()
        logo = root.find("./{*}g")
        self.assertEqual(logo.get("data-pptx-bounds"), "20 30 40 120")
        self.assertEqual(expand_use_data_icons(root, icons), 1)
        self.assertIn("scale(0.4)", logo[0].get("transform"))
        self.assertEqual(logo[0][0].get("transform"), "translate(5, -10)")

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

    def test_linked_crops_staging_and_video_identity(self) -> None:
        from video_motion_plan import build_video_motion_plan

        Image.new("RGB", (800, 400)).save(self.images / "source.png")
        with self.slide.group("detail", href="#slide-2") as g:
            g.photo(80, 100, 200, 200, "source.png", crop=(0.2, 0, 0.5, 1))
            g.photo(320, 100, 200, 200, "source.png", focal=(0.8, 0.2))
        self.slide.group("hero", href="#slide-2", morph_staging=True).text(1300, 190, 200, "Next")
        self.slide.save(self.page)
        checker = SVGQualityChecker(quick_generate=True, canonical_authoring=True)
        self.assertEqual(checker.check_file(str(self.page))["errors"], [])
        trace = []
        xml, _, _, targets, *_ = convert_svg_to_slide_shapes(
            self.page, slide_count=2, resource_root=self.project, trace_out=trace)
        slide = ET.fromstring(xml)
        self.assertEqual([node.get("l") for node in slide.findall(".//{*}srcRect")], ["20000", "40000"])
        self.assertEqual(len(slide.findall(".//{*}cNvPr/{*}hlinkClick")), 3)
        self.assertEqual([name for _, name in targets], ["detail", "hero"])
        trace[0]["animation"] = {"rows": [
            {"shape_id": sid, "effect": "entrance_fade", "trigger": "after-previous",
             "offset_ms": 0, "duration_ms": 500} for sid, _ in targets
        ]}
        path = self.project / "trace.json"
        path.write_text(json.dumps({"slides": trace}), encoding="utf-8")
        objects = build_video_motion_plan(path)["slides"][0]["objects"]
        self.assertEqual([item["group_id"] for item in objects], ["detail", "hero"])

    def test_linked_root_still_requires_module_bounds(self) -> None:
        self.slide.group("linked", href="#slide-2").text(80, 100, 200, "Read")
        self.slide.save(self.page)
        tree = ET.parse(self.page)
        tree.find("./{*}a/{*}g").attrib.pop("data-pptx-bounds")
        tree.write(self.page, encoding="utf-8")
        errors = SVGQualityChecker(canonical_authoring=True).check_file(str(self.page))["errors"]
        self.assertTrue(any("linked" in e and "data-pptx-bounds" in e for e in errors), errors)

    def test_photo_groups_morph_staging_marks_only_off_canvas_windows(self) -> None:
        Image.new("RGB", (800, 600)).save(self.images / "a.png")
        Image.new("RGB", (800, 600)).save(self.images / "b.png")
        self.slide.photo_groups(900, 120, 900, 400, ["a.png", "b.png"],
                                ids=["visible-win", "staged-win"], layout="strip", gap=40, morph_staging=True)
        self.slide.save(self.page)
        root = ET.fromstring(self.page.read_text(encoding="utf-8"))
        groups = {g.get("id"): g for g in root.findall("./{*}g")}
        self.assertIsNone(groups["visible-win"].get("data-pptx-morph-staging"))
        self.assertEqual(groups["staged-win"].get("data-pptx-morph-staging"), "true")
        checker = SVGQualityChecker(quick_generate=True, canonical_authoring=True)
        self.assertEqual(checker.check_file(str(self.page))["errors"], [])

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

    def test_block_formula_size_checked_before_adding_the_object(self) -> None:
        for size in (1, 401):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "font_size"):
                self.slide.formula("eq", "x", 20, 30, 500, 500, size=size)
        self.slide.formula("eq", "x", 20, 30, 500, 500, size=400)
        self.assertEqual(json.loads(ET.fromstring(self.slide.render())[1][0].text)["font_size"], 400)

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
        inherited = {"font_family": self.slide.font, "bg": "#FFFFFF"}
        self.assertEqual(json.loads(chart[0].text), {**spec, "theme": inherited})
        self.assertEqual(json.loads(table[0].text), {"type": "record_table", "theme": inherited})
        self.assertEqual(formula.get("data-pptx-bounds"), "680 80 500 200")
        self.assertEqual(formula.get("data-pptx-replace-with"), "formula")
        self.assertEqual(json.loads(formula[0].text)["latex"], r"\frac{x}{\sqrt{y}}")
        self.assertEqual(formula[1].text, "(x)/(√(y))")
        self.assertEqual(formula[1].get("text-anchor"), "middle")

    def test_visual_themes_inherit_missing_fields_without_mutating_inputs(self) -> None:
        cases = (None, {"font_family": "Arial"}, {"bg": "#FFF0DD"},
                 {"font_family": "Calibri", "bg": "#FFFFFF", "text": "#334455"})
        for overrides in cases:
            with self.subTest(overrides=overrides):
                slide = Slide(font="Georgia, serif", bg="#f0f2f4")
                expected = {"font_family": slide.font, "bg": "#F0F2F4", **(overrides or {})}
                chart = {"type": "column_chart"}
                table = {"type": "record_table"}
                if overrides is not None:
                    chart["theme"] = table["theme"] = overrides.copy()
                slide.chart("trend", chart).table("totals", table)
                for stub in ET.fromstring(slide.render()).findall("./{*}g"):
                    self.assertEqual(json.loads(stub[0].text)["theme"], expected)
                self.assertEqual(chart.get("theme"), overrides)
                self.assertEqual(table.get("theme"), overrides)
        for draw, kind in ((self.slide.chart, "column_chart"), (self.slide.table, "record_table")):
            with self.assertRaisesRegex(ValueError, "theme"):
                draw("invalid", {"type": kind, "theme": []})

    def test_dark_canvas_keeps_explicit_ink_and_surface(self) -> None:
        slide = Slide(bg="#0E2233")
        ink = {"text": "#F8F8FF", "secondary_text": "#DDEEFF", "surface": "#223344",
               "grid": "#708090", "border": "#AABBCC"}
        slide.chart("trend", {"type": "column_chart", "theme": ink})
        stub = ET.fromstring(slide.render()).find("./{*}g")
        self.assertEqual(json.loads(stub[0].text)["theme"], {**ink, "font_family": slide.font, "bg": "#0E2233"})

    def test_explicit_dark_theme_derives_the_same_colors_as_the_canvas(self) -> None:
        slide = Slide(bg="#111111")
        slide.chart("trend", {"type": "column_chart", "theme": {"bg": "#111111"}})
        slide.table("totals", {"type": "record_table"})
        chart, table = ET.fromstring(slide.render()).findall("./{*}g")
        theme = json.loads(chart[0].text)["theme"]
        self.assertEqual(theme, json.loads(table[0].text)["theme"])
        self.assertEqual(theme["surface"], "#111111")
        for key in ("text", "secondary_text", "grid", "border"):
            ratio = (_luminance(theme[key]) + 0.05) / (_luminance(theme["bg"]) + 0.05)
            self.assertGreaterEqual(ratio, 4.5 if key.endswith("text") else 3)

    def test_dark_horizontal_charts_do_not_declare_nonexistent_gridlines(self) -> None:
        from visualization_layout import render

        for kind in ("horizontal_bar_chart", "grouped_bar_chart", "stacked_bar_chart"):
            with self.subTest(kind=kind):
                slide = Slide(bg="#111111")
                data = {"type": kind, "frame": [80, 100, 850, 400], "categories": ["A", "B"],
                        "series": [{"name": "N", "values": [3, 7]}], "theme": {"bg": "#111111"}}
                if kind != "horizontal_bar_chart":
                    data["orientation"] = "horizontal"
                    data["series"].append({"name": "M", "values": [5, 2]})
                slide.chart("totals", data)
                spec = json.loads(ET.fromstring(slide.render()).findtext(".//{*}metadata"))
                group = ET.fromstring(render(dict(spec, key="totals")))
                self.assertNotIn("grid_color", json.loads(group.findtext("metadata"))["style"])

    def test_dark_canvas_preserves_contrast_through_visual_expansion(self) -> None:
        slide = Slide(project_path=self.project, font="Georgia, serif", bg="#0E2233")
        slide.chart("trend", {
            "type": "column_chart", "frame": [60, 90, 560, 360], "categories": ["A", "B"],
            "series": [{"name": "N", "values": [3, 7]}],
        })
        slide.table("totals", {
            "type": "record_table", "frame": [680, 120, 520, 300], "headers": ["Team", "N"],
            "rows": [["A", 3], ["B", 7]],
        })
        slide.save(self.page)
        chart, table = ET.parse(self.page).findall("./{*}g")
        theme = json.loads(chart[0].text)["theme"]
        self.assertEqual(json.loads(table[0].text)["theme"], theme)
        self.assertEqual(theme["bg"], "#0E2233")
        for key in ("text", "secondary_text"):
            for surface in ("bg", "surface"):
                ratio = (_luminance(theme[key]) + 0.05) / (_luminance(theme[surface]) + 0.05)
                self.assertGreaterEqual(ratio, 4.5)
        _run_cli("data_visual_svg.py", "expand", self.project)
        root = ET.parse(self.page).getroot()
        chart, table = root.findall("./{*}g")
        for group in (chart, table):
            self.assertEqual(group.get("font-family", root.get("font-family")), slide.font)
            self.assertEqual(json.loads(group[0].text)["style"]["font_family"], slide.font)
        axes = json.loads(chart[0].text)["axes"]
        self.assertEqual(json.loads(chart[0].text)["style"]["grid_color"], theme["grid"])
        self.assertEqual(json.loads(table[0].text)["rows"][0][0]["borders"]["bottom"]["color"], theme["border"])
        self.assertEqual(axes["category"]["color"], theme["text"])
        self.assertEqual(axes["value"]["color"], theme["secondary_text"])
        self.assertEqual(json.loads(table[0].text)["defaults"]["cell"]["color"], theme["text"])

    def test_mermaid_inherits_font_through_expansion_and_respects_overrides(self) -> None:
        slide = Slide(project_path=self.project, font="Calibri, DengXian")
        base = {"code": "flowchart LR\nA --> B", "theme": {"font_size": 24}}
        override = {"font_family": "Cambria, SimSun"}
        slide.mermaid("inherited", dict(base, frame=[40, 40, 560, 240]))
        slide.mermaid("explicit", dict(base, frame=[640, 40, 560, 240], theme=override))
        self.assertEqual(base["theme"], {"font_size": 24})
        with self.assertRaisesRegex(ValueError, "theme"):
            slide.mermaid("invalid", dict(base, theme=[]))
        slide.save(self.page)
        inherited, explicit = ET.parse(self.page).findall("./{*}g")
        self.assertEqual(json.loads(inherited[0].text)["theme"], {"font_size": 24, "font_family": slide.font})
        self.assertEqual(json.loads(explicit[0].text)["theme"], override)
        _run_cli("mermaid_to_svg.py", "expand", self.project)
        root = ET.parse(self.page).getroot()
        inherited, explicit = root.findall("./{*}g")
        self.assertEqual(inherited.get("font-family", root.get("font-family")), slide.font)
        self.assertEqual(explicit.get("font-family"), "Cambria, SimSun")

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
        self.slide.save(self.page)
        self.assertEqual(self.page.read_text(encoding="utf-8"), self.slide.render())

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

    def test_describe_text_lists_live_placement_api(self) -> None:
        text = _run_cli("svg_slide.py", "describe", "text")
        self.assertEqual(_run_cli("svg_slide.py", "describe", "text", "--compact"), text)
        for term in ("Slide.measure_text(", "Group.text(", "Group.text_stack(", "Group.accent_bar(", "Group.text_box(", "box_h"):
            self.assertIn(term, text)
        with self.assertRaisesRegex(AssertionError, "data_visual_svg.py describe TYPE"):
            _run_cli("svg_slide.py", "describe", "table")

    def test_describe_study_lists_live_signatures_and_docs(self) -> None:
        card = _run_cli("svg_slide.py", "describe", "study")
        for method in (Slide.study, CompositionStudy, CompositionStudy.photos, CompositionStudy.clip):
            self.assertIn(f"{method.__qualname__}{inspect.signature(method)}", card)
            self.assertIn(method.__doc__.strip(), card)
        self.assertNotIn("__init__", card)

    def test_describe_cli(self) -> None:
        card = _run_cli("svg_slide.py", "describe")
        self.assertEqual(_run_cli("svg_slide.py", "describe", "--compact"), card)
        self.assertLess(len(card), 5000)
        self.assertLessEqual(len(card.splitlines()), 60)
        self.assertIn(f'FONT = "{self.slide.font}"', card)
        self.assertIn("single-page", card.splitlines()[0])
        self.assertIn("describe study", card)
        self.assertEqual(card.count("s = Slide("), 1)
        self.assertEqual(card.count("s.save("), 1)
        for scaffold in ("build_slides", "deck_common", "slide_NN"):
            self.assertNotIn(scaffold, card)
        Image.new("RGB", (320, 180), "#184960").save(self.images / "lake.jpg")
        build = self.project / "scripts" / "shore.py"
        build.parent.mkdir()
        build.write_text(card + "print(project)\n", encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-E", build], cwd=self.project.parent, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(result.stdout.strip()), self.project.resolve())
        self.assertEqual(list(self.page.parent.glob("*.svg")), [self.page])
        root = ET.parse(self.page).getroot()
        self.assertIsNotNone(root.find(".//{*}image[@clip-path]"))
        self.assertIsNotNone(root.find(".//{*}path[@stroke-linejoin='round']"))
        targets = resolve_connector_targets(root)
        self.assertEqual(targets["dst"].get("data-pptx-prst"), "snip2DiagRect")
        wire = root.find(".//{*}g/{*}g[@data-pptx-prst='bentConnector3']")
        self.assertIsNotNone(wire)
        self.assertEqual(connector_target(wire.attrib, "start"), ("src", 3))
        self.assertEqual(connector_target(wire.attrib, "end"), ("dst", 2))
        self.assertIsNotNone(wire.find("./{*}path[@marker-end]"))


class SlideHashSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.manifest = self.project / "validation/svg_slide_hashes.json"
        self.page = self.project / "svg_output/01.svg"
        self.slide = Slide()

    def test_expansion_advances_only_matching_baselines(self) -> None:
        self.slide.chart("survey", {
            "type": "column_chart", "frame": [64, 132, 640, 380],
            "categories": ["A", "B"], "series": [{"name": "Data", "values": [12, 20]}],
        })
        self.slide.save(self.page)
        manual = self.slide.save(self.page.with_name("02.svg"))
        preview = self.slide.save(self.page.with_name("03.svg"))
        untracked = self.page.with_name("04.svg")
        original = self.page.read_bytes()
        untracked.write_bytes(original)
        before = json.loads(self.manifest.read_bytes())["hashes"]
        manual.write_bytes(original + b"<!-- manual -->")
        guarded_svg_replace(preview, before["svg_output/03.svg"], original + b"<!-- preview -->")

        receipt = json.loads(_run_cli("data_visual_svg.py", "expand", self.project))
        self.assertEqual(receipt["expanded"], 4)
        after = json.loads(self.manifest.read_bytes())["hashes"]
        digest = hashlib.sha256(self.page.read_bytes()).hexdigest()
        self.assertEqual(after, {**before, "svg_output/01.svg": digest})
        self.slide.save(self.page)
        self.assertEqual(self.page.read_bytes(), original)
        for path in (manual, preview, untracked):
            with self.subTest(page=path.name), self.assertRaises(FileExistsError):
                self.slide.save(path)

    def test_trusted_replace_respects_standalone_paths_and_absent_manifests(self) -> None:
        path = self.project / "01.svg"
        path.write_bytes(b"<svg/>")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        guarded_svg_replace(path, digest, b"<svg></svg>", sync_slide_hashes=True)
        self.assertFalse(self.manifest.parent.exists())
        self.slide.save(path, force=True)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        expanded = path.read_bytes() + b"<!-- expanded -->"
        guarded_svg_replace(path, digest, expanded, sync_slide_hashes=True)
        self.assertEqual(json.loads(self.manifest.read_bytes())["hashes"], {
            "01.svg": hashlib.sha256(expanded).hexdigest(),
        })
        with self.assertRaisesRegex(SvgWriteConflict, "changed on disk"):
            guarded_svg_replace(path, digest, b"<svg/>", sync_slide_hashes=True)
        self.assertEqual(path.read_bytes(), expanded)
        self.slide.save(path)

    def test_trusted_expansion_preserves_project_relative_keys_in_custom_directories(self) -> None:
        slide = Slide(project_path=self.project)
        page = slide.save(self.project / "drafts/part-1/01.svg")
        original = page.read_bytes()
        expanded = original + b"<!-- expanded -->"
        guarded_svg_batch([(page, original, expanded)], sync_slide_hashes=True)
        self.assertEqual(json.loads(self.manifest.read_bytes())["hashes"], {
            "drafts/part-1/01.svg": hashlib.sha256(expanded).hexdigest(),
        })
        slide.save(page)

    def test_trusted_expansion_rejects_linked_manifest_before_publication(self) -> None:
        self.page.parent.mkdir()
        self.page.write_bytes(b"<svg/>")
        self.manifest.parent.mkdir()
        self.manifest.symlink_to(self.project / "missing.json")
        with self.assertRaisesRegex(SvgWriteConflict, "symlink"):
            guarded_svg_batch([(self.page, b"<svg/>", b"<svg></svg>")], sync_slide_hashes=True)
        self.assertEqual(self.page.read_bytes(), b"<svg/>")

    def test_manifest_write_failure_rolls_back_expanded_pages(self) -> None:
        self.slide.save(self.page)
        second = self.slide.save(self.page.with_name("02.svg"))
        before = self.manifest.read_bytes()
        original = self.page.read_bytes()
        plans = [(p, original, original + b"<!-- expanded -->") for p in (self.page, second)]
        with patch("svg_write_guard.write_atomic_json", side_effect=OSError("busy")):
            with self.assertRaisesRegex(OSError, "busy"):
                guarded_svg_batch(plans, sync_slide_hashes=True)
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertEqual(self.page.read_bytes(), original)
        self.assertEqual(second.read_bytes(), original)

    def test_slide_bg_none_omits_flat_rect_and_supports_visuals_and_background(self) -> None:
        slide = Slide(1280, 720, bg=None, project_path=self.project)
        with slide.group("body") as g:
            g.text(72, 100, 400, "Structured content", size=20)
        slide.chart("sales", {
            "type": "column_chart",
            "frame": [72, 160, 480, 260],
            "categories": ["A", "B"],
            "series": [{"name": "N", "values": [3, 7]}],
        })
        slide.diagram("steps", {
            "kind": "sequence",
            "item_style": "underline",
            "frame": [600, 160, 520, 140],
            "nodes": [{"id": "a", "title": "A"}, {"id": "b", "title": "B"}],
            "theme": {
                "border": "#22778A", "text": "#123456", "secondary_text": "#445566",
                "accent": "#22778A", "title_size": 24, "body_size": 18,
            },
        })
        root = ET.parse(slide.save(self.page)).getroot()
        direct_rects = [el for el in root if el.tag.endswith("}rect")]
        self.assertEqual(direct_rects, [])

        slide.background("#F5F2EB")
        root_after = ET.parse(slide.save(self.page.with_name("02.svg"))).getroot()
        first_direct = [el for el in root_after if not el.tag.endswith("}defs")][0]
        self.assertTrue(first_direct.tag.endswith("}rect"))
        self.assertEqual(first_direct.get("fill"), "#F5F2EB")

    def test_preset_accepts_adjust_alias_on_slide_and_group(self) -> None:
        slide = Slide(1280, 720, project_path=self.project)
        slide.preset("roundRect", 72, 72, 200, 80, fill="#1F3A6B", adjust={"adj": 25000})
        with slide.group("card") as g:
            g.preset("roundRect", 72, 180, 200, 80, fill="#C94A29", adjust={"adj": 30000})
            with self.assertRaisesRegex(ValueError, "adjust or adjustments"):
                g.preset("roundRect", 300, 180, 200, 80, fill="#1F3A6B", adjust={"adj": 20000}, adjustments={"adj": 25000})
        root = ET.parse(slide.save(self.page)).getroot()
        presets = [el for el in root.iter() if el.get("data-pptx-prst") == "roundRect"]
        self.assertEqual(len(presets), 2)

    def test_boolean_accepts_filter_argument(self) -> None:
        slide = Slide(1280, 720, project_path=self.project)
        shadow = slide.drop_shadow("cut-shadow", dx=2, dy=4, blur=6, opacity=0.35)
        with slide.group("aperture") as g:
            g.boolean(
                "subtract",
                [
                    {"type": "rect", "x": 100, "y": 100, "width": 300, "height": 300},
                    {"type": "circle", "cx": 250, "cy": 250, "r": 80},
                ],
                fill="#1E2748",
                filter=shadow,
            )
        root = ET.parse(slide.save(self.page)).getroot()
        paths = [el for el in root.iter() if el.tag.endswith("}path")]
        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0].get("filter"), "url(#cut-shadow)")

    def test_text_accepts_italic_boolean_shorthand(self) -> None:
        slide = Slide(1280, 720, project_path=self.project)
        with slide.group("note") as g:
            g.text(72, 72, 400, "Illustrative cohort", size=18, italic=True)
            with self.assertRaisesRegex(ValueError, "italic"):
                g.text(72, 120, 400, "Conflict", size=18, italic=True, style="oblique")
            for value in ("false", 0, 1, None):
                with self.subTest(italic=value), self.assertRaisesRegex(ValueError, "italic must be a boolean"):
                    g.text(72, 120, 400, "Invalid", italic=value)
        root = ET.parse(slide.save(self.page)).getroot()
        texts = [el for el in root.iter() if el.tag.endswith("}text")]
        self.assertEqual(len(texts), 1)
        self.assertEqual(texts[0].get("font-style"), "italic")

    def test_preset_non_mapping_adjust_raises_clear_value_error(self) -> None:
        from pptx_to_svg.preset_authoring import render_preset_clip_path_fragment

        slide = Slide(1280, 720, project_path=self.project)
        group = slide.group("card")
        frame = (72, 72, 200, 80)
        for value in ([9000], [], 0, False, ""):
            for draw in (slide.preset, group.preset, slide.preset_layout):
                with self.subTest(adjust=value, draw=draw), self.assertRaisesRegex(ValueError, "mapping"):
                    draw("snip1Rect", *frame, adjust=value)
            with self.subTest(clip=value), self.assertRaisesRegex(ValueError, "mapping"):
                render_preset_clip_path_fragment("snip1Rect", frame, adjustments=value, element_id="clip")
