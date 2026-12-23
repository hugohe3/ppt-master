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

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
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

    def test_demo_validates_input_before_creating_project(self) -> None:
        demo = [sys.executable, str(_SCRIPTS_DIR / "photo_layout_demo.py")]
        output = self.project / "demo"
        source = str(self.project / "images/wide.png")
        for flags, code, message in (
            (["--help"], 0, "usage:"),
            (["--layout", "fan", source], 1, "count"),
            (["--layout", "wave", source, source, "--count", "3"], 1, "Omit --count"),
            (["--layout", "wave", source, source, "--focal", "0", "0"], 1, "--focal"),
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

    def test_registration_survives_aspect_and_count_changes(self) -> None:
        for frame in ((52, 80, 1150, 208), (72, 50, 380, 610), (0, 0, 1280, 720)):
            for n in (2, 3, 5, 8):
                for layout in ("wave", "focus", "fan", "slant"):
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
