#!/usr/bin/env python3
"""PPT Master - Source image format regressions

Check that archived image bytes and native project assets stay distinct.

Usage:
    python3 -m unittest tests.test_source_image_formats

Examples:
    python3 -m unittest tests.test_source_image_formats.SourceImageFormatTests

Dependencies:
    Pillow, beautifulsoup4, markdownify and requests.
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from PIL import Image

BACKEND = Path(__file__).resolve().parents[1] / "source_to_md"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import doc_to_md  # noqa: E402
import web_to_md  # noqa: E402
from project_manager import ProjectManager  # noqa: E402
from svg_to_pptx.drawingml.elements import load_project_image_source  # noqa: E402


def _image_bytes(fmt: str) -> bytes:
    with Image.new("RGB", (32, 32), "red") as image, io.BytesIO() as stream:
        image.save(stream, fmt)
        return stream.getvalue()


class SourceImageFormatTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # A format signature suffices for intake when Pillow lacks a codec.
        self.images = {
            ".ico": _image_bytes("ICO"),
            ".avif": _image_bytes("AVIF") if "AVIF" in Image.SAVE else b"\0\0\0\x18ftypavif",
            ".heic": b"\0\0\0\x18ftypheic",
            ".png": _image_bytes("PNG"),
        }

    def _check_manifest(self, folder: Path) -> None:
        entries = json.loads((folder / "image_manifest.json").read_text(encoding="utf-8"))
        self.assertCountEqual([Path(row["filename"]).suffix.lower() for row in entries], self.images)
        for entry in entries:
            path = folder / entry["filename"]
            ext = path.suffix.lower()
            with self.subTest(suffix=ext):
                self.assertEqual(path.read_bytes(), self.images[ext])
                self.assertEqual(entry["asset_kind"], "bitmap")
                self.assertIs(entry["pptx_native_supported"], ext == ".png")
                self.assertIs(entry["svg_renderable"], ext == ".png")
                image = ET.Element("{http://www.w3.org/2000/svg}image", href=path.name)
                if ext == ".png":
                    self.assertEqual(load_project_image_source(image, folder).img_data, self.images[ext])
                else:
                    with self.assertRaisesRegex(ValueError, "unsupported file extension"):
                        load_project_image_source(image, folder)

    def test_local_html_records_originals_but_only_stages_native_images(self) -> None:
        html = self.root / "page.html"
        tags = []
        for ext, data in self.images.items():
            source = self.root / ("photo" + ext.upper())
            source.write_bytes(data)
            tags.append(f'<img src="{source.name}">')
        html.write_text("".join(tags), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            doc_to_md.convert_to_markdown(str(html))
        assets = self.root / "page_files"
        self._check_manifest(assets)

        # An old manifest may overstate native support and reference missing files.
        manifest = assets / "image_manifest.json"
        rows = json.loads(manifest.read_text(encoding="utf-8"))
        rows[0]["pptx_native_supported"] = True
        rows.extend([{"filename": "missing.png"}, {"filename": "missing/nested.png"}])
        manifest.write_text(json.dumps(rows), encoding="utf-8")
        manager = ProjectManager(base_dir=self.root / "projects")
        with redirect_stdout(io.StringIO()):
            project = Path(manager.init_project("formats", quick_generate=True))
            summary = manager.import_sources(str(project), [str(html.with_suffix(".md"))], copy=True)
        self.assertEqual(summary["skipped"], [])
        images = project / "images"
        entry, = json.loads((images / "image_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((images / entry["filename"]).read_bytes(), self.images[".png"])
        for row in rows[:len(self.images)]:
            name = row["filename"]
            self.assertEqual((project / "sources/page_files" / name).read_bytes(), (assets / name).read_bytes())

    def test_web_flags_follow_detected_bytes_even_with_png_urls(self) -> None:
        tags = "".join(f'<img src="photo{i}.png">' for i in range(len(self.images)))
        soup = web_to_md.BeautifulSoup(tags, "html.parser")
        responses = [Mock(content=data, headers={"Content-Type": "image/png"}) for data in self.images.values()]
        with patch.object(web_to_md, "_http_get", side_effect=responses):
            saved = web_to_md.download_and_rewrite_images(soup, "https://example.invalid/", str(self.root), "media")
        self.assertEqual(saved, len(self.images))
        self._check_manifest(self.root)
