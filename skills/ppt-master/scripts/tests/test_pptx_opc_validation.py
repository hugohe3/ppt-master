#!/usr/bin/env python3
"""Regress part-local relationships and slide-local shape identifiers.

Usage:
    python3 -m unittest tests.test_pptx_opc_validation

Dependencies:
    Standard library and PPT Master scripts.
"""

from __future__ import annotations

import posixpath
import sys
import tempfile
import unittest
import zipfile
from collections.abc import Iterable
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
from pptx_ooxml.ooxml import _rels_name_for_part, parse_slide_refs  # noqa: E402
from pptx_ooxml.package import unused_slide_relationship_problems  # noqa: E402
from pptx_opc_validation import PACKAGE_REL_NS, verify_internal_relationships  # noqa: E402
from pptx_transitions import (  # noqa: E402
    MorphPairExpectation,
    create_transition_xml,
    validate_pptx_morph_pairs,
    validate_pptx_transition_package,
)
from pptx_workspace import inventory_package_resources  # noqa: E402
from svg_to_pptx.pptx_package.cli import _package_part_counts  # noqa: E402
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


def _write_roster(deck: zipfile.ZipFile, parts: Iterable[str]) -> None:
    """Register slides with relationships in reverse presentation order."""
    roster = ET.Element(f"{{{PML_NS}}}presentation")
    slide_ids = ET.SubElement(roster, f"{{{PML_NS}}}sldIdLst")
    rels = ET.Element(f"{{{PACKAGE_REL_NS}}}Relationships")
    for index, part in enumerate(parts, 1):
        rid = f"rId{index}"
        ET.SubElement(slide_ids, f"{{{PML_NS}}}sldId", {
            "id": str(255 + index), f"{{{REL_NS}}}id": rid,
        })
        rels.insert(0, ET.Element(f"{{{PACKAGE_REL_NS}}}Relationship", {
            "Id": rid, "Type": f"{REL_NS}/slide", "Target": posixpath.relpath(part, "ppt"),
        }))
    deck.writestr("ppt/presentation.xml", ET.tostring(roster))
    deck.writestr("ppt/_rels/presentation.xml.rels", ET.tostring(rels))


def _write_slides(deck: zipfile.ZipFile, slides: dict[str, str | bytes]) -> None:
    """Write slides in reverse ZIP order so only p:sldIdLst supplies page order."""
    _write_roster(deck, slides)
    for part in reversed(slides):
        deck.writestr(part, slides[part])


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
        for part in parts[1:]:
            self._write(part, f'<node xmlns:rel="{REL_NS}" rel:id="rId1" id="unrelated"/>')
        self._write("ppt/presentation.xml", (
            f'<p:presentation xmlns:p="{PML_NS}" xmlns:r="{REL_NS}" r:id="rId1">'
            '<p:sldIdLst/></p:presentation>'
        ))
        self._write("ppt/_rels/presentation.xml.rels", f'<Relationships xmlns="{PACKAGE_REL_NS}"/>')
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


class PresentationOrderTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "slides.pptx"

    def test_invalid_presentation_relationships_never_fall_back_to_numbered_parts(self) -> None:
        with zipfile.ZipFile(self.path, "w") as deck:
            _write_slides(deck, {
                "ppt/slides/page.xml": _slide(_shape(2)),
                "ppt/slides/slide1.xml": _slide(_shape(3)),
            })
        with zipfile.ZipFile(self.path) as deck:
            with self.assertRaisesRegex(ValueError, "Expected 3 slides.*found 2"):
                parse_slide_refs(deck, expected_count=3)
            entries = {name: deck.read(name) for name in deck.namelist()}
        main = "ppt/presentation.xml"
        sidecar = "ppt/_rels/presentation.xml.rels"
        for problem, message in (
            ("missing", "Slide 1.*missing presentation relationship"),
            ("wrong type", "Slide 1.*expected a slide relationship"),
            ("external", "Slide 1.*internal slide target.*External"),
            ("empty", "Slide 1.*missing slide relationship Target"),
            ("bad root", "Expected Relationships root"),
            ("bad id", "Invalid relationship Id"),
            ("duplicate relationship", "Duplicate relationship Id.*rId1"),
            ("duplicate reference", "Slide 2.*duplicate r:id"),
            ("duplicate id", "Slide 2.*duplicate p:sldId"),
            ("same part", "Slide 2.*duplicate slide part"),
            ("missing file", "Slide 1.*missing slide part"),
            ("../../outside.xml", "Slide 1.*invalid slide target"),
            ("https://example.org/page.xml", "Slide 1.*invalid slide target"),
            ("slides/%2fpage.xml", "Slide 1.*invalid slide target"),
            ("slides/page.xml#fragment", "Slide 1.*invalid slide target"),
        ):
            with self.subTest(problem=problem):
                presentation = ET.fromstring(entries[main])
                relationships = ET.fromstring(entries[sidecar])
                rel = next(item for item in relationships if item.get("Id") == "rId1")
                if problem == "missing":
                    relationships.remove(rel)
                elif problem == "wrong type":
                    rel.set("Type", f"{REL_NS}/image")
                elif problem == "external":
                    rel.set("TargetMode", "External")
                elif problem == "empty":
                    rel.attrib.pop("Target")
                elif problem == "bad root":
                    relationships.tag = "unexpected"
                elif problem == "bad id":
                    rel.set("Id", " rId1")
                elif problem == "duplicate relationship":
                    relationships.append(rel)
                elif problem == "duplicate reference":
                    presentation[0][1].set(f"{{{REL_NS}}}id", "rId1")
                elif problem == "duplicate id":
                    presentation[0][1].set("id", "0" + presentation[0][0].get("id"))
                elif problem == "same part":
                    rel.set("Target", relationships[0].get("Target"))
                elif problem == "missing file":
                    rel.set("Target", "slides/missing.xml")
                else:
                    rel.set("Target", problem)
                altered = {main: ET.tostring(presentation), sidecar: ET.tostring(relationships)}
                with zipfile.ZipFile(self.path, "w") as deck:
                    for name, data in entries.items():
                        deck.writestr(name, altered.get(name, data))
                with zipfile.ZipFile(self.path) as deck, self.assertRaisesRegex(ValueError, message):
                    parse_slide_refs(deck)

    def test_resource_inventory_accepts_templates_without_slide_ids(self) -> None:
        with zipfile.ZipFile(self.path, "w") as deck:
            deck.writestr("ppt/presentation.xml", f'<p:presentation xmlns:p="{PML_NS}"/>')
            deck.writestr("ppt/_rels/presentation.xml.rels", f'<Relationships xmlns="{PACKAGE_REL_NS}"/>')
            deck.writestr("ppt/media/photo.png", b"image")
        with zipfile.ZipFile(self.path) as deck:
            resource, = inventory_package_resources(deck).resources
        self.assertEqual(resource.owner_parts, ())

    def test_animation_exclusions_use_logical_slide_numbers(self) -> None:
        invalid = create_sequence_timing_xml([{"shape_id": 888, "effect": "entrance_fade"}])
        valid = create_sequence_timing_xml([{"shape_id": 2, "effect": "entrance_fade"}])
        for first, second in (("slide2", "slide1"), ("slide5", "slide7"), ("page", "slide2")):
            with self.subTest(first=first, second=second):
                with zipfile.ZipFile(self.path, "w") as deck:
                    _write_slides(deck, {
                        f"ppt/slides/{first}.xml": _slide(_shape(2), invalid),
                        f"ppt/slides/{second}.xml": _slide(_shape(2), valid),
                    })
                with zipfile.ZipFile(self.path) as deck:
                    refs = parse_slide_refs(deck)
                validate_pptx_animation_package(self.path, skip_slide_numbers={1})
                with self.assertRaisesRegex(ValueError, "missing shape id 888") as caught:
                    validate_pptx_animation_package(self.path, skip_slide_numbers={2})
                self.assertIn(refs[1].part_name, str(caught.exception))
                self.assertNotIn(refs[2].part_name, str(caught.exception))

    def test_morph_and_transitions_follow_presentation_order(self) -> None:
        shape = _shape(2).replace('name="item"', 'name="!!item"')
        with zipfile.ZipFile(self.path, "w") as deck:
            _write_slides(deck, {
                "ppt/slides/slide7.xml": _slide(shape, create_transition_xml("push")),
                "ppt/slides/page.xml": _slide(shape, create_transition_xml("morph")),
            })
            deck.writestr("ppt/slides/slide8.xml", _slide(shape))
        with zipfile.ZipFile(self.path) as deck:
            refs = parse_slide_refs(deck)
        transitions = validate_pptx_transition_package(self.path)
        self.assertEqual(list(transitions), [ref.part_name for ref in refs.values()])
        self.assertEqual(transitions[refs[1].part_name].canonical_effect, "push")
        self.assertEqual(transitions[refs[2].part_name].canonical_effect, "morph")
        validate_pptx_morph_pairs(self.path, [MorphPairExpectation(1, 2, "item")])

    def test_nonstandard_slide_owns_resources_and_cannot_jump_to_an_orphan(self) -> None:
        page = "ppt/slides/page.xml"
        orphan = "ppt/slides/slide9.xml"
        jump = '<a:hlinkClick r:id="jump" action="ppaction://hlinksldjump"/>'
        with zipfile.ZipFile(self.path, "w") as deck:
            _write_slides(deck, {page: _slide(_shape(2) + "<a:tbl/>" + jump)})
            deck.writestr(orphan, _slide(_shape(2) * 2 + "<a:tbl/>" * 2 + jump))
            for part, image, notes in (
                (page, "photo.png", "page.xml"),
                (orphan, "unused.png", "unused.xml"),
            ):
                deck.writestr(_rels_name_for_part(part), (
                    f'<Relationships xmlns="{PACKAGE_REL_NS}">'
                    f'<Relationship Id="jump" Type="{REL_NS}/slide" Target="{posixpath.basename(orphan)}"/>'
                    f'<Relationship Id="pic" Type="{REL_NS}/image" Target="../media/{image}"/>'
                    f'<Relationship Id="notes" Type="{REL_NS}/notesSlide" Target="../notesSlides/{notes}"/>'
                    '</Relationships>'
                ))
                deck.writestr(f"ppt/media/{image}", b"image")
                deck.writestr(f"ppt/notesSlides/{notes}", "<notes/>")
        extracted = self.path.parent / "extracted"
        with zipfile.ZipFile(self.path) as deck:
            deck.extractall(extracted)
            refs = parse_slide_refs(deck)
            owners = {r.package_part: r.owner_parts for r in inventory_package_resources(deck).resources}
        self.assertEqual(owners["ppt/media/photo.png"], (refs[1].part_name,))
        self.assertEqual(owners["ppt/media/unused.png"], ())
        counts = _package_part_counts(self.path)
        self.assertEqual(counts["slides"], len(refs))
        self.assertEqual(counts["tables"], 1)
        self.assertEqual(counts["notes"], 1)
        unused, = unused_slide_relationship_problems(extracted)
        self.assertIn(refs[1].part_name, unused)
        self.assertIn("photo.png", unused)
        validate_pptx_animation_package(self.path)
        problem, = verify_internal_relationships(extracted)
        self.assertIn(refs[1].part_name, problem)
        self.assertIn("targets non-roster part", problem)

    def test_animation_and_transition_sounds_use_the_actual_slide_relationships(self) -> None:
        page = "ppt/alternate/pages/page.xml"
        sound = {"relationship_id": "rId3", "name": "cue.wav"}
        transition = create_transition_xml("fade", sound=sound)
        timing = create_sequence_timing_xml([{"shape_id": 2, "effect": "entrance_fade", "sound": sound}])
        with zipfile.ZipFile(self.path, "w") as deck:
            _write_slides(deck, {page: _slide(_shape(2), transition + timing)})
            deck.writestr(_rels_name_for_part(page), (
                f'<Relationships xmlns="{PACKAGE_REL_NS}">'
                f'<Relationship Id="rId3" Type="{REL_NS}/audio" Target="../../media/cue.wav"/>'
                '</Relationships>'
            ))
            deck.writestr("[Content_Types].xml", (
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="wav" ContentType="audio/wav"/></Types>'
            ))
            deck.writestr("ppt/media/cue.wav", b"RIFF\x04\0\0\0WAVE")
        with zipfile.ZipFile(self.path) as deck:
            ref = parse_slide_refs(deck)[1]
        transitions = validate_pptx_transition_package(self.path, check_sound_payloads=False)
        self.assertEqual(transitions[ref.part_name].sound_relationship_id, "rId3")
        validate_pptx_animation_package(self.path, check_sound_payloads=False)
        with self.assertRaisesRegex(ValueError, "invalid animation sound"):
            validate_pptx_animation_package(self.path)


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
                            _write_slides(deck, {SLIDE: xml, "ppt/slides/slide2.xml": _slide(_shape(2))})
                        if child_id == 2:
                            with zipfile.ZipFile(path) as deck:
                                owner = parse_slide_refs(deck)[1].part_name
                            with self.assertRaisesRegex(ValueError, "duplicate p:cNvPr@id 2") as caught:
                                validate_pptx_animation_package(path)
                            self.assertIn(owner, str(caught.exception))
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
