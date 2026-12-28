#!/usr/bin/env python3
"""PPT Master - Photo Layout Tests

Exercise geometry, source registration and native picture export.

Usage:
    python3 -m unittest tests.test_photo_layout

Examples:
    python3 -m unittest tests.test_photo_layout.PhotoLayoutTests

Dependencies:
    Pillow, skia-pathops and local PPT Master modules.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from photo_layout import photo_windows  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_slide import Slide  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402


CENTERS = ((.1, .35), (.6, .18), (.8, .65), (.35, .80))


class PhotoLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        images = self.project / "images"
        images.mkdir()
        for name, size in (("wide.png", (800, 300)), ("tall.png", (480, 1000))):
            Image.new("RGB", size).save(images / name)

    def _export(self, slide, name):
        page = self.project / "svg_output" / f"01_{name}.svg"
        slide.save(page, force=True)
        result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(page))
        self.assertEqual(result["errors"] + result["warnings"], [])
        xml, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project, native_objects=True)
        return ET.fromstring(xml).findall(".//{*}pic")

    def test_helper_points_to_both_apis_without_publishing(self) -> None:
        helper = [sys.executable, str(_SCRIPTS_DIR / "photo_layout.py")]
        help_run = subprocess.run(helper + ["--help"], capture_output=True, text=True)
        self.assertEqual(help_run.returncode, 0)
        describe = subprocess.run([sys.executable, str(_SCRIPTS_DIR / "svg_slide.py"), "describe", "photo"],
                                  capture_output=True, text=True)
        self.assertEqual(describe.returncode, 0, describe.stderr)
        self.assertEqual(help_run.stdout, describe.stdout)
        self.assertIn("s.photo_groups(", describe.stdout)
        self.assertIn(".photo_view(", describe.stdout)
        self.assertIn("view.detail(", describe.stdout)
        self.assertIn(".variant(", describe.stdout)
        self.assertIn("animations.json", describe.stdout)
        for phrase in ("g.photos(", "photo_layout_demo.py", "count=4", "border_width", "focals"):
            self.assertIn(phrase, help_run.stdout)
        run = subprocess.run(helper + ["--unknown"], capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("Group.photos", run.stderr)

    def test_shadows_and_separate_contour_outlines_keep_native_crops(self) -> None:
        for layout, panorama in (("fan", False), ("wave", True), ("strip", False)):
            with self.subTest(layout=layout):
                slide = Slide(project_path=self.project)
                files = "wide.png" if panorama else ["wide.png", "tall.png"] * 2
                opts = {"count": 4} if panorama else {"focals": [(0.3, 0.6), None] * 2}
                frames = slide.group("art").photos(
                    60, 90, 1160, 450, files, layout=layout, gap=14, border="#FFFFFF", border_width=3,
                    filter=slide.drop_shadow(), alts=list("ABCD"), **opts,
                )
                pics = self._export(slide, layout)
                self.assertEqual(len(pics), 4)
                for i, (pic, frame) in enumerate(zip(pics, frames)):
                    props = pic.find(".//{*}cNvPr")
                    self.assertEqual(props.get("name"), f"art-photo-{i + 1}")
                    self.assertEqual(props.get("descr"), "ABCD"[i])
                    self.assertEqual(len(pic.findall(".//{*}outerShdw")), 1)
                    self._check_scale(pic, frame, (800, 300) if panorama or i % 2 == 0 else (480, 1000))
                page = self.project / "svg_output" / f"01_{layout}.svg"
                xml, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project, native_objects=True)
                lines = ET.fromstring(xml).findall(".//{*}sp/{*}spPr/{*}ln[@w='28575']")
                self.assertEqual(len(lines), 4)
                for line in lines:
                    self.assertEqual(line.find(".//{*}srgbClr").get("val"), "FFFFFF")

    def test_photo_groups_keep_captions_and_outlines_in_each_playback_target(self) -> None:
        for files in (["wide.png", "tall.png"], "wide.png"):
            with self.subTest(files=files):
                slide = Slide(project_path=self.project)
                names = ["shore", "boat"]
                windows = slide.photo_groups(
                    60, 80, 1160, 410, files, ids=names, layout="slant",
                    source_inset=.05, border="#FFFFFF", border_width=3, filter=slide.drop_shadow(),
                )
                for (group, frame), label in zip(windows, names):
                    group.text_box((frame.x, 510, frame.w, 100), label, size=28)
                self.assertEqual(len(self._export(slide, "motion")), 2)
                page = self.project / "svg_output" / "01_motion.svg"
                root = ET.parse(page).getroot()
                self.assertEqual([g.get("id") for g in root.findall("./{*}g")], names)
                xml, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project, native_objects=True)
                native = ET.fromstring(xml)
                for name in names:
                    target = native.find(f".//{{*}}grpSp/{{*}}nvGrpSpPr/{{*}}cNvPr[@name='{name}']/../..")
                    self.assertIsNotNone(target)
                    self.assertEqual(len(target.findall(".//{*}pic")), 1)
                    self.assertEqual(target.find(".//{*}t").text, name)
                    self.assertEqual(len(target.findall(".//{*}outerShdw")), 1)

    def test_photo_groups_do_not_publish_partial_targets_on_invalid_ids(self) -> None:
        slide = Slide(project_path=self.project)
        for ids in (["a"], ["a", "a"], ["a", "bad name"], "ab"):
            with self.assertRaises(ValueError):
                slide.photo_groups(20, 90, 900, 340, ["wide.png"] * 2, ids=ids, layout="wave")
        slide.photo_groups(20, 90, 900, 340, ["wide.png"] * 2, ids=["a", "b"], layout="wave")
        with self.assertRaises(ValueError):
            slide.photo_groups(20, 90, 900, 340, "wide.png", ids=["c", "b"], layout="fan")
        self.assertEqual(len(self._export(slide, "retry")), 2)

    def test_window_links_validate_before_creating_any_playback_groups(self) -> None:
        slide = Slide(project_path=self.project)
        for hrefs in (["#slide-2"], ["#slide-2", "#slide-0"], "#slide-3"):
            with self.subTest(hrefs=hrefs), self.assertRaises(ValueError):
                slide.photo_groups(30, 70, 1100, 450, "wide.png", hrefs=hrefs, layout="fan", ids=["a", "b"])
        self.assertFalse(slide._groups)

    def test_tour_links_each_picture_to_its_intact_source_and_back(self) -> None:
        from photo_layout_demo import _compose, build_parser

        sources = ["wide.png", "tall.png", "wide.png"]
        args = build_parser().parse_args([
            "--layout", "gallery", "--reorder", "--tour", "--gap", "20",
            "--label", "Bay", "--label", "Hill", "--label", "Sky", *sources,
        ])
        _compose(args, sources, self.project)
        pages = sorted((self.project / "svg_output").glob("*.svg"))
        self.assertEqual(len(pages), 4)
        for number, path in enumerate(pages, 1):
            xml, _, rels, *_ = convert_svg_to_slide_shapes(path, resource_root=self.project, slide_count=4)
            targets = {r["id"]: r["target"] for r in rels}
            root = ET.fromstring(xml)
            link_id = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            destinations = [targets[click.get(link_id)]
                            for click in root.findall(".//{*}pic/{*}nvPicPr/{*}cNvPr/{*}hlinkClick")]
            if number == 1:
                self.assertEqual(destinations, ["slide2.xml", "slide3.xml", "slide4.xml"])
            else:
                self.assertEqual(destinations, ["slide1.xml"])
                self.assertIsNone(root.find(".//{*}pic//{*}srcRect"))
                self.assertIn(args.label[number - 2], [t.text for t in root.findall(".//{*}t")])
                if number == 3:
                    self.assertTrue({"slide2.xml", "slide4.xml"}.issubset(targets.values()))

    def test_paper_mounts_contain_whole_prints_captions_and_continuous_edges(self) -> None:
        from photo_layout import stamp_outline

        frame = (50, 60, 1180, 560)
        for layout in ("album", "gallery", "steps", "focus", "strip"):
            args = {"aspects": [1.5, .6, 1, 2], "reorder": True} if layout in ("album", "gallery") else {}
            cells = photo_windows(frame, 4, layout=layout, mount="stamp", caption_h=38, gap=18, **args)
            for i, cell in enumerate(cells):
                x, y, w, h = cell.paper
                self.assertTrue(49.99 <= x < x + w <= 1230.01 and 59.99 <= y < y + h <= 620.01)
                self.assertGreater(cell.x - x, 5)
                self.assertGreater(y + h - cell.y - cell.h - 38, 5)
                if args:
                    self.assertAlmostEqual(cell.w / cell.h, args["aspects"][i])
                for other in cells[:i]:
                    a, b, c, d = other.paper
                    self.assertGreaterEqual(max(a-x-w, x-a-c, b-y-h, y-b-d), 17.99)
        for invalid in (("fan", "stamp"), ("strip", "unknown")):
            with self.assertRaises(ValueError):
                photo_windows(frame, 2, layout=invalid[0], mount=invalid[1])
        with self.assertRaises(ValueError):
            stamp_outline((0, 0, 0, 100))

    def test_perforated_paper_uses_one_native_path_per_photo_and_shadow(self) -> None:
        for mount in ("stamp", "print"):
            with self.subTest(mount=mount):
                s = Slide(project_path=self.project, bg="#10393D")
                s.photo_groups(60, 80, 1160, 460, ["wide.png", "tall.png"], ids=["a", "b"],
                               layout="gallery", mount=mount, gap=22, labels=["Bay", "Hill"],
                               filter=s.drop_shadow())
                pics = self._export(s, mount)
                self.assertEqual(len(pics), 2)
                self.assertTrue(all(not p.findall(".//{*}srcRect") for p in pics))
                path = self.project / f"svg_output/01_{mount}.svg"
                xml, *_ = convert_svg_to_slide_shapes(path, resource_root=self.project, native_objects=True)
                root = ET.fromstring(xml)
                self.assertEqual(len(root.findall(".//{*}outerShdw")), 2)
                self.assertEqual(len(root.findall(".//{*}custGeom")), 2 if mount == "stamp" else 0)
                for group in root.findall(".//{*}grpSp"):
                    paper, picture, label = [c for c in group if c.tag.endswith(("}sp", "}pic"))]
                    self.assertIsNotNone(paper.find(".//{*}outerShdw"))
                    self.assertTrue(picture.tag.endswith("}pic"))
                    self.assertIsNotNone(label.find(".//{*}t"))

    def test_single_stamp_is_a_native_cropped_picture(self) -> None:
        s = Slide(project_path=self.project)
        frame = s.group("postage").photo(60, 180, 460, 340, "wide.png", clip="stamp", focal=(.3, .5))
        pic, = self._export(s, "perforations")
        self.assertIsNotNone(pic.find(".//{*}custGeom"))
        self._check_scale(pic, frame, (800, 300))

    def test_optional_backing_receives_one_shadow_below_each_fan_picture(self) -> None:
        slide = Slide(project_path=self.project)
        slide.photo_groups(60, 80, 1160, 410, ["wide.png", "tall.png"], layout="fan",
                           ids=["lake", "trees"], backing="#FFFFFF", filter=slide.drop_shadow(),
                           border="#FFFFFF", border_width=3, focals=[(.3, .5), None])
        pics = self._export(slide, "mounted")
        self.assertEqual(len(pics), 2)
        self.assertTrue(all(pic.find(".//{*}outerShdw") is None for pic in pics))
        page = self.project / "svg_output" / "01_mounted.svg"
        xml, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project, native_objects=True)
        native = ET.fromstring(xml)
        self.assertEqual(len(native.findall(".//{*}outerShdw")), 2)
        for group in native.findall(".//{*}grpSp"):
            marks = [n for n in group if n.tag.endswith(("}sp", "}pic"))]
            plate, pic, outline = marks
            self.assertIsNotNone(plate.find(".//{*}outerShdw"))
            self.assertTrue(pic.tag.endswith("}pic"))
            self.assertIsNotNone(outline.find(".//{*}ln"))
            self.assertTrue(all(m.find(".//{*}custGeom") is not None for m in marks))

    def test_caption_fade_shares_the_crop_contour_and_keeps_native_stops(self) -> None:
        slide = Slide(project_path=self.project)
        fade = slide.scrim_fill(color="#131637", extent=.46)
        slide.photo_groups(60, 80, 1160, 410, ["wide.png", "tall.png"], layout="fan",
                           ids=["lake", "trees"], backing="#FFFFFF", filter=slide.drop_shadow(),
                           overlay=fade, border="#FFFFFF", border_width=3, focals=[(.3, .5), None])
        self.assertEqual(len(self._export(slide, "fades")), 2)
        page = self.project / "svg_output/01_fades.svg"
        root = ET.parse(page)
        for name in ("lake", "trees"):
            mount, _, surface = root.find(f"./{{*}}g[@id='{name}']")
            self.assertEqual(mount.get("d"), surface.get("d"))
            self.assertEqual(surface.get("fill"), fade)
            self.assertEqual(surface.get("stroke"), "#FFFFFF")
            self.assertIsNone(surface.get("filter"))
        xml, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project, native_objects=True)
        native = ET.fromstring(xml)
        self.assertEqual(len(native.findall(".//{*}outerShdw")), 2)
        fills = native.findall(".//{*}sp/{*}spPr/{*}gradFill")
        self.assertEqual(len(fills), 2)
        for fill in fills:
            stops = fill.findall(".//{*}gs")
            self.assertEqual([s.get("pos") for s in stops[-2:]], ["46000", "100000"])
            self.assertEqual(stops[-2].find(".//{*}alpha").get("val"), "0")
            self.assertEqual(stops[0].find(".//{*}alpha").get("val"), "80000")

    def test_single_fade_tracks_a_rotated_crop_and_anchored_whole_photo(self) -> None:
        slide = Slide(project_path=self.project)
        slide.group("arch").photo(60, 130, 420, 320, "wide.png", clip="arch", rotate=8,
                                  overlay=slide.scrim_fill(side="left"), backing="#FFFFFF",
                                  filter=slide.drop_shadow(), focal=(.25, .5))
        slide.group("intact").photo(640, 120, 480, 360, "wide.png", fit="contain",
                                    anchor="bottom", overlay=("#142536", .25), backing="#FFFFFF")
        self.assertEqual(len(self._export(slide, "layers")), 2)
        root = ET.parse(self.project / "svg_output/01_layers.svg")
        mount, photo, surface = root.find("./{*}g[@id='arch']")
        self.assertIsNotNone(photo.get("transform"))
        self.assertEqual(mount.get("transform"), photo.get("transform"))
        self.assertEqual(surface.get("transform"), photo.get("transform"))
        mount, _, surface = root.find("./{*}g[@id='intact']")
        for node in (mount, surface):
            self.assertEqual([node.get(k) for k in ("x", "y", "width", "height")],
                             ["640", "300", "480", "180"])
        self.assertEqual(surface.get("fill-opacity"), "0.25")

    def test_fade_validation_leaves_no_partially_painted_group(self) -> None:
        slide = Slide(project_path=self.project)
        for extent in (0, -1, 1.2, float("nan"), True):
            with self.assertRaises(ValueError):
                slide.scrim_fill(extent=extent)
        g = slide.group("print")
        with self.assertRaises(ValueError):
            g.photo(0, 0, 100, 100, "wide.png", overlay="url(#other)")
        with self.assertRaises(ValueError):
            slide.photo_groups(0, 0, 400, 120, "wide.png", ids=["a", "b"],
                               layout="wave", overlay="url(#other)")
        self.assertEqual(len(g._content), 0)
        slide.group("a")

    def test_caption_fit_follows_curves_and_diagonals_without_crossing_gaps(self) -> None:
        for layout in ("wave", "bow", "fan", "slant", "fold", "seam", "strip", "steps", "focus", "mosaic"):
            with self.subTest(layout=layout):
                slide = Slide(project_path=self.project)
                args = {"centers": CENTERS} if layout == "mosaic" else {}
                names = ["A", "B"] if layout == "seam" else ["A", "B", "C", "D"]
                slide.photo_groups(48, 80, 1184, 500, "wide.png", layout=layout, gap=18, ids=names,
                                   labels=names, label_size=24, **args)
                self.assertEqual(len(self._export(slide, layout)), len(names))
                path = self.project / "svg_output" / f"01_{layout}.svg"
                xml, *_ = convert_svg_to_slide_shapes(path, resource_root=self.project, native_objects=True)
                native = ET.fromstring(xml)
                self.assertEqual(len(native.findall(".//{*}sp/{*}spPr/{*}gradFill")), len(names))
                for name in names:
                    group = native.find(f".//{{*}}grpSp/{{*}}nvGrpSpPr/{{*}}cNvPr[@name='{name}']/../..")
                    self.assertIsNotNone(group)
                    self.assertEqual(group.find(".//{*}t").text, name)

    def test_poster_fills_the_frame_and_uses_cover_without_stretching_any_tile(self) -> None:
        aspects = (16/9, .75, 4/3, .8)
        for w, h in ((1196, 490), (630, 650), (470, 1080)):
            for rearrange in (True, False):
                with self.subTest(frame=(w, h), reorder=rearrange):
                    tiles = photo_windows((20, 40, w, h), 4, layout="poster", gap=13,
                                          aspects=aspects, reorder=rearrange)
                    area = sum((c.w + 13) * (c.h + 13) for c in tiles)
                    self.assertAlmostEqual(area, (w+13)*(h+13), places=3)
                    kept = []
                    for i, cell in enumerate(tiles):
                        self.assertTrue(19.999 <= cell.x < cell.x + cell.w <= w + 20.001)
                        self.assertTrue(39.999 <= cell.y < cell.y + cell.h <= h + 40.001)
                        for earlier in tiles[:i]:
                            self.assertGreaterEqual(max(cell.x - earlier.x - earlier.w,
                                                        earlier.x - cell.x - cell.w,
                                                        cell.y - earlier.y - earlier.h,
                                                        earlier.y - cell.y - cell.h), 12.999)
                        ratio = (cell.w / cell.h) / aspects[i]
                        kept.append(min(ratio, 1 / ratio))
                    self.assertAlmostEqual(min(kept), max(kept))

    def test_poster_and_panorama_take_one_shared_native_contour(self) -> None:
        for layout, clip in (("poster", "arch"), ("fold", "ellipse"), ("strip", "roundRect")):
            with self.subTest(layout=layout):
                s = Slide(project_path=self.project)
                source = ["wide.png", "tall.png"] * 2 if layout == "poster" else "wide.png"
                views = s.photo_groups(60, 72, 1160, 468, source, layout=layout, gap=16,
                                       clip=clip, ids=list("ABCD"), reorder=layout == "poster",
                                       labels=list("ABCD"), border="#FFFFFF", border_width=2)
                pictures = self._export(s, layout + "_shared")
                self.assertEqual(len(pictures), 4)
                for i, (pic, (_, frame)) in enumerate(zip(pictures, views)):
                    self.assertIsNotNone(pic.find(".//{*}custGeom"))
                    size = (480, 1000) if layout == "poster" and i % 2 else (800, 300)
                    cuts = self._check_scale(pic, frame, size)
                    if layout != "poster":
                        # One original is cover-fitted to the parent, including the hidden grooves.
                        self.assertAlmostEqual(cuts["t"], (frame.y - 72) / 468, delta=.0001)
                        self.assertAlmostEqual(cuts["l"], (frame.x - 60 + 44) / 1248, delta=.0001)

    def test_outer_perforations_survive_fractional_edges_and_center_seams(self) -> None:
        import pathops
        from photo_layout import clip_windows, stamp_outline
        from svg_to_pptx.shape_boolean import _shape_commands
        from svg_to_pptx.drawingml.paths import path_commands_to_pathops

        for frame, aspects in (
            ((40, 40, 928.5975314, 413.4766996), [.943168, .923289, 1.59077, 1.066164, 1.098439]),
            ((40, 40, 1145.217383, 352.369705), None),
        ):
            with self.subTest(frame=frame):
                tiles = photo_windows(frame, 5 if aspects else 2, layout="poster" if aspects else "seam",
                                      gap=0, aspects=aspects)
                sheet = ET.Element("path", d=stamp_outline(frame))
                segments = clip_windows(tiles, sheet)
                area = path_commands_to_pathops(_shape_commands(sheet), pathops).area
                pieces = sum(path_commands_to_pathops(_shape_commands(ET.Element("path", d=c.clip)), pathops).area
                             for c in segments)
                self.assertAlmostEqual(area, pieces, delta=.0001 * area)

    def test_invalid_common_cut_preserves_the_group_roster(self) -> None:
        slide = Slide(project_path=self.project)
        names = ["left", "right"]
        files = ["wide.png", "tall.png"]
        for layout, clip in (("strip", "M 0 0 H 600 V 100 H 60 V 300 H 600 V 400 H 0 Z"),
                             ("strip", "M 0 0 H 10 V 10 H 0 Z"), ("gallery", "arch")):
            with self.assertRaises(ValueError):
                slide.photo_groups(0, 0, 600, 400, files, layout=layout, clip=clip, ids=names)
        with self.assertRaises(ValueError):
            slide.photo_groups(0, 0, 600, 400, "wide.png", layout="poster", ids=names)
        self.assertFalse(slide._groups)

    def test_caption_uses_the_real_interior_above_a_concave_bottom_edge(self) -> None:
        from photo_layout import PhotoWindow

        cell = PhotoWindow((0, 0, 200, 160), "M 0 0 H 200 V 160 L 100 108 L 0 160 Z")
        # The four corners of a low label can lie inside when its center is outside.
        x, y, w, h = cell.caption_box(170, 28, padding=6)
        self.assertGreaterEqual(w, 170)
        self.assertGreaterEqual(x, 6)
        self.assertLessEqual(y + h + 6, 108)
        with self.assertRaisesRegex(ValueError, "Shorten"):
            cell.caption_box(194, 28, padding=6)

    def test_intact_labels_are_outside_and_bad_array_labels_publish_nothing(self) -> None:
        files = ["wide.png", "tall.png"]
        slide = Slide(project_path=self.project)
        args = (60, 60, 1160, 560, files)
        for labels in (["ok", ""], ["A"], "AB", ["ok", "too long " * 14], ["A", "B\nC"]):
            with self.subTest(labels=labels), self.assertRaises(ValueError):
                slide.photo_groups(*args, layout="fan", labels=labels, ids=["left", "right"])
        self.assertFalse(slide._groups)
        slide.group("whole").photos(*args, layout="gallery", labels=["Wide", "Tall"], reorder=True)
        self.assertEqual(len(self._export(slide, "prints")), 2)
        page = self.project / "svg_output/01_prints.svg"
        root = ET.parse(page)
        group = root.find("./{*}g[@id='whole']")
        for image, label in zip(group.findall("{*}image"), group.findall("{*}text")):
            self.assertGreater(float(label.get("y")), float(image.get("y")) + float(image.get("height")))
        self.assertIsNone(group.find("{*}rect"))

    def test_detail_keeps_source_registration_and_replays_only_visible_marks(self) -> None:
        slide = Slide(project_path=self.project)
        marks = []

        def spot(g, area):
            marks.append(area)
            g.circle(area.cx, area.cy, area.h / 3, fill="#CA3726")

        Image.new("RGB", (2400, 900)).save(self.project / "images" / "plate.png")
        patch = (.2, .3, .1, .2)
        full = slide.group("overview").photo_view(
            (40, 40, 640, 600), "plate.png", marks=[(patch, spot), ((.75, .6, .1, .2), spot)],
        )
        self.assertEqual(tuple(full.frame), (40, 220, 640, 240))
        self.assertEqual(full.point(.25, .4), (200, 316))
        zoom = full.detail(slide.group("magnified"), (800, 120, 320, 320), patch,
                           guide="#25354F", circle=True, alt="Detail")
        self.assertEqual(len(marks), 3)
        self.assertEqual(marks[-1], zoom.box(patch))
        self.assertAlmostEqual(marks[-1].cx, 960)
        self.assertAlmostEqual(marks[-1].cy, 280)
        self.assertAlmostEqual(marks[-1].w / marks[0].w, marks[-1].h / marks[0].h)
        pics = self._export(slide, "detail")
        self.assertEqual(len(pics), 2)
        page = self.project / "svg_output/01_detail.svg"
        _, media, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project, native_objects=True)
        self.assertEqual(set(media.values()), {(self.project / "images/plate.png").read_bytes()})
        self.assertIsNone(pics[0].find(".//{*}srcRect"))
        cuts = self._check_scale(pics[1], zoom.frame, (2400, 900))
        self.assertAlmostEqual(cuts["l"], zoom.crop[0], places=4)
        self.assertAlmostEqual(cuts["t"], zoom.crop[1], places=4)
        self.assertEqual(pics[1].find(".//{*}prstGeom").get("prst"), "ellipse")
        root = ET.parse(page)
        self.assertEqual(len(root.findall(".//{*}circle[@fill='#CA3726']")), 3)
        self.assertEqual(len(root.findall(".//{*}line")), 1)

    def test_detail_can_move_to_another_slide_without_a_cross_page_guide(self) -> None:
        first = Slide(project_path=self.project)
        close = Slide(project_path=self.project)

        def seam(g, b):
            paint = dict(fill="none", stroke="#FFEECC", stroke_width=3, dash=(9, 8), cap="round")
            g.circle(b.cx, b.cy, b.h / 4, **paint)
            g.rect(*b, **paint)

        patch = (.4, .35, .1, .2)
        Image.new("RGB", (2400, 900)).save(self.project / "images" / "textile.png")
        full = first.group("item").photo_view((60, 80, 900, 500), "textile.png", marks=[(patch, seam)])
        target = close.group("inset")
        with self.assertRaisesRegex(ValueError, "same slide"):
            full.detail(target, (400, 120, 400, 360), patch, guide="#EEEEDD")
        full.detail(target, (400, 120, 400, 360), patch)
        self.assertEqual(len(self._export(close, "later")), 1)
        page = self.project / "svg_output/01_later.svg"
        xml, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project, native_objects=True)
        lines = ET.fromstring(xml).findall(".//{*}sp/{*}spPr/{*}ln[@cap='rnd']")
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(line.find("{*}custDash") is not None for line in lines))

    def test_variants_change_only_native_marks_and_reuse_the_decoded_source_size(self) -> None:
        slide = Slide(project_path=self.project)
        primary = slide.group("a")
        frame = (40, 50, 520, 250)
        region = (325, 55, 100, 160)

        def paint(color):
            def draw(g, area):
                g.rect(*area, fill=color)
            return draw

        with patch.object(slide, "_image", wraps=slide._image) as read:
            base = primary.photo_view(frame, "wide.png", pixels=True, marks=[(region, paint("#134540"))])
            changed = base.variant(slide.group("b"), (640, 50, 520, 250), marks=[(region, paint("#FBBC48"))])
            copy = base.variant(slide.group("c"), (40, 350, 400, 300))
            clean = base.variant(slide.group("d"), (640, 350, 520, 250), marks=[])
        self.assertEqual(read.call_count, 1)
        self.assertEqual(changed.box(region).x - base.box(region).x, 600)
        self.assertEqual(changed.box(region).size, base.box(region).size)
        self.assertEqual(copy.box(region).size, (50, 80))
        self.assertEqual(copy.marks, base.marks)
        self.assertEqual(clean.marks, ())
        pics = self._export(slide, "variants")
        self.assertEqual(len(pics), 4)
        self.assertTrue(all(pic.find(".//{*}srcRect") is None for pic in pics))
        page = self.project / "svg_output/01_variants.svg"
        xml, media, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project, native_objects=True)
        self.assertEqual(set(media.values()), {(self.project / "images/wide.png").read_bytes()})
        ink = [n.get("val") for n in ET.fromstring(xml).findall(".//{*}sp/{*}spPr/{*}solidFill/{*}srgbClr")]
        self.assertEqual((ink.count("134540"), ink.count("FBBC48")), (2, 1))

    def test_fixed_view_uses_original_coordinates_even_with_a_cropped_stage(self) -> None:
        s = Slide(project_path=self.project)
        seen = []

        def panel(g, b):
            seen.append(b)
            g.rect(*b, fill="#196D8F")

        region = (240, 90, 96, 108)
        street = s.group("a").photo_view((40, 80, 480, 260), "wide.png", pixels=True,
                                         crop=(160, 60, 480, 180), marks=[(region, panel)])
        change = street.variant(s.group("b"), (660, 80, 480, 260))
        self.assertEqual(tuple(street.frame), (40, 120, 480, 180))
        self.assertEqual(tuple(round(z) for z in seen[0]), (120, 150, 96, 108))
        self.assertAlmostEqual(seen[1].x - seen[0].x, 620)
        self.assertEqual(street.crop, change.crop)
        target = s.group("c")
        with self.assertRaises(ValueError):
            target.photo_view((40, 380, 480, 260), "wide.png", crop=(.2, .2, 0, .5))
        crop = target.photo_view((40, 380, 480, 260), "wide.png", crop=(.2, .2, .6, .6))
        self.assertEqual(crop.crop, street.crop)
        pics = self._export(s, "options")
        self.assertEqual(len(pics), 3)
        for pic in pics:
            self.assertEqual(pic.find(".//{*}srcRect").attrib, dict.fromkeys("ltrb", "20000"))

    def test_variant_of_detail_keeps_crop_and_reports_a_replacement_outside_it(self) -> None:
        s = Slide(project_path=self.project)
        Image.new("RGB", (2400, 900)).save(self.project / "images" / "display.png")

        def mark(g, b):
            g.rect(*b, fill="#036DA2")

        box = (.24, .4, .09, .18)
        full = s.group("source").photo_view((40, 40, 620, 300), "display.png", marks=[(box, mark)])
        close = full.detail(s.group("detail"), (80, 360, 300, 300), box, circle=True)
        target = s.group("proposal")
        with self.assertRaisesRegex(ValueError, "shared crop"):
            close.variant(target, (760, 200, 300, 300), marks=[((.8, .3, .1, .05), mark)])
        with self.assertRaisesRegex(ValueError, "cuts through"):
            close.variant(target, (760, 200, 300, 300), marks=[((.24, .24, .20, .35), mark)])
        proposal = close.variant(target, (700, 160, 480, 300), marks=[], alt="Original detail")
        self.assertEqual(proposal.crop, close.crop)
        self.assertEqual(proposal.frame.size, close.frame.size)
        self.assertEqual(proposal.frame.cx, 940)
        pics = self._export(s, "detail_copy")
        self.assertEqual(len(pics), 3)
        self.assertEqual(pics[1].find(".//{*}srcRect").attrib, pics[2].find(".//{*}srcRect").attrib)
        self.assertTrue(all(p.find(".//{*}prstGeom").get("prst") == "ellipse" for p in pics[1:]))

    def test_detail_source_pixels_and_fractions_export_matching_geometry(self) -> None:
        pictures = []
        for pixels, patch in [(True, (160, 90, 80, 60)), (False, (.2, .3, .1, .2))]:
            s = Slide(project_path=self.project)
            view = s.group("overview").photo_view((40, 40, 640, 600), "wide.png", pixels=pixels)
            self.assertEqual(tuple(view.box(patch)), (168, 292, 64, 48))
            zoom = view.detail(s.group("inset"), (830, 200, 210, 150), patch, padding=.6)
            pics = self._export(s, "units")
            pictures.append((zoom.crop, pics[1].find(".//{*}srcRect").attrib))
        self.assertEqual(pictures[0], pictures[1])

    def test_edge_roundoff_in_source_pixels_does_not_hide_real_overflow(self) -> None:
        s = Slide(project_path=self.project)
        view = s.group("overview").photo_view((40, 40, 640, 600), "wide.png", pixels=True)
        x, width = 680.2667189418411, 119.733281058159
        self.assertGreater(x + width, 800)
        region = (x, 30, width, 90)
        self.assertAlmostEqual(view.box(region).right, view.frame.right)
        view.detail(s.group("close"), (800, 150, 150, 125), region)
        self.assertEqual(len(self._export(s, "flush")), 2)
        with self.assertRaises(ValueError):
            view.box((x, 30, width + .01, 90))

    def test_detail_at_source_edges_preserves_region_and_aspect(self) -> None:
        for file, pixels in (("wide.png", (800, 300)), ("tall.png", (480, 1000))):
            for roi in ((0, 0, .3, .32), (.7, .7, .3, .3), (.04, .1, .92, .55)):
                with self.subTest(file=file, roi=roi):
                    slide = Slide(project_path=self.project)
                    view = slide.group("overview").photo_view((48, 100, 480, 500), file)
                    detail = view.detail(slide.group("detail"), (640, 190, 580, 240), roi)
                    b = detail.box(roi)
                    self.assertGreaterEqual(b.x + 1e-6, detail.frame.x)
                    self.assertGreaterEqual(b.y + 1e-6, detail.frame.y)
                    self.assertLessEqual(b.right, detail.frame.right + 1e-6)
                    self.assertLessEqual(b.bottom, detail.frame.bottom + 1e-6)
                    self._check_scale(self._export(slide, "edges")[-1], detail.frame, pixels)

    def test_bad_detail_fails_before_painting_a_partial_mark(self) -> None:
        slide = Slide(project_path=self.project)
        full = slide.group("source").photo_view(
            (70, 100, 490, 350), "wide.png",
            marks=[((.4, .25, .2, .5), lambda g, box: g.rect(*box, fill="#FFCE78"))],
        )
        target = slide.group("detail")
        for rect, opts in (
            ((.35, .2, .1, .3), {"padding": 0}),
            ((0, 0, .1, .1), {"circle": True}),
            ((.8, .4, .3, .2), {}),
            ((.4, .25, .2, .5), {"padding": -1}),
        ):
            with self.subTest(rect=rect), self.assertRaises(ValueError):
                full.detail(target, (720, 120, 320, 320), rect, **opts)
        full.detail(target, (720, 120, 320, 320), (.4, .25, .2, .5))
        self.assertEqual(len(self._export(slide, "retry")), 2)

    def test_native_study_settings_survive_crops_and_remain_attached_to_each_photo(self) -> None:
        s = Slide(project_path=self.project)
        shadow = dict(blur_pt=15, distance_pt=6, ink="accent1", alpha=.20, lumMod=.5, rotate=False, align="r")
        g = s.group("panels")
        g.photo(40, 40, 570, 480, "wide.png", crop=(.2, .1, .4, .9), clip="ellipse",
                effects={"shadow": dict(shadow, angle=180), "reflection": dict(
                    blur_pt=7, start_alpha=.34, end_alpha=.003, end=.12, scale_y=-1, angle=90, align="bl"),
                    "camera": dict(preset="perspectiveLeft", fov=70, lat=10, lon=-20, rev=5,
                                   light="flat", light_dir="t", material="metal", depth_pt=6),
                    "bevel": dict(width_pt=2, height_pt=1, preset="coolSlant")})
        g.photo(660, 40, 570, 480, "wide.png", effects={"shadow": shadow})
        a, b = self._export(s, "treatments")
        self.assertEqual(a.find(".//{*}outerShdw").attrib, dict(
            blurRad="190500", dist="76200", dir="10800000", rotWithShape="0", algn="r"))
        self.assertIsNone(b.find(".//{*}outerShdw").get("dir"))
        self.assertEqual(b.find(".//{*}outerShdw/{*}schemeClr").get("val"), "accent1")
        self.assertEqual(b.find(".//{*}outerShdw//{*}alpha").get("val"), "20000")
        self.assertEqual(a.find(".//{*}reflection").get("endA"), "300")
        self.assertEqual(a.find(".//{*}camera").get("fov"), "4200000")
        self.assertEqual(a.find(".//{*}camera/{*}rot").get("lon"), "20400000")
        self.assertEqual(a.find(".//{*}lightRig").get("rig"), "flat")
        self.assertEqual(a.find(".//{*}sp3d").get("extrusionH"), "76200")
        self.assertEqual(a.find(".//{*}bevelT").get("prst"), "coolSlant")
        self.assertIsNone(b.find(".//{*}bevelT"))

    def test_invalid_study_fields_do_not_emit_a_photo(self) -> None:
        s = Slide(project_path=self.project)
        group = s.group("retry")
        for opts in ({"shadow": {"angle": -20}}, {"shadow": {"align": "left"}},
                     {"shadow": {"ink": "invalid"}}, {"inner_shadow": {"scale_x": 1}},
                     {"bevel": {"width_pt": -1}}, {"shadow": {"rotate": "yes"}}, {"shadow": {}},
                     {"camera": {"preset": "perspectiveLeft", "fov": -3}},
                     {"camera": {"lon": -10}, "yaw": 5}, {"reflection": {"end_alpha": 1.2}}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                group.photo(90, 110, 320, 150, "wide.png", effects=opts)
        group.photo(90, 110, 320, 150, "wide.png", effects={"inner_shadow": {"ink": "#001122", "blur_pt": 3}})
        self.assertEqual(len(self._export(s, "validated")), 1)

    def test_independent_photos_export_all_layouts(self) -> None:
        for layout in ("fan", "bow", "wave", "seam", "fold", "slant", "strip", "steps", "focus", "mosaic"):
            with self.subTest(layout=layout):
                n = 2 if layout == "seam" else 4
                opts = {"centers": CENTERS} if layout == "mosaic" else {}
                slide = Slide(project_path=self.project)
                frames = slide.group("images").photos(
                    60, 100, 1160, 520, ["wide.png", "tall.png"] * (n // 2),
                    layout=layout, gap=12, focals=[(.3, .6), None] * (n // 2), **opts,
                )
                pictures = self._export(slide, layout)
                self.assertEqual(len(pictures), n)
                for i, (frame, pic) in enumerate(zip(frames, pictures)):
                    if layout not in ("strip", "steps", "focus"):
                        self.assertIsNotNone(pic.find(".//{*}custGeom"))
                    self._check_scale(pic, frame, (800, 300) if i % 2 == 0 else (480, 1000))

    def _check_scale(self, pic, frame, pixels):
        crop = pic.find(".//{*}srcRect")
        cuts = {k: int(crop.get(k, "0")) / 100000 if crop is not None else 0 for k in "ltrb"}
        w = pixels[0] * (1 - cuts["l"] - cuts["r"])
        h = pixels[1] * (1 - cuts["t"] - cuts["b"])
        extent = pic.find(".//{*}xfrm/{*}ext")
        ratio = int(extent.get("cx")) / int(extent.get("cy"))
        self.assertAlmostEqual(ratio, w / h, delta=0.001)
        self.assertAlmostEqual(ratio, frame.w / frame.h, delta=0.001)
        return cuts

    def test_protected_cover_keeps_a_landmark_clear_of_copy_in_both_directions(self) -> None:
        slide = Slide(project_path=self.project)
        eye = slide.group("eye").photo(40, 80, 400, 300, "wide.png", clip="ellipse",
                                       keep=(.73, .4, .10, .2), avoid=(40, 80, 270, 300))
        top = slide.group("top").photo(620, 60, 240, 250, "tall.png", clip="arch",
                                       keep=(.3, .65, .3, .1))
        wide, tall = self._export(slide, "kept")
        self.assertAlmostEqual(self._check_scale(wide, eye, (800, 300))["l"], .3925)
        self.assertAlmostEqual(self._check_scale(tall, top, (480, 1000))["t"], .45)

    def test_protected_cover_preserves_source_margins_and_handles_caption_conflicts(self) -> None:
        slide = Slide(project_path=self.project)
        files = ["wide.png", "tall.png"]
        args = (20, 60, 820, 300, files)
        with self.assertRaisesRegex(ValueError, "keep region"):
            slide.photo_groups(*args, layout="strip", gap=20, ids=["one", "two"], labels=["A", "B"],
                               keeps=[(.75, .83, .10, .12), None])
        self.assertFalse(slide._groups)
        views = slide.photo_groups(*args, layout="strip", gap=20, ids=["one", "two"], labels=["A", "B"],
                                   keeps=[(.75, .32, .10, .12), None], focals=[None, (.5, .1)], source_inset=.05)
        wide, tall = self._export(slide, "mixed")
        cuts = self._check_scale(wide, views[0][1], (800, 300))
        self.assertEqual(cuts, {"l": .5, "r": .05, "t": .05, "b": .05})
        self._check_scale(tall, views[1][1], (480, 1000))

    def test_protected_crop_rejects_impossible_silhouettes_and_conflicting_controls(self) -> None:
        g = Slide(project_path=self.project).group("art")
        for options in (
            {"keep": (.9, .01, .1, .1), "clip": "ellipse"},
            {"keep": (.3, .2, .6, .5)},
            {"keep": (.1, .1, .1, .1), "avoid": (0, 0, 600, 600)},
            {"keep": (.3, .2, .1, .1), "fit": "contain"},
            {"keep": (.3, .2, .1, .1), "crop": (0, 0, .4, 1)},
            {"keep": (.3, .2, .1, .1), "focal": (0, 0)},
            {"keep": (.8, 0, .25, .1)}, {"keep": (0, 0, .1, 0)}, {"keep": (.1, False, .2, .1)},
            {"avoid": (0, 0, 100, 100)},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                g.photo(40, 80, 400, 300, "wide.png", **options)
        with self.assertRaisesRegex(ValueError, "independently"):
            g.photos(0, 0, 800, 300, "wide.png", count=2, layout="fold", keeps=[None, None])
        self.assertEqual(len(g._content), 0)

    def test_printed_margins_trim_before_cover_with_one_or_many_sources(self) -> None:
        for panorama in (True, False):
            with self.subTest(panorama=panorama):
                slide = Slide(project_path=self.project)
                files = "wide.png" if panorama else ["wide.png", "tall.png"]
                opts = {"count": 2, "focal": (0, 1)} if panorama else {"focals": [(0, 1), (1, 1)]}
                frames = slide.group("scene").photos(
                    40, 80, 1140, 420, files, layout="fan", source_inset=.05, gap=16,
                    border="#FFFFFF", filter=slide.drop_shadow(), **opts,
                )
                pics = self._export(slide, "margins")
                self.assertEqual(len(pics), 2)
                for i, (frame, pic) in enumerate(zip(frames, pics)):
                    size = (800, 300) if panorama or i == 0 else (480, 1000)
                    cut = self._check_scale(pic, frame, size)
                    self.assertGreaterEqual(min(cut.values()), .05)
                    if panorama:
                        self.assertAlmostEqual(cut["l"], .05 + .9 * (frame.x - 40) / 1140, places=4)
                    else:
                        self.assertAlmostEqual(cut["l" if i == 0 else "b"], .05, places=4)

    def test_panorama_uses_one_scale_and_preserves_gutters(self) -> None:
        for layout in ("fan", "wave", "strip", "mosaic"):
            with self.subTest(layout=layout):
                slide = Slide(project_path=self.project)
                frames = slide.group("scene").photos(
                    20, 70, 1200, 540, "wide.png", layout=layout, count=4, gap=16, focal=(.75, .5),
                    centers=CENTERS if layout == "mosaic" else None,
                )
                pics = self._export(slide, layout)
                self.assertEqual(len(pics), 4)
                for frame, pic in zip(frames, pics):
                    cuts = self._check_scale(pic, frame, (800, 300))
                    self.assertAlmostEqual(cuts["l"] * 1440, frame.x - 20 + 180, delta=.03)
                    self.assertAlmostEqual(cuts["t"] * 540, frame.y - 70, delta=.03)

    def test_fan_inner_width_is_independent_of_rise(self) -> None:
        from svg_to_pptx.drawingml.paths import parse_svg_path

        for rise in (.16, .38, .55):
            for ratio in (.48, .725, .88):
                first, *_, last = photo_windows(
                    (4, 102, 1272, 482), 4, layout="fan", gap=13, bend=rise, inner_ratio=ratio,
                )
                left = parse_svg_path(first.clip)
                right = parse_svg_path(last.clip)
                self.assertAlmostEqual(left[0].args[1], 102 + 482 * rise, places=4)
                self.assertAlmostEqual(left[-2].args[-1], 584, places=4)
                self.assertAlmostEqual(right[2].args[0] - left[-2].args[-2], 1272 * ratio, places=4)
        for invalid in (0, 1, float('nan'), True, -.2):
            with self.assertRaises(ValueError):
                photo_windows((10, 10, 720, 350), 4, layout="fan", inner_ratio=invalid)
        with self.assertRaises(ValueError):
            photo_windows((10, 10, 720, 350), 4, layout="wave", inner_ratio=.7)

    def test_fan_symmetry_and_varying_counts(self) -> None:
        for n in range(2, 10):
            cells = photo_windows((0, 0, 1280, 720), n, layout="fan", gap=11)
            for cell in cells:
                self.assertEqual((cell.x, cell.y, cell.w, cell.h), cell.frame)
            for first, last in zip(cells, reversed(cells)):
                x, y, w, h = first.frame
                self.assertAlmostEqual(x + w + last.frame[0], 1280, delta=.01)
                self.assertAlmostEqual(y, last.frame[1], delta=.01)
                self.assertAlmostEqual(h, last.frame[3], delta=.01)
                self.assertTrue(0 <= y < y + h <= 720)

    def test_demo_inspect_creates_native_details_with_independent_labels_and_mounts(self) -> None:
        from photo_layout_demo import _compose, build_parser

        source = self.project / "images/instrument.png"
        Image.new("RGB", (2400, 900)).save(source)
        args = build_parser().parse_args([
            "--layout", "inspect", "--title", "Controls", "--caption", "Find the dials",
            "--detail", ".22", ".42", ".10", ".16", "--label", "Left dial",
            "--detail", ".68", ".42", ".09", ".16", "--label", "Right dial",
            "--guide", "#C39C45", "--circle", "--shadow", "--backing", "#FFFFFF", str(source),
        ])
        _compose(args, [source.name], self.project)
        page = self.project / "svg_output/01_study.svg"
        xml, media, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project, native_objects=True)
        native = ET.fromstring(xml)
        self.assertEqual(set(media.values()), {source.read_bytes()})
        self.assertEqual(len(native.findall(".//{*}pic")), 3)
        self.assertEqual(len(native.findall(".//{*}srcRect")), 2)
        self.assertEqual(len(native.findall(".//{*}pic//{*}outerShdw")), 0)
        self.assertEqual(len(native.findall(".//{*}sp//{*}outerShdw")), 2)
        self.assertEqual(len(ET.parse(page).findall(".//{*}line")), 2)
        for i, label in enumerate(("Left dial", "Right dial"), 1):
            group = ET.parse(page).find(f".//{{*}}g[@id='detail-{i}']")
            self.assertEqual(group.find("{*}text").text, label)

    def test_study_demo_uses_explicit_slots_and_applies_only_selected_picture_effects(self) -> None:
        from photo_layout_demo import _compose, _study_plan, build_parser

        catalog = self.project / "studies.json"
        row = dict(page=21, job="compare", images=2, charts=0, items=2, objects={},
                   regions=[("text", 40, 80, 500, 120), ("picture", 90, 300, 360, 560),
                            ("picture", 520, 300, 360, 560)], clips={"picture-2": "ellipse"},
                   picture_ids={"picture-1": 35, "picture-2": 37}, design={"treatments": {
                       "shadow": {"picture": [{"objects": [35], "settings": {
                           "blur_pt": 15, "distance_pt": 6, "angle": 180, "alpha": .2}}]},
                       "camera": {"picture": [{"objects": [37], "settings": {"preset": "perspectiveFront"}}]},
                   }})
        catalog.write_text(json.dumps([row]), encoding="utf-8")
        base = ["--layout", "study", "--catalog", str(catalog), "--page", "21", "wide.png", "tall.png"]
        args = build_parser().parse_args(base + ["--slot", "2", "--slot", "1", "--technique", "shadow",
                                                "--text", "1", "36", "New exhibit"])
        plan = _study_plan(args)
        _compose(args, ["wide.png", "tall.png"], self.project, plan)
        path = self.project / "svg_output/01_study.svg"
        svg = ET.parse(path)
        first = svg.find(".//{*}g[@id='picture-1']/{*}image")
        self.assertTrue(first.get("href").endswith("tall.png"))
        xml, *_ = convert_svg_to_slide_shapes(path, resource_root=self.project, native_objects=True)
        page = ET.fromstring(xml)
        a, b = page.findall(".//{*}pic")
        self.assertEqual(a.find(".//{*}outerShdw").get("dir"), "10800000")
        self.assertIsNone(b.find(".//{*}outerShdw"))
        self.assertIsNone(b.find(".//{*}camera"))
        self.assertEqual(b.find(".//{*}prstGeom").get("prst"), "ellipse")
        self.assertEqual(page.find(".//{*}t").text, "New exhibit")
        for extra in (["--slot", "2", "--slot", "2"], ["--slot", "7", "--slot", "1"],
                      ["--technique", "reflection"], ["--text", "8", "22", "Missing"]):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                _study_plan(build_parser().parse_args(base + extra))

    def test_study_can_bind_by_reading_order_or_rearrange_across_shapes(self) -> None:
        from photo_layout_demo import _study_plan, build_parser

        path = self.project / "studies.json"
        row = dict(page=9, job="compare", images=3, charts=0, items=2, objects={},
                   regions=[("picture", 0, 0, 1000, 1000), ("picture", 470, 200, 440, 300),
                            ("picture", 80, 150, 180, 600), ("picture", 20, 10, 10, 10)])
        path.write_text(json.dumps([row]), encoding="utf-8")
        base = ["--layout", "study", "--catalog", str(path), "--page", "9", "--auto-slots",
                str(self.project / "images/wide.png"), str(self.project / "images/tall.png")]
        for flags, expected in (([], [1, 0]), (["--reorder"], [0, 1])):
            layers, _ = _study_plan(build_parser().parse_args(base + flags))
            self.assertEqual([layer[0] for layer in layers], ["picture-2", "picture-3"])
            self.assertEqual([layer[1] for layer in layers], expected)
        with self.assertRaisesRegex(ValueError, "slot"):
            _study_plan(build_parser().parse_args(base + ["--slot", "2"]))
        with self.assertRaisesRegex(ValueError, "slot"):
            _study_plan(build_parser().parse_args(base[:-1]))

    def test_demo_validates_input_before_creating_project(self) -> None:
        demo = [sys.executable, str(_SCRIPTS_DIR / "photo_layout_demo.py")]
        output = self.project / "demo"
        source = str(self.project / "images/wide.png")
        for flags, code, message in (
            (["--help"], 0, "usage:"),
            (["--layout", "study", source], 1, "--catalog"),
            (["--layout", "album", "--page", "2", source], 1, "study"),
            (["--layout", "album", source], 1, "at least two"),
            (["--layout", "fan", "--reorder", source, source], 1, "--reorder"),
            (["--layout", "inspect", source], 1, "--detail"),
            (["--layout", "fan", "--circle", source], 1, "--layout inspect"),
            (["--layout", "inspect", source, "--detail", ".7", "0", ".4", ".1"], 1, "unit square"),
            (["--layout", "inspect", source, "--detail", "0", "0", ".1", ".1",
              "--label", "One", "--label", "Two"], 1, "--label"),
            (["--layout", "fan", source], 1, "count"),
            (["--layout", "fan", source, "--count", "3", "--label", "One"], 1, "--label"),
            (["--layout", "wave", source, source, "--count", "3"], 1, "Omit --count"),
            (["--layout", "wave", source, source, "--focal", "0", "0"], 1, "--focal"),
            (["--layout", "seam", source, source, "--keep", ".2", ".4", ".2", ".4"], 1, "--keep"),
            (["--layout", "wave", source, "--count", "2", "--keep", ".1", ".2", ".3", ".4"], 1, "--keep"),
            (["--layout", "fan", source, source, "--border-width", "2"], 1, "--border"),
            (["--layout", "fan", source, source, "--border", "invalid"], 1, "#RRGGBB"),
            (["--layout", "fan", source, source, "--source-inset", "0.5"], 1, "--source-inset"),
        ):
            with self.subTest(flags=flags):
                run = subprocess.run(demo + ["--dir", str(output)] + flags, text=True, capture_output=True)
                self.assertEqual(run.returncode, code, run.stderr)
                self.assertIn(message, run.stdout if code == 0 else run.stderr)
                self.assertFalse(output.exists())

    def test_bad_inputs_are_not_published(self) -> None:
        slide = Slide(project_path=self.project)
        group = slide.group("retry")
        for options in (
            dict(layout="fan", gap=300), dict(layout="seam"), dict(layout="mosaic"),
            dict(layout="mosaic", centers=[(.5, .5)] * 4), dict(layout="bow", bend=1),
            dict(layout="wave", gap=-1), dict(layout="strip", gap=140),
            dict(layout="fold", gap=90), dict(layout="fan", focals=[(.5, .5)]),
            dict(layout="strip", count=3), dict(layout="other"), dict(layout="fan", gap=float("nan")),
            dict(layout="fan", source_inset=-.01), dict(layout="strip", source_inset=.5),
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                group.photos(0, 0, 400, 300, ["wide.png"] * 4, **options)
        with self.assertRaises(FileNotFoundError):
            group.photos(0, 0, 400, 300, ["wide.png", "missing.png"], layout="strip")
        group.photos(0, 0, 400, 300, "wide.png", layout="strip", count=3)
        self.assertEqual(len(self._export(slide, "recovered")), 3)

    def test_gallery_fits_equal_print_areas_and_leaves_clear_captions(self) -> None:
        aspects = [16 / 9, .75, 4 / 3, .8, .62, 1]
        for widths in (aspects[:4], aspects):
            for w, h in ((1196, 636), (570, 930), (1100, 225)):
                with self.subTest(ratios=widths, width=w):
                    fixed = photo_windows((0, 0, w, h), len(widths), layout="gallery", aspects=widths,
                                          gap=14, caption_h=42)
                    moved = photo_windows((0, 0, w, h), len(widths), layout="gallery", aspects=widths,
                                          gap=14, caption_h=42, reorder=True)
                    area = moved[0].w * moved[0].h
                    self.assertGreaterEqual(area + 1e-6, fixed[0].w * fixed[0].h)
                    for i, c in enumerate(moved):
                        self.assertAlmostEqual(c.w / c.h, widths[i])
                        self.assertAlmostEqual(c.w * c.h, area)
                        self.assertTrue(-1e-6 <= c.x and c.x + c.w <= w + 1e-6)
                        self.assertTrue(-1e-6 <= c.y and c.y + c.h + 42 <= h + 1e-6)
                        for d in moved[:i]:
                            dx = max(d.x - c.x - c.w, c.x - d.x - d.w)
                            dy = max(d.y - c.y - c.h, c.y - d.y - d.h) - 42
                            self.assertGreaterEqual(max(dx, dy), 14 - 1e-6)

    def test_gallery_exports_whole_adjustable_images_at_equal_area(self) -> None:
        s = Slide(project_path=self.project)
        files = ["wide.png", "tall.png", "wide.png", "tall.png"]
        s.group("prints").photos(42, 65, 1196, 575, files, layout="gallery", reorder=True)
        pics = self._export(s, "exhibit")
        self.assertEqual(len(pics), 4)
        areas = []
        for p in pics:
            ext = p.find(".//{*}xfrm/{*}ext")
            areas.append(int(ext.get("cx")) * int(ext.get("cy")))
            self.assertIsNone(p.find(".//{*}srcRect"))
        self.assertAlmostEqual(min(areas) / max(areas), 1, places=5)

    def test_album_keeps_all_source_edges_and_makes_use_of_free_order(self) -> None:
        aspects = [16 / 9, .75, 4 / 3, 895 / 1120]
        areas = []
        for reorder in (False, True):
            windows = photo_windows((42, 60, 1196, 568), 4, layout="album", gap=14,
                                    aspects=aspects, reorder=reorder)
            self.assertEqual(len(windows), 4)
            areas.append(sum(c.w * c.h for c in windows))
            for i, c in enumerate(windows):
                self.assertAlmostEqual(c.w / c.h, aspects[i])
                self.assertIsNone(c.clip)
                self.assertTrue(42 - 1e-7 <= c.x and c.x + c.w <= 1238 + 1e-7)
                self.assertTrue(60 - 1e-7 <= c.y and c.y + c.h <= 628 + 1e-7)
                for b in windows[:i]:
                    dx = max(c.x - b.x - b.w, b.x - c.x - c.w)
                    dy = max(c.y - b.y - b.h, b.y - c.y - c.h)
                    self.assertGreaterEqual(max(dx, dy), 14 - 1e-7)
                    if not reorder:
                        self.assertTrue(c.x > b.x or c.y > b.y)
        self.assertGreater(areas[1], areas[0])
        self.assertGreater(areas[1], 1196 * 568 * .8)

    def test_album_moving_a_picture_keeps_the_name_alt_and_native_geometry(self) -> None:
        s = Slide(project_path=self.project)
        sizes = [(1600, 900), (750, 1000), (1200, 900), (895, 1120)]
        sources = [f"exhibit{i}.png" for i in range(4)]
        names = ["dawn", "wood", "cabin", "dusk"]
        for name, size in zip(sources, sizes):
            Image.new("RGB", size).save(self.project / "images" / name)
        targets = s.photo_groups(42, 60, 1196, 568, sources, layout="album", gap=14,
                                 ids=names, alts=names, reorder=True, border="#FFFFFF")
        self.assertGreater(targets[0][1].x, targets[1][1].x)
        pics = self._export(s, "prints")
        self.assertEqual(len(pics), 4)
        for name, pic, (w, h) in zip(names, pics, sizes):
            props = pic.find(".//{*}cNvPr")
            self.assertEqual(props.get("descr"), name)
            self.assertEqual(props.get("name"), f"{name}-photo-1")
            rect = pic.find(".//{*}srcRect")
            self.assertTrue(rect is None or not any(int(n) for n in rect.attrib.values()))
            ext = pic.find(".//{*}xfrm/{*}ext")
            self.assertAlmostEqual(int(ext.get("cx")) / int(ext.get("cy")), w / h, places=4)

    def test_album_reserves_its_caption_space_inside_columns_and_rows(self) -> None:
        for w, h in ((1200, 550), (430, 980), (981, 950)):
            for reorder in (True, False):
                sizes = [16 / 9, .75, 4 / 3, .8, 1.]
                pics = photo_windows((0, 0, w, h), len(sizes), layout="album", aspects=sizes,
                                     gap=12, caption_h=46, reorder=reorder)
                for i, c in enumerate(pics):
                    self.assertAlmostEqual(c.w / c.h, sizes[i])
                    self.assertLessEqual(c.y + c.h + 46, h + 1e-6)
                    for d in pics[:i]:
                        dx = max(d.x - c.x - c.w, c.x - d.x - d.w)
                        dy = max(d.y - c.y - c.h, c.y - d.y - d.h) - 46
                        self.assertGreaterEqual(max(dx, dy), 12 - 1e-6)
        for value in (-1, 300, float("nan")):
            with self.assertRaises(ValueError):
                photo_windows((0, 0, 640, 300), 2, layout="album", aspects=[.8, 1], caption_h=value)

    def test_album_demo_keeps_caption_under_its_picture_after_reordering(self) -> None:
        from photo_layout_demo import _compose, build_parser

        sizes = [(1600, 900), (750, 1000), (1200, 900), (895, 1120)]
        sources = [f"print{i}.png" for i in range(4)]
        for name, size in zip(sources, sizes):
            Image.new("RGB", size).save(self.project / "images" / name)
        args = build_parser().parse_args(["--layout", "album", "--reorder", "--title", "Collection",
                                          "--label", "Dawn", "--label", "Autumn", "--label", "Cabin",
                                          "--label", "Dusk", *sources])
        _compose(args, sources, self.project)
        page = self.project / "svg_output/01_study.svg"
        svg = ET.parse(page)
        for i, name in enumerate(args.label, 1):
            group = svg.find(f".//{{*}}g[@id='photo-{i}']")
            img, label = group.find("{*}image"), group.find("{*}text")
            self.assertEqual(label.text, name)
            self.assertEqual(img.get("data-pptx-alt"), name)
            self.assertAlmostEqual(float(label.get("x")), float(img.get("x")) + float(img.get("width")) / 2, places=3)
            self.assertGreater(float(label.get("y")), float(img.get("y")) + float(img.get("height")))

    def test_album_rejects_crop_controls_and_invalid_aspects(self) -> None:
        for aspects in (None, [1], [1, 0], [1, -2], [1, float("inf")], [1, True]):
            with self.subTest(aspects=aspects), self.assertRaises(ValueError):
                photo_windows((0, 0, 900, 440), 2, layout="album", aspects=aspects)
        with self.assertRaises(ValueError):
            photo_windows((0, 0, 150, 10), 4, layout="album", aspects=[1] * 4, gap=145)
        # A poor break after sorting must not discard a feasible ordered layout.
        cells = photo_windows((0, 0, 212, 170), 4, layout="album", aspects=[3.2, 2, 3.2, .45],
                              gap=105, reorder=True)
        self.assertEqual(len(cells), 4)
        s = Slide(project_path=self.project)
        g = s.group("photos")
        for opts in (dict(source_inset=.02), dict(focals=[(.5, .5)] * 2), dict(bend=.3)):
            with self.assertRaises(ValueError):
                g.photos(10, 80, 840, 510, ["wide.png", "tall.png"], layout="album", **opts)
        with self.assertRaises(ValueError):
            g.photos(10, 80, 840, 510, "wide.png", count=2, layout="album")
        with self.assertRaises(ValueError):
            g.photos(10, 80, 840, 510, ["wide.png"] * 2, layout="strip", reorder=True)
        g.photos(10, 80, 840, 510, ["wide.png", "tall.png"], layout="album")
        self.assertEqual(len(self._export(s, "album_retry")), 2)

    def test_photo_wall_shares_arcs_across_rows_and_keeps_remainders(self) -> None:
        from svg_to_pptx.drawingml.paths import parse_svg_path

        frame = (0, 45, 1280, 630)
        for n, rows in ((10, 2), (11, 2), (21, 3), (60, 5)):
            with self.subTest(count=n):
                cells = photo_windows(frame, n, layout="wall", gap=6, bend=.48)
                self.assertEqual(len(cells), n)
                self.assertEqual(sum(c.x == 0 for c in cells), rows)
                self.assertTrue(all(c.w > 0 and c.h > 0 for c in cells))
                self.assertAlmostEqual(cells[0].y, frame[1])
                self.assertAlmostEqual(cells[-1].y + cells[-1].h, frame[1] + frame[3], places=4)
        # With zero gap, all three control points of a row boundary must
        # coincide with the reverse side of the neighboring picture.
        cells = photo_windows(frame, 21, layout="wall", gap=0, bend=.48)
        for upper, lower in zip(cells, cells[7:]):
            a, b = parse_svg_path(upper.clip), parse_svg_path(lower.clip)
            self.assertEqual((a[3].cmd, b[1].cmd), ("Q", "Q"))
            self.assertEqual(a[2].args, b[1].args[2:])
            self.assertEqual(a[3].args[:2], b[1].args[:2])
            self.assertEqual(a[3].args[2:], b[0].args)
        self.assertLess(cells[3].h, cells[0].h)
        self.assertGreater(cells[3].y, cells[0].y)
        for gap, bend in ((130, .75), (220, .1)):
            with self.assertRaisesRegex(ValueError, "gap"):
                photo_windows(frame, 21, layout="wall", gap=gap, bend=bend)
        slide = Slide(project_path=self.project)
        slide.group("wall").photos(*frame, ["wide.png", "tall.png"] * 5, layout="wall", gap=6, bend=.48)
        pictures = self._export(slide, "wall")
        self.assertEqual(len(pictures), 10)
        self.assertTrue(all(p.find(".//{*}custGeom") is not None for p in pictures))

    def test_registration_survives_aspect_and_count_changes(self) -> None:
        for frame in ((52, 80, 1150, 208), (72, 50, 380, 610), (0, 0, 1280, 720)):
            for n in (2, 3, 5, 8):
                for layout in ("wave", "focus", "fan", "slant", "wall"):
                    cells = photo_windows(frame, n, layout=layout)
                    self.assertEqual(len(cells), n)
                    for size in ((4800, 880), (850, 4000)):
                        scale = max(frame[2] / size[0], frame[3] / size[1])
                        for cell in cells:
                            u, v, du, dv = cell.source_crop(frame, size, (1, 0))
                            x, y, w, h = cell.frame
                            self.assertAlmostEqual(size[0] * scale * (1-u), frame[0] + frame[2] - x)
                            self.assertAlmostEqual(size[1] * scale * v, y - frame[1])
                            self.assertAlmostEqual(du * size[0] * scale, w)
                            self.assertAlmostEqual(dv * size[1] * scale, h)

    def test_labels_and_ids_survive_retry_and_reuse(self) -> None:
        slide = Slide(project_path=self.project)
        group = slide.group("set")
        with self.assertRaises(ValueError):
            group.photos(40, 50, 980, 230, ["wide.png"] * 3, layout="bow",
                         focals=[(.5, .5), None, (2, .5)])
        for y in (50, 380):
            group.photos(40, y, 980, 230, ["wide.png"] * 3, layout="bow", alts=["A", "B", "C"])
        pics = self._export(slide, "ids")
        meta = [pic.find(".//{*}cNvPr") for pic in pics]
        self.assertEqual([node.get("name") for node in meta], [f"set-photo-{i}" for i in range(1, 7)])
        self.assertEqual([node.get("descr") for node in meta], ["A", "B", "C"] * 2)

    def test_device_frame_registers_screen_cleanly_and_supports_detail_and_upscale_guard(self) -> None:
        Image.new("RGB", (1920, 1080), "#2563EB").save(self.project / "images" / "ui_hd.png")
        Image.new("RGB", (900, 1950), "#2563EB").save(self.project / "images" / "ui_mobile.png")
        Image.new("RGB", (400, 240), "#0F766E").save(self.project / "images" / "ui_low.png")
        for kind, box, src in (
            ("laptop", (60, 80, 620, 400), "ui_hd.png"),
            ("browser", (60, 80, 620, 400), "ui_hd.png"),
            ("phone", (100, 60, 240, 480), "ui_mobile.png"),
            ("tablet", (80, 80, 520, 380), "ui_hd.png"),
        ):
            with self.subTest(kind=kind):
                s = Slide(project_path=self.project)
                view = s.group("dev").device_frame(
                    *box, src, kind=kind, title="https://app.example.com/overview", alt=f"{kind} preview",
                )
                # Screen must stay strictly inside outer device bounds.
                self.assertGreater(view.frame.x, box[0])
                self.assertGreater(view.frame.y, box[1])
                self.assertLess(view.frame.right, box[0] + box[2])
                self.assertLess(view.frame.bottom, box[1] + box[3])
                # Housing subgroup is editable independently of the screen picture.
                root = ET.fromstring(s.render())
                housing = root.find(".//{*}g[@id='dev-housing-1']")
                self.assertIsNotNone(housing)
                # Chaining detail() directly off a cover-fitted device_frame PhotoView works cleanly.
                detail = view.detail(s.group("zoom"), (760, 120, 360, 240), (0.35, 0.35, 0.25, 0.25), max_upscale=2.5)
                self.assertLessEqual(detail.upscale_ratio, 2.5)
                pics = self._export(s, f"dev_{kind}")
                self.assertEqual(len(pics), 2)

        # Low-resolution micro-crop exceeds max_upscale and fails closed.
        s2 = Slide(project_path=self.project)
        low = s2.group("low").photo_view((60, 80, 400, 240), "ui_low.png")
        with self.assertRaisesRegex(ValueError, "upscales source"):
            low.detail(s2.group("blur"), (520, 80, 420, 260), (0.3, 0.3, 0.12, 0.12), max_upscale=2.5)
