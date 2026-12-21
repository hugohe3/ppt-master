#!/usr/bin/env python3
"""
PPT Master - Imported Image Tests

Exercise provenance merging, image analysis and the Quick Mode quality gate.

Usage:
    python3 -m unittest tests.test_import_sources_images

Examples:
    python3 -m unittest tests.test_import_sources_images.ImportedImageTests

Dependencies:
    Pillow and the project and checker CLIs.
"""

from __future__ import annotations

import csv
import io
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image

_SCRIPTS = Path(__file__).resolve().parents[1]
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import analyze_images  # noqa: E402
import project_manager  # noqa: E402
from svg_quality.image_references import read_image_sources_manifest  # noqa: E402


class ImportedImageTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "import_ppt169_20261221"
        self.images = self.project / "images"
        self.manifest = self.images / "image_sources.json"
        self.csv = self.project / "analysis/image_analysis.csv"
        self.project.mkdir()
        self.assets = self.root / "article_files"
        self.assets.mkdir()
        self.photo = self.assets / "museum.png"
        Image.new("RGB", (320, 180), "#18527F").save(self.photo)
        self.article = self.root / "article.md"
        self.article.write_text("![Museum](article_files/museum.png)", encoding="utf-8")

    def _import(self, *sources: str | Path, expected: int = 0) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = project_manager.main(["import-sources", str(self.project), *map(str, sources), "--copy"])
        self.assertEqual(code, expected, out.getvalue() + err.getvalue())
        return out.getvalue() + err.getvalue()

    def _sources(self) -> dict:
        payload, error = read_image_sources_manifest(self.manifest)
        self.assertIsNone(error)
        return payload

    def _rows(self) -> dict:
        with self.csv.open(newline="", encoding="utf-8") as handle:
            return {row["Filename"]: row for row in csv.DictReader(handle)}

    def test_article_directory_analyzed_once_and_referenced_without_warnings(self) -> None:
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (30, 50)).save(self.assets / "room,1.jpg", exif=exif)
        with patch.object(analyze_images, "analyze_images", wraps=analyze_images.analyze_images) as analyze:
            output = self._import(self.article, self.assets)
        analyze.assert_called_once_with(str(self.images))
        self.assertIn("Runtime image copies:", output)
        self.assertIn("Images staged: 2 (image_sources.json & analysis/image_analysis.csv ready)", output)
        self.assertNotIn("Image Size Analysis Report", output)
        items = {item["filename"]: item for item in self._sources()["items"]}
        rows = self._rows()
        self.assertEqual(items.keys(), rows.keys())
        for name, width, height in (("museum.png", 320, 180), ("room,1.jpg", 50, 30)):
            item = items[name]
            self.assertEqual((item["width"], item["height"]), (width, height))
            self.assertEqual((rows[name]["Width"], rows[name]["Height"]), (str(width), str(height)))
            self.assertEqual(item["provider"], "provided")
            self.assertEqual(item["status"], "Existing")
            self.assertEqual(item["selection_method"], "imported-source")
            self.assertEqual(item["license_tier"], "manual")
            self.assertIs(item["attribution_required"], False)
            self.assertEqual(item["attribution_text"], "")
            self.assertEqual((self.project / item["source_path"]).read_bytes(), (self.assets / name).read_bytes())

        slide = self.project / "svg_output/01_museum.svg"
        slide.parent.mkdir()
        slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="en-US" '
            'data-pptx-page-role="cover" font-family="Arial, sans-serif">'
            '<g id="photo" data-pptx-bounds="80 200 320 180">'
            '<image x="80" y="200" width="320" height="180" href="../images/museum.png" '
            'preserveAspectRatio="xMidYMid meet"/></g></svg>', encoding="utf-8",
        )
        check = subprocess.run(
            [sys.executable, _SCRIPTS / "svg_quality_checker.py", self.project, "--quick-generate",
             "--canonical-authoring", "--stage", "final", "--receipt", "json"],
            capture_output=True, encoding="utf-8",
        )
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        result = json.loads(check.stdout)
        self.assertEqual((result["blocking_count"], result["warning_count"]), (0, 0), result)

    def test_companion_collision_and_reimport_preserve_existing_entries(self) -> None:
        self.images.mkdir()
        Image.new("RGB", (10, 20)).save(self.images / "museum.png")
        Image.new("RGB", (10, 30)).save(self.images / "unrelated.png")
        (self.assets / "image_manifest.json").write_text('[{"filename":"museum.png"}]', encoding="utf-8")
        old = {
            "filename": "museum.png", "provider": "custom", "author": "A. Jones",
            "attribution_required": True, "attribution_text": "Credit A. Jones", "extra": {"a": [1]},
        }
        self.manifest.write_text(json.dumps({"generated_at": "keep", "other": 8, "items": [old]}), encoding="utf-8")
        self.assertIn("Images staged: 1", self._import(self.article, self.photo))
        result = self._sources()
        self.assertEqual(result["generated_at"], "keep")
        self.assertEqual(result["other"], 8)
        first, second = result["items"]
        self.assertEqual(first, old)
        self.assertEqual(second["filename"], "museum_2.png")
        self.assertEqual(second["source_path"], "sources/article_files/museum.png")
        self.assertEqual(second["width"], 320)
        before = self.manifest.read_bytes()
        self.csv.write_text("obsolete", encoding="utf-8")
        self._import(self.article)
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertEqual(set(self._rows()), {"museum.png", "museum_2.png", "unrelated.png"})

    def test_existing_key_is_case_insensitive_even_before_copy(self) -> None:
        self.images.mkdir()
        original = b'{"items":[{"filename":"Museum.PNG","provider":"reviewed"}]}'
        self.manifest.write_bytes(original)
        self._import(self.photo)
        self.assertEqual(self.manifest.read_bytes(), original)
        self.assertEqual(self._rows()["museum.png"]["Width"], "320")

    def test_case_only_collisions_and_explicit_runtime_files(self) -> None:
        other = self.root / "Museum.png"
        Image.new("RGB", (70, 30)).save(other)
        self._import(self.photo, other)
        items = self._sources()["items"]
        self.assertEqual([item["width"] for item in items], [320, 70])
        self.assertEqual({i["filename"].casefold() for i in items}, {"museum.png", "museum_2.png"})
        self.assertEqual(len(self._rows()), 2)
        local = self.images / "supplied.png"
        local.write_bytes(self.photo.read_bytes())
        self._import(local)
        self.assertEqual(self._sources()["items"][-1]["filename"], local.name)
        self.assertEqual(len(self._rows()), 3)

    def test_unreadable_image_keeps_provenance_without_inventing_dimensions(self) -> None:
        broken = self.root / "broken.jpg"
        broken.write_bytes(b"unreadable image")
        output = self._import(self.photo, broken)
        self.assertIn("dimensions unavailable", output)
        self.assertIn(broken.name, output)
        self.assertEqual(set(self._rows()), {self.photo.name})
        item = self._sources()["items"][-1]
        self.assertEqual(item["filename"], broken.name)
        self.assertNotIn("width", item)
        self.assertNotIn("height", item)

    def test_vector_display_ratio_is_not_an_intrinsic_size(self) -> None:
        (self.assets / "diagram.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
        (self.assets / "image_manifest.json").write_text(
            '[{"filename":"diagram.svg","display_ratio":2.0}]', encoding="utf-8",
        )
        self.assertIn("dimensions unavailable", self._import(self.article))
        items = {item["filename"]: item for item in self._sources()["items"]}
        self.assertNotIn("width", items["diagram.svg"])
        self.assertEqual(self._rows()["diagram.svg"]["RatioSource"], "manifest")

    def test_vectors_use_intrinsic_bounds_without_rasterizing(self) -> None:
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 180"/>'
        emf = bytearray(108)
        struct.pack_into("<14I", emf, 0, 1, 88, 0, 0, 400, 200, 0, 0, 4000, 2000, 0x464D4520, 65536, 108, 2)
        struct.pack_into("<5I", emf, 88, 14, 20, 0, 0, 20)
        header = struct.pack("<IH4hHI", 0x9AC6CDD7, 0, 0, 0, 300, 150, 72, 0)
        checksum = 0
        for word in struct.unpack("<10H", header):
            checksum ^= word
        wmf = header + struct.pack("<4HIHIHIH", checksum, 1, 9, 0x300, 12, 0, 3, 0, 3, 0)
        (self.assets / "plan.svg").write_bytes(svg)
        (self.assets / "plan.emf").write_bytes(emf)
        (self.root / "plan.wmf").write_bytes(wmf)
        (self.assets / "image_manifest.json").write_text(
            '[{"filename":"plan.svg"},{"filename":"plan.emf","display_ratio":2.0}]', encoding="utf-8",
        )
        self._import(self.article, self.root / "plan.wmf")
        items = {item["filename"]: item for item in self._sources()["items"]}
        rows = self._rows()
        for name, width in (("plan.svg", 360), ("plan.emf", 400), ("plan.wmf", 300)):
            self.assertEqual((items[name]["width"], items[name]["height"]), (width, width / 2))
            self.assertEqual(float(rows[name]["Width"]), width)
            self.assertEqual(rows[name]["SvgRenderable"], str(name == "plan.svg"))
        self.assertEqual((self.images / "plan.wmf").read_bytes(), wmf)
        (self.images / "image_manifest.json").write_text(
            '[{"filename":"plan.emf","display_ratio":9.0}]', encoding="utf-8",
        )
        refresh = subprocess.run(
            [sys.executable, _SCRIPTS / "analyze_images.py", self.images],
            capture_output=True, text=True,
        )
        self.assertEqual(refresh.returncode, 0, refresh.stderr)
        refreshed = self._rows()
        for name in ("plan.svg", "plan.emf", "plan.wmf"):
            self.assertEqual(refreshed[name]["RatioSource"], "native")
            for key in ("Width", "Height", "SvgRenderable"):
                self.assertEqual(refreshed[name][key], rows[name][key])

    def test_invalid_manifest_stops_without_overwriting_it(self) -> None:
        self.images.mkdir()
        for content in (
            b"\xff", b"{", b"[]", b'{"items":[{}]}', b'{"items":[{"filename":"../a.png"}]}',
            b'{"items":[{"filename":"a.png"},{"filename":"A.png"}]}',
        ):
            with self.subTest(content=content):
                self.manifest.write_bytes(content)
                output = self._import(self.photo, expected=1)
                self.assertIn("image_sources.json", output)
                self.assertNotIn("ready", output)
                self.assertEqual(self.manifest.read_bytes(), content)
                self.assertFalse((self.images / self.photo.name).exists())
                self.assertFalse(self.csv.exists())

    def test_failed_atomic_replace_leaves_original_manifest_intact(self) -> None:
        self.images.mkdir()
        original = b'{"items":[]}'
        self.manifest.write_bytes(original)
        with patch("os.replace", side_effect=OSError("replace interrupted")):
            self.assertIn("replace interrupted", self._import(self.photo, expected=1))
        self.assertEqual(self.manifest.read_bytes(), original)
        self.assertEqual(list(self.images.glob("*.tmp")), [])

    def test_text_only_and_disabled_propagation_do_not_touch_the_image_pool(self) -> None:
        (self.assets / "image_manifest.json").write_text('[{"filename":"museum.png"}]', encoding="utf-8")
        self.assertNotIn("Images staged", self._import(self.article, "--no-image-propagation"))
        self.assertFalse(self.images.exists())
        self.assertFalse(self.csv.exists())
        self._import(self.photo, "--no-image-propagation")
        before = self.manifest.read_bytes()
        self.csv.write_text("unchanged", encoding="utf-8")
        text = self.root / "text.md"
        text.write_text("# Text only", encoding="utf-8")
        self.assertNotIn("Images staged", self._import(text))
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertEqual(self.csv.read_text(encoding="utf-8"), "unchanged")
