#!/usr/bin/env python3
"""PPT Master - Native picture effect round-trip tests

Check both the complete SVG and edited, materialized picture carriers.

Usage:
    python3 -m unittest tests.test_roundtrip_picture_effects

Examples:
    Run the module from the scripts directory.

Dependencies:
    Pillow and the local PPTX/SVG converters.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import posixpath
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image

from authoring_roundtrip import materialize_flat_authoring_roundtrip
from pptx_effects import (
    NATIVE_PICTURE_3D_ATTRIBUTES,
    PRESERVED_EFFECT_ATTRIBUTES,
    picture_effect_attributes,
    project_effect_status_errors,
)
from pptx_to_svg.converter import ConvertOptions, convert_pptx_to_svg
from pptx_to_svg.emu_units import NS
from pptx_workspace import AUTHORING_SVG_FLAT_DIR, ROUNDTRIP_LAYERED_SVG_DIR
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes
from svg_to_pptx.pptx_package.builder import create_pptx_with_native_svg
from svg_to_pptx.pptx_package.cli import main as export_main


_SLIDE = "ppt/slides/slide1.xml"
_SVG = "http://www.w3.org/2000/svg"
_CAMERA = dict(preset="perspectiveRight", fov=70, lat=-14, lon=27, rev=-6,
               light="flat", light_dir="br", depth_pt=5, material="metal")
_BEVEL = dict(preset="coolSlant", width_pt=2, height_pt=3)


def _treatments(pic: ET.Element) -> list[str]:
    """Compare every attribute and descendant in native sibling order."""
    return [ET.canonicalize(ET.tostring(node, encoding="unicode"), rewrite_prefixes=True).strip()
            for node in pic.find("p:spPr", NS)
            if node.tag.rsplit("}", 1)[-1] in {"effectLst", "effectDag", "scene3d", "sp3d"}]


class RoundtripPictureEffectsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.workspace = self.root / "workspace"
        self.log = io.StringIO()
        self.enterContext(redirect_stdout(self.log))
        self.enterContext(redirect_stderr(self.log))
        Image.new("RGB", (24, 24), "red").save(self.root / "photo.png")
        svg = ET.Element("svg", xmlns=_SVG, viewBox="0 0 960 540")
        for index in range(3):
            effects = dict(camera=_CAMERA, bevel=_BEVEL, reflection=.23, inner_shadow=5, soft_edge=3)
            if index == 1:
                effects = dict(camera="perspectiveLeft", yaw=-25, depth=8, bevel=2)
            ET.SubElement(svg, "image", x=str(50 + index * 250), y="90", width="200", height="120",
                          href="photo.png", preserveAspectRatio="xMidYMid slice" if index == 1 else "none",
                          **picture_effect_attributes(effects))
        page = self.root / "slide.svg"
        ET.ElementTree(svg).write(page, encoding="utf-8")
        seed = self.root / "seed.pptx"
        self.assertTrue(create_pptx_with_native_svg(
            [page], seed, resource_root=self.root, pptx_structure="flat", use_compat_mode=False,
            transition=None, workers=1, verbose=False,
        ), self.log.getvalue())
        # Add features outside the authoring vocabulary to detect lossy regeneration.
        source = self.root / "source.pptx"
        with ZipFile(seed) as archive, ZipFile(source, "w") as output:
            slide = ET.fromstring(archive.read(_SLIDE))
            self.pics = slide.findall(".//p:pic", NS)
            self.assertEqual(len(self.pics), 3)
            self.pics[0].find(".//a:camera", NS).set("zoom", "112345")
            ET.SubElement(self.pics[0].find(".//a:lightRig", NS), f'{{{NS["a"]}}}rot', lat="0", lon="0", rev="800")
            self.pics[0].find(".//a:sp3d", NS).set("z", "4321")
            props = self.pics[1].find("p:spPr", NS)
            effects = ET.Element(f'{{{NS["a"]}}}effectLst')
            ET.SubElement(effects, f'{{{NS["a"]}}}blur', rad="61234", grow="0")
            props.insert(list(props).index(props.find("a:scene3d", NS)), effects)
            dag = self.pics[2].find(".//a:effectLst", NS)
            dag.clear()
            dag.tag = f'{{{NS["a"]}}}effectDag'
            container = ET.SubElement(dag, f'{{{NS["a"]}}}cont', type="tree", name="group")
            ET.SubElement(container, f'{{{NS["a"]}}}softEdge', rad="43210")
            for name in archive.namelist():
                output.writestr(name, ET.tostring(slide) if name == _SLIDE else archive.read(name))
        convert_pptx_to_svg(source, self.workspace, ConvertOptions(inheritance_mode="both", roundtrip=True))
        self.complete = self.workspace / ROUNDTRIP_LAYERED_SVG_DIR / "slide_01.svg"
        self.editable = self.workspace / AUTHORING_SVG_FLAT_DIR / "slide_01.svg"

    def _assert_all(self, root: ET.Element) -> None:
        pictures = root.findall(".//p:pic", NS)
        self.assertEqual([_treatments(pic) for pic in pictures], [_treatments(pic) for pic in self.pics])

    def test_full_svg_projects_controls_and_restores_exact_native_xml(self) -> None:
        images = ET.parse(self.complete).findall(".//{*}image")
        self.assertEqual(json.loads(images[0].get("data-pptx-camera")), _CAMERA)
        self.assertEqual(json.loads(images[0].get("data-pptx-bevel")), _BEVEL)
        self.assertEqual(images[1].get("data-pptx-camera"), "perspectiveLeft")
        self.assertEqual(float(images[1].get("data-pptx-yaw")), -25)
        self.assertEqual(float(images[1].get("data-pptx-depth")), 8)
        for image in images:
            self.assertTrue(NATIVE_PICTURE_3D_ATTRIBUTES.issubset(image.attrib))
        xml, *_ = convert_svg_to_slide_shapes(self.complete, resource_root=self.workspace)
        self._assert_all(ET.fromstring(xml))

    def test_move_resize_and_replace_rebuild_the_actual_pictures(self) -> None:
        original = ET.parse(self.editable).getroot()
        self.assertTrue(all(PRESERVED_EFFECT_ATTRIBUTES.isdisjoint(item.attrib) for item in original.iter()))
        replacement = self.workspace / "images/new.png"
        Image.new("RGB", (24, 24), "blue").save(replacement)
        for edit in ("move", "resize", "replace"):
            with self.subTest(edit=edit):
                root = copy.deepcopy(original)
                for group in root.findall('.//{*}g[@data-pptx-object="picture"]'):
                    frame = group[0]
                    if edit == "move":
                        frame.set("y", "120")
                    elif edit == "resize":
                        frame.set("width", "215")
                    else:
                        group.find(".//{*}image").set("href", "../images/new.png")
                ET.ElementTree(root).write(self.editable, encoding="utf-8")
                output = self.root / f"{edit}.pptx"
                self.assertEqual(export_main([str(self.workspace), "--roundtrip", "-o", str(output)]),
                                 0, self.log.getvalue())
                with ZipFile(output) as archive:
                    slide = ET.fromstring(archive.read(_SLIDE))
                    self._assert_all(slide)
                    rels = ET.fromstring(archive.read("ppt/slides/_rels/slide1.xml.rels"))
                    for pic in slide.findall(".//p:pic", NS):
                        if edit == "move":
                            self.assertEqual(int(pic.find(".//a:off", NS).get("y")), 120 * 9525)
                        elif edit == "resize":
                            self.assertEqual(int(pic.find(".//a:ext", NS).get("cx")), 215 * 9525)
                        else:
                            rid = pic.find(".//a:blip", NS).get(f'{{{NS["r"]}}}embed')
                            target = next(rel.get("Target") for rel in rels if rel.get("Id") == rid)
                            data = archive.read(posixpath.normpath(posixpath.join("ppt/slides", target)))
                            self.assertEqual(data, replacement.read_bytes())

    def test_explicit_3d_edits_take_priority_over_raw_siblings(self) -> None:
        tree = ET.parse(self.editable)
        first, second, third = tree.findall(".//{*}image")
        first.set("data-pptx-bevel", "4")
        second.set("data-pptx-depth", "12")
        third.set("data-pptx-camera", "isometricRightUp")
        tree.write(self.editable, encoding="utf-8")
        result = materialize_flat_authoring_roundtrip(
            self.workspace, self.editable.parent, self.workspace / "materialized",
        )
        xml, *_ = convert_svg_to_slide_shapes(result.svg_files[0], resource_root=self.workspace)
        first, second, third = ET.fromstring(xml).findall(".//p:pic", NS)
        self.assertEqual(first.find(".//a:camera", NS).get("zoom"), "112345")
        self.assertEqual(first.find(".//a:bevelT", NS).get("w"), str(4 * 9525))
        self.assertEqual(second.find(".//a:sp3d", NS).get("extrusionH"), str(12 * 9525))
        self.assertEqual(third.find(".//a:camera", NS).get("prst"), "isometricRightUp")
        self.assertIsNotNone(third.find(".//a:effectDag", NS))

    def test_reformatted_camera_or_surface_edits_keep_advanced_scene_details(self) -> None:
        tree = ET.parse(self.complete)
        image = tree.find(".//{*}image")
        for changes in ({}, {"depth_pt": 7, "material": "plastic"}):
            with self.subTest(changes=changes):
                camera = _CAMERA | changes
                image.set("data-pptx-camera", json.dumps(camera, sort_keys=True))
                tree.write(self.complete, encoding="utf-8")
                xml, *_ = convert_svg_to_slide_shapes(self.complete, resource_root=self.workspace)
                pic = ET.fromstring(xml).find(".//p:pic", NS)
                self.assertEqual(pic.find(".//a:camera", NS).get("zoom"), "112345")
                self.assertEqual(pic.find(".//a:lightRig/a:rot", NS).get("rev"), "800")
                body = pic.find(".//a:sp3d", NS)
                self.assertEqual(body.get("extrusionH"), str(camera["depth_pt"] * 12700))
                self.assertEqual(body.get("prstMaterial"), camera["material"])

    def test_ambiguous_picture_edit_warns_without_copying_effects_to_both_images(self) -> None:
        tree = ET.parse(self.editable)
        group = tree.find('.//{*}g[@data-pptx-object="picture"]')
        group.append(copy.deepcopy(group[0]))
        tree.write(self.editable, encoding="utf-8")
        result = materialize_flat_authoring_roundtrip(
            self.workspace, self.editable.parent, self.workspace / "materialized",
        )
        warnings = result.report["documents"][0]["warnings"]
        self.assertEqual([item["code"] for item in warnings], ["native-picture-effects-lost"])
        self.assertIn("exactly one edited image", self.log.getvalue())
        for image in ET.parse(result.svg_files[0]).findall(".//{*}image"):
            self.assertTrue(PRESERVED_EFFECT_ATTRIBUTES.isdisjoint(image.attrib))

    def test_bad_source_scene_reports_omission_and_retains_the_safe_body(self) -> None:
        broken = self.root / "broken.pptx"
        with ZipFile(self.root / "source.pptx") as source, ZipFile(broken, "w") as dest:
            slide = ET.fromstring(source.read(_SLIDE))
            slide.find(".//a:camera", NS).set(f'{{{NS["r"]}}}id', "rIdInvalid")
            for name in source.namelist():
                dest.writestr(name, ET.tostring(slide) if name == _SLIDE else source.read(name))
        result = convert_pptx_to_svg(broken, options=ConvertOptions(embed_images=True, inheritance_mode="flat"))
        self.assertIn("picture-3d-omitted", [item.code for item in result.diagnostics])
        image = ET.fromstring(result.slides[0].svg).find(".//{*}image")
        self.assertIsNone(image.get("data-pptx-scene3d-ooxml"))
        self.assertIsNotNone(image.get("data-pptx-sp3d-ooxml"))
        self.assertFalse(project_effect_status_errors(image))
        with self.assertRaisesRegex(ValueError, "Cannot preserve picture 3D.*relationships"):
            convert_pptx_to_svg(broken, options=ConvertOptions(inheritance_mode="flat", strict=True))

    def test_mismatched_hash_namespace_relationship_and_wrong_root_are_rejected(self) -> None:
        image = ET.parse(self.complete).find(".//{*}image")
        attr = "data-pptx-scene3d-ooxml"
        image.set(attr + "-sha256", "0" * 64)
        self.assertIn("does not match", str(project_effect_status_errors(image)))
        for fragment, reason in (
            ('<a:scene3d><foreign/></a:scene3d>', "only DrawingML"),
            ('<a:scene3d><a:camera r:id="rId1"/></a:scene3d>', "relationships"),
            ('<a:sp3d/>', "root"),
        ):
            with self.subTest(reason=reason):
                wrapped = f'<root xmlns:a="{NS["a"]}" xmlns:r="{NS["r"]}">{fragment}</root>'
                raw = ET.tostring(ET.fromstring(wrapped)[0])
                image.set(attr, base64.b64encode(raw).decode())
                image.set(attr + "-sha256", hashlib.sha256(raw).hexdigest())
                self.assertIn(reason, str(project_effect_status_errors(image)))
