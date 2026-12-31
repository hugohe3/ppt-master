#!/usr/bin/env python3
"""PPT Master - Regression tests for retained jumps in native page plans.

Usage: python3 -m unittest tests.test_pptx_clone_jumps
Examples: Run the command from the scripts directory.
Dependencies: python-pptx and the sibling OOXML package.
"""

import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE
from pptx.opc.packuri import PackURI
from pptx.parts.slide import SlidePart
from pptx.util import Inches

from hyperlink_contract import SLIDE_JUMP_ACTION
from pptx_ooxml.clone import clone_presentation_slides
from pptx_ooxml.ooxml import (
    NS,
    SLIDE_REL_TYPE,
    _normalize_part,
    parse_slide_refs,
)


class CloneSlideJumpTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / "source.pptx"
        self.output = Path(temporary.name) / "output.pptx"

    def _source_with_jump(self, names: tuple[str, ...] = ("slide5", "slide7", "slide9")) -> None:
        prs = Presentation()
        for index, name in enumerate(names, 1):
            part = SlidePart.new(
                PackURI(f"/ppt/slides/{name}.xml"), prs.part.package, prs.slide_layouts[6].part,
            )
            prs.slides._sldIdLst.add_sldId(prs.part.relate_to(part, RELATIONSHIP_TYPE.SLIDE))
            shape = part.slide.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(1))
            shape.text = f"Source {index}"
        prs.slides[0].shapes[0].click_action.target_slide = prs.slides[-1]
        prs.save(self.source)

    def _assert_plan(self, plan: tuple[int, ...], jumps: dict[int, int]) -> None:
        clone_presentation_slides(self.source, plan, self.output)
        with zipfile.ZipFile(self.output) as package:
            refs = parse_slide_refs(package, expected_count=len(plan))
            for index, source_index in enumerate(plan, 1):
                ref = refs[index]
                root = ET.fromstring(package.read(ref.part_name))
                self.assertEqual(root.findtext(".//a:t", namespaces=NS), f"Source {source_index}")
                links = root.findall(".//a:hlinkClick", NS)
                if index not in jumps:
                    self.assertFalse(links)
                    continue
                self.assertEqual(len(links), 1)
                self.assertEqual(links[0].get("action"), SLIDE_JUMP_ACTION)
                rel_id = links[0].attrib[f"{{{NS['r']}}}id"]
                rels = ET.fromstring(package.read(ref.rels_name))
                rel = next(node for node in rels if node.get("Id") == rel_id)
                self.assertEqual(rel.get("Type"), SLIDE_REL_TYPE)
                target = _normalize_part(rel.attrib["Target"], ref.part_name)
                self.assertEqual(target, refs[jumps[index]].part_name)

    def test_sparse_subset_and_reorder_keep_cross_slide_jump(self) -> None:
        self._source_with_jump()
        self._assert_plan((1, 3), {1: 2})
        self._assert_plan((3, 1), {2: 1})

    def test_copied_self_jump_targets_each_copy(self) -> None:
        self._source_with_jump(("slide1",))
        self._assert_plan((1, 1), {1: 1, 2: 2})

    def test_nested_slide_rebases_layout_and_self_jump(self) -> None:
        self._source_with_jump(("section/page",))
        self._assert_plan((1, 1), {1: 1, 2: 2})

    def test_omitted_and_ambiguous_targets_remain_invalid(self) -> None:
        self._source_with_jump()
        for plan, reason in (((1, 2), "omitted"), ((1, 3, 3), "repeated")):
            with self.subTest(plan=plan):
                with self.assertRaisesRegex(RuntimeError, f"links to {reason} source slide 3"):
                    clone_presentation_slides(self.source, plan, self.output)
                self.assertFalse(self.output.exists())

    def test_missing_reference_still_blocks_publication_after_remap(self) -> None:
        self._source_with_jump()
        with zipfile.ZipFile(self.source) as package:
            part = parse_slide_refs(package)[3].part_name
            root = ET.fromstring(package.read(part))
        fill = ET.SubElement(root.find(".//p:spPr", NS), f"{{{NS['a']}}}blipFill")
        ET.SubElement(fill, f"{{{NS['a']}}}blip", {f"{{{NS['r']}}}embed": "rIdMissing"})
        message = "Cloned PPTX package has invalid relationships: .*rIdMissing"
        with self.assertRaisesRegex(RuntimeError, message):
            clone_presentation_slides(
                self.source, (1, 3), self.output, package_overrides={part: ET.tostring(root)}
            )
        self.assertFalse(self.output.exists())
