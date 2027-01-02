#!/usr/bin/env python3
"""PPT Master - Native page layout and composition tests

Exercise capture, editable reassembly, picture and chart rebinding, and
PowerPoint-specific treatments on freshly drawn content.

Usage:
    python3 -m unittest tests.test_layout_bank

Examples:
    python3 -m unittest tests.test_layout_bank.LayoutTests

Dependencies:
    Local PPT Master scripts, lxml, python-pptx, openpyxl, Pillow.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Inches

_SCRIPTS = Path(__file__).resolve().parents[1]
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from composition_recall import (  # noqa: E402
    RECIPES,
    catalog_clips,
    catalog_pages,
    catalog_picture_fit,
    catalog_picture_styles,
    catalog_regions,
    composition_regions,
    main as recall,
    read_catalog,
    recommend,
    reference_candidates,
)
from layout_bank import main as cli  # noqa: E402
from pptx_delivery.pdf import check_pdf, load_pymupdf  # noqa: E402
from pptx_ooxml.layout_bank import add_catalog_regions, bank_pages, capture_layouts, compose_layouts  # noqa: E402
from pptx_ooxml.layout_techniques import treatment_study  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_slide import Slide  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402


class LayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "input.pptx"
        self.bank = self.root / "pages.pptbank"
        self.out = self.root / "result.pptx"
        folder = self.root / "images"
        folder.mkdir()
        self.pic = folder / "wide.png"
        self.other = folder / "portrait.jpg"
        Image.new("RGB", (900, 600), "green").save(self.pic)
        Image.new("RGB", (500, 1000), "red").save(self.other)

    def _source(self):
        prs = Presentation()
        page = prs.slides.add_slide(prs.slide_layouts[6])
        text = page.shapes.add_textbox(0, 0, Inches(5), Inches(1)).text_frame
        text.text = "One"
        run = text.paragraphs[0].add_run()
        run.text = " two"
        run.font.bold = True
        for x in (0, 4):
            page.shapes.add_picture(str(self.pic), Inches(x), Inches(1), Inches(3), Inches(2))
        second = prs.slides.add_slide(prs.slide_layouts[6])
        data = CategoryChartData()
        data.categories = ["A", "B"]
        data.add_series("Sales", [30, 50])
        second.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, 0, 0, Inches(6), Inches(3), data)
        second.shapes.add_table(1, 1, 0, Inches(4), Inches(5), Inches(1)).table.cell(0, 0).text = "Total"
        second._element.set("show", "0")
        prs.save(self.src)
        capture_layouts(self.src, self.bank)

    def test_roundtrip_without_source(self) -> None:
        self._source()
        original = self.src.read_bytes()
        with ZipFile(self.bank) as bank:
            self.assertFalse(any(p.startswith("base/ppt/slides/slide") for p in bank.namelist()))
            self.assertNotIn(b"One", bank.read("frames/1.xml"))
            pages = bank_pages(bank)
            self.assertEqual([p["hidden"] for p in pages], [False, True])
            self.assertEqual(pages[0]["images"], 2)
            self.assertEqual(json.loads(bank.read("slots/1.json"))["text"]["t1"], ["One", " two"])
        self.src.rename(self.root / "unavailable.pptx")
        self.assertEqual(compose_layouts(self.bank, self.out), 2)
        with ZipFile(BytesIO(original)) as src, ZipFile(self.out) as rebuilt:
            self.assertEqual(set(src.namelist()), set(rebuilt.namelist()))
            for name in src.namelist():
                if name.startswith("ppt/slides/slide"):
                    self.assertEqual(ET.canonicalize(src.read(name)), ET.canonicalize(rebuilt.read(name)))
                else:
                    self.assertEqual(src.read(name), rebuilt.read(name))

    def test_independent_images_text_table_and_roster(self) -> None:
        self._source()
        compose_layouts(self.bank, self.out, (2, 1), {
            "1": {"t1": ["Three", " four"], "p1": str(self.other)}, "2": {"t1": "Result"},
        })
        prs = Presentation(self.out)
        self.assertEqual(prs.slides[0].shapes[1].table.cell(0, 0).text, "Result")
        text, pic, original = prs.slides[1].shapes
        self.assertEqual(text.text, "Three four")
        self.assertTrue(text.text_frame.paragraphs[0].runs[1].font.bold)
        self.assertEqual(pic.image.size, (500, 1000))
        self.assertEqual(original.image.size, (900, 600))
        self.assertAlmostEqual(pic.crop_top, 1/3, places=4)
        self.assertEqual(pic.crop_left, 0)

    def test_group_fill_preserves_the_shared_view_and_accepts_png(self) -> None:
        prs = Presentation()
        page = prs.slides.add_slide(prs.slide_layouts[6])
        group = page.shapes.add_group_shape()
        picture = group.shapes.add_picture(str(self.other), 0, 0, Inches(2), Inches(2))
        # A group fill registers one scene across its children.
        fill = deepcopy(picture._element.blipFill)
        fill.tag = qn("a:blipFill")
        group._element.grpSpPr.append(fill)
        prs.save(self.src)
        capture_layouts(self.src, self.bank)
        compose_layouts(self.bank, self.out, overrides={"1": {"p1": str(self.pic)}})
        with ZipFile(self.out) as archive:
            slide = ET.fromstring(archive.read("ppt/slides/slide1.xml"))
            crop = slide.find(".//{*}grpSpPr/{*}blipFill/{*}srcRect")
            self.assertEqual(crop.attrib, {"l": "16667", "r": "16667", "t": "0", "b": "0"})
            self.assertEqual(archive.read("ppt/media/replacement_layout1.png"), self.pic.read_bytes())

    def test_chart_data_and_embedded_workbook(self) -> None:
        self._source()
        compose_layouts(self.bank, self.out, (2,), {
            "2": {"c1": {"series": [[10, 15]], "categories": ["East", "West"], "names": ["Volume"]}},
        })
        chart = Presentation(self.out).slides[0].shapes[0].chart
        with ZipFile(self.out) as archive:
            self.assertEqual(len([part for part in archive.namelist() if part.endswith(".xlsx")]), 1)
        self.assertEqual(tuple(chart.series[0].values), (10, 15))
        self.assertEqual(chart.series[0].name, "Volume")
        data = chart.part.chart_workbook.xlsx_part.blob
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
        self.assertEqual(list(workbook.active.values), [(None, "Volume"), ("East", 10), ("West", 15)])
        workbook.close()

    def test_wrong_binding_fails_before_publish(self) -> None:
        self._source()
        for edit in [{"2": {"t2": "typo"}}, {"1": {"t1": ["short"]}}, {"1": {"t1": {"x": 1, "y": 2}}},
                     {"2": {"c1": {"series": [[1]]}}}]:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                compose_layouts(self.bank, self.out, overrides=edit)
            self.assertFalse(self.out.exists())
        with self.assertRaises(FileExistsError):
            compose_layouts(self.bank, self.src)

    def test_authored_camera_warp_and_effects(self) -> None:
        slide = Slide(project_path=self.root)
        g = slide.group("show")
        g.photos(90, 190, 1000, 350, ["wide.png", "portrait.jpg"], layout="strip",
                 focals=[(.3, .6), None], effects=[
                     {"camera": "perspectiveLeft", "reflection": .25, "bevel": 1.5, "yaw": -30, "depth": 4},
                     {"soft_edge": 3, "inner_shadow": 5},
                 ])
        g.text(600, 24, 560, "A curved title", size=34, warp="textArchUp", box_h=128, align="middle")
        path = self.root / "svg_output/01.svg"
        slide.save(path)
        receipt = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(path))
        self.assertFalse(receipt["errors"], receipt["errors"])
        xml, *_ = convert_svg_to_slide_shapes(path, resource_root=self.root, native_objects=True)
        root = ET.fromstring(xml)
        self.assertEqual(root.find(".//{*}camera").get("prst"), "perspectiveLeft")
        self.assertEqual(root.find(".//{*}reflection").get("endPos"), "25000")
        self.assertEqual(root.find(".//{*}softEdge").get("rad"), "28575")
        self.assertEqual(root.find(".//{*}innerShdw").get("blurRad"), "47625")
        self.assertEqual(root.find(".//{*}prstTxWarp").get("prst"), "textArchUp")
        self.assertIsNotNone(root.find(".//{*}bevelT"))
        self.assertEqual(root.find(".//{*}camera/{*}rot").get("lon"), "19800000")
        self.assertEqual(root.find(".//{*}sp3d").get("extrusionH"), "38100")

    def test_catalog_matches_jobs_before_photo_counts(self) -> None:
        self._source()
        with ZipFile(self.bank) as bank:
            pages = bank_pages(bank)
        catalog = catalog_pages(pages, {"1": {"job": "team", "items": 2}, "2": {"job": "metrics"}})
        self.assertEqual([r["page"] for r in reference_candidates(catalog, "team", 2, 0)], [1])
        self.assertNotIn("Sales", json.dumps(catalog))
        self.assertEqual(reference_candidates(catalog, "lead", 2, 2), [])
        with self.assertRaises(ValueError):
            catalog_pages(pages, {"0": {"job": "metrics"}})

    def test_study_maps_only_unambiguous_native_picture_ids(self) -> None:
        prs = Presentation()
        page = prs.slides.add_slide(prs.slide_layouts[6])
        visible = page.shapes.add_picture(str(self.pic), 0, 0, Inches(3), Inches(2))
        other = page.shapes.add_picture(str(self.pic), Inches(4), 0, Inches(3), Inches(2))
        hidden = page.shapes.add_picture(str(self.pic), 0, Inches(3), Inches(3), Inches(2))
        attrs = hidden._element.nvPicPr.cNvPr
        attrs.set("hidden", "1")
        attrs.set("id", str(other.shape_id))
        attrs.set("name", "Do not retain this name")
        prs.save(self.src)
        capture_layouts(self.src, self.bank)
        with ZipFile(self.bank) as bank:
            rows = catalog_pages(bank_pages(bank), {"1": {"job": "collection", "items": 2}})
            add_catalog_regions(bank, rows)
        self.assertEqual(len(rows[0]["regions"]), 2)
        self.assertEqual(rows[0]["picture_ids"], {"picture-1": visible.shape_id})
        self.assertEqual(rows[0]["canvas_px"], [960, 720])
        self.assertNotIn("Do not retain", json.dumps(rows))

    def test_local_study_fits_new_area_without_opening_the_bank(self) -> None:
        self._source()
        with ZipFile(self.bank) as bank:
            rows = catalog_pages(bank_pages(bank), {"1": {"job": "team", "items": 2}, "2": {"job": "metrics"}})
            add_catalog_regions(bank, rows)
        study = self.root / "one.regions.json"
        study.write_text(json.dumps(rows), encoding="utf-8")
        self.assertFalse(any(key in study.read_text(encoding="utf-8") for key in ("One", "Sales", ".png", "Total")))
        self.bank.rename(self.root / "unavailable.pptbank")
        catalog = read_catalog(study)
        boxes = catalog_regions(catalog, 1, (30, 100, 1000, 750))
        self.assertEqual(boxes["picture-1"], (30, 199.75, 300, 200.25))
        self.assertEqual(boxes["picture-2"][0], 430)
        self.assertIn("chart-1", catalog_regions(catalog, 2, (0, 0, 1280, 720)))
        with patch("composition_recall._STUDIES", self.root), \
                patch("composition_recall._BUILTIN_STUDIES", self.root / "missing"):
            for extra, found in [([], True), (["--no-local"], False)]:
                with redirect_stdout(StringIO()) as out:
                    self.assertEqual(recall(["--job", "team", "--items", "2", "--images", "0", *extra]), 0)
                direction = json.loads(out.getvalue())[0]
                self.assertEqual("references" in direction, found)
                if found:
                    self.assertEqual(direction["references"][0]["catalog"], study.name)
        with self.assertRaises(ValueError):
            catalog_regions(catalog, 8, (0, 0, 1000, 750))

    def test_visual_capacity_breaks_unlabelled_ties_without_inventing_item_counts(self) -> None:
        def row(n, count, units=None):
            regions = [("picture", 0, 0, 1000, 1000), ("picture", 10, 10, 22, 22)]
            regions.extend(("picture", i*160, 350, 150, 280) for i in range(count))
            return dict(job="sequence", page=n, items=units, images=len(regions), charts=0, objects={}, regions=regions)

        rows = [row(1, 5), row(2, 3)]
        result = reference_candidates(rows, "sequence", 3, 0)
        self.assertEqual([r["page"] for r in result], [2, 1])
        self.assertIsNone(result[0]["items"])
        self.assertEqual(result[0]["picture_windows"], 3)
        rows.append(row(3, 1, 3))
        self.assertEqual(reference_candidates(rows, "sequence", 3, None)[0]["page"], 3)
        for r in rows:
            r["job"] = "channels"
        self.assertEqual(reference_candidates(rows[:2], "channels", 3, 0)[0]["page"], 1)

    def _study_file(self):
        row = dict(page=21, job="compare", images=4, items=2, charts=0, objects={}, canvas_px=[1000, 500],
                   regions=[["picture", 0, 0, 1000, 1000], ["text", 600, 810, 300, 60],
                            ["picture", 550, 200, 400, 400], ["text", 10, 50, 900, 80],
                            ["picture", 50, 220, 400, 400], ["text", 100, 820, 300, 60],
                            ["picture", 30, 40, 20, 30]],
                   clips={"picture-2": "ellipse", "picture-3": [
                       ["M", [0, 0]], ["L", [1, 0]], ["L", [.5, 1]], ["Z"],
                   ]},
                   picture_ids={"picture-2": 50, "picture-3": 40},
                   design={"treatments": {
                       "shadow": {"picture": [{"objects": [40], "settings": {"blur_pt": 12}}]},
                       "reflection": {"picture": [{"objects": [50], "settings": {"end": .25}}]},
                   }})
        path = self.root / "sample.regions.json"
        path.write_text(json.dumps([row]), encoding="utf-8")
        return path

    def test_job_describes_the_target_frame_and_feeds_a_local_study_directly(self) -> None:
        path = self._study_file()
        with patch("composition_recall._STUDIES", self.root), \
                patch("composition_recall._BUILTIN_STUDIES", self.root / "missing"), \
                redirect_stdout(StringIO()) as out:
            self.assertEqual(recall(["--job", "compare", "--items", "2", "--aspects", "2", "2"]), 0)
            result = json.loads(out.getvalue())[0]
            ref = result["references"][0]
            self.assertEqual(ref["layout"], "2 wide row, text bottom/top")
            self.assertNotIn("regions", ref)
            self.assertIn("s.study(", result["reuse"])
            s = Slide(project_path=self.root)
            study = s.study(ref["catalog"], page=ref["page"], frame=(0, 0, 1000, 500))
        self.assertEqual([p.key for p in study.pictures], [f"picture-{i}" for i in ref["binding"]["slots"]])
        self.assertEqual([t.key for t in study.texts], ["text-2", "text-3", "text-1"])
        self.assertEqual(tuple(study.texts[0].box), (10, 25, 900, 40))
        self.assertIs(study.slots["picture-3"], study.pictures[0])
        study.pictures[0].box = (90, 120, 280, 240)
        study.pictures[1].options.update(clip=None, opacity=.65)
        targets = study.photos(["wide.png", "portrait.jpg"], ids=["left", "right"],
                               techniques=["shadow"], scale=.5, opacity=.9)
        self.assertEqual(tuple(targets[0][1]), (90, 120, 280, 240))
        targets[0][0].text_box(study.texts[1].box, "West", size=18)
        root = ET.fromstring(s.render())
        self.assertEqual([g.get("id") for g in root.findall("{*}g")], ["right", "left"])
        right, left = root.findall(".//{*}image")
        self.assertTrue(left.get("href").endswith("wide.png"))
        self.assertEqual(json.loads(left.get("data-pptx-outer-shadow")), {"blur_pt": 6})
        self.assertEqual(left.get("opacity"), "0.9")
        self.assertIsNone(right.get("clip-path"))
        self.assertIsNone(right.get("data-pptx-reflection"))
        self.assertEqual(right.get("opacity"), "0.65")
        self.assertIn("230 360", root.find(".//{*}clipPath/{*}path").get("d"))
        ref = reference_candidates(read_catalog(path), "compare", 2, 2, frame=(0, 0, 400, 800))[0]
        self.assertEqual(ref["layout"], "2 tall row, text bottom/top")

    def test_study_single_group_selects_original_slots_without_inheriting_effects(self) -> None:
        s = Slide(project_path=self.root)
        study = s.study(self._study_file(), page=21, frame=(0, 0, 1000, 500))
        targets = study.photos(["wide.png", "portrait.jpg"], group="pair", slots=[4, 2])
        self.assertIs(targets[0][0], targets[1][0])
        self.assertEqual(targets[0][1], study.slots["picture-4"].box)
        root = ET.fromstring(s.render())
        self.assertEqual(len(root.findall("{*}g")), 1)
        self.assertIsNotNone(root.find(".//{*}clipPath/{*}ellipse"))
        right, badge = root.findall(".//{*}image")
        self.assertTrue(right.get("href").endswith("portrait.jpg"))
        self.assertIsNone(right.get("data-pptx-reflection"))
        self.assertIsNone(badge.get("clip-path"))

    def test_explicit_job_match_keeps_its_catalog_and_reordered_slots(self) -> None:
        path = self._study_file()
        row = read_catalog(path)[0]
        row["regions"][4] = ["picture", 50, 200, 100, 400]
        path.write_text(json.dumps([row]), encoding="utf-8")
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(recall(["--catalog", str(path), "--job", "compare", "--items", "2",
                                     "--aspects", "2", ".5", "--reorder"]), 0)
        result = json.loads(out.getvalue())[0]
        ref = result["references"][0]
        self.assertIn("slots=", result["binding_note"])
        self.assertEqual(ref["binding"]["slots"], [2, 3])
        study = Slide(project_path=self.root).study(ref["catalog"], page=ref["page"], frame=(0, 0, 1000, 500))
        targets = study.photos(["wide.png", "portrait.jpg"], group="pair", slots=ref["binding"]["slots"])
        self.assertEqual([box.x for _, box in targets], [550, 50])
        row["regions"][4] = ["picture", 600, 220, 300, 360]
        self.assertEqual(reference_candidates([row], "compare", 2, 2)[0]["layout"],
                         "2 wide layered, text bottom/top")

    def test_study_rejects_ambiguous_bindings_without_leaving_partial_targets(self) -> None:
        s = Slide(project_path=self.root)
        study = s.study(self._study_file(), page=21, frame=(0, 0, 1000, 500))
        before = s.render()
        for options in ({}, {"ids": ["one"]}, {"ids": ["one", "one"]}, {"ids": ["x", "y"], "group": "a"},
                        {"group": "pair", "slots": [2, 2]}, {"group": "pair", "slots": [1, 5]},
                        {"group": "pair", "techniques": ["unknown"]}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                study.photos(["wide.png", "portrait.jpg"], **options)
        with self.assertRaises(FileNotFoundError):
            study.photos(["missing.png", "portrait.jpg"], ids=["left", "right"])
        self.assertEqual(s.render(), before)
        study.photos(["wide.png", "portrait.jpg"], ids=["left", "right"])

    def test_study_binding_uses_spatial_rows_and_ignores_wallpaper_and_badges(self) -> None:
        row = dict(page=5, job="collection", images=6, items=4, charts=0, objects={},
                   regions=[("picture", 0, 0, 1000, 1000), ("picture", 490, 100, 210, 560),
                            ("picture", 30, 350, 280, 560), ("picture", 300, 100, 210, 560),
                            ("picture", 750, 350, 220, 560), ("picture", 30, 50, 45, 35)])
        plan = catalog_picture_fit(row, [1, 2, 1, 2])
        self.assertEqual(plan["slots"], [3, 4, 2, 5])
        self.assertIsNone(catalog_picture_fit(row, [1, 1]))
        for bad in ([1, float("nan")], [True, 1], [0, 1], []):
            with self.assertRaises(ValueError):
                catalog_picture_fit(row, bad)
        file = self.root / "spatial.regions.json"
        file.write_text(json.dumps([row]), encoding="utf-8")
        for query in (["--job", "collection", "--items", "4"],
                      ["--page", "5", "--frame", "0", "0", "1280", "720"]):
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(recall(["--catalog", str(file), *query, "--aspects", "1", "2", "1", "2"]), 0)
            data = json.loads(out.getvalue())
            found = data[0]["references"][0] if isinstance(data, list) else data
            self.assertEqual(found["binding"], plan)

    def test_aspect_cli_preserves_order_across_formats_and_repeated_flags(self) -> None:
        path = self._study_file()
        query = ["--catalog", str(path), "--job", "compare", "--items", "2", "--images", "2"]
        for args, expected in (
            (["16:9", "4:3"], [16 / 9, 4 / 3]),
            (["16:9,1.33"], [16 / 9, 1.33]),
            ([" 16 / 9 ", "--aspects", " 3 : 2 "], [16 / 9, 1.5]),
            (["1.78,", "0.75"], [1.78, .75]),
        ):
            with self.subTest(args=args), redirect_stdout(StringIO()) as out:
                self.assertEqual(recall([*query, "--aspects", *args]), 0)
                ref = json.loads(out.getvalue())[0]["references"][0]
                self.assertEqual(ref["binding"], catalog_picture_fit(read_catalog(path)[0], expected))

    def test_aspect_cli_rejects_invalid_values_and_wrong_image_count(self) -> None:
        query = ["--job", "compare", "--items", "2", "--no-local"]
        for bad in ("0", "-1", "0:2", "3/0", "3:-1", "inf", "nan", "1:2:3", "16:", "bad", "1,,2"):
            with self.subTest(bad=bad), redirect_stderr(StringIO()) as err:
                self.assertEqual(recall([*query, "--aspects", bad]), 1)
                self.assertIn("Invalid --aspects", err.getvalue())
                self.assertIn("16:9", err.getvalue())
        with redirect_stderr(StringIO()) as err:
            self.assertEqual(recall([*query, "--images", "1", "--aspects", "16:9,4:3"]), 1)
            self.assertIn("--images", err.getvalue())

    def test_aspects_choose_fitting_studies_and_only_reorder_with_permission(self) -> None:
        def study(page, first, second):
            return dict(page=page, job="collection", items=2, images=2, charts=0, objects={},
                        canvas_px=(1200, 600), regions=[("picture", 50, 200, first, 400),
                                                        ("picture", 530, 200, second, 400)])

        rows = [study(1, 100, 400), study(2, 400, 100), study(3, 200, 200)]
        fixed = reference_candidates(rows, "collection", 2, 2, aspects=[2, .5])
        self.assertEqual([r["page"] for r in fixed], [2, 3, 1])
        self.assertEqual(fixed[-1]["binding"], {"slots": [1, 2], "box_retained": [.25, .25]})
        swapped = reference_candidates(rows, "collection", 2, 2, aspects=[2, .5], reorder=True)
        self.assertEqual(swapped[0]["binding"], {"slots": [2, 1], "box_retained": [1, 1]})
        self.assertEqual(swapped[2]["binding"]["slots"], [1, 2])
        self.assertEqual(catalog_picture_fit(rows[0], [2, .5], frame=(0, 0, 1, 1)), fixed[-1]["binding"])
        self.assertEqual(catalog_picture_fit(rows[0], [.25, 1], frame=(0, 0, 400, 400))["box_retained"], [1, 1])
        self.assertEqual(reference_candidates(rows, "collection", 2, 1, aspects=[1]), [])
        with self.assertRaises(ValueError):
            reference_candidates(rows, "collection", 2, 3, aspects=[2, .5])

    def test_content_free_mask_scales_and_preserves_clearance(self) -> None:
        prs = Presentation()
        page = prs.slides.add_slide(prs.slide_layouts[6])
        pic = page.shapes.add_picture(str(self.pic), 0, 0, Inches(5), Inches(3.75))
        props = pic._element.spPr
        props.replace(props.prstGeom, parse_xml(
            f'<a:custGeom {nsdecls("a")}><a:pathLst><a:path w="100" h="100">'
            '<a:moveTo><a:pt x="0" y="0"/></a:moveTo><a:lnTo><a:pt x="100" y="0"/></a:lnTo>'
            '<a:lnTo><a:pt x="50" y="100"/></a:lnTo><a:close/></a:path></a:pathLst></a:custGeom>'
        ))
        prs.save(self.src)
        capture_layouts(self.src, self.bank)
        with ZipFile(self.bank) as bank:
            rows = catalog_pages(bank_pages(bank), {"1": {"job": "overview", "items": 1}})
            add_catalog_regions(bank, rows)
        boxes = catalog_regions(rows, 1, (60, 30, 700, 400))
        path = catalog_clips(rows, 1, boxes)["picture-1"]
        self.assertIn("235.00000 230.00000", path)
        group = Slide(project_path=self.root).group("custom")
        group.photo(*boxes["picture-1"], "portrait.jpg", fit="cover", clip=path)
        rows.append(dict(rows[0], page=2, regions=[("picture", 500, 500, 500, 500)]))
        ranked = reference_candidates(rows, "overview", 1, 0, reserve=(.1, .2, .3, .2))
        self.assertEqual([r["page"] for r in ranked], [2, 1])
        with self.assertRaises(ValueError):
            reference_candidates(rows, "overview", 1, 0, reserve=(.8, .8, .4, .4))

    def test_rounded_picture_contours_compact_only_on_exact_reconstruction(self) -> None:
        legacy = [
            ["M", [.1, 0]], ["L", [.9, 0]], ["C", [.96, 0], [1, .09], [1, .2]],
            ["L", [1, .8]], ["C", [1, .91], [.96, 1], [.9, 1]],
            ["L", [.1, 1]], ["C", [.04, 1], [0, .91], [0, .8]],
            ["L", [0, .2]], ["C", [0, .09], [.04, 0], [.1, 0]], ["Z"],
        ]
        altered = deepcopy(legacy)
        altered[2][1][0] = .9  # Same axes and commands, different control point.
        prs = Presentation()
        page = prs.slides.add_slide(prs.slide_layouts[6])
        tags = {"M": "moveTo", "L": "lnTo", "C": "cubicBezTo", "Z": "close"}
        for contour in (legacy, altered):
            props = page.shapes.add_picture(str(self.pic), 0, 0, Inches(5), Inches(3.75))._element.spPr
            parts = []
            for op, *points in contour:
                coords = "".join(f'<a:pt x="{x*100:.0f}" y="{y*100:.0f}"/>' for x, y in points)
                parts.append(f'<a:{tags[op]}>{coords}</a:{tags[op]}>')
            props.replace(props.prstGeom, parse_xml(
                f'<a:custGeom {nsdecls("a")}><a:pathLst><a:path w="100" h="100">'
                f'{"".join(parts)}</a:path></a:pathLst></a:custGeom>'
            ))
        prs.save(self.src)
        capture_layouts(self.src, self.bank)
        with ZipFile(self.bank) as bank:
            rows = catalog_pages(bank_pages(bank), {"1": {"job": "overview", "items": 1}})
            add_catalog_regions(bank, rows)
        clips = rows[0]["clips"]
        self.assertIn("roundRectAxes", clips["picture-1"])
        self.assertEqual(clips["picture-2"], altered)
        boxes = catalog_regions(rows, 1, (20, 40, 900, 300))
        actual = catalog_clips(rows, 1, boxes)
        x, y = clips["picture-1"]["roundRectAxes"]
        clips["picture-1"] = legacy
        self.assertEqual(catalog_clips(rows, 1, boxes), actual)
        for axes in ([x], [x, y[:-1]], [x, [y[1], *y[1:]]], [x, [False, *y[1:]]], [x, [*y[:-1], float("inf")]]):
            clips["picture-1"] = {"roundRectAxes": axes}
            with self.assertRaises(ValueError):
                catalog_clips(rows, 1, boxes)

    def test_techniques_keep_the_target_light_and_alpha_separate(self) -> None:
        root = parse_xml(f'''<p:spTree {nsdecls("p", "a")}>
            <p:sp><p:nvSpPr><p:cNvPr id="5" name="Confidential"/></p:nvSpPr>
            <p:spPr><a:gradFill><a:gsLst>
              <a:gs pos="100000"><a:schemeClr val="bg1"/></a:gs>
              <a:gs pos="0"><a:schemeClr val="bg1"><a:alpha val="0"/></a:schemeClr></a:gs>
            </a:gsLst><a:lin ang="5400000"/></a:gradFill>
            <a:effectLst><a:outerShdw blurRad="317500" dist="88900" dir="16200000">
              <a:schemeClr val="tx1"><a:alpha val="10000"/></a:schemeClr>
            </a:outerShdw></a:effectLst></p:spPr></p:sp>
            <p:pic><p:spPr><a:effectLst><a:outerShdw dir="10800000"/></a:effectLst></p:spPr></p:pic>
            <p:pic><p:spPr><a:effectLst><a:outerShdw/></a:effectLst></p:spPr></p:pic>
            <p:sp><p:txBody><a:bodyPr><a:prstTxWarp prst="textNoShape"/></a:bodyPr>
              <a:p><a:r><a:rPr sz="3600"/><a:t>Private</a:t></a:r></a:p>
            </p:txBody></p:sp></p:spTree>''')
        study = treatment_study(root)
        self.assertEqual(study["explicit_pt"], [36])
        self.assertNotRegex(json.dumps(study), "Confidential|Private|warped-type")
        layers = study["treatments"]
        self.assertEqual(len(layers["shadow"]["picture"]), 2)
        self.assertEqual(layers["shadow"]["shape"][0], {"objects": [5], "settings": {
            "blur_pt": 25, "distance_pt": 7, "angle": 270, "ink": "tx1", "alpha": .1,
        }})
        fade = layers["alpha-gradient"]["shape"][0]["settings"]
        self.assertEqual(fade["angle"], 90)
        self.assertEqual(fade["stops"][0], {"at": 0, "ink": "bg1", "alpha": 0})

    def test_study_picture_options_bind_shadows_by_identity_and_ignore_shape_decoration(self) -> None:
        regions = [("picture", 40, 40, 420, 320), ("picture", 530, 40, 420, 320)]
        treatments = {
            "shadow": {"picture": [
                {"objects": [37], "settings": {"distance_pt": 6, "blur_pt": 15}},
                {"objects": [35], "settings": {"distance_pt": 6, "blur_pt": 15, "angle": 180}},
            ], "shape": [{"objects": [12, 4], "settings": {"angle": 270}}]},
            "soft-edge": {"picture-fill": [{"objects": [35], "settings": {"radius_pt": 3}}]},
            "picture-opacity": {"picture": [{"objects": [37], "settings": {"opacity": .7}}]},
        }
        row = dict(page=1, regions=regions, design={"treatments": treatments})
        self.assertEqual(catalog_picture_styles([row], 1), {})
        row["picture_ids"] = {"picture-1": 35, "picture-2": 37}
        study = catalog_picture_styles([row], 1)
        self.assertEqual(study["picture-1"]["effects"]["shadow"]["angle"], 180)
        self.assertEqual(study["picture-1"]["effects"]["soft_edge"], 4)
        self.assertNotIn("angle", study["picture-2"]["effects"]["shadow"])
        self.assertEqual(study["picture-2"]["opacity"], .7)
        scaled = catalog_picture_styles([row], 1, techniques="shadow", scale=.5)
        self.assertEqual(scaled["picture-2"], {"effects": {"shadow": {"distance_pt": 3, "blur_pt": 7.5}}})
        study["picture-1"]["effects"]["shadow"]["angle"] = 45
        self.assertEqual(treatments["shadow"]["picture"][1]["settings"]["angle"], 180)
        for bad in ({"picture-1": 35, "picture-2": 35}, {"picture-3": 35}, {"picture-1": "35"}):
            with self.assertRaises(ValueError):
                catalog_picture_styles([dict(row, picture_ids=bad)], 1)
        with self.assertRaises(ValueError):
            catalog_picture_styles([row], 1, techniques="gradient")
        treatments["shadow"]["picture"].append({"objects": [35], "settings": {"angle": 30}})
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            catalog_picture_styles([row], 1)

    def test_treatments_distinguish_alignment_scale_lighting_and_reflection_fade(self) -> None:
        root = parse_xml(f'''<p:pic {nsdecls("p", "a")}><p:nvPicPr><p:cNvPr id="35" name="ignored"/></p:nvPicPr>
            <p:spPr><a:effectLst>
            <a:outerShdw blurRad="190500" dist="76200" dir="10800000" sx="90000" sy="92000"
                         kx="1200000" algn="bl" rotWithShape="0">
              <a:prstClr val="black"><a:alpha val="20000"/></a:prstClr>
            </a:outerShdw>
            <a:reflection stA="34000" endA="300" endPos="12000" sy="-100000" algn="bl"/>
            </a:effectLst>
            <a:scene3d><a:camera prst="perspectiveLeft" fov="4200000"><a:rot lon="20400000"/></a:camera>
             <a:lightRig rig="flat" dir="t"/></a:scene3d>
            <a:sp3d extrusionH="76200" prstMaterial="metal"><a:bevelT prst="coolSlant" w="25400"/></a:sp3d>
            </p:spPr></p:pic>''')
        study = treatment_study(root)["treatments"]
        settings = {k: v["picture"][0]["settings"] for k, v in study.items()}
        self.assertEqual(settings["shadow"], dict(blur_pt=15, distance_pt=6, angle=180,
                         scale_x=.9, scale_y=.92, skew_x=20, align="bl", rotate=False, ink="#000000", alpha=.2))
        self.assertEqual(settings["reflection"]["end_alpha"], .003)
        self.assertEqual(settings["reflection"]["end"], .12)
        self.assertEqual(settings["camera"], dict(preset="perspectiveLeft", fov=70, light="flat",
                         light_dir="t", lat=0, lon=-20, rev=0, depth_pt=6, material="metal"))
        self.assertEqual(settings["bevel"], dict(preset="coolSlant", width_pt=2))

    def test_picture_treatments_round_trip_native_defaults_and_signed_luminance(self) -> None:
        source = parse_xml(f'''<p:pic {nsdecls("p", "a")}>
          <p:nvPicPr><p:cNvPr id="35" name="ignored"/></p:nvPicPr>
          <p:spPr><a:effectLst>
            <a:outerShdw><a:schemeClr val="accent2"><a:lumMod val="140000"/>
              <a:lumOff val="-15000"/><a:alpha val="35000"/></a:schemeClr></a:outerShdw>
            <a:innerShdw><a:schemeClr val="phClr"/></a:innerShdw>
            <a:reflection/>
          </a:effectLst>
          <a:scene3d><a:camera prst="isometricOffAxis3Bottom"/><a:lightRig rig="flat" dir="l"/></a:scene3d>
          <a:sp3d><a:bevelT/></a:sp3d></p:spPr></p:pic>''')
        row = dict(page=1, regions=[["picture", 0, 0, 1000, 1000]],
                   picture_ids={"picture-1": 35}, design=treatment_study(source))
        settings = catalog_picture_styles([row], 1)["picture-1"]
        self.assertNotIn("inner_shadow", settings["effects"])
        slide = Slide(project_path=self.root)
        slide.group("gallery").photo(40, 40, 420, 280, "wide.png", **settings)
        page = self.root / "svg_output/01.svg"
        slide.save(page)
        xml, *_ = convert_svg_to_slide_shapes(page, resource_root=self.root, native_objects=True)
        pic = ET.fromstring(xml).find(".//{*}pic")
        self.assertEqual(pic.find(".//{*}camera").get("prst"), "isometricOffAxis3Bottom")
        self.assertIsNone(pic.find(".//{*}innerShdw"))
        self.assertEqual(pic.find(".//{*}bevelT").attrib, {})
        self.assertEqual(pic.find(".//{*}reflection").attrib, {})
        self.assertEqual(pic.find(".//{*}lumMod").get("val"), "140000")
        self.assertEqual(pic.find(".//{*}lumOff").get("val"), "-15000")
        self.assertEqual(pic.find(".//{*}alpha").get("val"), "35000")

    def test_legacy_catalog_skips_unusable_controls_individually(self) -> None:
        def layer(**settings):
            return {"picture": [{"objects": [1], "settings": settings}]}

        row = dict(page=1, regions=[["picture", 0, 0, 1000, 1000]], picture_ids={"picture-1": 1},
                   design={"treatments": {
                       "camera": layer(preset="perspectiveUnknown"), "inner-shadow": layer(ink="phClr"),
                       "shadow": layer(ink="accent1", alpha=1.1), "soft-edge": layer(),
                       "reflection": layer(end=.3),
                   }})
        self.assertEqual(catalog_picture_styles([row], 1), {"picture-1": {"effects": {"reflection": {"end": .3}}}})

    def test_photos_prefer_applicable_effects_only_after_matching_relationships(self) -> None:
        def row(page, items, role):
            return dict(job="compare", page=page, items=items, charts=0, images=2, objects={},
                        picture_ids={"picture-1": 35}, design={"treatments": {
                            "shadow": {role: [{"objects": [35], "settings": {"angle": 180}}]}}})

        rows = [row(1, 2, "shape"), row(2, 2, "picture"), row(3, 3, "picture-fill")]
        ref = reference_candidates(rows, "compare", 2, 2, technique="shadow")
        self.assertEqual([r["page"] for r in ref], [2, 1, 3])
        self.assertEqual([r["picture_treatments"] for r in ref], [["shadow"], [], ["shadow"]])
        self.assertEqual(reference_candidates(rows, "compare", 2, 0)[0]["page"], 1)

    def test_filter_by_technique_keeps_semantic_job_and_does_not_assume_warp(self) -> None:
        common = dict(job="team", items=2, images=2, charts=0, objects={"prstTxWarp": 1})
        choices = [dict(common, page=1), dict(common, page=2, design={"treatments": {"shadow": {}}})]
        found = reference_candidates(choices, "team", 2, 0, technique="shadow")
        self.assertEqual([r["page"] for r in found], [2])
        self.assertEqual(found[0]["effects"], [])
        self.assertEqual(reference_candidates(choices, "lead", 2, 0, technique="shadow"), [])
        self.assertEqual(reference_candidates(choices, "team", 2, 0, technique="glow"), [])
        self.assertIn("eye lines", recommend("team", 2, 0)["design_test"])

    def test_arch_requires_one_run_before_delivery(self) -> None:
        slide = Slide(project_path=self.root)
        group = slide.group("caption")
        with self.assertRaisesRegex(ValueError, "one run"):
            group.text(120, 30, 320, warp="textArchUp", box_h=100,
                       spans=[("Two", {}), (" colors", {"fill": "#AA0000"})])
        group.text(120, 30, 320, warp="textArchDown", box_h=100, spans=[("One", {"fill": "#AA0000"})])
        page = self.root / "svg_output/01.svg"
        slide.save(page)
        xml, *_ = convert_svg_to_slide_shapes(page, resource_root=self.root, native_objects=True)
        root = ET.fromstring(xml)
        self.assertEqual(len(root.findall(".//{*}r")), 1)
        self.assertEqual(root.find(".//{*}prstTxWarp").get("prst"), "textArchDown")

    def test_pdf_outline_requires_specific_warp_ink_and_location(self) -> None:
        engine = load_pymupdf()
        if engine is None:
            self.skipTest("PyMuPDF not installed")
        slide = Slide(project_path=self.root)
        group = slide.group("caption")
        group.text(120, 30, 320, "ARC", size=32, warp="textArchDown", box_h=100, color="#FF0000")
        group.text(120, 210, 320, "Plain", size=32, color="#FF0000")
        path = self.root / "svg_output/01.svg"
        slide.save(path)
        xml, *_ = convert_svg_to_slide_shapes(path, resource_root=self.root, native_objects=True)
        root = ET.fromstring(xml)
        for x, color, contours, expect_outline in [(120, (1, 0, 0), 3, True), (600, (1, 0, 0), 3, False),
                                                   (120, (0, 0, 1), 3, False), (120, (1, 0, 0), 1, False)]:
            pdf = self.root / f"page-{x}-{color[0]}-{contours}.pdf"
            with engine.open() as doc:
                page = doc.new_page(width=960, height=540)
                drawing = page.new_shape()
                for index in range(contours):
                    drawing.draw_polyline([(x+index*60+i*3, 45+(i % 2)*10) for i in range(15)])
                drawing.finish(fill=color)
                drawing.commit()
                doc.save(str(pdf))
            errors, warnings = [], []
            check_pdf(pdf, [root], errors, warnings)
            self.assertEqual(errors[0]["code"], "pdf_missing_text")
            self.assertIn("Plain", errors[0]["missing"])
            self.assertEqual("ARC" not in errors[0]["missing"], expect_outline)
            self.assertEqual(bool(warnings), expect_outline)

    def test_control_errors_never_become_markup(self) -> None:
        group = Slide(project_path=self.root).group("sample")
        for kwargs in [{"camera": "unsupported"}, {"reflection": 3}, {"soft_edge": -1}, {"unknown": 3}]:
            with self.assertRaises(ValueError):
                group.photo(12, 12, 150, 160, "wide.png", effects=kwargs)
        with self.assertRaises(ValueError):
            group.text(20, 20, 300, "Invalid", warp="any", box_h=60)

    def test_collection_suggestions_match_source_modes(self) -> None:
        self.assertIn("g.photo(", recommend("collection", 1, 1)["compose"])
        single_scene = recommend("collection", 4, 1)["compose"]
        self.assertIn("count=", single_scene)
        self.assertIn("distinct views", single_scene)
        for available in (0, 4, None):
            peers = recommend("collection", 4, available)["compose"]
            self.assertIn("files", peers)
            self.assertIn("border_width", peers)
            self.assertIn("album", peers)
            self.assertIn("gallery", peers)
            self.assertIn("reorder", peers)
            self.assertNotIn("count=", peers)

    def test_reserve_cli_accepts_packed_fractions_and_rejects_out_of_bounds(self) -> None:
        query = ["--catalog", str(self._study_file()), "--job", "compare", "--items", "2", "--reserve"]
        expected = self._recall_json(*query, "0", ".72", "1", ".28")
        for packed in ("0 .72 1 .28", "0,.72,1,.28", "0, .72, 1, .28"):
            with self.subTest(packed=packed):
                self.assertEqual(self._recall_json(*query, packed), expected)
        for bad in ("0 .72 1 .29", "0,0,0,1", "0,0,nan,1"):
            with self.subTest(bad=bad), redirect_stderr(StringIO()) as err:
                self.assertEqual(recall([*query, bad]), 1)
                self.assertIn("--reserve", err.getvalue())
                self.assertEqual(recall(["--job", "compare", "--items", "2", "--no-local", "--reserve", bad]), 1)

    def test_recall_keeps_normalized_frame_and_reservation_units_separate(self) -> None:
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(recall(["--job", "collection", "--job", "inspect", "--items", "4",
                                     "--frame", "0", "0", "1", "1", "--reserve", "0", ".72", "1", ".28",
                                     "--no-local"]), 0)
        collection, inspect = json.loads(out.getvalue())
        self.assertEqual(collection["boxes"]["pictures"], [0, 0, 1, .8])
        self.assertEqual(inspect["boxes"]["comment"], [.7, 0, .3, 1])
        pixels = composition_regions("collection", 4, (64, 80, 1152, 520))
        self.assertEqual(pixels, composition_regions("collection", 4, (64, 80, 1152, 520), gap=16))
        self.assertAlmostEqual(composition_regions("inspect", 1, (0, 0, 1, 1), gap=.1)["field"][2], .63)
        with self.assertRaises(ValueError):
            composition_regions("inspect", 1, (0, 0, 1, 1), gap=16)

    def test_inspect_offers_multiple_detail_caption_pairs_inside_the_comment_region(self) -> None:
        for count in (2, 3, 4):
            boxes = composition_regions("inspect", count, (64, 90, 1152, 544))
            self.assertIn("photo_view", recommend("inspect", count, 0)["compose"])
            x, y, width, height = boxes["comment"]
            cells = [boxes[f"{kind}-{i}"] for i in range(1, count + 1) for kind in ("detail", "caption")]
            for j, (a, b, w, h) in enumerate(cells):
                self.assertTrue(x <= a and a + w <= x + width + .001)
                self.assertTrue(y <= b and b + h <= y + height + .001)
                for c, d, cw, ch in cells[:j]:
                    self.assertTrue(a + w <= c or c + cw <= a or b + h <= d or d + ch <= b)
        single = composition_regions("inspect", 1, (64, 90, 1152, 544))
        self.assertEqual(set(single), {"field", "comment"})
        self.assertEqual(set(composition_regions("metrics", 3, (64, 90, 1152, 544))), set(single))

    def test_recall_preserves_relationships(self) -> None:
        self.assertEqual(len({recommend(job, n, 6)["regions"]
                              for job, n in [("channels", 2), ("team", 6), ("lead", 6)]}), 3)
        for job in RECIPES:
            suggestion = recommend(job, 3, 0)
            self.assertTrue(suggestion["seek"])
            boxes = composition_regions(job, 3, (60, 80, 1160, 500))
            for x, y, w, h in boxes.values():
                self.assertTrue(0 < w and 0 < h and x >= 60 and y >= 80)
                self.assertLessEqual(x+w, 1220.001)
                self.assertLessEqual(y+h, 580.001)

    def _panorama_file(self):
        path = self.root / "views.regions.json"
        row = dict(page=4, job="overview", items=1, family="panorama", cue="A gap separates two views.",
                   images=4, charts=0, objects={}, canvas_px=[900, 600], panorama=True, picture_slots=[4, 2],
                   regions=[["picture", 0, 0, 1000, 1000], ["picture", 0, 0, 400, 1000],
                            ["picture", 10, 10, 10, 10], ["picture", 600, 0, 400, 1000],
                            ["text", 420, 160, 160, 100]], clips={"picture-4": "ellipse"})
        path.write_text(json.dumps([row]), encoding="utf-8")
        return path

    def test_registered_source_preserves_seams_slot_edits_and_paint_order(self) -> None:
        path = self._panorama_file()
        row = read_catalog(path)[0]
        plan = catalog_picture_fit(row, [1.5], reorder=True)
        self.assertEqual(plan, {"slots": [4, 2], "box_retained": [1.0], "panorama": True})
        self.assertIsNone(catalog_picture_fit(row, [1.5, 1.5]))
        self.assertEqual(catalog_picture_fit(dict(row, panorama=False), [.6, .6])["slots"], [4, 2])
        self.assertIsNone(catalog_picture_fit(dict(row, panorama=False), [1.5]))
        slide = Slide(project_path=self.root)
        study = slide.study(path, page=4, frame=(100, 50, 900, 600))
        self.assertEqual(study.cue, row["cue"])
        self.assertEqual([w.key for w in study.pictures], ["picture-4", "picture-2"])
        study.pictures[0].box = (775, 50, 225, 600)
        study.photos([self.pic], slots=plan["slots"], ids=["east", "west"])
        svg = self.root / "svg_output/01_view.svg"
        slide.save(svg)
        self.assertEqual([g.get("id") for g in ET.parse(svg).findall("{*}g")], ["west", "east"])
        xml, *_ = convert_svg_to_slide_shapes(svg, resource_root=self.root, native_objects=True)
        west, east = ET.fromstring(xml).findall(".//{*}pic")
        self.assertEqual(west.find(".//{*}srcRect").get("r"), "60000")
        self.assertEqual(east.find(".//{*}srcRect").get("l"), "75000")
        self.assertEqual(east.find(".//{*}prstGeom").get("prst"), "ellipse")

    def test_family_search_and_content_free_previews(self) -> None:
        path = self._panorama_file()
        shared = read_catalog(path)[0]
        flat = dict(shared, page=1, panorama=False, picture_slots=[1])
        other = dict(shared, page=2, family="collage")
        path.write_text(json.dumps([flat, other, shared]), encoding="utf-8")
        flags = ["--catalog", str(path), "--family", "panorama"]
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(recall([*flags, "--list"]), 0)
        self.assertEqual([r["page"] for r in json.loads(out.getvalue())], [1, 4])
        list_preview = self.root / "family_list.svg"
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(recall([*flags, "--list", "--preview", str(list_preview)]), 0)
        self.assertEqual([r["page"] for r in json.loads(out.getvalue())], [1, 4])
        self.assertEqual(len(ET.parse(list_preview).findall("{*}svg")), 2)
        with redirect_stderr(StringIO()):
            self.assertEqual(recall(["--catalog", str(path), "--list", "--preview",
                                     str(self.root / "unfiltered.svg")]), 1)
        preview = self.root / "contact.svg"
        query = [*flags, "--job", "overview", "--items", "1", "--aspects", "16:9", "--preview", str(preview)]
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(recall(query), 0)
        refs = json.loads(out.getvalue())[0]["references"]
        self.assertEqual([r["page"] for r in refs], [4, 1])
        self.assertEqual((refs[0]["photo_inputs"], refs[0]["picture_windows"]), (1, 2))
        self.assertEqual(refs[0]["cue"], shared["cue"])
        tree = ET.parse(preview)
        self.assertEqual(len(tree.findall("{*}svg")), 2)
        self.assertIsNotNone(tree.find(".//{*}ellipse"))
        self.assertFalse(tree.findall(".//{*}image"))
        labels = [el.text for el in tree.findall("{*}text")]
        self.assertIn(f"{path.name.removesuffix('.regions.json')}:4", labels[0])
        self.assertIn("panorama", labels[0])
        before = preview.read_bytes()
        with redirect_stderr(StringIO()):
            self.assertEqual(recall(query), 1)
        self.assertEqual(preview.read_bytes(), before)
        absent = self.root / "absent.svg"
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            self.assertEqual(recall([*flags, "--job", "metrics", "--items", "3", "--preview", str(absent)]), 0)
        option = json.loads(out.getvalue())[0]
        self.assertEqual(option["references"], [])
        self.assertTrue(option["design_test"])
        self.assertIn("Preview skipped", err.getvalue())
        self.assertFalse(absent.exists())
        for size in (["1", "1"], ["900", "600"]):
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(recall(["--catalog", str(path), "--page", "4", "--frame", "0", "0",
                                         *size, "--aspects", "3:2"]), 0)
            crops = json.loads(out.getvalue())["binding"]["crops"]
            self.assertEqual(crops["picture-2"], [0, 0, .4, 1])
            self.assertEqual(crops["picture-4"], [.6, 0, .4, 1])

    def test_panorama_guards_and_demo_use_the_same_slot_contract(self) -> None:
        from composition_recall import panorama_crops
        from photo_layout_demo import _study_plan, build_parser

        path = self._panorama_file()
        slide = Slide(project_path=self.root)
        study = slide.study(path, page=4, frame=slide.canvas)
        before = slide.render()
        for options in ({"focal": (1.1, 0)}, {"crop": (0, 0, 1, 1)}, {"ids": ["left"]}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                study.photos(self.pic, **(options if "ids" in options else dict(group="both", **options)))
        with self.assertRaises(ValueError):
            study.photos([self.pic, self.other], group="both")
        with self.assertRaises(ValueError):
            panorama_crops({"first": (0, 0, -2, 1)}, (3, 2))
        with self.assertRaises(ValueError):
            panorama_crops({"first": (0, 0, 1, 1)}, (1e-320, 1))
        self.assertEqual(before, slide.render())
        with patch("composition_recall._STUDIES", self.root):
            args = build_parser().parse_args(["--layout", "study", "--catalog", path.name, "--page", "4",
                                              "--auto-slots", "--focal", "0", "1", str(self.pic)])
            layers, _ = _study_plan(args)
        self.assertEqual([t[:2] for t in layers], [("picture-2", 0), ("picture-4", 0)])
        self.assertAlmostEqual(layers[1][-1]["crop"][0], .6)
        self.assertGreater(layers[1][-1]["crop"][1], 0)
        original = read_catalog(path)[0]
        for change in ({"picture_slots": [0, 2]}, {"picture_slots": [2, 5]}, {"picture_slots": [2, 2]},
                       {"picture_slots": [2]}, {"picture_slots": [True, 2]}, {"panorama": "yes"},
                       {"cue": "not\na description"}, {"family": "unknown"}):
            path.write_text(json.dumps([dict(original, **change)]), encoding="utf-8")
            with self.subTest(change=change), self.assertRaises(ValueError):
                read_catalog(path)

    def test_repeated_subject_crops_independently_and_reserves_only_selected_windows(self) -> None:
        from photo_layout_demo import _study_plan, build_parser

        path = self._panorama_file()
        row = dict(read_catalog(path)[0], family="focus", panorama=False, picture_slots=[2, 3, 4],
                   picture_sources=[1, 1, 2])
        # A decorative backing crosses the reserved area, but none of the selected pictures does.
        row["regions"][0] = ["picture", 0, 0, 980, 900]
        path.write_text(json.dumps([row]), encoding="utf-8")
        other = dict(row, page=1, picture_slots=[1, 2, 3])
        refs = reference_candidates([other, row], "overview", 1, 2, reserve=(.45, .2, .1, .6))
        self.assertEqual([r["page"] for r in refs], [4, 1])
        plan = catalog_picture_fit(row, [1.5, .5], reorder=True)
        self.assertEqual(plan["slots"], [2, 3, 4])
        self.assertEqual(plan["picture_sources"], [1, 1, 2])
        self.assertEqual(plan["box_retained"], [.4, .8333])
        self.assertIsNone(catalog_picture_fit(row, [1.5, 1.5, .5]))
        s = Slide(project_path=self.root)
        study = s.study(path, page=4, frame=(0, 0, 900, 600))
        self.assertEqual(study.photo_inputs, 2)
        with self.assertRaises(ValueError):
            study.photos([self.pic], group="index")
        targets = study.photos([self.pic, self.other], group="index", slots=plan["slots"])
        self.assertEqual(len(targets), 3)
        photos = ET.fromstring(s.render()).findall(".//{*}image")
        self.assertEqual([Path(p.get("href")).name for p in photos], ["wide.png", "wide.png", "portrait.jpg"])
        args = build_parser().parse_args(["--layout", "study", "--catalog", str(path), "--page", "4",
                                          "--auto-slots", str(self.pic), str(self.other)])
        layers, _ = _study_plan(args)
        self.assertEqual([layer[1] for layer in layers], [0, 0, 1])
        for bad in ([1, 3, 3], [0, 1, 2], [1, 2], [1, False, 2]):
            path.write_text(json.dumps([dict(row, picture_sources=bad)]), encoding="utf-8")
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                read_catalog(path)

    def test_study_photos_supports_per_slot_focals_and_off_canvas_morph_staging(self) -> None:
        from svg_quality_checker import SVGQualityChecker

        path = self._panorama_file()
        row = dict(read_catalog(path)[0], family="collage", panorama=False, picture_slots=[2, 4])
        path.write_text(json.dumps([row]), encoding="utf-8")
        # Shift right so picture-2 (u=0.0..0.4 -> x=700..1180) is on-canvas and picture-4 (u=0.6..1.0 -> x=1420..1900) is wholly off-canvas.
        slide = Slide(project_path=self.root)
        study = slide.study(path, page=4, frame=(700, 100, 1200, 500))
        with self.assertRaises(ValueError):
            study.photos([self.pic, self.other], ids=["a", "b"], focal=(0.5, 0.5), focals=[(0.2, 0.5), None])
        with self.assertRaises(ValueError):
            study.photos([self.pic, self.other], ids=["a", "b"], focals=[(0.2, 0.5)])
        with self.assertRaises(ValueError):
            study.photos([self.pic, self.other], ids=["a", "b"], morph_staging="yes")
        study.photos([self.pic, self.other], ids=["on-slot", "off-slot"],
                     focals=[(0.8, 0.5), (0.2, 0.3)], morph_staging=True)
        out = self.root / "svg_output" / "01_staged.svg"
        slide.save(out)
        root = ET.fromstring(out.read_text(encoding="utf-8"))
        groups = {g.get("id"): g for g in root.findall("./{*}g")}
        self.assertIsNone(groups["on-slot"].get("data-pptx-morph-staging"))
        self.assertEqual(groups["off-slot"].get("data-pptx-morph-staging"), "true")
        self.assertEqual(groups["on-slot"].find("./{*}svg").get("viewBox"), "0.288 0 0.64 1")
        checker = SVGQualityChecker(quick_generate=True, canonical_authoring=True)
        self.assertEqual(checker.check_file(str(out))["errors"], [])

        # Panorama study rejects per-window focals, and wholly off-canvas single group honors morph_staging=True.
        pano = self._panorama_file()
        s2 = Slide(project_path=self.root)
        st2 = s2.study(pano, page=4, frame=(0, -800, 1280, 720))
        with self.assertRaises(ValueError):
            st2.photos(self.pic, group="staged", focals=[(0.5, 0.5), (0.5, 0.5)])
        st2.photos(self.pic, group="staged", morph_staging=True)
        root2 = ET.fromstring(s2.render())
        self.assertEqual(root2.find("./{*}g[@id='staged']").get("data-pptx-morph-staging"), "true")

    def test_study_cycle_moves_identity_and_crop_in_reading_order_but_paints_back_to_front(self) -> None:
        items = [
            dict(id=f"item-{i}", file=self.pic if i % 2 else self.other, focal=(.08 * i, .12 * i), label=f"View {i}")
            for i in range(6)
        ]
        original = deepcopy(items)
        for handle, slots, step, active, paint in (
            ("studio:391", [1, 2, 3, 4, 5, 6], 8, 2, [2, 3, 4, 5, 0, 1]),
            ("studio:113", [2, 4, 6, 5, 3], -1, 1, [4, 3, 0, 2, 1]),
        ):
            with self.subTest(handle=handle):
                slide = Slide(project_path=self.root)
                study = slide.study(handle)
                state = study.cycle(items[:len(slots)], step=step)
                rotated = [items[(i + step) % len(slots)] for i in range(len(slots))]
                self.assertEqual(state.active, items[active])
                self.assertEqual(state.ids, tuple(item["id"] for item in rotated))
                self.assertEqual(state.files, tuple(item["file"] for item in rotated))
                self.assertEqual([box for _, box in state.targets], [study.slots[f"picture-{n}"].box for n in slots])
                groups = ET.fromstring(slide.render()).findall("{*}g")
                self.assertEqual([g.get("id") for g in groups], [items[i]["id"] for i in paint])
                for group, index in zip(groups, paint):
                    image = group.find(".//{*}image")
                    self.assertEqual(Path(image.get("href")).name, items[index]["file"].name)
                    self.assertIsNotNone(image.get("clip-path"))
                    u, v, w, h = map(float, group.find("{*}svg").get("viewBox").split())
                    fx, fy = items[index]["focal"]
                    self.assertAlmostEqual(u, fx * (1 - w))
                    self.assertAlmostEqual(v, fy * (1 - h))
        self.assertEqual(items, original)

    def test_study_cycle_keeps_the_foreground_independent_and_protects_the_moving_subject(self) -> None:
        slide = Slide(project_path=self.root)
        study = slide.study("studio:453")
        items = [
            dict(id="west", file=self.pic, keep=(.1, .44, .04, .04)),
            dict(id="east", image=self.other, focal=(.3, .6)),
        ]
        state = study.cycle(items, step=1, active_slot=2)
        self.assertEqual(state.active, items[0])
        self.assertEqual(state.files, (self.other, self.pic))
        study.slots["picture-3"].box = (0, 490, 1280, 216)
        study.photos(self.pic, slots=[3], group="foreground")
        groups = ET.fromstring(slide.render()).findall("{*}g")
        self.assertEqual([g.get("id") for g in groups], ["east", "west", "foreground"])
        self.assertEqual(groups[2].get("data-pptx-bounds"), "0 490 1280 216")
        u, v, w, h = map(float, groups[1].find("{*}svg").get("viewBox").split())
        self.assertLessEqual(u, .1)
        self.assertGreaterEqual(u + w, .14)
        self.assertLessEqual(v, .44)
        self.assertGreaterEqual(v + h, .48)

    def test_study_cycle_rejects_invalid_bindings_without_partial_groups(self) -> None:
        slide = Slide(project_path=self.root)
        study = slide.study("studio:453")
        before = slide.render()
        a, b = dict(id="a", file=self.pic), dict(id="b", file=self.other)
        for items, options in (
            ([a], {}), ([a, a], {}), ([a, {"id": "b"}], {}), ([a, {"file": self.pic}], {}),
            ([a, dict(b, image=self.pic)], {}), ([a, dict(b, focal=(.2, .4))], {"focal": (.4, .4)}),
            ([a, b], {"active_slot": 0}), ([a, b], {"active_slot": True}), ([a, b], {"active_slot": 3}),
            ([a, b], {"step": .5}), ([a, b], {"slots": [1, 1]}),
            ([a, dict(b, focal=(.2, .4), keep=(.1, .1, .2, .2))], {}),
        ):
            with self.subTest(items=items, options=options), self.assertRaises(ValueError):
                study.cycle(items, **options)
        for handle in ("studio:101", "studio:307", "studio:454"):
            unsupported = slide.study(handle)
            with self.subTest(handle=handle), self.assertRaises(ValueError):
                unsupported.cycle([dict(id=f"item-{i}", file=self.pic) for i in range(len(unsupported.pictures))])
        with self.assertRaises(FileNotFoundError):
            study.cycle([a, dict(b, file="missing.png")])
        self.assertEqual(slide.render(), before)
        self.assertEqual(study.cycle([a, b]).active, a)

    def test_study_handle_shorthand_resolves_builtin_catalogs_and_defaults_canvas(self) -> None:
        for handle, expected_family, expected_min_pics in (
            ("studio:307", "panorama", 4),
            ("C077", None, 4),
            ("B485", None, 8),
        ):
            with self.subTest(handle=handle):
                slide = Slide(project_path=self.root)
                study = slide.study(handle)
                self.assertEqual(study.family, expected_family)
                self.assertGreaterEqual(len(study.pictures), expected_min_pics)
        with self.assertRaises(ValueError):
            Slide(project_path=self.root).study("studio:307", page=307)
        with self.assertRaises(ValueError):
            Slide(project_path=self.root).study("studio.regions.json")

    def _recall_json(self, *args):
        with patch("composition_recall._STUDIES", self.root / "empty_local"), redirect_stdout(StringIO()) as out:
            self.assertEqual(recall(list(args)), 0)
        return json.loads(out.getvalue())

    def test_preview_prefers_native_renderer_and_preserves_page_scale_and_json(self) -> None:
        args = ("--page", "studio:145", "--frame", "0", "0", "1280", "720")
        svg = self.root / "native.svg"
        png = self.root / "native.png"

        def render(payload, out, size, scale, bg):
            self.assertEqual(payload, svg.read_bytes())
            self.assertEqual((size, scale, bg), ((480, 310), 2, None))
            Image.new("RGB", (960, 620), "red").save(out)

        with patch("svg_draft._render_png", side_effect=render) as raster, \
                patch("composition_recall._pillow_preview") as fallback, redirect_stderr(StringIO()) as err:
            page = self._recall_json(*args, "--preview", str(svg))
            self.assertEqual(self._recall_json(*args, "--preview", str(png)), page)
        raster.assert_called_once()
        fallback.assert_not_called()
        self.assertEqual(err.getvalue(), "")
        with Image.open(png) as image:
            self.assertEqual(image.size, (960, 620))
            self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))

    def test_pillow_preview_preserves_catalog_curves_gaps_bars_and_labels(self) -> None:
        from composition_recall import _BUILTIN_STUDIES, _preview

        rows = []
        for name, pages in (("studio", (145, 271, 391, 413)), ("creative", (3,)), ("business", (31,))):
            catalog = {r["page"]: r for r in read_catalog(_BUILTIN_STUDIES / f"{name}.regions.json")}
            rows.extend(catalog[page] for page in pages)
        target = self.root / "sheet.png"
        missing = RuntimeError("Install rsvg-convert or cairosvg with Cairo to preview SVG fragments")
        with patch("svg_draft._render_png", side_effect=missing), redirect_stderr(StringIO()) as err:
            _preview(target, rows, None)
        self.assertEqual(len(err.getvalue().splitlines()), 1)
        self.assertRegex(err.getvalue(), "Pillow.*rsvg-convert.*cairosvg")
        with Image.open(target) as image:
            self.assertEqual((image.format, image.size), ("PNG", (1440, 620)))
            self.assertEqual(image.getpixel((0, 0)), (244, 242, 236))
            self.assertEqual(image.getpixel((54, 112)), (195, 85, 42))
            # The narrow bar picks up a little white from the Lanczos filter.
            for channel, expected in zip(image.getpixel((54, 78)), (29, 48, 44)):
                self.assertAlmostEqual(channel, expected, delta=3)
            # Check on both sides of each contour, including the radial hubs and winding band.
            for i, (inside, outside) in enumerate((
                ((226, 60), (265, 35)), ((145, 140), (40, 150)), ((218, 140), (115, 140)),
                ((132, 80), (132, 165)), ((404, 120), (290, 120)), ((204, 112), (270, 112)),
            )):
                x, y = i % 3 * 480, i // 3 * 310
                with self.subTest(card=i):
                    self.assertEqual(image.getpixel((x + inside[0], y + inside[1])), (23, 114, 109))
                    self.assertEqual(image.getpixel((x + outside[0], y + outside[1])), (255, 255, 255))
                    label = image.crop((x + 10, y + 274, x + 450, y + 304))
                    self.assertLess(label.getextrema()[0][0], 100)

    def test_sample_studio_studies_preserves_studio_representation_under_small_sample(self) -> None:
        from composition_recall import _load_discovered_catalogs, sample_studio_studies

        catalog = _load_discovered_catalogs()
        for role in ("cover", "toc", "section", "ending"):
            for seed in (1, 7, 19, 42, 99):
                picks = sample_studio_studies(catalog, count=4, role=role, seed=seed)
                studio_count = sum(1 for row, _, _ in picks if row.get("_builtin_studio"))
                with self.subTest(role=role, tone=None, seed=seed):
                    self.assertGreaterEqual(studio_count, 2, [row.get("page") for row, _, _ in picks])
        for role, min_st in (("cover", 1), ("section", 2), ("ending", 1)):
            for seed in (1, 7, 19, 42, 99):
                picks = sample_studio_studies(catalog, count=4, role=role, tone="restrained", seed=seed)
                studio_count = sum(1 for row, _, _ in picks if row.get("_builtin_studio"))
                with self.subTest(role=role, tone="restrained", seed=seed):
                    self.assertGreaterEqual(studio_count, min_st, [row.get("page") for row, _, _ in picks])

    def test_preview_font_uses_only_local_sources_and_legacy_pillow_default(self) -> None:
        from composition_recall import _preview_font

        cached = self.root / "inter.ttf"
        with patch("PIL.ImageFont.truetype", side_effect=[OSError, OSError, OSError, "cached"]) as load, \
                patch("font_assets.get_cached_font_path", return_value=cached) as lookup:
            self.assertEqual(_preview_font(26), "cached")
            lookup.assert_called_once_with("Inter", allow_download=False)
            self.assertEqual(load.call_args.args, (cached, 26))
        with patch("PIL.ImageFont.truetype", side_effect=OSError), \
                patch("font_assets.get_cached_font_path", return_value=None), \
                patch("PIL.ImageFont.load_default", side_effect=[TypeError, "bitmap"]):
            self.assertEqual(_preview_font(26), "bitmap")

    def test_pillow_preview_primitives_smooth_curves_and_compound_fill(self) -> None:
        from composition_recall import _pillow_preview

        root = ET.fromstring("""
        <svg width="480" height="310"><rect fill="#F4F2EC"/>
          <svg x="10" y="10" width="460" height="260" viewBox="0 0 460 260">
            <rect width="460" height="260" fill="white"/>
            <rect width="80" height="80" rx="40" ry="20" fill="red"/>
            <circle cx="130" cy="40" r="38" fill="red"/>
            <ellipse cx="220" cy="40" rx="40" ry="20" fill="red"/>
            <polygon points="270,80 310,0 350,80" fill="red"/>
            <polyline points="360,80 400,0 440,80" fill="red" stroke="blue" stroke-width="2"/>
            <path fill="red" d="m0 130 c0 -60 40 -60 40 0 s40 60 40 0 v50 H0 z"/>
            <path fill="red" d="M90 130 Q110 50 130 130 T170 130 L170 180 h-80 Z"/>
            <path fill="red" d="M180 130 a40 30 0 1 1 80 0 A40 30 0 1 1 180 130Z"/>
            <rect x="270" y="100" width="80" height="80" fill="blue"/>
            <path fill="red" fill-rule="evenodd" d="M270 100h80v80h-80z m20 20h40v40h-40z"/>
            <path fill="red" d="M360 100h80v80h-80z M380 120v40h40v-40z"/>
            <path fill="red" d="M360 190h80v60h-80z M380 200h40v40h-40z"/>
          </svg>
          <text x="10" y="292" font-size="13" fill="black">Test</text>
        </svg>""")
        with Image.open(BytesIO(_pillow_preview(root))) as image:
            card = image.crop((10, 10, 470, 270))
            for point in ((40, 40), (130, 40), (220, 40), (310, 40), (400, 40),
                          (20, 110), (110, 110), (220, 110), (280, 140), (370, 140), (400, 220)):
                self.assertEqual(card.getpixel(point), (255, 0, 0), point)
            for point in ((4, 4), (96, 6), (220, 8), (276, 12), (366, 12),
                          (60, 150), (150, 150), (186, 104), (400, 140)):
                self.assertEqual(card.getpixel(point), (255, 255, 255), point)
            self.assertEqual(card.getpixel((310, 140)), (0, 0, 255))

    def test_preview_uses_guarded_svg_sibling_only_if_pillow_also_fails(self) -> None:
        args = ("--page", "studio:391", "--frame", "0", "0", "1280", "720")
        png = self.root / "fallback.png"
        svg = png.with_suffix(".svg")
        missing = RuntimeError("Install rsvg-convert or cairosvg with Cairo to preview SVG fragments")
        with patch("svg_draft._render_png", side_effect=missing):
            with patch.dict(sys.modules, {"PIL": None}), redirect_stderr(StringIO()) as err:
                page = self._recall_json(*args, "--preview", str(png))
            self.assertEqual(page["page"], 391)
            self.assertFalse(png.exists())
            self.assertIn(str(svg), err.getvalue())
            self.assertEqual(len(err.getvalue().splitlines()), 1)
            self.assertIn("studio:391", ET.parse(svg).findtext("{*}text"))
            before = svg.read_bytes()
            with patch("PIL.Image.new", side_effect=OSError("Pillow failed")), \
                    redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                other = self.root / "other.png"
                self.assertEqual(recall([*args, "--preview", str(other)]), 0)
                self.assertEqual(other.with_suffix(".svg").read_bytes(), before)
                self.assertEqual(recall([*args, "--preview", str(png)]), 1)
                self.assertEqual(svg.read_bytes(), before)
                link = self.root / "linked.svg"
                try:
                    link.symlink_to(self.root / "missing.svg")
                except OSError:
                    self.skipTest("Symlinks unavailable")
                self.assertEqual(recall([*args, "--preview", str(link.with_suffix(".png"))]), 1)
                self.assertTrue(link.is_symlink())
                self.assertFalse(link.exists())

    def test_motion_recall_reports_main_slots_and_distinguishes_repeated_instances(self) -> None:
        for kind, expected in (
            ("carousel", {"studio:391": ([1, 2, 3, 4, 5, 6], 1), "studio:113": ([2, 4, 6, 5, 3], 6)}),
            ("focus-swap", {"studio:453": ([1, 2], 1)}),
            ("orbit", {"studio:454": ([1, 2, 3, 4, 5, 6], 1)}),
        ):
            with self.subTest(kind=kind):
                rows = self._recall_json("--motion", kind)
                self.assertEqual({r["handle"]: (r["main_slots"], r["active_slot"]) for r in rows}, expected)
                for row in rows:
                    self.assertEqual(row["motion"], kind)
                    self.assertTrue(row["asset_needs"])
                    self.assertIn("morph-pairs", row["tool_hint"])
                    if kind == "orbit":
                        self.assertEqual(row["photo_inputs"], 5)
                        self.assertEqual(row["picture_sources"], [1, 1, 2, 3, 4, 5])
                        self.assertIn("study.photos", row["tool_hint"])
                        self.assertNotIn("study.cycle", row["tool_hint"])
                    else:
                        self.assertIn("study.cycle", row["tool_hint"])
                    if kind == "focus-swap":
                        self.assertIn("slots=[3]", row["tool_hint"])
                        self.assertTrue(any("foreground" in need for need in row["asset_needs"]))
        five = self._recall_json("--motion", "carousel", "--images", "5")
        self.assertEqual([r["handle"] for r in five], ["studio:113"])
        with redirect_stderr(StringIO()):
            self.assertEqual(recall(["--motion", "carousel", "--sample"]), 1)

    def test_motion_metadata_does_not_change_job_list_or_seeded_sample(self) -> None:
        refs = self._recall_json("--job", "collection", "--items", "6", "--images", "6")[0]["references"]
        self.assertEqual([r["handle"] for r in refs], ["studio:145", "studio:413", "studio:320"])
        path = _SCRIPTS.parent / "templates/compositions/studio.regions.json"
        rows = json.loads(path.read_text(encoding="utf-8"))
        for row in rows:
            row.pop("motion", None)
        (self.root / path.name).write_text(json.dumps(rows), encoding="utf-8")
        for query in (("--job", "collection", "--items", "6"), ("--list",), ("--sample", "6", "--seed", "7")):
            args = ("--catalog", path.name, "--images", "6", *query)
            with self.subTest(query=query):
                actual = self._recall_json(*args)
                with patch("composition_recall._BUILTIN_STUDIES", self.root):
                    self.assertEqual(actual, self._recall_json(*args))

    def test_motion_metadata_rejects_invalid_slots_and_unknown_kinds(self) -> None:
        path = self._study_file()
        row = dict(read_catalog(path)[0], picture_slots=[3, 2])
        for motion in ({"kind": "unknown"}, {"kind": "carousel", "active_slot": 1},
                       {"kind": "carousel", "main_slots": [3, 3]}, {"kind": "carousel", "main_slots": [2, 3]}):
            path.write_text(json.dumps([dict(row, motion=motion)]), encoding="utf-8")
            with self.subTest(motion=motion), self.assertRaises(ValueError):
                read_catalog(path)

    def test_method_browsing_preserves_all_original_pages_and_groups(self) -> None:
        from composition_methods import browse_methods

        rows = [row for name in ("business", "creative")
                for row in read_catalog(_SCRIPTS.parent / f"templates/compositions/{name}.regions.json")]
        methods = self._recall_json("--methods")
        self.assertEqual(len(methods), 32)
        self.assertEqual(sum(m["studies"] for m in methods), len(rows))
        self.assertEqual(sum(m["featured_groups"] for m in methods), 125)
        self.assertEqual(len({row["study_id"] for row in rows}), 753)
        groups = [g for m in methods for g in browse_methods(rows, m["method"])]
        self.assertEqual(len(groups), 186)
        self.assertEqual(sum(bool(g.get("featured")) for g in groups), 125)
        self.assertEqual({g["study_id"] for g in groups}, {r["study_group"] for r in rows})
        self.assertEqual(sum(bool(r.get("boundary_case")) for r in rows), 32)
        self.assertTrue(all(row["cue"] and len(row["cue"]) <= 160 for row in rows))
        group = self._recall_json("--list", "--group", "c034")
        self.assertEqual([r["study_id"] for r in group], ["C034", "C035", "C036"])
        self.assertEqual([r["photo_inputs"] for r in group], [4, 5, 6])
        self.assertEqual({r["method"] for r in group}, {"grouped-evidence"})
        self.assertTrue(all(r.get("featured") for r in group))
        scoped = self._recall_json("--list", "--method", "split-focus", "--catalog", "creative.regions.json")
        self.assertTrue(any(r["study_group"] == "B452" for r in scoped))
        self.assertTrue(all(r["catalog"] == "creative.regions.json" for r in scoped))

    def test_group_level_competition_featured_pool_and_ranking_fixes(self) -> None:
        refs = self._recall_json("--job", "channels", "--items", "4")[0]["references"]
        self.assertEqual([r["study_id"] for r in refs], ["C033", "C034", "C037"])
        refs = self._recall_json("--job", "channels", "--items", "4", "--images", "5",
                                 "--method", "grouped-evidence")[0]["references"]
        self.assertEqual(refs[0]["study_id"], "C035")
        self.assertEqual(refs[0]["study_group"], "C034")

        # Group-level competition: each study_group submits its best variant first within a tier.
        # Comparable aspect retention (0.80 vs 1.00) diversifies across distinct groups; severe crop
        # loss (>0.35 gap) or --reserve collision never crowds out clean same-group variants.
        def candidate(page, group, x, width):
            return dict(job="collection", items=1, images=1, charts=0, page=page, study_group=group,
                        regions=[["picture", x, 0, width, 500]], objects={}, canvas_px=[1000, 1000])

        rows = [candidate(3, "a", 0, 500), candidate(2, "a", 0, 500), candidate(1, "a", 0, 500),
                candidate(4, "b", 500, 500), candidate(5, "c", 600, 400)]
        def order(pool=rows, **options):
            return [r["page"] for r in reference_candidates(pool, "collection", 1, 1, **options)]

        self.assertEqual(order(), [1, 4, 5])
        self.assertEqual(order(aspects=[1]), [1, 4, 5])
        self.assertEqual(order(reserve=(.8, 0, .1, .1)), [1, 2, 3])
        severe_rows = [*rows[:4], candidate(5, "c", 600, 150)]  # 0.30 retained (0.70 drop > 0.35)
        self.assertEqual(order(severe_rows, aspects=[1]), [1, 4, 2])

        # Real built-in queries no longer let one study_group hog all 3 recommendation slots.
        for job, items, images in (("team", 4, 4), ("proof", 7, 7), ("geography", 3, 2)):
            with self.subTest(job=job, items=items, images=images):
                q_refs = self._recall_json(
                    "--job", job, "--items", str(items), "--images", str(images), "--role", "content",
                )[0]["references"]
                groups = [r["study_group"] for r in q_refs if r.get("study_group")]
                self.assertEqual(len(groups), len(set(groups)))

        # Positive --images ranks by actual bindable photo_inputs (never letting 0-photo or 1-pic
        # ornament slides outrank real matching photo compositions).
        proc = self._recall_json("--job", "process", "--items", "5", "--images", "5")[0]["references"]
        self.assertEqual(proc[0]["photo_inputs"], 5)
        self.assertNotIn("B346", {r.get("study_id") for r in proc})
        rev4 = self._recall_json("--job", "review", "--items", "4", "--images", "4")[0]["references"]
        self.assertEqual(rev4[0]["photo_inputs"], 4)
        self.assertNotEqual(rev4[0].get("study_id"), "B032")

        # Default featured pool excludes pure-text box grids (B008/B107/B346), while --all,
        # explicit --method, --page, and s.study() retain full access to all 753 indexed studies.
        rev0 = self._recall_json("--job", "review", "--items", "3", "--images", "0")[0]["references"]
        self.assertTrue(all(r.get("featured") for r in rev0))
        self.assertTrue({"B008", "B011", "B014"}.isdisjoint({r.get("study_id") for r in rev0}))
        rev_all = self._recall_json("--job", "review", "--items", "3", "--images", "0", "--all")[0]["references"]
        self.assertTrue(any(not r.get("featured") for r in rev_all))
        peer_refs = self._recall_json(
            "--job", "review", "--items", "3", "--images", "0", "--method", "peer-rhythm",
        )[0]["references"]
        self.assertTrue(peer_refs and all(r["method"] == "peer-rhythm" for r in peer_refs))
        b008_page = self._recall_json("--page", "B008", "--frame", "0", "0", "1280", "720")
        self.assertEqual(b008_page["study_id"], "B008")
        self.assertTrue(Slide(project_path=self.root).study("B008").texts)

        # --reserve penalizes pure-text matrices overlapping requested copy space (even under --all),
        # while chart/visual layouts with clear copy zones rank first.
        met_res = self._recall_json(
            "--job", "metrics", "--items", "4", "--images", "0", "--reserve", ".7", "0", ".3", "1", "--all",
        )[0]["references"]
        self.assertNotEqual(met_res[0].get("study_id"), "B107")
        self.assertGreater(met_res[0]["charts"], 0)

        # Picture-style --technique prefers usable picture_treatments even when --images is omitted.
        sh_refs = self._recall_json("--job", "compare", "--items", "2", "--technique", "shadow")[0]["references"]
        self.assertTrue(all("shadow" in r["picture_treatments"] for r in sh_refs))

        # Invalid --all usages fail cleanly.
        for bad in (
            ["--list", "--all"],
            ["--methods", "--all"],
            ["--page", "B008", "--frame", "0", "0", "1280", "720", "--all"],
            ["--job", "review", "--items", "3", "--no-local", "--all"],
        ):
            with self.subTest(bad=bad), redirect_stderr(StringIO()):
                self.assertEqual(recall(bad), 1)

    def test_featured_default_pool_preserves_full_visual_and_data_capability_coverage(self) -> None:
        from composition_recall import _for_inputs, _linked_treatments, _load_discovered_catalogs

        with patch("composition_recall._STUDIES", self.root / "empty_local"):
            all_rows = _load_discovered_catalogs()
        default_pool = [r for r in all_rows if "_method_order" not in r or r.get("featured")]
        self.assertLess(len(default_pool), 520)

        # 100% preservation of bindable (job, 1..6 photo_inputs), linked picture treatments, and chart counts.
        def bindable_keys(pool):
            return {
                (r["job"], k)
                for r in pool
                for k in range(1, 7)
                if catalog_picture_fit(_for_inputs(r, k), [1.5] * k) is not None
            }

        self.assertEqual(bindable_keys(default_pool), bindable_keys(all_rows))
        self.assertEqual(
            {(r["job"], t) for r in default_pool for t in _linked_treatments(r)},
            {(r["job"], t) for r in all_rows for t in _linked_treatments(r)},
        )
        self.assertEqual(
            {(r["job"], r["charts"]) for r in default_pool if r["charts"] > 0},
            {(r["job"], r["charts"]) for r in all_rows if r["charts"] > 0},
        )
        # Zero top-1 aspect-retention regression across representative aspect patterns.
        for job in RECIPES:
            for asp in ([16 / 9], [1.0], [9 / 16], [16 / 9, 16 / 9], [1.0, 1.0], [9 / 16, 9 / 16]):
                best_all = max(
                    (min(p["box_retained"]) for r in all_rows
                     if r["job"] == job and (p := catalog_picture_fit(_for_inputs(r, len(asp)), asp))),
                    default=None,
                )
                if best_all is None:
                    continue
                best_def = max(
                    (min(p["box_retained"]) for r in default_pool
                     if r["job"] == job and (p := catalog_picture_fit(_for_inputs(r, len(asp)), asp))),
                    default=None,
                )
                self.assertIsNotNone(best_def, (job, asp))
                self.assertLessEqual(best_all - best_def, 0.001, (job, asp))

    def test_same_named_catalog_does_not_inherit_method_or_windows(self) -> None:
        local = self.root / "creative.regions.json"
        row = dict(page=61, job="lead", items=1, images=1, charts=0, objects={},
                   regions=[["picture", 0, 0, 800, 800]], cue="Local composition.", featured=True)
        local.write_text(json.dumps([row]), encoding="utf-8")
        with patch("composition_recall._STUDIES", self.root), redirect_stdout(StringIO()) as out:
            self.assertEqual(recall(["--list", "--catalog", local.name]), 0)
        entry, = json.loads(out.getvalue())
        self.assertEqual(entry["cue"], row["cue"])
        self.assertNotIn("method", entry)
        self.assertNotIn("featured", entry)
        self.assertNotIn("foreground_slots", entry)
        self.assertEqual(self._recall_json("--methods", "--catalog", str(local)), [])

    def test_foreground_window_binding_and_layer_diagnostics(self) -> None:
        from photo_layout_demo import _study_plan, build_parser

        query = ["--catalog", "creative.regions.json", "--page", "61", "--frame", "0", "0", "1280", "720"]
        original = self._recall_json(*query)
        self.assertEqual(original["picture_slots"], [1])
        self.assertEqual(original["foreground_slots"], [4, 3, 2, 5])
        self.assertEqual(original["photo_inputs"], 1)
        for flags in (["--images", "4"], ["--aspects", "1", "1", "1", "1"]):
            foreground = self._recall_json(*query, *flags)
            self.assertEqual(foreground["picture_slots"], [4, 3, 2, 5])
            self.assertEqual(foreground["boxes"], original["boxes"])
            self.assertEqual(foreground["photo_inputs"], 4)
        lead = self._recall_json("--job", "lead", "--items", "3", "--images", "3")[0]["references"][0]
        self.assertEqual((lead["catalog"], lead["page"]), ("studio.regions.json", 123))
        refs = self._recall_json("--job", "lead", "--method", "crossing-windows",
                                 "--items", "3", "--images", "5")[0]["references"]
        self.assertEqual((refs[0]["study_id"], refs[0]["photo_inputs"]), ("C062", 5))
        self.assertEqual(next(r for r in refs if r["study_id"] == "C061")["picture_treatments"], [])
        pair = self._recall_json("--list", "--group", "C110")[0]
        self.assertEqual((pair["picture_regions"], pair["overlapping_pairs"]), (32, 16))
        files = [self.pic, self.other, self.pic, self.other]
        slide = Slide(project_path=self.root)
        study = slide.study("creative.regions.json", page=61, frame=slide.canvas)
        self.assertEqual(study.study_group, "C060")
        study.photos(files, ids=["first", "second", "third", "fourth"])
        groups = ET.fromstring(slide.render()).findall("{*}g")
        self.assertEqual([g.get("id") for g in groups], ["third", "second", "first", "fourth"])
        args = build_parser().parse_args(["--layout", "study", *query[:4], "--auto-slots", *map(str, files)])
        layers, _ = _study_plan(args)
        self.assertEqual([layer[1] for layer in layers], [2, 1, 0, 3])

    def test_builtin_compositions_recall_and_local_override(self) -> None:
        import composition_recall

        self.assertTrue((composition_recall._BUILTIN_STUDIES / "business.regions.json").is_file())
        self.assertTrue((composition_recall._BUILTIN_STUDIES / "creative.regions.json").is_file())

        empty_local = self.root / "empty_local"
        with patch("composition_recall._STUDIES", empty_local):
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(recall(["--job", "compare", "--items", "2", "--aspects", "1.5", "1.5"]), 0)
            result = json.loads(out.getvalue())[0]
            self.assertTrue(result.get("references"))
            ref = result["references"][0]
            self.assertIn(ref["catalog"], ("business.regions.json", "creative.regions.json"))
            s = Slide(project_path=self.root)
            study = s.study(ref["catalog"], page=ref["page"], frame=(64, 90, 1152, 544))
            self.assertTrue(study.pictures)

            with redirect_stdout(StringIO()) as out:
                self.assertEqual(
                    recall(["--page", str(ref["page"]), "--catalog", ref["catalog"],
                            "--frame", "64", "90", "1152", "544"]),
                    0,
                )
            scaled = json.loads(out.getvalue())
            self.assertEqual(scaled["page"], ref["page"])
            self.assertTrue(scaled["boxes"])

            with redirect_stdout(StringIO()) as out:
                self.assertEqual(recall(["--job", "compare", "--items", "2", "--no-local"]), 0)
            self.assertNotIn("references", json.loads(out.getvalue())[0])

        # Default merge: valid local file overrides same-named built-in; extra local merges with built-in.
        local_dir = self.root / "local_override"
        local_dir.mkdir()
        override_row = dict(
            page=999, job="compare", items=2, images=2, charts=0, objects={}, canvas_px=[1000, 500],
            regions=[["picture", 50, 100, 400, 300], ["picture", 550, 100, 400, 300], ["text", 50, 20, 900, 60]],
        )
        (local_dir / "business.regions.json").write_text(json.dumps([override_row]), encoding="utf-8")
        extra_row = dict(override_row, page=888, job="proof", items=1)
        (local_dir / "custom.regions.json").write_text(json.dumps([extra_row]), encoding="utf-8")
        with patch("composition_recall._STUDIES", local_dir):
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(recall(["--job", "proof", "--items", "1"]), 0)
            catalogs = {r["catalog"] for r in json.loads(out.getvalue())[0]["references"]}
            self.assertIn("custom.regions.json", catalogs)
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(recall(["--job", "compare", "--items", "2", "--catalog", "business.regions.json"]), 0)
            overridden = json.loads(out.getvalue())[0]["references"]
            self.assertEqual([r["page"] for r in overridden], [999])
            self.assertEqual(overridden[0]["catalog"], "business.regions.json")
            study = Slide(project_path=self.root).study("business.regions.json", page=999, frame=(0, 0, 1000, 500))
            self.assertEqual(len(study.pictures), 2)

        # Validate before overriding. The returned reference must work while the bad file is present.
        corrupt_dir = self.root / "corrupt_local"
        corrupt_dir.mkdir()
        builtin = self._study_file()
        invalid = [
            "{broken json", "[]", json.dumps([override_row, override_row]),
            json.dumps([dict(override_row, regions=[["picture", -5, 0, 0, 10]])]),
            json.dumps([dict(override_row, regions=[])]), json.dumps([dict(override_row, canvas_px=[1, 0])]),
            json.dumps([dict(override_row, picture_ids=None)]),
            json.dumps([dict(override_row, clips={"picture-3": "ellipse"})]),
            json.dumps([dict(override_row, design={"treatments": {"shadow": None}})]),
        ]
        with patch("composition_recall._STUDIES", corrupt_dir), \
                patch("composition_recall._BUILTIN_STUDIES", self.root), redirect_stderr(StringIO()) as err:
            for payload in invalid:
                (corrupt_dir / builtin.name).write_text(payload, encoding="utf-8")
                for args in ([], ["--catalog", builtin.name]):
                    with self.subTest(payload=payload, args=args), redirect_stdout(StringIO()) as out:
                        self.assertEqual(recall(["--job", "compare", "--items", "2", *args]), 0)
                        ref = json.loads(out.getvalue())[0]["references"][0]
                        self.assertEqual(Path(ref["catalog"]), builtin.resolve())
                        self.assertEqual(ref["page"], 21)
            self.assertIn(f"Skipping {builtin.name}", err.getvalue())
            for source in (builtin.name, ref["catalog"]):
                bound = Slide(project_path=self.root).study(source, page=21, frame=(64, 90, 1152, 544))
                self.assertTrue(bound.slots)
                with redirect_stdout(StringIO()):
                    self.assertEqual(recall(["--page", "21", "--catalog", source, "--frame", "0", "0", "10", "5"]), 0)

        # Explicit CWD relative paths (--catalog catalog.json / ./catalog.json / ./business.regions.json) win.
        cwd_dir = self.root / "cwd_test"
        cwd_dir.mkdir()
        cwd_cat = cwd_dir / "catalog.json"
        cwd_cat.write_text(json.dumps([override_row]), encoding="utf-8")
        cwd_shadow = cwd_dir / "business.regions.json"
        cwd_shadow.write_text(json.dumps([override_row]), encoding="utf-8")
        prev_cwd = os.getcwd()
        try:
            os.chdir(cwd_dir)
            for arg in ("catalog.json", "./catalog.json", "./business.regions.json"):
                with self.subTest(arg=arg), patch("composition_recall._STUDIES", empty_local), \
                        redirect_stdout(StringIO()) as out:
                    self.assertEqual(recall(["--job", "compare", "--items", "2", "--catalog", arg]), 0)
                ref = json.loads(out.getvalue())[0]["references"][0]
                self.assertEqual(ref["page"], 999)
                self.assertEqual(Path(ref["catalog"]), (cwd_dir / arg).resolve())
                bound = Slide(project_path=self.root).study(ref["catalog"], page=999, frame=(0, 0, 1000, 500))
                self.assertEqual(len(bound.pictures), 2)
        finally:
            os.chdir(prev_cwd)

    def test_recall_never_opens_presentations_or_appends_to_project_logs(self) -> None:
        self._source()
        with patch.object(Path, "read_text", side_effect=AssertionError("opened PPTX")), redirect_stderr(StringIO()):
            self.assertEqual(recall(["--job", "compare", "--items", "2", "--catalog", str(self.src)]), 1)
            with self.assertRaises(ValueError):
                read_catalog(self.src)
            with patch.object(Path, "resolve", return_value=self.src), self.assertRaises(ValueError):
                read_catalog(self.root / "alias.regions.json")
        log = self.root / "validation/workflow.log"
        log.parent.mkdir()
        log.write_bytes(b"previous run")
        subprocess.run(
            [sys.executable, "-B", str(_SCRIPTS / "composition_recall.py"), "--project", str(self.root),
             "--job", "compare", "--items", "2", "--no-local"],
            cwd=self.root, check=True, capture_output=True,
        )
        self.assertEqual(log.read_bytes(), b"previous run")

    def test_learn_cli_batch_inheritance_safety_and_readonly_recall(self) -> None:
        self._source()
        local_dir = self.root / "learned_local"
        local_dir.mkdir()

        # 1. Explicit `learn` skips hidden slides by default, strips all text, and leaves auto items=None.
        with patch("composition_recall._STUDIES", local_dir), redirect_stdout(StringIO()) as out:
            self.assertEqual(cli(["learn", str(self.src), "--name", "auto_demo"]), 0)
        summary = json.loads(out.getvalue())
        learned_path = local_dir / "auto_demo.regions.json"
        self.assertEqual(Path(summary["output"]), learned_path.resolve())
        self.assertEqual(summary["pages"], 1)
        self.assertEqual(summary["skipped_pages"], [{"page": 2, "reason": "hidden"}])
        raw = learned_path.read_text(encoding="utf-8")
        self.assertFalse(any(secret in raw for secret in ("One", "Sales", "Total", "Do not retain", ".png")))
        rows = read_catalog(learned_path)
        self.assertEqual([(r["page"], r["job"], r["items"]) for r in rows], [(1, "compare", None)])

        # --include-hidden learns hidden chart/table slide too.
        with patch("composition_recall._STUDIES", local_dir), redirect_stdout(StringIO()) as out:
            self.assertEqual(cli(["learn", str(self.src), "--name", "auto_demo", "--include-hidden", "--overwrite"]), 0)
        rows = read_catalog(learned_path)
        self.assertEqual(
            [(r["page"], r["job"], r["items"]) for r in rows],
            [(1, "compare", None), (2, "metrics", None)],
        )

        # Safety guards: refuse overwrite without flag, source/labels collision, non-.json & path escape.
        labels_file = self.root / "overrides.json"
        labels_file.write_text(json.dumps({"1": {"job": "team", "items": 2}, "2": None}), encoding="utf-8")
        with patch("composition_recall._STUDIES", local_dir), redirect_stderr(StringIO()):
            self.assertEqual(cli(["learn", str(self.src), "--name", "auto_demo"]), 1)
            self.assertEqual(cli(["learn", str(self.src), "--name", "../escape"]), 1)
            self.assertEqual(cli(["learn", str(self.src), "-o", str(self.src), "--overwrite"]), 1)
            self.assertEqual(
                cli(["learn", str(self.src), "--labels", str(labels_file), "-o", str(labels_file), "--overwrite"]), 1,
            )
            self.assertEqual(cli(["learn", str(self.src), "-o", str(self.root / "bad.txt")]), 1)
        self.assertTrue(self.src.read_bytes().startswith(b"PK"))

        # Partial --labels override: explicit label can target hidden slide 2 or skip it with null.
        with patch("composition_recall._STUDIES", local_dir), redirect_stdout(StringIO()) as out:
            self.assertEqual(
                cli(["learn", str(self.src), "--name", "auto_demo", "--labels", str(labels_file), "--overwrite"]),
                0,
            )
        rows = read_catalog(learned_path)
        self.assertEqual([(r["page"], r["job"], r["items"]) for r in rows], [(1, "team", 2)])
        labels_file.write_text("null", encoding="utf-8")
        with redirect_stderr(StringIO()):
            self.assertEqual(cli(["learn", str(self.src), "--labels", str(labels_file), "-o", str(learned_path),
                                  "--overwrite"]), 1)
        self.assertEqual(read_catalog(learned_path), rows)
        labels_file.write_text('{"2":{"job":"metrics"}}', encoding="utf-8")
        with redirect_stdout(StringIO()):
            self.assertEqual(cli(["learn", str(self.src), "--labels", str(labels_file), "-o", str(learned_path),
                                  "--overwrite"]), 0)
        self.assertEqual([row["page"] for row in read_catalog(learned_path)], [1, 2])

        # 2. Layout-inherited placeholders (standard Two Content layout) + empty slide rejection + principal pictures.
        ph_pptx = self.root / "placeholders.pptx"
        prs = Presentation()
        s1 = prs.slides.add_slide(prs.slide_layouts[3])  # Two Content layout (inherited xfrm)
        s1.shapes.title.text = "Inherited Title"
        s1.placeholders[1].text = "Left column copy"
        s1.placeholders[2].text = "Right column copy"
        s2 = prs.slides.add_slide(prs.slide_layouts[6])  # Two main pics + tiny badge -> unified 2 principal pics
        s2.shapes.add_picture(str(self.pic), Inches(0.5), Inches(1.5), Inches(4), Inches(3))
        s2.shapes.add_picture(str(self.pic), Inches(5.0), Inches(1.5), Inches(4), Inches(3))
        s2.shapes.add_picture(str(self.pic), Inches(9.0), Inches(0.3), Inches(0.6), Inches(0.4))
        prs.slides.add_slide(prs.slide_layouts[6])  # Genuinely empty slide 3
        prs.save(ph_pptx)

        ph_out = self.root / "ph.regions.json"
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli(["learn", str(ph_pptx), "-o", str(ph_out)]), 0)
        ph_summary = json.loads(out.getvalue())
        self.assertEqual(ph_summary["pages"], 2)
        self.assertEqual(ph_summary["skipped_pages"], [{"page": 3, "reason": "no-regions"}])
        ph_rows = read_catalog(ph_out)
        self.assertEqual([(r["page"], r["job"]) for r in ph_rows], [(1, "compare"), (2, "compare")])
        self.assertEqual(len(ph_rows[0]["regions"]), 3)
        bound_ph = Slide(project_path=self.root).study(ph_out, page=1, frame=(64, 90, 1152, 544))
        self.assertEqual(len(bound_ph.texts), 3)

        # Explicit label on empty slide 3 must fail instead of emitting unbindable regions=[].
        bad_labels = self.root / "empty_label.json"
        bad_labels.write_text(json.dumps({"3": {"job": "compare", "items": 2}}), encoding="utf-8")
        with redirect_stderr(StringIO()):
            self.assertEqual(
                cli(["learn", str(ph_pptx), "--labels", str(bad_labels), "-o", str(ph_out), "--overwrite"]),
                1,
            )

        # 3. Directory batch learn isolates corrupt/broken-ZIP PPTXs & stem collisions; recall stays strictly read-only.
        batch_dir = self.root / "decks_batch"
        batch_dir.mkdir()
        shutil.copy2(self.src, batch_dir / "clean_deck.pptx")
        shutil.copy2(self.src, batch_dir / "dup.pptx")
        shutil.copy2(self.src, batch_dir / "dup.regions.json.PPTX")
        shutil.copy2(self.src, batch_dir / "bad..name.pptx")
        empty = Presentation()
        empty.slides.add_slide(empty.slide_layouts[6])
        empty.save(batch_dir / "empty.pptx")
        (batch_dir / "~$office_lock.pptx").write_bytes(b"not a zip")
        (batch_dir / "not_a_zip.pptx").write_bytes(b"broken")
        with ZipFile(batch_dir / "missing_pres.pptx", "w") as zf:
            zf.writestr("[Content_Types].xml", "<Types/>")
        batch_local = self.root / "batch_local"
        batch_local.mkdir()
        # Recall never touches .pptx inside _STUDIES (purely read-only).
        shutil.copy2(self.src, batch_local / "untouched.pptx")
        with patch("composition_recall._STUDIES", batch_local), \
                patch("composition_recall._BUILTIN_STUDIES", self.root / "empty_builtin"), \
                redirect_stdout(StringIO()) as out:
            self.assertEqual(recall(["--job", "compare", "--items", "2"]), 0)
        self.assertFalse((batch_local / "untouched.regions.json").exists())
        self.assertNotIn("references", json.loads(out.getvalue())[0])

        with patch("composition_recall._STUDIES", batch_local), redirect_stdout(StringIO()) as out:
            self.assertEqual(cli(["learn", str(batch_dir)]), 0)
        batch_res = json.loads(out.getvalue())
        self.assertEqual([d["source"] for d in batch_res["learned"]], ["clean_deck.pptx"])
        skipped = {d["source"]: d for d in batch_res["skipped"]}
        self.assertEqual(set(skipped), {
            "dup.pptx", "dup.regions.json.PPTX", "not_a_zip.pptx", "missing_pres.pptx", "bad..name.pptx", "empty.pptx",
        })
        self.assertEqual(skipped["empty.pptx"]["skipped_pages"], [{"page": 1, "reason": "no-regions"}])
        self.assertTrue((batch_local / "clean_deck.regions.json").is_file())

    def test_learn_filters_low_value_and_duplicate_slides(self) -> None:
        self._source()
        mixed = self.root / "mixed_quality.pptx"
        prs = Presentation()
        blank = prs.slide_layouts[6]
        # 1. Bare cover (page 1 of >=4 slides, no principal picture) -> cover-or-closing
        p1 = prs.slides.add_slide(blank)
        p1.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(1)).text_frame.text = "Annual Deck"
        p1.shapes.add_textbox(Inches(1), Inches(3.2), Inches(8), Inches(0.8)).text_frame.text = "2026 Overview"
        # 2. Valuable 2-photo comparison -> KEPT
        p2 = prs.slides.add_slide(blank)
        p2.shapes.add_textbox(Inches(0.5), Inches(0.4), Inches(9), Inches(0.6)).text_frame.text = "Before vs After"
        p2.shapes.add_picture(str(self.pic), Inches(0.5), Inches(1.4), Inches(4.2), Inches(3.2))
        p2.shapes.add_picture(str(self.pic), Inches(5.2), Inches(1.4), Inches(4.2), Inches(3.2))
        # 3. Duplicate of slide 2 -> duplicate-layout
        p3 = prs.slides.add_slide(blank)
        p3.shapes.add_textbox(Inches(0.5), Inches(0.4), Inches(9), Inches(0.6)).text_frame.text = "Second Comparison"
        p3.shapes.add_picture(str(self.pic), Inches(0.5), Inches(1.4), Inches(4.2), Inches(3.2))
        p3.shapes.add_picture(str(self.pic), Inches(5.2), Inches(1.4), Inches(4.2), Inches(3.2))
        # 4. Single pasted full-screen screenshot -> single-screenshot-dump
        p4 = prs.slides.add_slide(blank)
        p4.shapes.add_picture(str(self.pic), Inches(0.2), Inches(0.3), Inches(9.5), Inches(6.8))
        # 5. Unstructured Word-paste bullet wall -> unstructured-text-wall
        p5 = prs.slides.add_slide(blank)
        p5.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.7)).text_frame.text = "Notes"
        p5.shapes.add_textbox(Inches(0.5), Inches(1.4), Inches(8.5), Inches(4.8)).text_frame.text = "Long bullets"
        # 6. Boilerplate Thank You / Q&A -> boilerplate-or-filler
        p6 = prs.slides.add_slide(blank)
        p6.shapes.add_textbox(Inches(2), Inches(2.5), Inches(6), Inches(1.2)).text_frame.text = "Thank You & Q&A"
        p6.shapes.add_textbox(Inches(2), Inches(4.0), Inches(6), Inches(0.8)).text_frame.text = "Contact us"
        p6.shapes.add_textbox(Inches(2), Inches(5.0), Inches(6), Inches(0.6)).text_frame.text = "2026"
        # 7. Fragmented PDF-import dump (50 tiny textboxes) -> fragmented-layout
        p7 = prs.slides.add_slide(blank)
        for idx in range(50):
            col, row = idx % 10, idx // 10
            p7.shapes.add_textbox(
                Inches(0.4 + col * 0.9), Inches(0.5 + row * 1.0), Inches(0.8), Inches(0.5),
            ).text_frame.text = f"w{idx}"
        # 8. Valuable 3-column structured slide -> KEPT
        p8 = prs.slides.add_slide(blank)
        p8.shapes.add_textbox(Inches(0.5), Inches(0.4), Inches(9), Inches(0.6)).text_frame.text = "Three Pillars"
        for col in range(3):
            p8.shapes.add_textbox(
                Inches(0.5 + col * 3.1), Inches(1.6), Inches(2.8), Inches(3.8),
            ).text_frame.text = f"Pillar {col + 1}"
        # 9. Bare closing slide -> cover-or-closing
        p9 = prs.slides.add_slide(blank)
        p9.shapes.add_textbox(Inches(1), Inches(2.5), Inches(8), Inches(1.2)).text_frame.text = "Closing Thought"
        p9.shapes.add_textbox(Inches(1), Inches(4.0), Inches(8), Inches(0.8)).text_frame.text = "End"
        prs.save(mixed)

        out_path = self.root / "filtered.regions.json"
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli(["learn", str(mixed), "-o", str(out_path)]), 0)
        summary = json.loads(out.getvalue())
        rows = read_catalog(out_path)
        self.assertEqual([(r["page"], r["job"]) for r in rows], [(2, "compare"), (8, "channels")])
        reasons = {item["page"]: item["reason"] for item in summary["skipped_pages"]}
        self.assertEqual(reasons, {
            1: "cover-or-closing",
            3: "duplicate-layout",
            4: "single-screenshot-dump",
            5: "unstructured-text-wall",
            6: "boilerplate-or-filler",
            7: "fragmented-layout",
            9: "cover-or-closing",
        })
        # Explicit --labels can still force-learn a filtered page (e.g. page 1 cover).
        force = self.root / "force_cover.json"
        force.write_text(json.dumps({"1": {"job": "overview", "items": 1}}), encoding="utf-8")
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli(["learn", str(mixed), "--labels", str(force), "-o", str(out_path), "--overwrite"]), 0)
        forced_rows = read_catalog(out_path)
        self.assertEqual([(r["page"], r["job"], r["items"]) for r in forced_rows], [
            (1, "overview", 1), (2, "compare", None), (8, "channels", None),
        ])

    def test_learn_keeps_dense_directories_and_galleries_but_skips_chapters_and_credits(self) -> None:
        prs = Presentation()
        blank = prs.slide_layouts[6]

        def label(slide, text, x, y, w, h):
            slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text = text

        # 46 regions including a map, eight pins and eight numbered directory entries.
        page = prs.slides.add_slide(blank)
        page.shapes.add_picture(str(self.pic), Inches(.5), Inches(1.6), Inches(9), Inches(3))
        for i in range(8):
            x, y = .5 + i % 4 * 2.3, 4.8 + i // 4 * 1.1
            label(page, str(i), i + 1, 2 + i % 3 * .5, .15, .2)
            label(page, str(i), x, y, .2, .25)
            for j in range(3):
                label(page, "PrivateCityName", x + .25, y + j * .3, 1.8, .3)
        for y in (.1, .5, .9, 7, 7.25):
            label(page, "巡礼地图", .5, y, 4, .25)

        for count in (2, 3):
            page = prs.slides.add_slide(blank)
            label(page, "PART II", .5, .5, 6, .7)
            for i in range(count):
                page.shapes.add_picture(str(self.pic), Inches(i * 10 / count), 0, Inches(10 / count), Inches(7.5))
        # A background with three columns of evidence still carries a composition.
        page = prs.slides.add_slide(blank)
        page.shapes.add_picture(str(self.pic), 0, 0, Inches(10), Inches(7.5))
        for x in (1, 4, 7):
            for y in (4, 5):
                label(page, "Metric", x, y, 2, .7)

        for x, heading in ((0, "CHAPTER 02"), (4, "03 / 08"), (0, "结语 / EPILOGUE")):
            page = prs.slides.add_slide(blank)
            page.shapes.add_picture(str(self.pic), Inches(x), 0, Inches(10 - x), Inches(7.5))
            for i, line in enumerate((heading, "Title", "Subtitle", "Location", "A short quote", "Author")):
                label(page, line, .5, .8 + i * .8, 3.4, .65)
        for heading in ("COLOPHON / 图源与参考", "Photo credits"):
            page = prs.slides.add_slide(blank)
            label(page, heading, .5, .4, 7, .8)
            for i in range(20):
                label(page, "Private source and attribution", .5 + 4.5 * (i % 2), 1.5 + i // 2 * .5, 4, .45)
        prs.save(self.src)
        target = self.root / "studies.regions.json"
        args = ["learn", str(self.src), "-o", str(target)]
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli(args), 0)
        rows = read_catalog(target)
        self.assertEqual([r["page"] for r in rows], [1, 2, 3, 4])
        self.assertEqual(len(rows[0]["regions"]), 46)
        self.assertEqual([r["job"] for r in rows[1:3]], ["compare", "collection"])
        self.assertEqual([r["reason"] for r in json.loads(out.getvalue())["skipped_pages"]],
                         ["section-divider"] * 3 + ["boilerplate-or-filler"] * 2)
        labels = self.root / "force.json"
        labels.write_text(json.dumps({str(i): {"job": "review"} for i in range(5, 10)}), encoding="utf-8")
        with redirect_stdout(StringIO()):
            self.assertEqual(cli([*args, "--labels", str(labels), "--overwrite"]), 0)
        rows = read_catalog(target)
        self.assertEqual(len(rows), 9)
        content = json.dumps(rows, ensure_ascii=False)
        self.assertTrue(content.isascii())
        self.assertNotIn("Private", content)
        self.assertNotIn("COLOPHON", content)

    def test_learn_distinguishes_small_layout_changes_and_filters_full_screen_dumps(self) -> None:
        prs = Presentation()
        blank = prs.slide_layouts[6]
        for x in (.1, .1, .4):
            page = prs.slides.add_slide(blank)
            for left in (x, 5):
                page.shapes.add_picture(str(self.pic), Inches(left), Inches(1), Inches(4), Inches(4))
        page = prs.slides.add_slide(blank)
        page.shapes.add_picture(str(self.pic), 0, 0, Inches(10), Inches(7.5))
        page = prs.slides.add_slide(blank)
        page.shapes.add_textbox(0, 0, Inches(.2), Inches(.3)).text = "4"
        page = prs.slides.add_slide(blank)
        page.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(1.5)).text = "Headline"
        page = prs.slides.add_slide(blank)
        for i in range(5):
            page.shapes.add_textbox(Inches(1), Inches(2 + i), Inches(8), Inches(.7)).text = "Bullet"
        page = prs.slides.add_slide(blank)
        page.shapes.add_picture(str(self.pic), Inches(4), Inches(3), Inches(2), Inches(2))
        page.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text = "扫码关注"
        prs.save(self.src)
        labels = self.root / "labels.json"
        labels.write_text('{"1":{"job":"team"}}', encoding="utf-8")
        target = self.root / "filtered.regions.json"
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli(["learn", str(self.src), "--labels", str(labels), "-o", str(target)]), 0)
        self.assertEqual([r["page"] for r in read_catalog(target)], [1, 3])
        self.assertEqual([r["reason"] for r in json.loads(out.getvalue())["skipped_pages"]], [
            "duplicate-layout", "single-screenshot-dump", "too-sparse", "unstructured-or-minimal",
            "unstructured-text-wall", "boilerplate-or-filler",
        ])

    def test_recall_surfaces_handles_prerequisites_and_diverse_studio_families(self) -> None:
        overview = self._recall_json("--job", "overview", "--items", "1", "--images", "1", "--aspects", "16:9")[0]
        refs = overview["references"]
        self.assertEqual(len(refs), 3)
        families = [r["family"] for r in refs if r.get("family")]
        # Distinct studio families avoid returning duplicate panorama variants back-to-back.
        self.assertEqual(len(families), len(set(families)))
        self.assertTrue(all(r.get("handle") for r in refs))

        inspect = self._recall_json("--job", "inspect", "--items", "1")[0]
        by_handle = {r["handle"]: r for r in inspect["references"]}
        self.assertIn("studio:412", by_handle)
        self.assertTrue(any("transparent foreground PNG" in n for n in by_handle["studio:412"].get("asset_needs", [])))
        self.assertIn("photo_view", by_handle["studio:412"].get("tool_hint", ""))

        # --page accepts preview handles directly without --catalog.
        direct = self._recall_json("--page", "studio:101", "--frame", "0", "0", "1280", "720")
        self.assertEqual(direct["page"], 101)
        self.assertEqual(direct["handle"], "studio:101")
        self.assertEqual(direct["contour"], "rising-peak-silhouette")
        self.assertNotIn("caution", direct)
        self.assertTrue(direct["boxes"])

    def test_studio_sample_diversifies_contours_honors_exclude_and_warns_on_folds(self) -> None:
        from composition_recall import _BUSINESS_CONTOURS, _CREATIVE_CONTOURS, _FOLDED_CAUTION_PAGES, _STUDIO_CONTOURS

        # Built-in contour, flexible, framing metadata and all 6 folded-ribbon caution notes.
        diamond = self._recall_json("--page", "studio:67", "--frame", "0", "0", "1280", "720")
        self.assertEqual(diamond["contour"], "diamond-aperture-lattice")
        self.assertNotIn("caution", diamond)
        self.assertEqual(diamond["framing"]["windows"], 15)
        self.assertEqual(diamond["framing"]["center"], "open")
        self.assertLess(diamond["framing"]["coverage"], 0.8)

        capsules = self._recall_json("--page", "studio:126", "--frame", "0", "0", "1280", "720", "--aspects", "16:9")
        self.assertTrue(capsules["flexible"])
        self.assertEqual(capsules["framing"]["center"], "gap")
        self.assertEqual(capsules["framing"]["pan_axis"], "y")
        self.assertEqual(len(capsules["framing"]["slot_ar"]), 2)

        for folded_page in sorted(_FOLDED_CAUTION_PAGES):
            folded = self._recall_json("--page", f"studio:{folded_page}", "--frame", "0", "0", "1280", "720")
            self.assertIn("caution", folded)
            self.assertIn("folded", folded["caution"].lower())
        ring_page = self._recall_json("--page", "studio:390", "--frame", "0", "0", "1280", "720")
        self.assertNotIn("caution", ring_page)

        # --list --sample 3 --images 1 mixes unbroken single-window and multi-window across distinct buckets.
        sample_svg = self.root / "sample_picks.svg"
        picks = self._recall_json(
            "--list", "--sample", "3", "--images", "1", "--seed", "7", "--preview", str(sample_svg),
        )
        self.assertEqual(len(picks), 3)
        def _bucket(entry: dict) -> str:
            if entry["catalog"] == "studio.regions.json":
                return _STUDIO_CONTOURS[entry["page"]][1]
            if entry["catalog"] == "creative.regions.json":
                return _CREATIVE_CONTOURS[entry["page"]][1]
            return _BUSINESS_CONTOURS[entry["page"]][1]

        buckets = [_bucket(p) for p in picks]
        self.assertEqual(len(buckets), len(set(buckets)))
        self.assertNotIn("folded-ribbon", buckets)
        self.assertTrue(any(p["framing"]["windows"] == 1 for p in picks))
        self.assertTrue(any(p["framing"]["windows"] > 1 for p in picks))
        self.assertTrue(
            all((p["photo_inputs"] == 1 or p.get("flexible")) and p.get("contour") and p.get("framing") for p in picks)
        )
        tree = ET.parse(sample_svg)
        self.assertEqual(len(tree.findall("{*}svg")), 3)
        labels = [el.text for el in tree.findall("{*}text")]
        self.assertTrue(all("[sample]" in text for text in labels))

        # Exhausting --sample never backfills folded-ribbon or specialized studies (short return instead).
        exhausted = self._recall_json("--list", "--sample", "40", "--images", "1", "--seed", "19")
        exhausted_handles = {p["handle"] for p in exhausted}
        self.assertNotIn("studio:307", exhausted_handles)
        self.assertNotIn("studio:3", exhausted_handles)
        self.assertNotIn("studio:390", exhausted_handles)
        # Curated creative single-photo gems participate alongside studio.
        self.assertTrue({"C003", "C007", "C016"}.issubset(exhausted_handles))

        # --exclude normalizes equivalent handles (C34/C034/creative:34) and applies to --list --method.
        used = [p["handle"] for p in picks]
        second = self._recall_json(
            "--list", "--sample", "--images", "1", "--seed", "7", "--exclude", ",".join(used),
        )
        self.assertEqual(len(second), 9)
        self.assertTrue(set(used).isdisjoint({p["handle"] for p in second}))

        # Bare --job ... --sample fills formal references + sampled up to 9 (3x3 contact sheet).
        job_default = self._recall_json("--job", "overview", "--items", "1", "--images", "1", "--sample", "--seed", "7")[0]
        self.assertEqual(len(job_default["references"]) + len(job_default["sampled"]), 9)

        # Narrow pools (<9 eligible) return faithfully without mixing mismatched tones.
        narrow = self._recall_json("--role", "content", "--tone", "expressive", "--images", "2", "--sample", "--seed", "7")
        self.assertGreater(len(narrow), 0)
        self.assertLess(len(narrow), 9)
        self.assertTrue(all(p["tone"] == "expressive" for p in narrow))

        # Ordinary photo sampling prioritizes ready-to-use apertures ahead of transparent-cutout studies.
        expr_nine = self._recall_json(
            "--role", "cover", "--role", "section", "--role", "ending",
            "--tone", "expressive", "--images", "1", "--sample", "--seed", "1",
        )
        self.assertEqual(len(expr_nine), 9)
        cutout_idx = [
            i for i, p in enumerate(expr_nine)
            if any("transparent foreground PNG" in n for n in p.get("asset_needs", []))
        ]
        non_cutout_idx = [i for i in range(len(expr_nine)) if i not in cutout_idx]
        if cutout_idx and non_cutout_idx:
            self.assertGreater(min(cutout_idx), max(non_cutout_idx))
        method_filtered = self._recall_json("--list", "--method", "crossing-windows", "--exclude", "C60")
        self.assertNotIn("C060", {e["study_id"] for e in method_filtered})
        method_filtered_alt = self._recall_json("--list", "--method", "crossing-windows", "--exclude", "creative:60")
        self.assertEqual(method_filtered, method_filtered_alt)

        # --images 3 exhausts exact 3-photo studies before flexible 4-photo adaptations.
        three_picks = self._recall_json("--list", "--sample", "3", "--images", "3", "--seed", "7")
        self.assertEqual(len(three_picks), 3)
        self.assertTrue(all(p["photo_inputs"] == 3 and "adapt" not in p for p in three_picks))

        # --job ... --aspects ... --sample 3 never returns unbindable non-flexible studies.
        two_aspect = self._recall_json(
            "--job", "collection", "--items", "2", "--aspects", "16:9", "1",
            "--family", "collage", "--sample", "3", "--seed", "7",
        )[0]
        self.assertEqual(two_aspect["references"], [])
        for s_entry in two_aspect["sampled"]:
            self.assertTrue(s_entry.get("binding") or (s_entry.get("flexible") and s_entry.get("adapt")))

        # Multi-job --sample never steals a formal reference from another job in the same call.
        multi_svg = self.root / "multi_job_sample.svg"
        multi = self._recall_json(
            "--job", "inspect", "--job", "overview", "--items", "1", "--images", "1",
            "--sample", "3", "--seed", "0", "--exclude", "studio:67", "--preview", str(multi_svg),
        )
        all_refs = {r["handle"] for opt in multi for r in opt["references"]}
        all_samples = {r["handle"] for opt in multi for r in opt["sampled"]}
        self.assertNotIn("studio:67", all_refs | all_samples)
        self.assertTrue(all_refs.isdisjoint(all_samples))
        preview_labels = [el.text for el in ET.parse(multi_svg).findall("{*}text")]
        for ref_h in all_refs:
            matching = [lbl for lbl in preview_labels if ref_h in lbl]
            self.assertTrue(matching and all("[sample]" not in lbl for lbl in matching))

        # Invalid flag combinations fail cleanly.
        for bad in (
            ["--list", "--sample", "0"],
            ["--list", "--seed", "1"],
            ["--page", "studio:67", "--frame", "0", "0", "1280", "720", "--sample", "3"],
            ["--methods", "--sample", "3"],
            ["--job", "overview", "--items", "1", "--no-local", "--sample", "3"],
            ["--job", "overview", "--items", "1", "--method", "split-focus", "--sample", "3"],
            ["--methods", "--role", "cover"],
            ["--page", "studio:67", "--frame", "0", "0", "1280", "720", "--role", "cover"],
        ):
            with self.subTest(bad=bad), redirect_stderr(StringIO()):
                self.assertEqual(recall(bad), 1)

        # --role filters silhouettes cleanly by natural page role (cover/toc/section/content/ending).
        for role_name in ("cover", "toc", "section", "content", "ending"):
            role_svg = self.root / f"role_{role_name}.svg"
            role_picks = self._recall_json(
                "--list", "--sample", "3", "--role", role_name, "--seed", "7", "--preview", str(role_svg),
            )
            self.assertEqual(len(role_picks), 3, role_name)
            self.assertTrue(all(role_name in p.get("roles", []) for p in role_picks), role_name)
            self.assertEqual(len(ET.parse(role_svg).findall("{*}svg")), 3)

        # Verify updated role boundaries from geometry audit.
        sec_all = {p["handle"] for p in self._recall_json("--list", "--sample", "30", "--role", "section", "--images", "1", "--seed", "3")}
        self.assertNotIn("studio:411", sec_all)
        self.assertNotIn("C007", sec_all)
        self.assertIn("studio:67", sec_all)
        toc_all = {p["handle"] for p in self._recall_json("--list", "--sample", "30", "--role", "toc", "--seed", "3")}
        self.assertTrue({"studio:411", "studio:3", "studio:96", "studio:183", "studio:195", "C016", "C007"}.issubset(toc_all))
        self.assertTrue({"studio:320", "studio:391", "B485"}.isdisjoint(toc_all))
        ending_all = {p["handle"] for p in self._recall_json("--list", "--sample", "30", "--role", "ending", "--seed", "3")}
        self.assertTrue({"C044", "B485", "studio:265", "studio:205"}.issubset(ending_all))
        cover_all = {p["handle"] for p in self._recall_json("--list", "--sample", "30", "--role", "cover", "--seed", "3")}
        self.assertTrue({"studio:145", "studio:456", "studio:206"}.isdisjoint(cover_all))
        self.assertNotIn("studio:456", sec_all)
        self.assertTrue({"studio:145", "studio:456"}.isdisjoint(ending_all))
        sec_all_any = {p["handle"] for p in self._recall_json("--list", "--sample", "30", "--role", "section", "--seed", "3")}
        self.assertIn("studio:145", sec_all_any)
        s145 = self._recall_json("--page", "studio:145", "--frame", "0", "0", "1280", "720")
        self.assertEqual(s145["contour"], "aligned-slanted-panels")
        self.assertEqual(s145["tone"], "restrained")
        self.assertTrue(s145["flexible"])
        self.assertEqual(s145["roles"], ["section", "content"])

        # Tone balancing: default cover/section/ending --sample 3 includes both restrained and expressive,
        # while explicit --tone filters strictly and invalid --tone usages fail cleanly.
        for role_name in ("cover", "section", "ending"):
            mixed = self._recall_json("--list", "--sample", "3", "--role", role_name, "--seed", "7")
            self.assertEqual({p["tone"] for p in mixed}, {"restrained", "expressive"}, role_name)
        restrained_covers = self._recall_json("--list", "--sample", "3", "--role", "cover", "--tone", "restrained", "--seed", "7")
        self.assertEqual(len(restrained_covers), 3)
        self.assertTrue(all(p["tone"] == "restrained" for p in restrained_covers))
        self.assertTrue({"studio:285", "studio:398", "studio:85"}.isdisjoint({p["handle"] for p in restrained_covers}))
        expressive_covers = self._recall_json("--list", "--sample", "3", "--role", "cover", "--tone", "expressive", "--seed", "7")
        self.assertEqual(len(expressive_covers), 3)
        self.assertTrue(all(p["tone"] == "expressive" for p in expressive_covers))
        for bad in (
            ["--job", "overview", "--items", "1", "--no-local", "--tone", "restrained"],
            ["--list", "--method", "split-focus", "--tone", "restrained"],
            ["--methods", "--tone", "restrained"],
            ["--page", "studio:380", "--frame", "0", "0", "1280", "720", "--tone", "restrained"],
        ):
            with self.subTest(bad=bad), redirect_stderr(StringIO()):
                self.assertEqual(recall(bad), 1)

        # --reserve with --sample keeps clear candidates ahead of colliding ones.
        clear_sample = self._recall_json(
            "--job", "overview", "--items", "1", "--role", "cover",
            "--aspects", "2.1", "--reserve", ".042", ".156", ".353", ".211",
            "--sample", "1", "--seed", "0",
        )[0]["sampled"]
        self.assertTrue(clear_sample)
        self.assertNotEqual(clear_sample[0]["handle"], "studio:67")

    def test_builtin_origin_isolation_contour_reserve_and_flexible_study_binding(self) -> None:
        # 1. Local same-named studio.regions.json never inherits built-in contour/caution/flexible metadata.
        local_dir = self.root / "local_studio"
        local_dir.mkdir()
        custom_307 = dict(
            page=307, job="overview", items=1, images=1, charts=0, family="panorama",
            cue="Custom single ellipse override.", objects={}, canvas_px=[1280, 720],
            regions=[["picture", 400, 100, 500, 500], ["text", 50, 100, 300, 120]],
            clips={"picture-1": "ellipse"},
        )
        (local_dir / "studio.regions.json").write_text(
            json.dumps([dict(custom_307, _builtin_studio=True)]), encoding="utf-8",
        )
        with patch("composition_recall._STUDIES", local_dir), redirect_stdout(StringIO()) as out:
            self.assertEqual(recall(["--page", "studio:307", "--frame", "0", "0", "1280", "720"]), 0)
        override_res = json.loads(out.getvalue())
        self.assertNotIn("contour", override_res)
        self.assertNotIn("caution", override_res)
        self.assertNotIn("flexible", override_res)

        # 2. --reserve honors actual clip contour (studio:115 clears its own text-1 copy zone).
        res_115 = self._recall_json(
            "--catalog", "studio.regions.json", "--job", "overview", "--items", "1",
            "--aspects", "1.127", "--reserve", ".042", ".156", ".353", ".211",
        )[0]["references"]
        self.assertEqual(res_115[0]["handle"], "studio:115")

        # 3. Flexible binding: panorama=True on multi-window collage, panorama=False on panorama,
        # slot_groups mixed binding preserving paint order + rollback, and study.clip().
        s1 = Slide(project_path=self.root)
        st_petals = s1.study("studio:285")
        st_petals.photos(self.pic, panorama=True, group="petals", focal=(0.5, 0.5))
        self.assertEqual(len(ET.fromstring(s1.render()).findall(".//{*}image")), 4)
        self.assertIsNotNone(st_petals.clip(1))

        s2 = Slide(project_path=self.root)
        st_caps = s2.study("studio:258")
        st_caps.photos([self.pic, self.other], panorama=False, group="pair")
        hrefs = [Path(el.get("href")).name for el in ET.fromstring(s2.render()).findall(".//{*}image")]
        self.assertEqual(sorted(hrefs), ["portrait.jpg", "wide.png"])

        s3 = Slide(project_path=self.root)
        st_fold = s3.study("studio:165")
        # Original picture_slots order for studio:165 is [2, 3, 4] (slots 2 & 3 share scene, slot 4 gets detail).
        slot_nums = [int(p.key.split("-")[1]) for p in st_fold.pictures]
        st_fold.photos(
            [self.pic, self.other],
            slot_groups=[slot_nums[:2], [slot_nums[2]]],
            focals=[(0.4, 0.5), (0.6, 0.5)],
            group="mixed",
        )
        imgs3 = ET.fromstring(s3.render()).findall(".//{*}image")
        self.assertEqual(len(imgs3), 3)
        self.assertEqual(sum(Path(el.get("href")).name == "wide.png" for el in imgs3), 2)
        self.assertEqual(sum(Path(el.get("href")).name == "portrait.jpg" for el in imgs3), 1)

        # Explicit external same-named studio.regions.json never emits a colliding bare 'studio:307' handle.
        ext_studio = self.root / "ext_dir" / "studio.regions.json"
        ext_studio.parent.mkdir()
        ext_studio.write_text(json.dumps([custom_307]), encoding="utf-8")
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(recall(["--catalog", str(ext_studio), "--job", "overview", "--items", "1"]), 0)
        ext_ref = json.loads(out.getvalue())[0]["references"][0]
        self.assertNotIn("handle", ext_ref)
        self.assertEqual(Path(ext_ref["catalog"]), ext_studio.resolve())

        # Tuple .box + slot_groups + morph_staging works cleanly, and mid-flight error rolls back atomically.
        s_tuple = Slide(project_path=self.root)
        st_tuple = s_tuple.study("studio:165")
        st_tuple.pictures[2].box = (850, 110, 300, 300)
        st_tuple.photos(
            [self.pic, self.other],
            slot_groups=[slot_nums[:2], [slot_nums[2]]],
            ids=["a", "b", "c"],
            morph_staging=True,
        )
        self.assertEqual(len(ET.fromstring(s_tuple.render()).findall(".//{*}image")), 3)

        # studio:123 panorama=False with 4 independent files rejects mismatched 3-focal list cleanly.
        s_123 = Slide(project_path=self.root)
        st_123 = s_123.study("studio:123")
        with self.assertRaises(ValueError):
            st_123.photos(
                [self.pic, self.other, self.pic, self.other],
                panorama=False,
                focals=[(0.5, 0.5), (0.5, 0.5), (0.5, 0.5)],
                group="four",
            )

        # Invalid slot_groups / combined args fail atomically without mutating the slide.
        s4 = Slide(project_path=self.root)
        st4 = s4.study("studio:165")
        before = s4.render()
        for bad_kwargs in (
            {"slot_groups": [[slot_nums[0]], [slot_nums[0]]], "group": "dup"},
            {"slot_groups": [[slot_nums[0]]], "slots": [slot_nums[0]], "group": "conflict"},
            {"slot_groups": [[slot_nums[0]]], "panorama": True, "group": "conflict2"},
            {"slot_groups": [[slot_nums[0]], [slot_nums[1]]], "group": "wrong_count"},
        ):
            with self.subTest(bad_kwargs=bad_kwargs), self.assertRaises(ValueError):
                st4.photos(self.pic, **bad_kwargs)
        self.assertEqual(s4.render(), before)

    def test_multirole_sample_tone_filtered_job_references_and_anti_monopoly_spread(self) -> None:
        from collections import Counter

        from composition_recall import _load_discovered_catalogs, _study_handle, sample_studio_studies

        # 1. Standalone --sample auto-infers --list, and missing mode fails cleanly.
        inferred = self._recall_json("--role", "cover", "--tone", "restrained", "--images", "1", "--sample", "3", "--seed", "7")
        self.assertEqual(len(inferred), 3)
        self.assertTrue(all(p["tone"] == "restrained" and "cover" in p["roles"] for p in inferred))
        with redirect_stderr(StringIO()):
            self.assertEqual(recall([]), 1)

        # 2. Repeatable --role merges eligible pools, and --sample accepts --aspects/--reserve without --job.
        multi_role = self._recall_json(
            "--role", "cover", "--role", "section", "--tone", "restrained",
            "--aspects", "16:9", "--reserve", ".04", ".12", ".38", ".28", "--sample", "6", "--seed", "42",
        )
        self.assertEqual(len(multi_role), 6)
        self.assertEqual(len({p["handle"] for p in multi_role}), 6)
        self.assertTrue(all(p["tone"] == "restrained" and ({"cover", "section"} & set(p["roles"])) for p in multi_role))
        self.assertTrue(all(p.get("binding") and p["binding"]["box_retained"] for p in multi_role))

        # 3. --list --role cover --images 1 works without --sample.
        listed = self._recall_json("--list", "--role", "cover", "--images", "1")
        listed_handles = {p["handle"] for p in listed}
        self.assertTrue({"C014", "B450", "B506", "B527", "C003", "C022", "C063", "C030", "B201", "studio:383"}.issubset(listed_handles))

        # 4. --job --tone filters formal references as well as sampled picks (never leaking expressive into restrained).
        job_restrained = self._recall_json(
            "--job", "overview", "--items", "1", "--role", "cover", "--tone", "restrained", "--sample", "3", "--seed", "7",
        )[0]
        self.assertTrue(job_restrained["references"])
        self.assertTrue(all(r.get("tone") == "restrained" for r in job_restrained["references"]))
        self.assertTrue(all(r.get("tone") == "restrained" for r in job_restrained["sampled"]))
        self.assertTrue(
            {"studio:67", "studio:115", "studio:85"}.isdisjoint({r["handle"] for r in job_restrained["references"]})
        )
        # Standalone --job --tone restrained without --sample or --role also rejects expressive silhouettes.
        job_standalone = self._recall_json("--job", "overview", "--items", "1", "--tone", "restrained")[0]
        self.assertTrue(job_standalone["references"])
        self.assertTrue(all(r.get("tone") != "expressive" for r in job_standalone["references"]))
        job_expressive = self._recall_json("--job", "overview", "--items", "1", "--tone", "expressive")[0]
        self.assertTrue(job_expressive["references"])
        self.assertTrue(all(r.get("tone") == "expressive" for r in job_expressive["references"]))

        # 5. Anti-monopoly spread: across 200 seeds no silhouette monopolizes inclusion or slot #1.
        catalog = _load_discovered_catalogs()
        for role_name, tone_name, min_combos in (
            ("cover", "restrained", 20),
            ("cover", "expressive", 40),
            ("ending", "restrained", 20),
        ):
            inc: Counter[str] = Counter()
            slot1: Counter[str] = Counter()
            combos: set[tuple[str, ...]] = set()
            for seed in range(200):
                picks = sample_studio_studies(catalog, 3, images=1, role=role_name, tone=tone_name, seed=seed)
                handles = [_study_handle(r) for r, _, _ in picks]
                combos.add(tuple(sorted(handles)))
                for h in handles:
                    inc[h] += 1
                slot1[handles[0]] += 1
            self.assertGreaterEqual(len(combos), min_combos, (role_name, tone_name))
            self.assertLess(inc.most_common(1)[0][1] / 200, 0.55, (role_name, tone_name, inc.most_common(3)))
            self.assertLess(slot1.most_common(1)[0][1] / 200, 0.25, (role_name, tone_name, slot1.most_common(3)))
