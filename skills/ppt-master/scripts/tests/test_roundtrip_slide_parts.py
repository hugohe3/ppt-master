#!/usr/bin/env python3
"""Regress preserve exports where slide names differ from presentation order.

Usage: python3 -m unittest tests.test_roundtrip_slide_parts
Examples: Run the command from the scripts directory.
Dependencies: python-pptx and the native importer and exporter.
"""

from __future__ import annotations

import io
import json
import posixpath
import re
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.opc.packuri import PackURI
from pptx.util import Inches

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pptx_ooxml.ooxml import (  # noqa: E402
    NS,
    _normalize_part,
    _parse_slide_refs,
    _rels_name_for_part,
    _slide_relationships,
)
from pptx_to_svg.converter import ConvertOptions, convert_pptx_to_svg  # noqa: E402
from svg_to_pptx.pptx_package.cli import main as export_main  # noqa: E402


def rename_slide_parts(source: Path, names: list[str]) -> None:
    """Let python-pptx update inbound relationships and overrides at save time."""
    prs = Presentation(source)
    for slide, name in zip(prs.slides, names, strict=True):
        slide.part.partname = PackURI(f"/ppt/slides/{name}")
        # python-pptx caches the old owner directory even after a part moves.
        if "/" in name:
            for rel in slide.part.rels.values():
                rel._base_uri = slide.part.partname.baseURI
    prs.save(source)


def _targets(archive: zipfile.ZipFile, owner: str, kind: str) -> list[str]:
    rels = _slide_relationships(archive, _rels_name_for_part(owner))
    return [_normalize_part(rel["target"], owner) for rel in rels.values() if rel["type"] == kind]


def _prefix_package_xml(source: Path) -> None:
    """Exercise equivalent relationship and content type markup with explicit prefixes."""
    with zipfile.ZipFile(source) as archive:
        entries = {part: archive.read(part) for part in archive.namelist()}
    with zipfile.ZipFile(source, "w") as archive:
        for part, data in entries.items():
            if part == "[Content_Types].xml" or part.endswith(".rels"):
                data = data.replace(b"xmlns=", b"xmlns:opc=").replace(b'"', b"'")
                data = re.sub(rb"<(/?)(Types|Default|Override|Relationships?)\b", rb"<\1opc:\2", data)
            archive.writestr(part, data)


def _text(archive: zipfile.ZipFile, part: str) -> str:
    root = ET.fromstring(archive.read(part))
    return " ".join(node.text or "" for node in root.findall(".//a:t", NS))


def _add_resources(prs, slide, index: int) -> None:
    data = CategoryChartData()
    data.categories = ["A", "B"]
    data.add_series(f"Series {index}", [index, 20])
    slide.shapes.add_chart(XL_CHART_TYPE.AREA, Inches(1), Inches(3), Inches(4), Inches(2), data)
    if index == 1:
        authors = Part(
            PackURI("/ppt/commentAuthors.xml"), CT.PML_COMMENT_AUTHORS, prs.part.package,
            (f'<p:cmAuthorLst xmlns:p="{NS["p"]}"><p:cmAuthor id="0" name="Author" '
             'initials="A" lastIdx="2" clrIdx="0"/></p:cmAuthorLst>').encode(),
        )
        prs.part.relate_to(authors, RT.COMMENT_AUTHORS)
    comments = Part(
        PackURI(f"/ppt/comments/comment{index}.xml"), CT.PML_COMMENTS, prs.part.package,
        (f'<p:cmLst xmlns:p="{NS["p"]}"><p:cm authorId="0" idx="{index}">'
         f'<p:pos x="10" y="10"/><p:text>Comment {index}</p:text></p:cm></p:cmLst>').encode(),
    )
    slide.part.relate_to(comments, RT.COMMENTS)


class RoundtripSlidePartTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source.pptx"

    def _import(
        self, names: list[str], *, notes: bool = True, resources: bool = False, prefixed: bool = False,
    ) -> None:
        prs = Presentation()
        for index in range(1, len(names) + 1):
            slide = prs.slides.add_slide(prs.slide_layouts[6])
            shape = slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE, Inches(1), Inches(1), Inches(4), Inches(1),
            )
            shape.text = f"BODY{index}"
            if notes:
                slide.notes_slide.notes_text_frame.text = f"NOTE{index}"
            if resources:
                _add_resources(prs, slide, index)
        prs.save(self.source)
        rename_slide_parts(self.source, names)
        if prefixed:
            _prefix_package_xml(self.source)
        with zipfile.ZipFile(self.source) as source:
            refs = _parse_slide_refs(source)
            roster = [ref.part_name.removeprefix("ppt/slides/") for ref in refs]
            self.assertEqual(roster, names)
        self.project = self.root / "-".join(names).replace("/", "-")
        self.page = self.project / "authoring-svg-flat/slide_01.svg"
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            convert_pptx_to_svg(
                self.source, self.project, ConvertOptions(inheritance_mode="both", roundtrip=True),
            )

    def _export(self, *flags: str) -> zipfile.ZipFile:
        path = self.project / "result.pptx"
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            status = export_main([str(self.project), "--roundtrip", "-o", str(path), *flags])
        self.assertEqual(status, 0, log.getvalue())
        output = zipfile.ZipFile(path)
        self.addCleanup(output.close)
        # Resolve both rosters from the actual packages, including all relationship IDs.
        with zipfile.ZipFile(self.source) as source:
            self.refs = _parse_slide_refs(output)
            self.assertEqual(self.refs, _parse_slide_refs(source))
        return output

    def _assert_unchanged(self, archive: zipfile.ZipFile, *parts: str) -> None:
        with zipfile.ZipFile(self.source) as source:
            if not parts:
                self.assertCountEqual(archive.namelist(), source.namelist())
            for part in parts or source.namelist():
                self.assertEqual(archive.read(part), source.read(part), part)

    def _assert_notes(self, archive: zipfile.ZipFile, *expected: str | None) -> None:
        notes = set()
        for ref, text in zip(self.refs, expected, strict=True):
            targets = _targets(archive, ref.part_name, RT.NOTES_SLIDE)
            if text is None:
                self.assertEqual(targets, [])
                continue
            part, = targets
            notes.add(part)
            self.assertIn(text, _text(archive, part))
            self.assertEqual(_targets(archive, part, RT.SLIDE), [ref.part_name])
        overrides = ET.fromstring(archive.read("[Content_Types].xml"))
        self.assertCountEqual(notes, [
            node.get("PartName").lstrip("/") for node in overrides
            if node.get("ContentType") == CT.PML_NOTES_SLIDE
        ])
        self.assertEqual(
            {name for name in archive.namelist() if name.startswith("ppt/notesSlides/")},
            notes | {_rels_name_for_part(part) for part in notes},
        )

    def _edit_first(self) -> None:
        body = self.page.read_text(encoding="utf-8")
        self.assertIn("BODY1", body)
        self.page.write_text(body.replace("BODY1", "EDIT1"), encoding="utf-8")

    def test_native_structure_must_match_source_before_preserve_or_cloning(self) -> None:
        self._import(["slide2.xml", "slide1.xml"])
        path = self.project / "analysis/native_structure.json"
        contract = json.loads(path.read_text(encoding="utf-8"))
        first, second = contract["slides"]
        first["packagePart"], second["packagePart"] = second["packagePart"], first["packagePart"]
        path.write_text(json.dumps(contract), encoding="utf-8")
        output = self.project / "result.pptx"
        for planned in (False, True):
            with self.subTest(planned=planned):
                if planned:
                    (self.project / "page_plan.json").write_text(json.dumps({
                        "schema": "ppt-master.roundtrip-page-plan.v1",
                        "pages": [{"source_slide": 2}],
                    }), encoding="utf-8")
                log = io.StringIO()
                with redirect_stdout(log), redirect_stderr(log):
                    status = export_main([str(self.project), "--roundtrip", "-o", str(output)])
                self.assertNotEqual(status, 0, log.getvalue())
                self.assertIn("Slide 1 resolves to", log.getvalue())
                self.assertIn(first["packagePart"], log.getvalue())
                self.assertFalse(output.exists())

    def test_single_slide_body_and_notes(self) -> None:
        for name in ("slide1.xml", "slide2.xml", "page.xml"):
            with self.subTest(name=name):
                self._import([name])
                self._edit_first()
                output = self._export()
                self.assertEqual(_text(output, self.refs[0].part_name), "EDIT1")
                self._assert_notes(output, "NOTE1")

    def test_sparse_passthrough_preserves_source_parts(self) -> None:
        for names in (["slide5.xml"], ["slide2.xml", "slide5.xml"]):
            with self.subTest(names=names):
                self._import(names)
                output = self._export()
                self.assertEqual(len(self.refs), len(names))
                self._assert_unchanged(output)
                for ref in self.refs:
                    self.assertEqual(_text(output, ref.part_name), f"BODY{ref.index}")
                self._assert_notes(output, *(f"NOTE{ref.index}" for ref in self.refs))

    def test_reordered_body_only_changes_the_requested_page(self) -> None:
        self._import(["slide2.xml", "slide1.xml"])
        self._edit_first()
        output = self._export()
        first, second = self.refs
        self.assertEqual(_text(output, first.part_name), "EDIT1")
        self._assert_unchanged(output, second.part_name, second.rels_name)
        self._assert_notes(output, "NOTE1", "NOTE2")

    def test_reordered_notes_only_update_the_requested_owner(self) -> None:
        self._import(["slide2.xml", "slide1.xml"])
        (self.project / "notes/slide_01.md").write_text("Revised", encoding="utf-8")
        output = self._export()
        first, second = self.refs
        self._assert_unchanged(output, first.part_name, second.part_name, second.rels_name)
        self._assert_notes(output, "Revised", "NOTE2")

    def test_add_notes_to_sparse_slide(self) -> None:
        self._import(["slide5.xml"], notes=False, prefixed=True)
        (self.project / "notes").mkdir(exist_ok=True)
        (self.project / "notes/slide_01.md").write_text("Added", encoding="utf-8")
        output = self._export()
        self._assert_notes(output, "Added")

    def test_remove_one_sparse_note(self) -> None:
        self._import(["slide5.xml", "slide7.xml"], prefixed=True)
        (self.project / "notes/slide_01.md").write_text("", encoding="utf-8")
        self._assert_notes(self._export(), None, "NOTE2")

    def test_no_notes_on_sparse_slides(self) -> None:
        self._import(["slide5.xml", "slide7.xml"])
        output = self._export("--no-notes")
        self._assert_notes(output, None, None)
        self.assertNotIn(b"notesMaster", output.read("[Content_Types].xml"))

    def test_new_jump_uses_output_order(self) -> None:
        self._import(["slide1.xml", "slide3.xml", "slide2.xml"])
        self._assert_jump_to_second_slide()

    def test_jump_across_slide_directories(self) -> None:
        self._import(["chapter/page.xml", "other/card.xml", "slide2.xml"])
        self._assert_jump_to_second_slide()

    def _assert_jump_to_second_slide(self) -> None:
        root = ET.parse(self.page).getroot()
        shape = next(node for node in root if node.get("data-pptx-source-ref") == "slide:2")
        root.remove(shape)
        ET.SubElement(root, "{http://www.w3.org/2000/svg}a", {"href": "#slide-2"}).append(shape)
        self.page.write_bytes(ET.tostring(root))
        output = self._export()
        first, second, _ = self.refs
        click = ET.fromstring(output.read(first.part_name)).find(".//a:hlinkClick", NS)
        self.assertIsNotNone(click)
        self.assertEqual(click.get("action"), "ppaction://hlinksldjump")
        jump = _slide_relationships(output, first.rels_name)[click.get(f'{{{NS["r"]}}}id')]
        self.assertEqual(jump["type"], RT.SLIDE)
        expected = posixpath.relpath(second.part_name, posixpath.dirname(first.part_name))
        self.assertEqual(jump["target"], expected)

    def test_reordered_transition_and_advance_only_affect_first_page(self) -> None:
        self._import(["slide2.xml", "slide1.xml"])
        path = self.project / "animations.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        settings = {"effect": "fade", "duration": 0.4, "auto_advance": 2.5}
        config["slides"] = {"slide_01": {"transition": settings}}
        path.write_text(json.dumps(config), encoding="utf-8")
        output = self._export()
        first, second = self.refs
        transition = ET.fromstring(output.read(first.part_name)).find("p:transition", NS)
        self.assertIsNotNone(transition)
        self.assertIsNotNone(transition.find("p:fade", NS))
        self.assertEqual(transition.get("advTm"), "2500")
        self._assert_unchanged(output, second.part_name, second.rels_name)

    def test_chart_replacement_preserves_other_workbook_and_comments(self) -> None:
        self._import(["chapter/slide2.xml", "slide1.xml"], resources=True)
        root = ET.parse(self.page).getroot()
        marker = next(node for node in root.iter() if node.get("data-pptx-replace-with") == "chart")
        metadata = marker.find('{http://www.w3.org/2000/svg}metadata[@type="application/json"]')
        payload = json.loads(metadata.text)
        payload["series"][0]["values"] = [98765, 30]
        metadata.text = json.dumps(payload)
        self.page.write_bytes(ET.tostring(root))
        output = self._export("--native-charts-and-tables")
        first, second = self.refs
        authors, = _targets(output, "ppt/presentation.xml", RT.COMMENT_AUTHORS)
        self._assert_unchanged(output, second.part_name, second.rels_name, authors)
        self._assert_notes(output, "NOTE1", "NOTE2")
        charts, books = set(), set()
        for ref in self.refs:
            comment, = _targets(output, ref.part_name, RT.COMMENTS)
            self._assert_unchanged(output, comment)
            self.assertIn(f"Comment {ref.index}".encode(), output.read(comment))
            chart, = _targets(output, ref.part_name, RT.CHART)
            book, = _targets(output, chart, RT.PACKAGE)
            charts.add(chart)
            books.add(book)
            if ref == first:
                self.assertIn(b"98765", output.read(chart))
                with zipfile.ZipFile(io.BytesIO(output.read(book))) as workbook:
                    self.assertIn(b"98765", workbook.read("xl/worksheets/sheet1.xml"))
            else:
                self._assert_unchanged(output, chart, _rels_name_for_part(chart), book)
        self.assertEqual(len(books), 2)
        self.assertEqual(charts, {
            name for name in output.namelist()
            if name.startswith("ppt/charts/") and name.endswith(".xml")
        })
        self.assertEqual(books, {
            name for name in output.namelist() if name.startswith("ppt/embeddings/")
        })
