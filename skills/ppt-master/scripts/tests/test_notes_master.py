#!/usr/bin/env python3
"""Regression tests for notes master geometry in exported PPTX packages."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from svg_to_pptx import create_pptx_with_native_svg  # noqa: E402
from svg_to_pptx.pptx_package.notes import create_notes_master_xml  # noqa: E402

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
}


def _placeholder_box(master: ET.Element, kind: str) -> tuple[int, int, int, int]:
    for shape in master.findall("./p:cSld/p:spTree/p:sp", NS):
        placeholder = shape.find("./p:nvSpPr/p:nvPr/p:ph", NS)
        if placeholder is not None and placeholder.get("type") == kind:
            offset = shape.find("./p:spPr/a:xfrm/a:off", NS).attrib
            extent = shape.find("./p:spPr/a:xfrm/a:ext", NS).attrib
            return int(offset["x"]), int(offset["y"]), int(extent["cx"]), int(extent["cy"])
    raise AssertionError(f"Missing notes master placeholder: {kind}")


class NotesMasterTests(unittest.TestCase):
    def test_default_thumbnail_keeps_original_four_by_three_geometry(self) -> None:
        master = ET.fromstring(create_notes_master_xml())
        self.assertEqual(_placeholder_box(master, "sldImg"), (1143000, 685800, 4572000, 3429000))

    def test_nonpositive_dimensions_are_rejected(self) -> None:
        for width, height in [(0, 1), (1, -1)]:
            with self.subTest(width=width, height=height), self.assertRaises(ValueError):
                create_notes_master_xml(slide_width_emu=width, slide_height_emu=height)

    def test_export_fits_slide_above_notes_body(self) -> None:
        sizes = [(1280, 720), (1024, 768), (2400, 600), (720, 960), (1240, 1754)]
        for width, height in sizes:
            with self.subTest(width=width, height=height), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                page = root / "01_cover.svg"
                page.write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">'
                    '<rect width="100" height="100" fill="#336699"/></svg>',
                    encoding="utf-8",
                )
                output = root / "deck.pptx"
                self.assertTrue(create_pptx_with_native_svg(
                    [page], output, resource_root=root, pptx_structure="flat",
                    notes={page.stem: "Speaker notes"}, verbose=False,
                ))
                with ZipFile(output) as package:
                    presentation = ET.fromstring(package.read("ppt/presentation.xml"))
                    master = ET.fromstring(package.read("ppt/notesMasters/notesMaster1.xml"))

                notes_size = presentation.find("p:notesSz", NS).attrib
                self.assertEqual(notes_size, {"cx": "6858000", "cy": "9144000"})
                x, y, cx, cy = _placeholder_box(master, "sldImg")
                body_x, body_y, body_cx, body_cy = _placeholder_box(master, "body")
                self.assertGreater(min(cx, cy), 0)
                self.assertAlmostEqual(cx, cy * width / height, delta=1)
                self.assertAlmostEqual(2 * x + cx, int(notes_size["cx"]), delta=1)
                self.assertGreaterEqual(x, body_x)
                self.assertLessEqual(x + cx, body_x + body_cx)
                self.assertGreaterEqual(y, 685800)
                self.assertLess(y + cy, body_y)
                self.assertLessEqual(body_y + body_cy, int(notes_size["cy"]))
                if (width, height) == (1280, 720):
                    self.assertEqual((cx, cy), (5486400, 3086100))
