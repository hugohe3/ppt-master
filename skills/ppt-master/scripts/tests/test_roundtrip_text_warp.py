#!/usr/bin/env python3
"""PPT Master - Native Text Warp Round-trip Tests

Exercise edits to warped DrawingML text through import and materialization.

Usage:
    python3 -m unittest tests.test_roundtrip_text_warp

Examples:
    Run the module from the scripts directory.

Dependencies:
    Standard library and the local PPTX/SVG converters.
"""

from __future__ import annotations

import io
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from xml.etree import ElementTree as ET

from authoring_roundtrip import materialize_flat_authoring_roundtrip
from pptx_to_svg.converter import ConvertOptions, convert_pptx_to_svg
from pptx_to_svg.emu_units import NS
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes
from svg_to_pptx.drawingml.utils import project_transform_errors
from svg_to_pptx.pptx_package.builder import create_pptx_with_native_svg


def _normalized(body: ET.Element) -> str:
    return ET.canonicalize(ET.tostring(body, encoding="unicode"), rewrite_prefixes=True)


class RoundtripTextWarpTests(unittest.TestCase):
    def _import(
        self, *, preset: str = "textArchUp", vertical: bool = False, flip: bool = False,
        vertical_text: str = "\u6625\u590f\u79cb\u51ac",
        mixed: bool = False, linked: bool = False,
    ) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        page = root / "page.svg"
        page.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540">'
            '<text x="90" y="140" data-pptx-frame="80 100 500 140" font-size="24">Seed</text></svg>',
            encoding="utf-8",
        )
        seed = root / "seed.pptx"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertTrue(create_pptx_with_native_svg(
                [page], seed, resource_root=root, pptx_structure="flat", use_compat_mode=False,
                transition=None, workers=1, verbose=False,
            ))
        part = "ppt/slides/slide1.xml"
        source = root / "source.pptx"
        with zipfile.ZipFile(seed) as archive, zipfile.ZipFile(source, "w") as output:
            slide = ET.fromstring(archive.read(part))
            shape = slide.find(".//p:sp", NS)
            shape.remove(shape.find("p:txBody", NS))
            transform = shape.find("p:spPr/a:xfrm", NS)
            if flip:
                transform.attrib.update({"rot": "1200000", "flipH": "1"})
            if vertical:
                transform.set("rot", "5400000")
            alignment = "" if mixed else '<a:pPr algn="ctr"/>'
            paragraphs = (
                f'<a:p><a:r><a:rPr sz="1800"/><a:t>{vertical_text}</a:t></a:r></a:p>'
                if vertical else
                '<a:p><a:pPr algn="ctr"/><a:r><a:rPr sz="1800" b="1"/><a:t>First </a:t></a:r>'
                '<a:r><a:rPr sz="1600" i="1"/><a:t>Second</a:t></a:r></a:p>'
                f'<a:p>{alignment}<a:r><a:rPr sz="1500"/><a:t>Final</a:t></a:r><a:endParaRPr sz="1500"/></a:p>'
            )
            self.body = ET.fromstring(
                f'<p:txBody xmlns:p="{NS["p"]}" xmlns:a="{NS["a"]}">'
                f'<a:bodyPr vert="{"eaVert" if vertical else "horz"}" wrap="none">'
                f'<a:prstTxWarp prst="{preset}"><a:avLst><a:gd name="adj" fmla="val 123400"/>'
                '</a:avLst></a:prstTxWarp><a:noAutofit/></a:bodyPr>'
                f'<a:lstStyle/>{paragraphs}</p:txBody>'
            )
            shape.append(self.body)
            if linked:
                ET.SubElement(self.body.find("a:p/a:r/a:rPr", NS), f'{{{NS["a"]}}}hlinkClick', {
                    f'{{{NS["r"]}}}id': "rIdLink",
                })
            for name in archive.namelist():
                data = ET.tostring(slide) if name == part else archive.read(name)
                if linked and name == "ppt/slides/_rels/slide1.xml.rels":
                    rels = ET.fromstring(data)
                    ET.SubElement(rels, rels[0].tag, {
                        "Id": "rIdLink", "Type": NS["r"] + "/hyperlink",
                        "TargetMode": "External", "Target": "https://example.org/read",
                    })
                    data = ET.tostring(rels)
                output.writestr(name, data)
        self.workspace = root / "workspace"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            convert_pptx_to_svg(
                source, self.workspace, ConvertOptions(inheritance_mode="both", roundtrip=True),
            )
        self.path = self.workspace / "authoring-svg-flat" / "slide_01.svg"
        self.root = ET.parse(self.path).getroot()
        self.shape = self.root.find('.//{*}g[@data-pptx-object="shape"]')
        self.text = self.shape.find("{*}text")

    def _export(self) -> ET.Element:
        self.path.write_bytes(ET.tostring(self.root))
        log = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(log):
            result = materialize_flat_authoring_roundtrip(
                self.workspace, self.path.parent, self.workspace / "materialized",
            )
            xml, *_ = convert_svg_to_slide_shapes(
                result.svg_files[0], resource_root=self.workspace, text_flow="preserve",
            )
        self.log = log.getvalue()
        self.warnings = result.report["documents"][0]["warnings"]
        return ET.fromstring(xml).find(".//p:sp/p:txBody", NS)

    def test_multi_paragraph_replacement_preserves_all_nonliteral_xml(self) -> None:
        self._import()
        for old, new in (("First ", "A & B "), ("Final", "<last line>")):
            next(item for item in self.text.iter() if item.text == old).text = new
            next(item for item in self.body.iter() if item.text == old).text = new
        self.assertEqual(_normalized(self._export()), _normalized(self.body))
        self.assertFalse(self.warnings)

    def test_differently_aligned_paragraphs_keep_one_native_shape(self) -> None:
        self._import(mixed=True)
        self.assertEqual(len(self.shape.findall("{*}text")), 2)
        next(run for run in self.shape.iter() if run.text == "Final").text = "Replaced"
        self.body.findall("a:p/a:r/a:t", NS)[2].text = "Replaced"
        self.assertEqual(_normalized(self._export()), _normalized(self.body))
        self.assertFalse(self.warnings)

    def test_clearing_one_run_keeps_its_formatting_and_neighboring_runs(self) -> None:
        self._import()
        next(run for run in self.text.iter() if run.text == "Second").text = None
        self.body.findall("a:p/a:r/a:t", NS)[1].text = None
        self.assertEqual(_normalized(self._export()), _normalized(self.body))
        self.assertFalse(self.warnings)

    def test_vertical_glyphs_recombine_into_one_native_run(self) -> None:
        self._import(vertical=True, preset="textArchDown")
        self.assertTrue(self.text.get("transform").startswith("rotate(-90 "))
        next(item for item in self.text.iter() if item.text == "\u590f").text = "\u6708"
        self.body.find("a:p/a:r/a:t", NS).text = "\u6625\u6708\u79cb\u51ac"
        self.assertEqual(_normalized(self._export()), _normalized(self.body))
        self.assertFalse(self.warnings)

    def test_rotated_reflection_only_accepts_a_verified_native_body(self) -> None:
        self._import(flip=True, preset="textCanUp")
        self.assertTrue(project_transform_errors(self.root))
        next(item for item in self.text.iter() if item.text == "Second").text = "New"
        self.body.findall("a:p/a:r/a:t", NS)[1].text = "New"
        self.assertEqual(_normalized(self._export()), _normalized(self.body))
        self.assertFalse(self.warnings)

    def test_sideways_or_reflected_vertical_runs_keep_individual_transforms(self) -> None:
        for value, flip in (("AB", False), ("\u6625\u590f", True), ("AB", True)):
            with self.subTest(value=value, flip=flip):
                self._import(vertical=True, vertical_text=value, flip=flip)
                run = next(node for node in self.shape.iter() if (node.text or "").startswith(value[0]))
                run.text = "C" + run.text[1:]
                self.body.find("a:p/a:r/a:t", NS).text = "C" + value[1:]
                self.assertEqual(_normalized(self._export()), _normalized(self.body))
                self.assertFalse(self.warnings)

    def test_changed_frame_style_or_run_structure_warns_without_reverting_edits(self) -> None:
        for change in ("resize", "move", "style", "run"):
            with self.subTest(change=change):
                self._import(preset="textArchDown")
                changed = next(item for item in self.text.iter() if item.text == "Second")
                changed.text = "Updated"
                if change == "resize":
                    self.shape.set("data-pptx-frame", "80 100 600 140")
                elif change == "move":
                    self.shape.set("transform", "translate(20 0)")
                elif change == "style":
                    changed.set("font-weight", "700")
                else:
                    self.text[0].remove(self.text[0][0])
                body = self._export()
                self.assertIsNone(body.find("a:bodyPr/a:prstTxWarp", NS))
                self.assertIn("Updated", "".join(body.itertext()))
                self.assertEqual(len(self.warnings), 1)
                self.assertEqual(self.warnings[0]["code"], "native-text-warp-lost")
                self.assertEqual(self.warnings[0]["output_page"], 1)
                for detail in ("prstTxWarp textArchDown", "slide_01.svg", "source_ref=slide:"):
                    self.assertIn(detail, self.log)

    def test_relationship_bearing_body_warns_on_rebuild_without_copying_source_ids(self) -> None:
        self._import(linked=True)
        next(run for run in self.shape.iter() if run.text == "Second").text = "Updated"
        body = self._export()
        self.assertIn("Updated", "".join(body.itertext()))
        self.assertNotIn("rIdLink", ET.tostring(body, encoding="unicode"))
        self.assertEqual([entry["code"] for entry in self.warnings], ["native-text-warp-lost"])
        self.assertIn("prstTxWarp textArchUp", self.log)

    def test_no_shape_is_not_a_warp(self) -> None:
        self._import(preset="textNoShape")
        next(item for item in self.text.iter() if item.text == "Second").text = "Edited"
        self.assertIn("Edited", "".join(self._export().itertext()))
        self.assertFalse(self.warnings)
