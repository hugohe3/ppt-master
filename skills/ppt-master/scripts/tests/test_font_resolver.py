#!/usr/bin/env python3
"""
PPT Master - Font Resolution Regression Tests

Exercise bundled font data, the confirmation catalog, SVG checks and native
DrawingML output with self-contained fixtures.

Usage:
    python3 -m unittest tests.test_font_resolver

Examples:
    python3 -m unittest tests.test_font_resolver.FontCatalogTests

Dependencies:
    Standard library and the existing Confirm UI and SVG conversion modules.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from confirm_ui import server
from font_resolver import (
    EAST_ASIAN_SCRIPTS,
    catalog_entry_for_family,
    face_has_real_weight,
    is_east_asian_face,
    load_font_catalog,
    resolve_font_face,
)
from svg_quality.checker import SVGQualityChecker
from svg_quality.svg_contracts import check_text_property_contract
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes
from svg_to_pptx.drawingml.text_baseline import _ascent_ratio, font_vertical_metrics
from svg_to_pptx.drawingml.text_properties import quote_invalid_font_families
from svg_to_pptx.drawingml.theme_fonts import DML_NS, apply_theme_font_spec, load_theme_font_spec
from svg_to_pptx.drawingml.utils import (
    parse_font_family,
    redundant_font_stack_faces,
    unsafe_exported_font_faces,
)
from svg_to_pptx.pptx_package.cli import _source_resource_audit
from text_measure import _font_diagnostics, measure_text


SCRIPTS = Path(__file__).resolve().parents[1]
NS = {"a": DML_NS}


class FontCatalogTests(unittest.TestCase):
    def test_verified_sources_and_unique_names(self) -> None:
        catalog = load_font_catalog()
        records = json.loads((SCRIPTS / "font_catalog.json").read_text(encoding="utf-8"))["fonts"]
        self.assertEqual(len(catalog), len(records))
        curated = [entry for entry in records if entry["availability"] == "curated-ofl"]
        self.assertEqual(len(curated), 23)
        self.assertEqual(len({entry["family"] for entry in curated}), 18)
        self.assertEqual(len({entry["sha256"] for entry in curated}), len(curated))
        self.assertEqual(len({entry["filename"] for entry in curated}), len(curated))
        for entry in records:
            with self.subTest(source=entry["id"]):
                self.assertTrue(entry["scripts"])
                self.assertTrue(entry["category"])
                self.assertEqual(entry["real_weights"], sorted(set(entry["real_weights"])))
                for name in (entry["family"], *entry.get("aliases", ())):
                    self.assertEqual(resolve_font_face(name).family, entry["family"])
                if entry["availability"] != "curated-ofl":
                    self.assertNotIn("url", entry)
                    continue
                self.assertEqual((entry["license"], entry["outline"]), ("OFL-1.1", "truetype"))
                self.assertEqual(entry["fs_type"], 8 if entry["id"] == "smiley-sans" else 0)
                url = urlsplit(entry["url"])
                self.assertEqual(url.scheme, "https")
                if "archive_member" in entry:
                    self.assertTrue(url.path.endswith(".zip"))
                    self.assertEqual(entry["archive_member"], entry["filename"])
                    self.assertGreater(entry["archive_bytes"], 0)
                    self.assertRegex(entry["archive_sha256"], r"^[0-9a-f]{64}$")
                else:
                    self.assertEqual(unquote(url.path.split("/")[-1]), entry["filename"])
                self.assertTrue(entry["filename"].endswith(".ttf"))
                self.assertGreater(entry["bytes"], 0)
                self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
                for name in (entry["family"], *entry.get("aliases", ())):
                    self.assertEqual(catalog_entry_for_family(
                        name, entry["weight_class"], italic=entry.get("style") == "italic",
                    ), entry)
                if entry["axes"]:
                    low, default, high = entry["axes"]["wght"]
                    self.assertEqual(entry["weight_class"], default)
                    self.assertEqual(entry["real_weights"], list(range(int(low), int(high) + 1, 100)))

    def test_aliases_and_named_instances_preserve_export_names(self) -> None:
        for style, localized in (("Serif", "思源宋体"), ("Sans", "思源黑体")):
            family = f"Noto {style} SC"
            for alias in (localized, f"Source Han {style} SC", f"Noto {style} CJK SC", family.lower()):
                with self.subTest(alias=alias):
                    face = resolve_font_face(f" '{alias}' ")
                    self.assertEqual((face.family, face.weight), (family, 400))
                    self.assertTrue(is_east_asian_face(face))
                    medium = resolve_font_face(f"{alias} medium")
                    self.assertEqual(medium.family, family + " Medium")
                    self.assertEqual(medium.base_family, family)
                    self.assertEqual(medium.catalog_id, f"noto-{style.lower()}-sc")
                    self.assertEqual(medium.weight, 500)
                    self.assertTrue(face_has_real_weight(medium, 500))
                    self.assertFalse(face_has_real_weight(medium, 700))
        self.assertEqual(resolve_font_face("霞鹜文楷").family, "LXGW WenKai")
        self.assertEqual(resolve_font_face("马善政毛笔楷书").family, "Ma Shan Zheng")

    def test_real_weights_and_static_file_selection(self) -> None:
        for family in ("SimSun", "KaiTi", "FangSong", "STZhongsong", "LXGW WenKai", "Ma Shan Zheng"):
            self.assertEqual(resolve_font_face(family).real_weights, (400,))
            self.assertFalse(face_has_real_weight(family, 700))
        for family in ("Noto Serif SC", "Noto Sans SC", "Source Serif 4", "Inter", "Playfair Display",
                       "Space Grotesk", "IBM Plex Mono", "Microsoft YaHei", "DengXian", "Aptos Serif"):
            self.assertTrue(face_has_real_weight(family, 700), family)
        self.assertTrue(face_has_real_weight("Inter", 455))
        self.assertFalse(face_has_real_weight("Space Grotesk", 800))
        self.assertFalse(face_has_real_weight("IBM Plex Mono", 500))
        self.assertEqual(resolve_font_face("IBM Plex Mono").catalog_id, "ibm-plex-mono")
        self.assertEqual(resolve_font_face("IBM Plex Mono", 700).catalog_id, "ibm-plex-mono-bold")
        self.assertEqual(resolve_font_face("DengXian Light").weight, 300)
        self.assertIsNone(catalog_entry_for_family("Example Custom Font"))

    def test_italic_sources_and_upright_fallbacks(self) -> None:
        for family in ("Source Serif 4", "Playfair Display", "Inter"):
            for weight in (None, 400, 575, 700):
                with self.subTest(family=family, weight=weight):
                    regular = resolve_font_face(family, weight)
                    italic = resolve_font_face(family, weight, italic=True)
                    self.assertFalse(regular.italic)
                    self.assertTrue(italic.italic)
                    self.assertEqual(italic.catalog_id, regular.catalog_id + "-italic")
                    self.assertNotEqual(italic.file_sha256, regular.file_sha256)
                    self.assertEqual((italic.family, italic.weight), (family, weight or 400))
                    self.assertTrue(face_has_real_weight(italic, 575))
                    self.assertEqual(catalog_entry_for_family(family, weight, True)["id"], italic.catalog_id)
        for name in ("Fredoka", "得意黑", "IBM Plex Mono", "思源宋体 Medium", "Arial", "Unknown"):
            for weight in (None, 700):
                self.assertEqual(resolve_font_face(name, weight, True), resolve_font_face(name, weight))

    def test_swei_static_aliases_select_the_intended_source(self) -> None:
        for name in ("Swei Gothic CJK SC", "狮尾圆体", "獅尾圓體", "狮尾圆体 SC", "獅尾圓體SC"):
            with self.subTest(name=name):
                self.assertEqual(resolve_font_face(name).catalog_id, "swei-gothic-cjk-sc")
                self.assertEqual(resolve_font_face(name, 700, True).catalog_id, "swei-gothic-cjk-sc-bold")
                self.assertTrue(face_has_real_weight(name, 700))
                self.assertFalse(face_has_real_weight(name, 500))
        for suffix, weight in (("Regular", 400), ("Bold", 700)):
            face = resolve_font_face("Swei Gothic CJK SC " + suffix)
            self.assertEqual((face.family, face.weight), ("Swei Gothic CJK SC", weight))
            self.assertEqual(face.catalog_id, resolve_font_face(face.family, weight).catalog_id)

    def test_availability_distinguishes_target_platform_from_office_and_ofl(self) -> None:
        tiers = {
            "office-safe": ("Microsoft YaHei", "Microsoft YaHei Light", "SimSun"),
            "windows-language-feature": ("DengXian", "DengXian Light", "KaiTi", "FangSong"),
            "office-cloud": ("STZhongsong", "STKaiti", "STXihei", "STXingkai", "STFangsong",
                             "Aptos", "Aptos Display", "Aptos Serif", "Aptos Mono"),
            "platform": ("PingFang SC", "Songti SC", "Kaiti SC"),
            "curated-ofl": ("思源宋体", "Noto Sans SC Medium", "LXGW WenKai", "Inter"),
        }
        for tier, families in tiers.items():
            for family in families:
                with self.subTest(family=family):
                    self.assertEqual(resolve_font_face(family).availability, tier)
                    if tier == "platform":
                        stack = f"Inter, {family}"
                        self.assertEqual(parse_font_family(stack)["ea"], family)
                        self.assertEqual(unsafe_exported_font_faces(stack), {"ea": family})
                    else:
                        self.assertEqual(unsafe_exported_font_faces(family), {})

    def test_confirm_ui_and_export_use_the_same_faces(self) -> None:
        data = json.loads((SCRIPTS / "confirm_ui/static/catalogs.json").read_text(encoding="utf-8"))
        options = {row["id"]: row for row in server._build_catalogs()["fonts"]}
        self.assertEqual(len(options), len(data["fonts"]))
        for row in data["fonts"]:
            name = row["id"]
            with self.subTest(name=name):
                face = resolve_font_face(name)
                self.assertIsNotNone(face.catalog_id)
                self.assertEqual(row["availability"], face.availability)
                self.assertEqual(options[name]["availability"], face.availability)
                self.assertEqual(options[name]["real_weights"], list(face.real_weights))
                scripts = EAST_ASIAN_SCRIPTS.intersection(face.scripts) or set(face.scripts)
                self.assertEqual(set(row["scripts"]), scripts)
                if is_east_asian_face(face):
                    self.assertEqual(parse_font_family(f"Arial, {name}")["ea"], name)
                else:
                    self.assertEqual(parse_font_family(name)["latin"], name)
        for entry in load_font_catalog().values():
            if entry["availability"] == "curated-ofl":
                for name in (entry["family"], *entry.get("named_weights", ())):
                    self.assertIn(name, options)


class FontExportTests(unittest.TestCase):
    def test_invalid_css_names_warn_once_per_stack_without_blocking_export(self) -> None:
        root = ET.fromstring(
            '<svg font-family="Source Serif 4, Noto Serif SC">'
            '<g id="quote" style="font-family:Source Serif 4, Noto Serif SC">'
            '<text>Title<tspan font-family="Inter, 3D Face, serif">Body</tspan></text>'
            '</g></svg>'
        )
        result = {"warnings": [], "errors": []}
        check_text_property_contract(root, result)
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["warnings"]), 2)
        warning = next(w for w in result["warnings"] if "Source Serif" in w)
        self.assertIn("2 location(s)", warning)
        self.assertIn('<g id="quote">', warning)
        self.assertIn("browser", warning)
        self.assertIn("font-family=\"'Source Serif 4', Noto Serif SC\"", warning)
        self.assertIn("Inter, '3D Face', serif", " ".join(result["warnings"]))
        self.assertEqual(root.get("font-family"), "Source Serif 4, Noto Serif SC")

    def test_only_complete_literal_font_lists_are_repaired(self) -> None:
        raw = """Red/Black, "Face, 2 (SC)", Source Serif 4, sans-serif"""
        quoted = """'Red/Black', "Face, 2 (SC)", 'Source Serif 4', sans-serif"""
        self.assertEqual(quote_invalid_font_families(raw), quoted)
        self.assertEqual(quote_invalid_font_families(quoted), quoted)
        for stack in ("'Source Serif 4", "Face 2, 'unfinished", "var(--font, Face 2)", "Face 2 /* test */"):
            self.assertEqual(quote_invalid_font_families(stack), stack)

    def test_valid_css_font_lists_do_not_warn(self) -> None:
        for stack in (
            "Inter, Noto Sans SC Medium, sans-serif", "H1, DIN-1451, 思源宋体, serif",
            """'Source Serif 4', "Family, 2", system-ui""", r"Source Serif \34 , serif",
            "var(--heading, 'Source Serif 4')", "inherit",
        ):
            with self.subTest(stack=stack):
                result = {"warnings": [], "errors": []}
                check_text_property_contract(ET.Element("svg", {"font-family": stack}), result)
                self.assertEqual(result, {"warnings": [], "errors": []})

    def test_stacks_preserve_css_and_language_fallbacks(self) -> None:
        for stack, latin, ea in (
            ("sans-serif", "Segoe UI", "Microsoft YaHei"),
            ("serif", "Times New Roman", "SimSun"),
            ("system-ui, monospace", "Consolas", "Microsoft YaHei"),
            ("'Noto Serif SC Medium', serif", "Noto Serif SC Medium", "Noto Serif SC Medium"),
            ("'霞鹜文楷', Cambria, serif", "Cambria", "LXGW WenKai"),
            ("Source Serif 4, 思源宋体", "Source Serif 4", "Noto Serif SC"),
            ("'Source Serif 4', 'Noto Serif SC'", "Source Serif 4", "Noto Serif SC"),
            ("Inter, 华文中宋", "Inter", "STZhongsong"),
            ("Aptos, Source Han Sans SC", "Aptos", "Noto Sans SC"),
        ):
            self.assertEqual(parse_font_family(stack), {"latin": latin, "ea": ea}, stack)
            self.assertEqual(redundant_font_stack_faces(stack), {})
        self.assertEqual(parse_font_family("Source Serif 4", "ja-JP")["ea"], "Yu Mincho")
        self.assertEqual(parse_font_family("system-ui", "zh-Hant")["ea"], "Microsoft JhengHei")
        self.assertEqual(parse_font_family("Arial", "ko-KR")["ea"], "Malgun Gothic")
        self.assertEqual(redundant_font_stack_faces("Noto Serif SC, 思源宋体"), {})
        self.assertEqual(
            redundant_font_stack_faces("SF Pro Display, Segoe UI"),
            {"latin": ["SF Pro Display", "Segoe UI"]},
        )
        self.assertEqual(
            redundant_font_stack_faces("Hiragino Sans, Microsoft YaHei"),
            {"ea": ["Hiragino Sans", "Microsoft YaHei"]},
        )
        self.assertEqual(unsafe_exported_font_faces("Custom Sans, Noto Sans SC"), {"latin": "Custom Sans"})

    def test_checker_audit_and_run_xml_keep_curated_and_cloud_faces(self) -> None:
        pairs = (
            ("Source Serif 4", "Noto Serif SC Medium"), ("Inter", "Noto Sans SC Medium"),
            ("Cambria", "LXGW WenKai"), ("Playfair Display", "Ma Shan Zheng"),
            ("Space Grotesk", "Noto Serif TC"), ("IBM Plex Mono", "Noto Serif JP"),
            ("Aptos", "Noto Sans KR"), ("Aptos Display", "STZhongsong"),
            ("Aptos Serif", "STKaiti"), ("Aptos Mono", "STXihei"),
            ("Arial", "STXingkai"), ("Georgia", "STFangsong"), ("Inter", "Microsoft YaHei"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            svg = Path(tmp) / "01_fonts.svg"
            lines = "".join(
                f'<text x="64" y="{60 + i * 42}" font-family="{latin}, {ea}">A中</text>'
                for i, (latin, ea) in enumerate(pairs)
            )
            svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
                'data-pptx-page-role="content" lang="zh-CN">'
                f'<g id="sample" font-size="24" data-pptx-bounds="40 20 400 660">{lines}</g></svg>',
                encoding="utf-8",
            )
            report = SVGQualityChecker(quick_generate=True).check_file(str(svg))
            self.assertEqual(report["errors"], [])
            self.assertFalse(any("Font stack" in item for item in report["warnings"]), report["warnings"])
            self.assertEqual(_source_resource_audit([svg])["fonts"]["unsafe_exported_faces"], [])
            xml, *_ = convert_svg_to_slide_shapes(svg, resource_root=svg.parent)
            runs = ET.fromstring(xml).findall(".//a:r/a:rPr", NS)
            self.assertEqual(tuple(
                (run.find("a:latin", NS).get("typeface"), run.find("a:ea", NS).get("typeface"))
                for run in runs
            ), pairs)

    def test_theme_updates_only_active_script_in_both_collections(self) -> None:
        scripts = ("Hans", "Hant", "Jpan", "Hang", "Arab")
        fonts = "".join(f'<a:font script="{s}" typeface="old-{s}"/>' for s in scripts)
        roles = ("majorFont", "minorFont")
        collections = "".join(
            f'<a:{role}><a:latin/><a:ea/><a:cs/>{fonts}</a:{role}>' for role in roles
        )
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            theme = project / "ppt/theme/theme1.xml"
            theme.parent.mkdir(parents=True)
            for language, family, active in (
                ("zh-Hans", "Noto Serif SC Medium", "Hans"),
                ("zh-Hant", "LXGW WenKai", "Hant"),
                ("zh-yue-Hant-HK", "LXGW WenKai", "Hant"),
                ("zh-CN-x-hk", "STZhongsong", "Hans"),
                ("zh-HK", "Noto Serif TC", "Hant"),
                ("ja-JP", "Noto Serif JP", "Jpan"),
                ("ko-KR", "Noto Sans KR", "Hang"),
                (None, "Noto Serif JP", "Jpan"),
            ):
                with self.subTest(language=language):
                    (project / "spec_lock.md").write_text(
                        f"# Spec Lock\n## typography\n- font_family: Inter, {family}\n", encoding="utf-8",
                    )
                    theme.write_text(
                        f'<a:theme xmlns:a="{DML_NS}"><a:fontScheme>{collections}</a:fontScheme></a:theme>',
                        encoding="utf-8",
                    )
                    apply_theme_font_spec(project, load_theme_font_spec(project, language))
                    for role in roles:
                        node = ET.parse(theme).find(f".//a:{role}", NS)
                        self.assertEqual(node.find("a:ea", NS).get("typeface"), family)
                        self.assertEqual(
                            {e.get("script"): e.get("typeface") for e in node.findall("a:font", NS)},
                            {s: family if s == active else f"old-{s}" for s in scripts},
                        )


class FontMetricTests(unittest.TestCase):
    def test_all_verified_metrics_match_source_records(self) -> None:
        for entry in load_font_catalog().values():
            if entry["availability"] != "curated-ofl":
                continue
            with self.subTest(source=entry["id"]):
                weight = str(entry["weight_class"])
                style = entry.get("style", "normal")
                metrics = font_vertical_metrics(entry["family"], weight, style)
                self.assertEqual(metrics["sha256"], entry["sha256"])
                if style == "italic":
                    self.assertEqual(font_vertical_metrics(entry["family"], "bold", style), metrics)
                self.assertEqual(metrics["units_per_em"], entry["units_per_em"])
                self.assertEqual(metrics["hhea"][:2], [entry["ascent"], entry["descent"]])
                self.assertEqual(len(metrics["hhea"]), 3)
                self.assertEqual(len(metrics["typo"]), 3)
                self.assertIn("fsSelection", metrics)
                self.assertEqual(metrics["win"], [entry["win_ascent"], entry["win_descent"]])

    def test_baseline_and_calibration_are_independent_of_local_fonts(self) -> None:
        self.assertEqual(_ascent_ratio("思源宋体 Medium", "normal", "normal"), Fraction(1151, 1437))
        self.assertEqual(_ascent_ratio("Noto Sans SC Medium", "400", "normal"), Fraction(1160, 1448))
        self.assertEqual(_ascent_ratio("霞鹜文楷", "bold", "italic"), Fraction(1032, 1317))
        self.assertEqual(_ascent_ratio("Ma Shan Zheng", "normal", "normal"), Fraction(880, 1000))
        self.assertEqual(_ascent_ratio("Inter", "normal", "normal"), Fraction(1984, 2478))
        self.assertEqual(_ascent_ratio("Unlisted", "bold", "normal"), Fraction(4, 5))
        roles = {"title": {"family": "Inter, 霞鹜文楷", "weight": "bold"}}
        with patch("text_measure.subprocess.run", side_effect=FileNotFoundError):
            latin, ea = _font_diagnostics(roles, ["A中"])
        self.assertEqual(latin["vertical_metrics"]["units_per_em"], 2048)
        self.assertTrue(latin["real_bold"])
        self.assertFalse(ea["real_bold"])
        self.assertEqual(ea["vertical_metrics"]["win_ascent"], 1032)
        with patch("text_measure.subprocess.run", side_effect=AssertionError):
            self.assertEqual(measure_text("A中", size=24, family="Inter, 霞鹜文楷"),
                             measure_text("A中", size=24, family="LXGW WenKai, Inter"))
