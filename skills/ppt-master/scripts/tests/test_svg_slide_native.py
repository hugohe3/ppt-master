#!/usr/bin/env python3
"""PPT Master - Native SVG Slide Authoring Tests

Check the composer through SVG validation, native conversion and packaged XML.

Usage:
    python3 -m unittest tests.test_svg_slide_native

Examples:
    python3 -m unittest tests.test_svg_slide_native.NativeSlideTests

Dependencies:
    Pillow and local PPT Master scripts.
"""

from __future__ import annotations

import io
import json
import math
import struct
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

from hyperlink_contract import trigger_shape_hyperlink_errors  # noqa: E402
from pptx_shapes import CONNECTOR_PRESET_TYPES, get_preset_registry  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_slide import Slide  # noqa: E402
from svg_to_pptx.animation_config import scan_svg_targets  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.native_objects import require_fresh_native_fallback  # noqa: E402
from tests.test_svg_slide import _run_cli  # noqa: E402
from visualization_layout.verify_charts import verify_charts  # noqa: E402

_RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_MATH = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
_URL = "https://example.com/?q=water&lang=en"


class NativeSlideTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name) / "author_ppt169_20261221"
        self.images = self.project / "images"
        self.images.mkdir(parents=True)
        self.output = self.project / "svg_output"
        self.slide = Slide(project_path=self.project)

    def _check(self, page: str = "01.svg") -> ET.Element:
        path = self.slide.save(self.output / page)
        check = SVGQualityChecker(quick_generate=True, canonical_authoring=True)
        result = check.check_file(str(path))
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        return ET.parse(path).getroot()

    def _export(self, *flags: str) -> ZipFile:
        receipt = json.loads(_run_cli(
            "svg_quality_checker.py", self.project, "--quick-generate", "--canonical-authoring",
            "--stage", "final", "--receipt", "json",
        ))
        self.assertEqual((receipt["blocking_count"], receipt["warning_count"]), (0, 0), receipt)
        log = _run_cli("svg_to_pptx.py", self.project, "--quick-generate", "--draft", *flags)
        self.assertIn("warning_categories=0", log)
        return ZipFile(self.project / "validation" / "preview" / "draft.pptx")

    def test_linked_subgroups_rotate_about_local_and_external_pivots(self) -> None:
        root = self.slide.group("controls", alt="Volume & balance")
        with root.subgroup("volume", rotate=90, href=_URL, alt="Open report") as left:
            left.rect(100, 100, 120, 60, fill="#ABCDEF")
            left.subgroup("unit").text(110, 110, 100, "dB")
        self.assertEqual(left._node.get("transform"), "rotate(90 160 130)")
        right = root.subgroup("balance", rotate=-90, pivot=(500, 200), href="#slide-1", alt="Replay")
        right.rect(500, 200, 100, 40, fill="#BBCCDD")
        right.text(510, 210, 90, "Left")
        group = self._check().find("./{*}g")
        self.assertEqual(group.get("data-pptx-bounds"), "130 70 410 130")
        self.assertEqual(group.find("./{*}a/{*}g[@id='balance']").get("transform"), "rotate(-90 500 200)")
        self.assertEqual(self.slide.render(), (self.output / "01.svg").read_text(encoding="utf-8"))
        targets, _ = scan_svg_targets(self.output / "01.svg")
        self.assertEqual([t.group_id for t in targets if t.has_hyperlink], ["controls"])
        with self._export() as deck:
            slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
            rels = ET.fromstring(deck.read("ppt/slides/_rels/slide1.xml.rels"))
        by_id = {rel.get("Id"): rel.get("Target") for rel in rels}
        outer = slide.find(".//{*}spTree/{*}grpSp")
        self.assertEqual(outer.find("./{*}nvGrpSpPr/{*}cNvPr").get("descr"), "Volume & balance")
        frame = outer.find("./{*}grpSpPr/{*}xfrm")
        for tag in ("off", "chOff"):
            self.assertEqual(frame.find(f"{{*}}{tag}").attrib, {"x": str(130 * 9525), "y": str(70 * 9525)})
        for tag in ("ext", "chExt"):
            self.assertEqual(frame.find(f"{{*}}{tag}").attrib, {"cx": str(410 * 9525), "cy": str(130 * 9525)})
        for g, desc, target, angle in zip(outer.findall("./{*}grpSp"), ("Open report", "Replay"),
                                          (_URL, "slide1.xml"), (90, -90), strict=True):
            self.assertEqual(g.find("./{*}nvGrpSpPr/{*}cNvPr").get("descr"), desc)
            self.assertEqual([by_id[n.attrib[_RID]] for n in g.findall(".//{*}hlinkClick")], [target] * 2)
            xfrm = g.find("./{*}grpSpPr/{*}xfrm")
            self.assertEqual(int(xfrm.get("rot")), angle * 60000)
            if angle == -90:
                self.assertEqual(xfrm.find("{*}off").attrib, {"x": str(470 * 9525), "y": str(130 * 9525)})
                self.assertEqual(xfrm.find("{*}chOff").attrib, {"x": str(500 * 9525), "y": str(200 * 9525)})

    def test_rotated_subgroup_checks_text_in_page_coordinates(self) -> None:
        box = (340, 110, 80, 100)
        group = self.slide.group("axis", bounds=box)
        with group.subgroup("labels", rotate=90, pivot=(300, 100)) as labels:
            labels.subgroup("value").text(320, 30, 100, "Sales", container=box)
        self.slide.group("other").subgroup("turn", rotate=36001).text(720, 330, 120, "Revenue")
        self._check()
        xml, *_ = convert_svg_to_slide_shapes(self.output / "01.svg", resource_root=self.project)
        self.assertIsNotNone(ET.fromstring(xml).find(".//{*}grpSpPr/{*}xfrm[@rot='60000']"))
        with self.assertRaisesRegex(ValueError, "bounds"):
            with group.subgroup("outside", rotate=90, pivot=(300, 100)) as labels:
                labels.text(350, 125, 60, "Q1")

    def test_subgroup_validation_and_late_edits(self) -> None:
        root = self.slide.group("root")
        for options in (dict(rotate=math.nan), dict(rotate=True), dict(pivot=(1, "2")),
                        dict(pivot=(1,)), dict(pivot=(0, math.inf)), dict(href="local"), dict(alt=" ")):
            with self.subTest(options=options), self.assertRaises(ValueError):
                root.subgroup("bad", **options)
        parent = root.subgroup("linked", href=_URL, rotate=90)
        child = parent.subgroup("middle")
        with self.assertRaisesRegex(ValueError, "href"):
            child.subgroup("nested", href="#slide-1")
        with self.assertRaisesRegex(ValueError, "href"):
            child.text(60, 80, 250, spans=[("Site", {"href": _URL})])
        with self.assertRaisesRegex(ValueError, "rotation"):
            child.subgroup("nested", rotate=15)
        child.rect(100, 100, 80, 40, fill="#CCCCCC")
        self.assertIn('transform="rotate(90 140 120)"', self.slide.render())
        child.rect(180, 100, 40, 40, fill="#AAAAAA")
        self.assertIn('transform="rotate(90 160 120)"', self.slide.render())
        table = {"schema": "ppt-master.semantic-table.v2", "rows": [["Value"]]}
        preview = self.slide.native_object("preview", table)
        for kwargs in (dict(rotate=45), dict(href=_URL)):
            with self.assertRaisesRegex(ValueError, "Native object"):
                preview.subgroup("inner", **kwargs)
        for method, args in ((self.slide.formula, ("eq", "x", 200, 80, 90, 50)),
                             (self.slide.chart, ("chart", {})), (self.slide.table, ("table", {})),
                             (self.slide.native_object, ("rows", table))):
            with self.assertRaisesRegex(ValueError, "hyperlink"):
                method(*args, href="file:///private")

    def test_native_object_links_and_non_solid_backgrounds(self) -> None:
        s = self.slide
        stops = [(0, "#FFFFFF"), (1, "#D7E9F0")]
        self.assertIs(s.background(s.linear_gradient(stops)), s)
        s.chart("counts", {
            "type": "column_chart", "frame": [64, 132, 640, 380], "categories": ["Q1", "Q2", "Q3"],
            "series": [{"name": "R&D", "values": [12, 20, 30]}],
        }, href=_URL)
        s.table("records", {
            "type": "record_table", "frame": [742, 132, 474, 280],
            "headers": ["Region", "Net"], "rows": [["East", 20], ["North", 10]],
        }, href="#slide-2")
        s.formula("ratio", r"\frac{a}{b}", 742, 464, 474, 128, href="https://example.com/math")
        s.save(self.output / "01.svg")
        self.slide = s = Slide(project_path=self.project)
        tile = s.pattern("smGrid", "#CEDAFF", "#FFFFFF", fg_opacity=0.8)
        s.background(tile)
        pie = {"type": "pie", "categories": ["A", "B"], "series": [{"name": "Sales", "values": [1, 1]}],
               "show_legend": False, "style": {"colors": ["#24638C", "#C17A3D"]}}
        with s.native_object("share", pie, plot_area=(80, 100, 200, 200), href="#slide-1") as g:
            g.path("M180 100 A100 100 0 0 1 180 300 L180 200 Z", fill="#24638C")
            g.path("M180 300 A100 100 0 0 1 180 100 L180 200 Z", fill="#C17A3D")
        s.group("sample").rect(350, 100, 120, 80, fill=(s.linear_gradient(stops), 0.6),
                               stroke=(tile, 0.5), stroke_width=4)
        self._check("02.svg")
        self.slide = s = Slide(project_path=self.project)
        s.background(s.radial_gradient(stops))
        s.group("marks").circle(120, 150, 40, fill="#445566")
        self._check("03.svg")
        self.assertEqual(json.loads(_run_cli("data_visual_svg.py", "expand", self.project))["expanded"], 2)
        verification = verify_charts(self.project, 0.1)
        self.assertEqual((verification["checked"], verification["failed"]), (2, 0), verification)
        with self._export("--native-charts-and-tables") as deck:
            for page, destinations in ((1, [_URL, "slide2.xml", "https://example.com/math"]), (2, ["slide1.xml"])):
                xml = ET.fromstring(deck.read(f"ppt/slides/slide{page}.xml"))
                rels = ET.fromstring(deck.read(f"ppt/slides/_rels/slide{page}.xml.rels"))
                by_id = {rel.get("Id"): rel.get("Target") for rel in rels}
                frames = xml.findall(".//{*}graphicFrame")
                self.assertIsNotNone(frames[0].find(".//{*}chart"))
                if page == 1:
                    self.assertIsNotNone(xml.find(".//{*}bgPr/{*}gradFill/{*}lin"))
                    self.assertIsNotNone(frames[1].find(".//{*}tbl"))
                    math_shape, = [sp for sp in xml.findall(".//{*}sp") if sp.find(f".//{_MATH}f") is not None]
                    frames.append(math_shape)
                else:
                    self.assertIsNotNone(xml.find(".//{*}bgPr/{*}pattFill[@prst='smGrid']"))
                    alpha = xml.find(".//{*}ln/{*}pattFill/{*}fgClr/*/{*}alpha")
                    self.assertEqual(alpha.get("val"), "40000")
                    self.assertEqual(xml.find(".//{*}spPr/{*}gradFill//{*}alpha").get("val"), "60000")
                for obj, target in zip(frames, destinations, strict=True):
                    click = obj.find("./*/{*}cNvPr/{*}hlinkClick")
                    self.assertEqual(by_id[click.attrib[_RID]], target)
            radial = ET.fromstring(deck.read("ppt/slides/slide3.xml"))
            self.assertIsNotNone(radial.find(".//{*}bgPr/{*}gradFill/{*}path"))

    def test_hand_drawn_plot_and_replacing_background(self) -> None:
        s = self.slide
        for fill in ("none", "url(#absent)", s.glow(), ("#123456", 1.1)):
            with self.assertRaises(ValueError):
                s.background(fill)
        s.background(("#112233", 0.7)).background("#FAFAFA")
        g = s.group("daily-views")
        g.line(80, 360, 480, 360)
        self.assertIs(g.plot_area(80, 120, 400, 240), g)
        g.rect(100, 160, 40, 200, fill="#29415A")
        with self.assertRaisesRegex(ValueError, "plot area"):
            g.plot_area(90, 120, 400, 240)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            s.group("daily-views-chartArea")
        base = self._check().find("./{*}rect")
        self.assertEqual(base.get("fill"), "#FAFAFA")
        self.assertNotIn("fill-opacity", base.attrib)
        report = verify_charts(self.project, 0)
        self.assertEqual((report["checked"], report["failed"]), (0, 0))
        self.assertEqual(report["svg_plot_areas"], [
            dict(page="01.svg", key="daily-views", x=80, y=120, width=400, height=240),
        ])
        xml, *_ = convert_svg_to_slide_shapes(self.output / "01.svg", resource_root=self.project)
        self.assertIsNotNone(ET.fromstring(xml).find(".//{*}bgPr/{*}solidFill"))

    def test_windows_links_math_and_bound_connector_in_package(self) -> None:
        s = self.slide
        Image.new("RGB", (1600, 900), "#205570").save(self.images / "lake.png")
        (self.images / "logo.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 150">'
            '<rect width="300" height="150" fill="#333333"/></svg>', encoding="utf-8",
        )
        s.bg_photo(0, 0, 320, 180, "lake.png", crop=(0.1, 0.2, 0.5, 0.5), opacity=0.4)
        with s.group("views") as g:
            g.photo(120, 230, 320, 180, "lake.png", crop=(0.2, 0.1, 0.4, 0.4), opacity=0.52,
                    clip="snip1Rect", filter=s.drop_shadow(), rotate=12, border="#FF2222")
            g.photo(490, 200, 300, 200, "logo.svg", fit="contain", anchor="bottom-left")
        grad = s.radial_gradient([(0, "#112233"), (1, "#ABBCCD")], fx=0.3, fy=0.6)
        s.preset("rect", 50, 480, 100, 80, id="source", fill=grad, filter=s.glow())
        s.preset("rect", 450, 480, 100, 80, id="dest", fill="#AABBCC")
        s.group("wires").connector(
            "bentConnector3", 150, 520, 300, 0, start_target=("source", 3), end_target="dest:1",
            marker_start="dot", marker_end="arrow", dash="dash", filter=s.drop_shadow(), adjust={"adj1": "40%"},
        )
        s.group("next", href="#slide-2").text(850, 60, 250, "See next")
        label = "测试折行超链接检验第三行链接"
        s.group("links").text(850, 140, 140, spans=[
            ("报告", {}), (label, {"href": _URL, "size": 24}), ("公式", {}),
            ("aᵢ/bᵢ", {"formula": r"\frac{a_i}{b_i}", "href": "mailto:hi@example.com"}),
        ])
        s.formula("math", r"\frac{1}{2}", 780, 520, 350, 100, align="right")
        path = s.save(self.output / "01.svg")
        second = Slide(project_path=self.project)
        second.bg_photo(40, 40, 400, 200, "logo.svg")
        second.group("external", href=_URL).rect(50, 300, 160, 80, fill="#123456")
        second.group("back").text(50, 400, 160, spans=[("Back", {"href": "#slide-1"})])
        second.save(self.output / "02.svg")
        root = ET.parse(path).getroot()
        self.assertIsNotNone(root.find("./{*}a[@href='#slide-2']/{*}g[@id='next']"))
        self.assertEqual(len(trigger_shape_hyperlink_errors(root, {"links", "next"})), 2)
        targets, _ = scan_svg_targets(path)
        self.assertEqual({t.group_id for t in targets if t.has_hyperlink}, {"links", "next"})
        links = root.findall(".//{*}text/{*}tspan/{*}a")
        self.assertGreater(len(links), 2)
        self.assertEqual("".join(a[0].text for a in links if a.get("href") == _URL), label)
        for anchor in links:
            self.assertFalse(any({"x", "y", "dx", "dy"} & node.attrib.keys() for node in anchor.iter()))
        photo, border, logo = root.find("./{*}g[@id='views']")
        self.assertEqual(photo[0].get("data-pptx-crop"), "1")
        self.assertEqual(photo[0].get("transform"), border.get("transform"))
        self.assertEqual(logo.get("preserveAspectRatio"), "xMinYMax meet")
        with self._export() as deck:
            slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
            background, window, vector = slide.findall(".//{*}pic")
            self.assertIsNone(background.find(".//{*}svgBlip"))
            self.assertIsNone(window.find(".//{*}svgBlip"))
            self.assertIsNotNone(vector.find(".//{*}svgBlip"))
            self.assertGreater(len(slide.findall(".//{*}sp")), 1)
            for pic, sides, alpha in ((background, (10000, 20000, 40000, 30000), 40000),
                                      (window, (20000, 10000, 40000, 50000), 52000)):
                self.assertEqual(pic.find(".//{*}srcRect").attrib, dict(zip("ltrb", map(str, sides))))
                self.assertEqual(pic.find(".//{*}alphaModFix").get("amt"), str(alpha))
            self.assertEqual(vector.find(".//{*}off").get("y"), str(250 * 9525))
            self.assertIsNotNone(window.find(".//{*}custGeom"))
            self.assertIsNotNone(window.find(".//{*}outerShdw"))
            self.assertEqual(window.find(".//{*}xfrm").get("rot"), "720000")
            self.assertIsNotNone(slide.find(".//{*}sp/{*}spPr/{*}effectLst/{*}glow"))
            self.assertEqual(slide.find(".//{*}fillToRect").attrib,
                             {"l": "30000", "t": "60000", "r": "70000", "b": "40000"})
            wire, = slide.findall(".//{*}cxnSp")
            self.assertIsNotNone(wire.find(".//{*}outerShdw"))
            self.assertEqual(wire.find(".//{*}headEnd").get("type"), "oval")
            self.assertEqual(wire.find(".//{*}tailEnd").get("type"), "triangle")
            self.assertEqual(wire.find(".//{*}prstDash").get("val"), "dash")
            self.assertEqual(wire.find(".//{*}gd[@name='adj1']").get("fmla"), "val 40000")
            rects = [n.find(".//{*}cNvPr").get("id") for n in slide.findall(".//{*}sp")
                     if n.find("./{*}spPr/{*}prstGeom[@prst='rect']") is not None and n.find("{*}txBody") is None]
            for endpoint, idx, target in zip(("stCxn", "endCxn"), ("3", "1"), rects, strict=True):
                self.assertEqual(wire.find(f".//{{*}}{endpoint}").attrib, {"id": target, "idx": idx})
            self.assertEqual(len(slide.findall(f".//{_MATH}oMath/{_MATH}f")), 2)
            self.assertEqual(slide.find(f".//{_MATH}jc").get(_MATH + "val"), "right")
            for page, jump in ((1, 2), (2, 1)):
                xml = ET.fromstring(deck.read(f"ppt/slides/slide{page}.xml"))
                rels = ET.fromstring(deck.read(f"ppt/slides/_rels/slide{page}.xml.rels"))
                by_id = {rel.get("Id"): rel for rel in rels}
                destinations = set()
                for click in xml.findall(".//{*}hlinkClick"):
                    rel = by_id[click.attrib[_RID]]
                    destinations.add(rel.get("Target"))
                    if click.get("action"):
                        self.assertEqual(click.get("action"), "ppaction://hlinksldjump")
                        self.assertTrue(rel.get("Type").endswith("/slide"))
                    else:
                        self.assertTrue(rel.get("Type").endswith("/hyperlink"))
                        self.assertEqual(rel.get("TargetMode"), "External")
                expected = {_URL, f"slide{jump}.xml"}
                if page == 1:
                    expected.add("mailto:hi@example.com")
                self.assertEqual(destinations, expected)

    def test_photo_validation_anchors_and_same_source_windows(self) -> None:
        Image.new("RGB", (1200, 600)).save(self.images / "lake.png")
        g = self.slide.group("photos")
        for crop in ("1234", [], [0, 0, 1, 1], (0, 0, 1), (0, 0, 0, 1), (0, 0, 1, -1),
                     (0.5, 0, 0.6, 1), (0, 0.6, 1, 0.5), (-1, 0, 1, 1), (0, math.nan, 1, 1),
                     (0, 0, True, 1), (0, 0, 0.000001, 1)):
            with self.subTest(crop=crop), self.assertRaisesRegex(ValueError, "crop"):
                g.photo(10, 10, 100, 100, "lake.png", crop=crop)
        for value in (-0.1, 1.01, math.inf, math.nan, False, "0.5"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                g.photo(10, 10, 100, 100, "lake.png", opacity=value)
        for options in ({"focal": (0.5, 0.5)}, {"fit": "contain"}, {"anchor": "left"}):
            with self.assertRaises(ValueError):
                g.photo(10, 10, 100, 100, "lake.png", crop=(0, 0, 0.5, 1), **options)
        with self.assertRaises(ValueError):
            g.photo(10, 10, 100, 100, "lake.png", fit="contain", anchor="unknown")
        anchors = ("top-left", "top", "top-right", "left", "center", "right", "bottom-left", "bottom", "bottom-right")
        for i, anchor in enumerate(anchors):
            g.photo(20 + i * 130, 30, 110, 110, "lake.png", fit="contain", anchor=anchor)
        g.photo(20, 160, 200, 100, "lake.png", crop=(0, 0, 1, 1), opacity=1)
        g.photo(240, 160, 100, 100, "lake.png", crop=(0.5, 0, 0.5, 1), filter=self.slide.glow())
        g.photo(360, 160, 100, 100, "lake.png", crop=(0, 0, 0.5, 1), rx=12)
        group = self._check().find("./{*}g")
        self.assertEqual([n.get("preserveAspectRatio") for n in group[:9]],
                         [f"x{x}Y{y} meet" for y in ("Min", "Mid", "Max") for x in ("Min", "Mid", "Max")])
        self.assertTrue(group[9].tag.endswith("}image"))
        self.assertEqual(group[10][0].get("viewBox"), "0.5 0 0.5 1")
        self.assertEqual(group[11].get("viewBox"), "0 0 0.5 1")

    def test_vector_dimensions_need_no_rasterizer(self) -> None:
        # Minimal EMF and placeable WMF with a 2:1 bounding box and end record.
        emf = bytearray(108)
        struct.pack_into("<14I", emf, 0, 1, 88, 0, 0, 400, 200, 0, 0, 4000, 2000, 0x464D4520, 65536, 108, 2)
        struct.pack_into("<5I", emf, 88, 14, 20, 0, 0, 20)
        header = struct.pack("<IH4hHI", 0x9AC6CDD7, 0, 0, 0, 400, 200, 72, 0)
        checksum = 0
        for word in struct.unpack("<10H", header):
            checksum ^= word
        wmf = header + struct.pack("<4HIHIHIH", checksum, 1, 9, 0x300, 12, 0, 3, 0, 3, 0)
        g = self.slide.group("vectors")
        for x, ext, data in ((40, "emf", emf), (300, "wmf", wmf)):
            name = "art." + ext
            (self.images / name).write_bytes(data)
            g.photo(x, 80, 200, 200, name, focal=(1, 0))
        self._check()
        xml, *_ = convert_svg_to_slide_shapes(self.output / "01.svg", resource_root=self.project)
        crops = ET.fromstring(xml).findall(".//{*}pic/{*}blipFill/{*}srcRect")
        self.assertEqual([n.get("l") for n in crops], ["50000", "50000"])

    def test_invalid_links_and_span_combinations(self) -> None:
        g = self.slide.group("plain")
        for href in ("", " ", "#slide-0", "#slide-01", "#slide-x", "#anchor", "page.html", "C:/path",
                     "https://", "https://a/ a", "http://a:bad", "javascript:go()", "mailto:", "data:text/plain,x",
                     "file:///x", "vbscript:x", "ppaction://show", "https://example.org/%zz"):
            with self.subTest(href=href):
                with self.assertRaises(ValueError):
                    self.slide.group("link", href=href)
                with self.assertRaises(ValueError):
                    g.text(50, 50, 300, spans=[("A", {"href": href})])
        link = self.slide.group("link", href="http://example.com")
        with self.assertRaisesRegex(ValueError, "href"):
            link.text(50, 50, 300, spans=[("A", {"href": "#slide-3"})])
        for fields in ({"formula": ""}, {"formula": " "}, {"formula": "x", "sup": True},
                       {"dx": 1, "formula": "a"}, {"dx": 1, "href": _URL}, {"dx": [1]}, {"dx": -math.inf},
                       {"size": 0}, {"size": math.inf}, {"formula": 1}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                g.text(50, 50, 300, spans=[("A", fields)])
        for preview in ("", " x", "x ", "x\ny"):
            with self.assertRaises(ValueError):
                g.text(50, 50, 300, spans=[("Ratio", {}), (preview, {"formula": "x"})])
        with self.assertRaises(ValueError):
            self.slide.formula("f", "x", 0, 0, 100, 80, align="bad")
        with self.assertRaisesRegex(ValueError, "Widen"):
            g.text(40, 50, 5, spans=[("a + b", {"formula": "a+b"})])

    def test_atomic_formula_runs_size_dx_and_block_alignment(self) -> None:
        g = self.slide.group("notes")
        formula = {"formula": r"\frac{a_i}{b_i}"}
        bottom = g.text(50, 70, 120, spans=[("结果如下", {}), ("a / b", formula), ("a / b", formula)])
        self.assertGreater(bottom, 70 + 24 + 30)
        g.text(50, bottom + 10, 120, spans=[("• ", {}), ("增长放缓继续观察", {"size": 24, "dx": 8})])
        self.slide.formula("left", "x", 300, 100, 300, 150, align="left")
        self.slide.formula("right", "x", 300, 300, 300, 150, align="right")
        root = self._check()
        markers = root.findall(".//{*}tspan[@data-pptx-inline-formula]")
        self.assertEqual([n.text for n in markers], ["a / b", "a / b"])
        self.assertTrue(all(len(n) == 0 and len(n.attrib) == 1 for n in markers))
        self.assertEqual(len(root.findall(".//{*}tspan[@dx='8']")), 1)
        self.assertGreater(len(root.findall(".//{*}tspan[@font-size='24']")), 1)
        for key, x, anchor in (("left", "300", "start"), ("right", "600", "end")):
            block = root.find(f"./{{*}}g[@id='{key}']")
            self.assertEqual(json.loads(block[0].text)["align"], key)
            self.assertEqual((block[1].get("x"), block[1].get("text-anchor")), (x, anchor))
        xml, *_ = convert_svg_to_slide_shapes(self.output / "01.svg", resource_root=self.project)
        self.assertNotIn("<a:buChar", xml)
        self.assertEqual(len(ET.fromstring(xml).findall(f".//{_MATH}oMath/{_MATH}f")), 2)

    def test_complete_preset_registry_and_connector_errors(self) -> None:
        s = self.slide
        g = s.group("catalog")
        for i, name in enumerate(get_preset_registry().names):
            with self.subTest(name=name):
                owner = g if i % 2 else s
                frame = (28 + 72 * (i % 17), 24 + 62 * (i // 17), 50, 40)
                if name in CONNECTOR_PRESET_TYPES:
                    with self.assertRaisesRegex(ValueError, r"connector\(\)"):
                        owner.preset(name, *frame, id=name)
                    owner.connector(name, *frame, stroke="#337777", id=name, rotate=5)
                else:
                    owner.preset(name, *frame, fill="#669999", stroke="#337777", id=name)
        self._check()
        xml, *_ = convert_svg_to_slide_shapes(self.output / "01.svg", resource_root=self.project)
        root = ET.fromstring(xml)
        self.assertEqual(len(root.findall(".//{*}sp/{*}spPr/{*}prstGeom")), 176)
        self.assertEqual(len(root.findall(".//{*}cxnSp/{*}spPr/{*}prstGeom")), 11)
        for target in ("bad", ("bad", -1), ("bad", True), (1, 2), (1,), "bad:1.5"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                g.connector("line", 20, 20, 20, 20, start_target=target)
        with self.assertRaisesRegex(ValueError, "connector preset"):
            g.connector("rect", 20, 20, 20, 20)

    def test_data_word_cloud_preserves_weights_and_scoped_plot(self) -> None:
        words = [{"text": word, "weight": i} for i, word in enumerate("one two three four five six".split(), 1)]
        spec = {
            "theme": dict(title_size=24, body_size=18, accent="#097E74", text="#103145",
                          secondary_text="#475568", border="#B7C7D2"),
            "frame": [30, 80, 580, 360], "words": words,
        }
        self.slide.word_cloud("terms", spec)
        self.slide.diagram("cloud", dict(spec, kind="wordcloud", frame=[640, 80, 580, 360]))
        root = self._check()
        self.assertNotIn("kind", spec)
        xml = self.slide.render()
        self.assertEqual(xml.count("chart-plot-area:"), 2)
        for key, x in (("terms", 30), ("cloud", 640)):
            group = root.find(f"./{{*}}g[@id='{key}']")
            self.assertNotIn("data-pptx-replace-with", group.attrib)
            self.assertEqual(json.loads(group.find("{*}metadata").text)["words"], words)
            self.assertIn(f"<!-- chart-plot-area: object={key} x={x} y=80 width=580 height=360 -->", xml)
            area, = group.findall(f"./{{*}}g[@id='{key}-chartArea']")
            sizes = {t.text: float(t.get("font-size")) for t in area.iterfind(".//{*}text")}
            self.assertEqual([sizes[w["text"]] for w in words], [18, 28.8, 39.6, 50.4, 61.2, 72])
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                self.slide.group(key + "-chartArea")

    def test_native_projection_hash_workbooks_and_merged_table(self) -> None:
        colors = ["#24638C", "#C17A3D"]
        chart = {"type": "treemap", "levels": [["A", "B"]], "values": [3, 1],
                 "show_legend": False, "style": {"colors": colors}}
        with self.slide.native_object("market", payload=chart, plot_area=(50, 120, 560, 320)) as g:
            g.rect(50, 120, 420, 320, fill=colors[0])
            g.rect(470, 120, 140, 320, fill=colors[1])
            g.text(70, 150, 200, "A", color="#FFFFFF")
            g.text(70, 190, 200, "3", color="#FFFFFF")
            g.text(500, 150, 90, "B", color="#FFFFFF")
            g.text(500, 190, 90, "1", color="#FFFFFF")
        table = {
            "schema": "ppt-master.semantic-table.v2", "header_rows": 0, "style": {"body_text": "#1A1917"},
            "rows": [[{"text": "Total", "col_span": 2}, {"merge_continuation": True}], ["A", "B"]],
        }
        with self.slide.native_object("totals", table, bounds=(680, 120, 480, 200)) as g:
            g.rect(680, 120, 480, 100, fill="#FFFFFF")
            g.rect(680, 220, 240, 100, fill="#FFFFFF")
            g.rect(920, 220, 240, 100, fill="#FFFFFF")
            g.text(700, 150, 400, "Total")
            g.text(700, 250, 150, "A")
            g.text(940, 250, 150, "B")
        root = self._check()
        self.assertNotIn("name", chart)
        self.assertNotIn("width", table)
        self.assertEqual(self.slide.render(), (self.output / "01.svg").read_text(encoding="utf-8"))
        self.assertEqual(self.slide.render().count("chart-plot-area:"), 1)
        for kind, key in (("table", "totals"), ("chart", "market")):
            group, = root.findall(f"./{{*}}g[@data-pptx-replace-with='{kind}']")
            metadata, = group.findall("./{*}metadata[@type='application/json']")
            self.assertEqual(json.loads(metadata.text)["name"], key)
            self.assertRegex(group.get("data-pptx-fallback-sha256"), r"^[0-9a-f]{64}$")
            require_fresh_native_fallback(group, document_root=root)
            group.find(".//{*}rect").set("width", "99")
            with self.assertRaisesRegex(RuntimeError, "edited"):
                require_fresh_native_fallback(group, document_root=root)
        xml, *_ = convert_svg_to_slide_shapes(self.output / "01.svg", resource_root=self.project)
        self.assertIn("Total", xml)
        self.assertNotIn("<a:tbl>", xml)

        self.slide = Slide(project_path=self.project)
        pie = {"type": "pie", "categories": ["A", "B"], "series": [{"name": "Sales", "values": [1, 1]}],
               "show_legend": False, "style": {"colors": colors}}
        with self.slide.native_object("share", pie, plot_area=(80, 100, 200, 200)) as g:
            g.path("M180 100 A100 100 0 0 1 180 300 L180 200 Z", fill=colors[0])
            g.path("M180 300 A100 100 0 0 1 180 100 L180 200 Z", fill=colors[1])
        self._check("02.svg")
        report = verify_charts(self.output / "02.svg", 0.1)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["results"][0]["max_drift_px"], 0)
        with self._export("--native-charts-and-tables") as deck:
            slide = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
            cells = slide.findall(".//{*}tbl/{*}tr/{*}tc")
            self.assertEqual([c.attrib for c in cells], [{"gridSpan": "2"}, {"hMerge": "1"}, {}, {}])
            for index, kind, values in ((1, "chartEx", ["3", "1"]), (2, "chart", ["1", "1"])):
                page = ET.fromstring(deck.read(f"ppt/slides/slide{index}.xml"))
                rid = page.find(".//{*}chart").attrib[_RID]
                rels = ET.fromstring(deck.read(f"ppt/slides/_rels/slide{index}.xml.rels"))
                target = rels.find(f"{{*}}Relationship[@Id='{rid}']").get("Target")
                self.assertRegex(target, rf"^\.\./charts/{kind}\d+\.xml$")
                name = target.split("/")[-1]
                part = ET.fromstring(deck.read("ppt/charts/" + name))
                if kind == "chartEx":
                    self.assertIsNotNone(part.find(".//{*}series[@layoutId='treemap']"))
                else:
                    self.assertIsNotNone(part.find(".//{*}pieChart"))
                rid = part.find(".//{*}externalData").attrib[_RID]
                rels = ET.fromstring(deck.read(f"ppt/charts/_rels/{name}.rels"))
                target = rels.find(f"{{*}}Relationship[@Id='{rid}']").get("Target")
                self.assertRegex(target, r"^\.\./embeddings/.+\.xlsx$")
                with ZipFile(io.BytesIO(deck.read("ppt/" + target[3:]))) as book:
                    sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
                    self.assertEqual([sheet.findtext(f".//{{*}}c[@r='B{i}']/{{*}}v") for i in (2, 3)], values)

    def test_reject_invalid_native_payloads_and_preview_links(self) -> None:
        for data in ({}, {"schema": "v1"}, {"type": "unknown"}, {"type": "pie", "x": 0},
                     {"type": "pie", "name": "wrong"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.slide.native_object("item", data, plot_area=(0, 0, 100, 100))
        table = {"schema": "ppt-master.semantic-table.v2", "rows": [["Value"]]}
        g = self.slide.native_object("table", table)
        for fields in ({"formula": "v"}, {"href": _URL}):
            with self.assertRaises(ValueError):
                g.text(30, 30, 200, spans=[("Value", fields)])
        with self.assertRaisesRegex(ValueError, "Empty group"):
            self.slide.render()

    def test_connect_auto_binds_shapes_and_groups_into_native_cxnsp(self) -> None:
        with self.slide.group("step-1") as g1:
            g1.rect(80, 140, 220, 110, rx=10, fill="#F1F5F9", stroke="#1E293B")
            g1.text(100, 175, 180, "Step 1")
        with self.slide.group("step-2") as g2:
            g2.rect(420, 140, 220, 110, rx=10, fill="#F1F5F9", stroke="#1E293B")
            g2.text(440, 175, 180, "Step 2")
        with self.slide.group("step-3") as g3:
            g3.rect(420, 360, 220, 110, rx=10, fill="#F1F5F9", stroke="#1E293B", id="box-3")
            g3.text(440, 395, 180, "Step 3")
        with self.slide.group("wires") as gw:
            gw.connect("step-1", "step-2", style="straight", stroke="#0F766E")
            gw.connect("step-2", "box-3", style="elbow", stroke="#0F766E")
        self._check("01.svg")
        with self._export() as deck:
            slide_xml = ET.fromstring(deck.read("ppt/slides/slide1.xml"))
            cxns = slide_xml.findall(".//{*}cxnSp")
            self.assertEqual(len(cxns), 2)
            for cxn in cxns:
                st = cxn.find(".//{*}stCxn")
                end = cxn.find(".//{*}endCxn")
                self.assertIsNotNone(st)
                self.assertIsNotNone(end)
                self.assertTrue(st.get("id") and end.get("id"))
                self.assertNotEqual(st.get("id"), end.get("id"))
            prsts = [c.find(".//{*}prstGeom").get("prst") for c in cxns]
            self.assertEqual(prsts, ["straightConnector1", "bentConnector3"])
