#!/usr/bin/env python3
"""PPT Master - Picture extraction resource tests

Check relocated page links and self-contained SVG assets before export.

Usage:
    python3 -m unittest tests.test_extract_svg_pictures

Examples:
    python3 -m unittest tests.test_extract_svg_pictures.PictureResourceTests

Dependencies:
    Pillow and local PPT Master scripts.
"""

import base64
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree as ET

from PIL import Image

from extract_svg_pictures import main
from resource_paths import resolve_external_image_reference, svg_image_payload_error
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes


def _svg(body: str) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{body}</svg>'


def _image(href: str) -> str:
    return f'<image href="{href}" width="32" height="32"/>'


def _embedded_image(svg: bytes) -> bytes:
    image, = ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}image")
    return base64.b64decode(image.get("href").partition(",")[2], validate=True)


class PictureResourceTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.src = self.root / "src"
        self.src.mkdir()
        self.source = self.src / "page.svg"
        self.output = self.root / "svg_output" / "01_page.svg"
        self.images = self.root / "images"
        self.asset = self.images / "Art %20 #1.svg"
        self.inventory = self.root / "inventory.json"

    def _extract(self, selected: str, remaining: str = "", *, error: str = "") -> None:
        group = f'<g id="art" data-pptx-frame="0 0 32 32">{selected}</g>'
        self.source.write_text(_svg(group + remaining), encoding="utf-8")
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            result = main([
                str(self.source), "--select", "art", "--asset-name", f"art={self.asset.name}",
                "--images-dir", str(self.images), "--inventory", str(self.inventory),
                "--output", str(self.output),
            ])
        self.assertEqual(result, 1 if error else 0, errors.getvalue())
        if error:
            self.assertIn(error, errors.getvalue())
            for path in (self.output, self.images, self.inventory):
                self.assertFalse(path.exists(), path)

    def test_relocation_quotes_literal_percent_hash_and_space_once(self) -> None:
        names = ("A%20B.png", "A B.png", "A%23B.png", "A#B.png")
        for index, name in enumerate(names):
            Image.new("RGB", (2, 2), (index, 0, 0)).save(self.src / name)
        self._extract('<rect width="10" height="10"/>', "".join(_image(quote(name)) for name in names))
        images = ET.parse(self.output).getroot()
        resolved = [resolve_external_image_reference(self.output.parent, image.get("href")) for image in images]
        self.assertEqual(resolved, [self.asset, *(self.src / name for name in names)])
        item, = json.loads(self.inventory.read_text(encoding="utf-8"))["items"]
        self.assertEqual(item["href"], "../images/Art%20%2520%20%231.svg")

    def test_nested_paths_use_their_own_directories_and_export_as_one_asset(self) -> None:
        layer = self.src / "sub" / "layer.svg"
        inner = layer.parent / "art" / "inner.svg"
        inner.parent.mkdir(parents=True)
        Image.new("RGB", (2, 2), "blue").save(self.src / "logo.png")
        logo = inner.parent / "logo.png"
        Image.new("RGB", (2, 2), "red").save(logo)
        inner.write_text(_svg(_image("logo.png")), encoding="utf-8")
        layer.write_text(_svg(_image("art/inner.svg")), encoding="utf-8")
        self._extract(_image("sub/layer.svg"))
        item, = json.loads(self.inventory.read_text(encoding="utf-8"))["items"]
        self.assertEqual(item["embeddedResources"], ["sub/art/inner.svg", "sub/art/logo.png", "sub/layer.svg"])
        asset = self.asset.read_bytes()
        self.assertIsNone(svg_image_payload_error(asset))
        self.assertEqual(_embedded_image(_embedded_image(_embedded_image(asset))), logo.read_bytes())
        xml, media, *_ = convert_svg_to_slide_shapes(self.output, resource_root=self.root)
        self.assertEqual(xml.count("<p:pic>"), 1)
        self.assertIn(asset, media.values())

    def test_mixed_case_inline_references_survive_extraction_and_relocation(self) -> None:
        data = io.BytesIO()
        Image.new("RGB", (2, 2), "blue").save(data, "PNG")
        uri = "DaTa:image/png;BASE64," + quote(base64.b64encode(data.getvalue())) + "#left"
        self._extract(_image(uri), _image(uri))
        self.assertEqual(ET.parse(self.output).getroot()[1].get("href"), uri)
        selected, = ET.parse(self.asset).getroot().iter("{http://www.w3.org/2000/svg}image")
        self.assertEqual(selected.get("href"), uri)
        self.assertIsNone(svg_image_payload_error(self.asset.read_bytes()))

    def test_bad_dependencies_fail_before_any_output(self) -> None:
        layer = self.src / "layer.svg"
        (self.root / "outside.png").write_bytes(b"outside")
        for contents, message in (
            (_svg(_image("../outside.png")), "escapes --resource-root"),
            (_svg(_image("layer.svg")), "Circular SVG resource"),
            (_svg(_image("missing.png")), "does not exist"),
            (_svg('<rect src="outside.png"/>'), "not closed"),
            ('<?xml-stylesheet href="bad.css"?>' + _svg(_image("layer.svg")), "stylesheet"),
            ('<?xml version="1.0" encoding="x-foo"?>' + _svg(""), "invalid SVG XML"),
        ):
            with self.subTest(message=message):
                layer.write_text(contents, encoding="utf-8")
                self._extract(_image("layer.svg"), error=message)
