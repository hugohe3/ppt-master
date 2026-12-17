#!/usr/bin/env python3
"""Regress part-local relationships and slide-local shape identifiers.

Usage:
    python3 -m unittest tests.test_pptx_opc_validation

Dependencies:
    Standard library and PPT Master scripts.
"""

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from pptx_animations import (  # noqa: E402
    PML_NS,
    create_sequence_timing_xml,
    validate_pptx_animation_package,
    validate_slide_animation_structure,
)
from pptx_opc_validation import PACKAGE_REL_NS, verify_internal_relationships  # noqa: E402
from svg_to_pptx.pptx_package.narration import inject_narration  # noqa: E402

REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
SLIDE = "ppt/slides/slide1.xml"
SLIDE_RELS = "ppt/slides/_rels/slide1.xml.rels"


def _slide(shapes: str, timing: str = "") -> str:
    return (
        f'<p:sld xmlns:p="{PML_NS}" xmlns:r="{REL_NS}" xmlns:mc="{MC_NS}" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main">'
        '<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/></p:nvGrpSpPr>'
        f'{shapes}</p:spTree></p:cSld>{timing}</p:sld>'
    )


def _shape(shape_id: int) -> str:
    return f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="item"/></p:nvSpPr></p:sp>'


class RelationshipTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def _write(self, part: str, content: str) -> None:
        path = self.root / part
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def _slide_rels(self, entries: str) -> None:
        self._write(SLIDE_RELS, f'<Relationships xmlns="{PACKAGE_REL_NS}">{entries}</Relationships>')

    def test_missing_embed_and_missing_internal_target_are_both_detected(self) -> None:
        self._write(SLIDE, _slide('<p:pic><p:blipFill><a:blip r:embed="rId2"/></p:blipFill></p:pic>'))
        self._slide_rels(f'<Relationship Id="rId2" Type="{REL_NS}/image" Target="../media/photo.png"/>')
        self.assertIn("ppt/media/photo.png", str(verify_internal_relationships(self.root)))
        self._write("ppt/media/photo.png", "poster")
        self.assertEqual(verify_internal_relationships(self.root), [])
        self._slide_rels("")
        errors = verify_internal_relationships(self.root)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(SLIDE, errors[0])
        self.assertIn("rId2", errors[0])
        self.assertIn("r:embed", errors[0])

    def test_relationship_ids_are_local_to_each_xml_part_even_without_rels(self) -> None:
        self._slide_rels(f'<Relationship Id="rId1" Type="{REL_NS}/image" TargetMode="External" '
                         'Target="https://example.org/picture.png"/>')
        self._write(SLIDE, _slide('<a:blip r:link="rId1"/>'))
        parts = (
            "ppt/presentation.xml", "ppt/slideLayouts/slideLayout1.xml",
            "ppt/slideMasters/slideMaster1.xml", "ppt/notesSlides/notesSlide1.xml",
            "ppt/notesMasters/notesMaster1.xml", "ppt/charts/chart1.xml",
            "ppt/diagrams/data1.xml", "ppt/drawings/vmlDrawing1.vml",
        )
        for part in parts:
            self._write(part, f'<node xmlns:rel="{REL_NS}" rel:id="rId1" id="unrelated"/>')
        errors = verify_internal_relationships(self.root)
        self.assertEqual(len(errors), len(parts), errors)
        for part in parts:
            self.assertTrue(any(part in item and "rId1" in item for item in errors), errors)

    def test_both_alternate_branches_require_real_relationships(self) -> None:
        self._write(SLIDE, _slide(
            '<mc:AlternateContent><mc:Choice Requires="a14"><a:blip r:link="choice"/></mc:Choice>'
            '<mc:Fallback><a:blip r:embed="fallback"/></mc:Fallback></mc:AlternateContent>'
        ))
        errors = verify_internal_relationships(self.root)
        self.assertEqual(len(errors), 2, errors)
        self.assertIn("choice", str(errors))
        self.assertIn("fallback", str(errors))

    def test_xml_content_types_include_nonstandard_parts_and_respect_overrides(self) -> None:
        self._write("[Content_Types].xml", (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="data" ContentType="application/custom+xml"/>'
            '<Override PartName="/custom/binary.data" ContentType="application/octet-stream"/>'
            '<Override PartName="/custom/override.dat" ContentType="text/xml"/></Types>'
        ))
        self._write("custom/binary.data", "binary")
        for part in ("custom/default.data", "custom/override.dat"):
            self._write(part, f'<node xmlns:r="{REL_NS}" r:id="missing"/>')
        errors = verify_internal_relationships(self.root)
        self.assertEqual(len(errors), 2, errors)
        self.assertIn("custom/default.data", str(errors))
        self.assertIn("custom/override.dat", str(errors))

    def test_narration_empty_action_and_real_audio_links(self) -> None:
        self._write(SLIDE, inject_narration(
            _slide(_shape(2)), shape_id=3, shape_name="voice",
            audio_rid="sound", media_rid="media", poster_rid="image",
        ))
        self._write("ppt/media/audio.wav", "sound")
        self._write("ppt/media/poster.png", "image")
        entries = (
            f'<Relationship Id="media" Type="{REL_NS}/media" Target="../media/audio.wav"/>'
            f'<Relationship Id="image" Type="{REL_NS}/image" Target="../media/poster.png"/>'
        )
        self._slide_rels(entries + f'<Relationship Id="sound" Type="{REL_NS}/audio" Target="../media/audio.wav"/>')
        self.assertEqual(verify_internal_relationships(self.root), [])
        self._slide_rels(entries)
        errors = verify_internal_relationships(self.root)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("sound", errors[0])
        self.assertIn("r:link", errors[0])


class ShapeIdTests(unittest.TestCase):
    def test_shape_ids_are_slide_local_with_or_without_timing(self) -> None:
        animation = create_sequence_timing_xml([{"shape_id": 2, "effect": "entrance_fade"}])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shapes.pptx"
            for timing in ("", animation):
                for child_id in (2, 3):
                    with self.subTest(animated=bool(timing), child_id=child_id):
                        xml = _slide(_shape(2) + f"<p:grpSp>{_shape(child_id)}</p:grpSp>", timing)
                        with zipfile.ZipFile(path, "w") as deck:
                            deck.writestr(SLIDE, xml)
                            deck.writestr("ppt/slides/slide2.xml", _slide(_shape(2)))
                        if child_id == 2:
                            with self.assertRaisesRegex(ValueError, r"slide1.xml: duplicate p:cNvPr@id 2"):
                                validate_pptx_animation_package(path)
                        else:
                            validate_pptx_animation_package(path)

    def test_shape_ids_can_repeat_only_in_mutually_exclusive_branches(self) -> None:
        def alternate(fallback: str) -> str:
            return (
                f'<mc:AlternateContent><mc:Choice Requires="a14">{_shape(2)}</mc:Choice>'
                f'<mc:Fallback>{fallback}</mc:Fallback></mc:AlternateContent>'
            )

        self.assertEqual(validate_slide_animation_structure(ET.fromstring(_slide(alternate(_shape(2))))), [])
        for shapes in (alternate(_shape(2) + _shape(2)), alternate(_shape(3)) + _shape(3)):
            with self.subTest(shapes=shapes):
                errors = validate_slide_animation_structure(ET.fromstring(_slide(shapes)))
                self.assertIn("duplicate p:cNvPr@id", str(errors))
