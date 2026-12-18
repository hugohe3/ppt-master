#!/usr/bin/env python3
"""
PPT Master - Authored Connector Endpoint Tests

Exercise SVG binding, native shape allocation and the packaged slide XML.

Usage:
    python3 -m unittest tests.test_authored_connector_endpoints

Examples:
    Run this module from the scripts directory.

Dependencies:
    Standard library and the local PPTX pipeline.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import pptx_delivery_check  # noqa: E402
import preset_shape_svg  # noqa: E402
from pptx_ooxml.ooxml import NS  # noqa: E402
from pptx_to_svg.converter import ConvertOptions, convert_pptx_to_svg  # noqa: E402
from pptx_to_svg.emu_units import EMU_PER_PX  # noqa: E402
from pptx_to_svg.preset_authoring import render_preset_shape_fragment  # noqa: E402
from pptx_to_svg.preset_shorthand import expand_preset_shorthands_in_svg_text  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx import create_pptx_with_native_svg, main as export_main  # noqa: E402
from svg_to_pptx.drawingml.converter import SvgNativeConversionError, convert_svg_to_slide_shapes  # noqa: E402


_LEFT = '<rect id="left" x="100" y="100" width="100" height="80" fill="#175369"/>'
_RIGHT = '<rect id="right" x="400" y="240" width="100" height="80" rx="10" fill="#236348"/>'
_BIND = ('data-pptx-start-shape-id="left" data-pptx-start-site="3" '
         'data-pptx-end-shape-id="right" data-pptx-end-site="1"')
_LINE = (f'<line id="link" data-pptx-object="connector" {_BIND} '
         'x1="200" y1="140" x2="400" y2="280" stroke="#123456" stroke-width="2"/>')


class AuthoredConnectorTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        self.svg = self.project / "svg_output/01_nodes.svg"
        self.svg.parent.mkdir()
        self.deck = self.project / "nodes.pptx"

    def _page(self, body: str) -> dict:
        self.svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            'lang="en" font-family="Arial" data-pptx-page-role="content">'
            f'<g id="network" data-pptx-bounds="20 20 600 400">{body}</g></svg>', encoding="utf-8",
        )
        return SVGQualityChecker(quick_generate=True).check_file(str(self.svg))

    def _audit(self, expected: int) -> dict:
        log = io.StringIO()
        with redirect_stdout(log):
            code = pptx_delivery_check.main([str(self.deck), "--json"])
        self.assertEqual(code, expected, log.getvalue())
        return json.loads(log.getvalue())

    def _export(self, body: str) -> ET.Element:
        self.assertEqual(self._page(body)["errors"], [])
        self.assertTrue(create_pptx_with_native_svg(
            [self.svg], self.deck, resource_root=self.project, pptx_structure="flat",
            enable_notes=False, animation=None, verbose=False,
        ))
        report = self._audit(0)
        self.assertEqual((report["blocking_count"], report["warning_count"]), (0, 0))
        with ZipFile(self.deck) as package:
            return ET.fromstring(package.read("ppt/slides/slide1.xml"))

    def _bindings(self, root: ET.Element) -> list[tuple[str, str, int]]:
        names = {nv.get("id"): nv.get("name") for nv in root.findall(".//p:sp/p:nvSpPr/p:cNvPr", NS)}
        props = root.find(".//p:cxnSp/p:nvCxnSpPr/p:cNvCxnSpPr", NS)
        self.assertIsNotNone(props)
        return [(node.tag.split("}")[-1], names[node.get("id")], int(node.get("idx"))) for node in props]

    def test_forward_and_backward_references_in_packaged_slide(self) -> None:
        # Retain a colliding source id and distinguish card and enclosing group.
        cards = ('<rect x="40" y="40" width="20" height="20" data-pptx-shape-id="2" fill="#DDDDDD"/>'
                 f'<g id="cards">{_LEFT}{_RIGHT}</g>')
        for preset in ("line", "straightConnector1", "bentConnector3", "curvedConnector3"):
            edge = render_preset_shape_fragment(
                preset, (200, 140, 200, 140), element_id="link", object_kind="connector",
                start_target=("left", 3), end_target=("right", 1),
                style={"fill": "none", "stroke": "#123456"},
            )
            for first in (True, False):
                with self.subTest(preset=preset, first=first):
                    root = self._export(edge + cards if first else cards + edge)
                    self.assertEqual(self._bindings(root), [("stCxn", "left", 3), ("endCxn", "right", 1)])
                    self.assertEqual(root.find(".//p:cxnSp/p:spPr/a:prstGeom", NS).get("prst"), preset)
                    xfrm = root.find(".//p:cxnSp/p:spPr/a:xfrm", NS)
                    self.assertEqual(xfrm.attrib, {})
                    ids = [nv.get("id") for nv in root.findall(".//p:cNvPr", NS)]
                    self.assertEqual(len(ids), len(set(ids)))

    def test_reverse_line_honors_transformed_endpoints_and_zero_axes(self) -> None:
        for x, y, flip_h, flip_v in ((400, 280, True, True), (400, 140, True, False),
                                     (200, 280, False, True), (180, 100, False, False)):
            with self.subTest(x=x, y=y):
                start = f'<rect id="right" x="{x}" y="{y-40}" width="100" height="80" fill="#236348"/>'
                edge = (f'<line id="edge" x1="{x-10}" y1="{y}" x2="190" y2="140" transform="translate(10 0)" '
                        'data-pptx-object="connector" data-pptx-prst="straightConnector1" stroke="#123456" '
                        'data-pptx-start-shape-id="right" data-pptx-start-site="1" '
                        'data-pptx-end-shape-id="left" data-pptx-end-site="3"/>')
                root = self._export(start + edge + _LEFT)
                self.assertEqual(self._bindings(root), [("stCxn", "right", 1), ("endCxn", "left", 3)])
                xfrm = root.find(".//p:cxnSp/p:spPr/a:xfrm", NS)
                self.assertEqual((xfrm.get("flipH") == "1", xfrm.get("flipV") == "1"), (flip_h, flip_v))
                ext = xfrm.find("a:ext", NS)
                self.assertEqual((int(ext.get("cx")), int(ext.get("cy"))),
                                 (abs(x - 200) * EMU_PER_PX, abs(y - 140) * EMU_PER_PX))

    def test_ellipse_and_rotated_compact_diamond(self) -> None:
        oval = '<ellipse id="left" cx="150" cy="140" rx="50" ry="40" fill="#175369"/>'
        gate = render_preset_shape_fragment(
            "diamond", (400, 240, 100, 80), element_id="right", name="Decision", rotate=180,
            style={"fill": "#236348", "stroke": "none"},
        )
        edge = _LINE.replace('start-site="3"', 'start-site="6"').replace('end-site="1"', 'end-site="3"')
        root = self._export(edge + gate + oval)
        self.assertEqual(self._bindings(root), [("stCxn", "left", 6), ("endCxn", "Decision", 3)])

    def test_reflected_elbow_and_inverse_line(self) -> None:
        cards = _LEFT.replace('y="100"', 'y="240"') + _RIGHT.replace('y="240"', 'y="100"')
        elbow = ET.fromstring(render_preset_shape_fragment(
            "bentConnector3", (0, 0, 200, 140), element_id="edge", object_kind="connector",
            start_target=("right", 1), end_target=("left", 3), adjustments={"adj1": "35%"},
            style={"fill": "none", "stroke": "#123456"},
        ))
        elbow.set("transform", "matrix(-1 0 0 1 400 140)")
        root = self._export(ET.tostring(elbow, encoding="unicode") + cards)
        self.assertEqual(self._bindings(root), [("stCxn", "right", 1), ("endCxn", "left", 3)])
        props = root.find(".//p:cxnSp/p:spPr", NS)
        self.assertEqual(props.find("a:xfrm", NS).attrib, {"flipH": "1"})
        self.assertEqual(props.find(".//a:gd", NS).get("fmla"), "val 35000")
        inverse = _LINE.replace('id="link"', 'id="link" data-pptx-prst="lineInv" data-pptx-shape-id="8"')
        inverse = inverse.replace('y1="140"', 'y1="280"').replace('y2="280"', 'y2="140"')
        root = self._export(cards + inverse)
        props = root.find(".//p:cxnSp/p:spPr", NS)
        self.assertEqual(props.find("a:prstGeom", NS).get("prst"), "straightConnector1")
        self.assertEqual(props.find("a:xfrm", NS).attrib, {"flipV": "1"})
        self.assertEqual(self._bindings(root), [("stCxn", "left", 3), ("endCxn", "right", 1)])
        downward_inverse = _LINE.replace('id="link"', 'id="link" data-pptx-prst="lineInv"')
        root = self._export(_LEFT + _RIGHT + downward_inverse)
        props = root.find(".//p:cxnSp/p:spPr", NS)
        self.assertEqual(props.find("a:prstGeom", NS).get("prst"), "straightConnector1")
        self.assertEqual(props.find("a:xfrm", NS).attrib, {})
        self.assertEqual(self._bindings(root), [("stCxn", "left", 3), ("endCxn", "right", 1)])
        preset_inverse = render_preset_shape_fragment(
            "lineInv", (200, 140, 200, 140), element_id="edge", object_kind="connector",
            start_target=("left", 3), end_target=("right", 1),
            style={"fill": "none", "stroke": "#123456"},
        )
        root = self._export(cards + preset_inverse)
        props = root.find(".//p:cxnSp/p:spPr", NS)
        self.assertEqual(props.find("a:prstGeom", NS).get("prst"), "straightConnector1")
        self.assertEqual(props.find("a:xfrm", NS).attrib, {"flipV": "1"})
        self.assertEqual(self._bindings(root), [("stCxn", "left", 3), ("endCxn", "right", 1)])
        reflected_inverse = ET.fromstring(render_preset_shape_fragment(
            "lineInv", (0, 0, 200, 140), element_id="edge", object_kind="connector",
            start_target=("right", 1), end_target=("left", 3),
            style={"fill": "none", "stroke": "#123456"},
        ))
        reflected_inverse.set("transform", "matrix(-1 0 0 1 400 140)")
        root = self._export(_LEFT + _RIGHT + ET.tostring(reflected_inverse, encoding="unicode"))
        props = root.find(".//p:cxnSp/p:spPr", NS)
        self.assertEqual(props.find("a:prstGeom", NS).get("prst"), "straightConnector1")
        self.assertEqual(props.find("a:xfrm", NS).attrib, {"flipH": "1", "flipV": "1"})
        self.assertEqual(self._bindings(root), [("stCxn", "right", 1), ("endCxn", "left", 3)])

    def test_edited_roundtrip_preserves_numeric_attachments(self) -> None:
        before = self._bindings(self._export(_LINE + _LEFT + _RIGHT))
        workspace = self.project / "workspace"
        output = self.project / "edited.pptx"
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            convert_pptx_to_svg(self.deck, workspace, ConvertOptions(roundtrip=True, inheritance_mode="both"))
            page = workspace / "authoring-svg-flat/slide_01.svg"
            tree = ET.parse(page)
            carrier = tree.find(".//*[@data-pptx-object='connector']/*[@data-pptx-part='geometry']")
            carrier.set("stroke", "#AABBCC")
            tree.write(page, encoding="utf-8")
            code = export_main([str(workspace), "--roundtrip", "-o", str(output)])
        self.assertEqual(code, 0, log.getvalue())
        with ZipFile(output) as package:
            root = ET.fromstring(package.read("ppt/slides/slide1.xml"))
        self.assertEqual(self._bindings(root), before)
        self.assertIsNotNone(root.find(".//p:cxnSp//a:srgbClr[@val='AABBCC']", NS))

    def test_invalid_references_fail_checker_and_export(self) -> None:
        for change, message in (
            (_LINE.replace('"left"', '"absent"'), "absent"),
            (_LINE.replace('"left"', '"network"'), "p:sp"),
            (_LINE.replace('"left"', '"link"'), "p:sp"),
            (_LINE.replace('"left"', '""'), "shape-id"),
            (_LINE.replace('data-pptx-end-site="1"', ''), "both shape-id and site"),
            (_LINE.replace('start-site="3"', 'start-site="-1"'), "site"),
            (_LINE.replace('start-site="3"', 'start-site="4"'), "invalid site"),
            (_LINE.replace('start-site="3"', 'start-site="1"'), "misses site"),
            (_LINE + _LEFT, "found 2"),
            (_LINE.replace('"left"', '"2"') + '<g data-pptx-object="group" data-pptx-shape-id="2">'
             '<rect width="20" height="20" fill="#123456"/></g>', "p:sp"),
            (_LINE.replace('"left"', '"extra"') +
             _LEFT.replace('id="left"', 'id="extra" style="x:300px"'), "misses site"),
        ):
            with self.subTest(change=change):
                errors = self._page(change + _LEFT + _RIGHT)["errors"]
                self.assertIn(message, str(errors))
                with self.assertRaisesRegex(SvgNativeConversionError, message):
                    convert_svg_to_slide_shapes(self.svg, resource_root=self.project)

    def test_delivery_rejects_corrupted_export(self) -> None:
        root = self._export(_LINE + _LEFT + _RIGHT)
        props = root.find(".//p:cxnSp/p:nvCxnSpPr/p:cNvCxnSpPr", NS)
        with ZipFile(self.deck) as package:
            parts = {name: package.read(name) for name in package.namelist()}
        for tag in ("stCxn", "endCxn"):
            endpoint = props.find(f"a:{tag}", NS)
            original = endpoint.get("id")
            endpoint.set("id", "999")
            with ZipFile(self.deck, "w") as package:
                for name, data in parts.items():
                    package.writestr(name, ET.tostring(root) if name == "ppt/slides/slide1.xml" else data)
            issue, = self._audit(1)["issues"]
            self.assertEqual((issue["code"], issue["endpoint"]), ("slide_connector_target", tag))
            endpoint.set("id", original)

    def test_helper_batch_and_shorthand_keep_single_endpoint(self) -> None:
        args = ["render", "bentConnector3", "--id", "edge", "--frame", "200", "140", "200", "140",
                "--object-kind", "connector", "--stroke", "#123456", "--start-target", "left:3"]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(preset_shape_svg.main(args), 0)
        self.assertEqual(self._bindings(self._export(output.getvalue() + _LEFT)), [("stCxn", "left", 3)])
        with redirect_stderr(io.StringIO()):
            self.assertEqual(preset_shape_svg.main(args[:-1] + ["left:-1"]), 1)
        batch = [{"preset": "line", "frame": [200, 140, 200, 140], "id": "edge", "object_kind": "connector",
                  "stroke": "#123456", "end_target": "right:1"}]
        output = io.StringIO()
        with patch("sys.stdin", io.StringIO(json.dumps(batch))), redirect_stdout(output):
            self.assertEqual(preset_shape_svg.main(["render-batch", "--input", "-"]), 0)
        self.assertEqual(self._bindings(self._export(output.getvalue() + _RIGHT)), [("endCxn", "right", 1)])
        source = ('<svg xmlns="http://www.w3.org/2000/svg"><rect id="edge" data-pptx-preset="bentConnector3" '
                  f'x="200" y="140" width="200" height="140" stroke="#123456" {_BIND}/></svg>')
        expanded, _, _ = expand_preset_shorthands_in_svg_text(source)
        edge = ET.tostring(ET.fromstring(expanded)[0], encoding="unicode")
        self.assertEqual(self._bindings(self._export(edge + _LEFT + _RIGHT)),
                         [("stCxn", "left", 3), ("endCxn", "right", 1)])
