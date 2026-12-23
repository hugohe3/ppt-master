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
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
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
        with patch("composition_recall._STUDIES", self.root):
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
        with patch("composition_recall._STUDIES", self.root), redirect_stdout(StringIO()) as out:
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
