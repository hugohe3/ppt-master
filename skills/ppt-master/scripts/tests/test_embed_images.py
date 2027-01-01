#!/usr/bin/env python3
"""PPT Master - SVG Image Embedding Tests

Exercise the standalone embedder and the default alignment pass.

Usage:
    python3 -m unittest tests.test_embed_images

Examples:
    python3 -m unittest tests.test_embed_images.EmbedImagesTests

Dependencies:
    Pillow and local PPT Master scripts.
"""

from __future__ import annotations

import base64
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from xml.etree import ElementTree as ET

from PIL import Image

from svg_finalize.align_embed_images import align_and_embed_images_in_svg
from svg_finalize.embed_images import embed_images_in_svg, get_mime_type, main
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes


class EmbedImagesTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.slide = self.root / 'slide.svg'

    def _embed(self, **kwargs) -> int:
        with redirect_stdout(io.StringIO()):
            count, size = embed_images_in_svg(str(self.slide), **kwargs)
        self.assertEqual(size, self.slide.stat().st_size)
        return count

    def test_tiff_signatures_override_extensions(self) -> None:
        for signature in (b'II*\x00', b'MM\x00*'):
            self.assertEqual(get_mime_type('misnamed.png', signature), 'image/tiff')
        for name in ('photo.tif', 'photo.TIFF'):
            self.assertEqual(get_mime_type(name), 'image/tiff')

    def test_multiframe_tiff_survives_finalize_and_native_export(self) -> None:
        source = self.root / 'pages.tif'
        Image.new('RGB', (64, 64), 'red').save(
            source, save_all=True, append_images=[Image.new('RGB', (64, 64), 'blue')],
        )
        self.slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            '<image href="pages.tif" width="20" height="20"/></svg>', encoding='utf-8',
        )
        self.assertEqual(align_and_embed_images_in_svg(self.slide), (1, 0))
        uri = ET.parse(self.slide).getroot()[0].get('href')
        self.assertTrue(uri.startswith('data:image/tiff;base64,'))
        _, media, *_ = convert_svg_to_slide_shapes(self.slide, resource_root=self.root)
        self.assertEqual(list(media.values()), [source.read_bytes()])

    def test_standalone_only_embeds_svg_image_links(self) -> None:
        source = self.root / 'logo&ref.PNG'
        Image.new('RGB', (4, 4), 'blue').save(source)
        (self.root / 'ref.png').write_bytes(source.read_bytes())
        self.slide.write_text(
            '<?xml version="1.0"?><?keep this?>'
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            "<a href='ref.png'><image href='logo&amp;ref.PNG'/></a>"
            '<a xlink:href="ref.png"><image xlink:href="ref.png"/></a>'
            '<image data-href="ref.png"/><image xmlns="urn:other" href="ref.png"/>'
            '<!-- <image href="ref.png"/> --></svg>', encoding='utf-8',
        )
        original = self.slide.read_bytes()
        self.assertEqual(self._embed(dry_run=True), 2)
        self.assertEqual(self.slide.read_bytes(), original)
        self.assertEqual(self._embed(), 2)
        plain, legacy, metadata, foreign = ET.parse(self.slide).getroot()
        expected = 'data:image/png;base64,' + base64.b64encode(source.read_bytes()).decode('ascii')
        for anchor, key in ((plain, 'href'), (legacy, '{http://www.w3.org/1999/xlink}href')):
            self.assertEqual(anchor.get(key), 'ref.png')
            self.assertEqual(anchor[0].get(key), expected)
        self.assertEqual(metadata.get('data-href'), 'ref.png')
        self.assertEqual(foreign.get('href'), 'ref.png')
        saved = self.slide.read_bytes()
        self.assertIn(b"<?keep this?>", saved)
        self.assertIn(b"<a href='ref.png'>", saved)
        self.assertIn(b'<!-- <image href="ref.png"/> -->', saved)
        self.assertEqual(self._embed(), 0)

    def test_standalone_rejects_malformed_xml_without_writing(self) -> None:
        original = b'<svg><image href="logo.png"/>'
        self.slide.write_bytes(original)
        Image.new('RGB', (2, 2), 'red').save(self.root / 'logo.png')
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(main([str(self.slide)]), 1)
        self.assertIn(str(self.slide), errors.getvalue())
        self.assertEqual(self.slide.read_bytes(), original)

    def test_standalone_keeps_both_resized_axes_positive(self) -> None:
        for size, expected in (((1, 3000), (1, 2560)), ((3000, 1), (2560, 1))):
            with self.subTest(size=size):
                Image.new('RGB', size, 'red').save(self.root / 'thin.png', compress_level=0)
                self.slide.write_text('<svg><image href="thin.png"/></svg>', encoding='utf-8')
                self.assertEqual(self._embed(max_dimension=2560), 1)
                uri = ET.parse(self.slide).getroot()[0].get('href')
                with Image.open(io.BytesIO(base64.b64decode(uri.partition(',')[2]))) as resized:
                    self.assertEqual(resized.size, expected)
