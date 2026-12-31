#!/usr/bin/env python3
"""PPT Master - Native raster optimization tests

Exercise per-export image reuse independently of picture geometry and relationships.

Usage:
    python3 -m unittest tests.test_pptx_image_cache

Examples:
    python3 -m unittest tests.test_pptx_image_cache.ImageCacheTests

Dependencies:
    Pillow and local PPT Master scripts.
"""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from pptx_to_svg.emu_units import EMU_PER_PX, NS  # noqa: E402
from svg_to_pptx.drawingml import elements  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.pptx_package.builder import create_pptx_with_native_svg  # noqa: E402


class ImageCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "photo.png"
        Image.new("RGBA", (640, 320), (60, 80, 100, 128)).save(self.source)

    def _slide(self, name: str, body: str) -> Path:
        path = self.root / f"{name}.svg"
        path.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{body}</svg>',
            encoding="utf-8",
        )
        return path

    def test_one_encoding_per_export_preserves_slide_relationships_and_windows(self) -> None:
        (self.root / "copy.png").write_bytes(self.source.read_bytes())
        slides = [
            self._slide(
                "01",
                '<g id="left"><image href="photo.png" width="50" height="50" '
                'preserveAspectRatio="xMinYMid slice"/></g>'
                '<g id="right"><image x="100" href="photo.png" width="50" height="50" '
                'preserveAspectRatio="xMaxYMid slice"/></g>',
            ),
            self._slide("02", '<image href="copy.png" x="300" width="100" height="50"/>'),
        ]
        with patch.object(elements, "_encode_optimized_image", wraps=elements._encode_optimized_image) as encode:
            for run in (1, 2):
                output = self.root / f"deck{run}.pptx"
                self.assertTrue(create_pptx_with_native_svg(
                    slides, output, resource_root=self.root, pptx_structure="flat",
                    image_max_dimension=160, verbose=False,
                ))
                self.assertEqual(encode.call_count, run)

        with zipfile.ZipFile(output) as deck:
            media, = [name for name in deck.namelist() if name.startswith("ppt/media/")]
            with Image.open(io.BytesIO(deck.read(media))) as image:
                self.assertEqual(image.size, (160, 80))
                self.assertEqual(image.getpixel((0, 0))[3], 128)
            for number, positions in ((1, [0, 100]), (2, [300])):
                slide = ET.fromstring(deck.read(f"ppt/slides/slide{number}.xml"))
                rels = ET.fromstring(deck.read(f"ppt/slides/_rels/slide{number}.xml.rels"))
                images = {rel.get("Id"): rel.get("Target") for rel in rels if rel.get("Type").endswith("/image")}
                pictures = slide.findall(".//p:pic", NS)
                ids = [pic.find(".//a:blip", NS).get(f"{{{NS['r']}}}embed") for pic in pictures]
                self.assertEqual(len(set(ids)), len(positions))
                self.assertEqual(set(ids), set(images))
                self.assertEqual(set(images.values()), {f"../media/{Path(media).name}"})
                offsets = [int(pic.find(".//a:off", NS).get("x")) for pic in pictures]
                self.assertEqual(offsets, [x * EMU_PER_PX for x in positions])
                crops = [rect.attrib for rect in slide.findall(".//a:srcRect", NS)]
                if number == 1:
                    self.assertEqual([(crop["l"], crop["r"]) for crop in crops], [("0", "50000"), ("50000", "0")])
                else:
                    self.assertEqual(crops, [])

    def test_crop_floor_and_display_scale_select_independent_sizes(self) -> None:
        slide = self._slide(
            "01",
            '<image href="photo.png" width="120" height="60" preserveAspectRatio="none"/>'
            '<svg x="150" y="0" width="120" height="60" viewBox="0 0 0.25 1" '
            'preserveAspectRatio="none" overflow="hidden">'
            '<image href="photo.png" x="0" y="0" width="1" height="1" preserveAspectRatio="none"/></svg>',
        )
        cache = {}
        for sizing, cap, scale, widths in (
            ("cap", 160, 2, [160, 480]),
            ("cap", 320, 2, [320, 480]),
            ("display", 640, 1, [120, 480]),
            ("display", 640, 2, [240, 640]),
        ):
            _, media, *_ = convert_svg_to_slide_shapes(
                slide, resource_root=self.root, image_cache=cache,
                image_sizing=sizing, image_max_dimension=cap, image_scale=scale,
            )
            self.assertEqual([Image.open(io.BytesIO(data)).width for data in media.values()], widths)

    def test_quality_orientation_and_replaced_source_are_respected(self) -> None:
        photo = self.root / "photo.jpg"
        slide = self._slide("01", '<image href="photo.jpg" width="32" height="32"/>')
        cache = {}
        exif = Image.Exif()
        image = Image.linear_gradient("L").resize((320, 160)).convert("RGB")
        for orientation, expected in ((6, (40, 80)), (1, (80, 40))):
            exif[274] = orientation
            image.save(photo, exif=exif)
            outputs = []
            for quality in (20, 90, 20):
                _, media, *_ = convert_svg_to_slide_shapes(
                    slide, resource_root=self.root, image_cache=cache,
                    image_max_dimension=80, image_quality=quality,
                )
                data, = media.values()
                outputs.append(data)
                with Image.open(io.BytesIO(data)) as result:
                    self.assertEqual((result.format, result.size), ("JPEG", expected))
            self.assertNotEqual(outputs[0], outputs[1])
            self.assertEqual(outputs[0], outputs[2])

    def test_animation_and_disabled_optimization_keep_original_bytes(self) -> None:
        gif = self.root / "clip.gif"
        first, last = [Image.new("RGB", (80, 40), color) for color in ("red", "blue")]
        first.save(gif, save_all=True, append_images=[last], duration=100)
        slide = self._slide(
            "01",
            '<image href="photo.png" width="16" height="8"/>'
            '<image href="clip.gif" x="100" width="16" height="8"/>',
        )
        cache = {}
        for optimize in (True, False):
            _, media, *_ = convert_svg_to_slide_shapes(
                slide, resource_root=self.root, image_cache=cache,
                image_max_dimension=32, image_optimize=optimize,
            )
            png, animation = media.values()
            self.assertEqual(animation, gif.read_bytes())
            self.assertEqual(png == self.source.read_bytes(), not optimize)
