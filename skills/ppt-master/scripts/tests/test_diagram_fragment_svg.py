#!/usr/bin/env python3
"""
PPT Master - Diagram Fragment Regression Tests

Exercise the public CLI, diagram geometry and native DrawingML export.

Usage:
    python3 -m unittest tests.test_diagram_fragment_svg

Examples:
    python3 -m unittest tests.test_diagram_fragment_svg.DiagramFragmentTests

Dependencies:
    Standard library and local PPT Master scripts.
"""

from __future__ import annotations

import io
import json
import math
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from itertools import combinations
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import diagram_fragment_svg  # noqa: E402
from pptx_animations import validate_slide_animation_structure  # noqa: E402
from pptx_opc_validation import verify_internal_relationships  # noqa: E402
from pptx_to_svg.emu_units import ANGLE_UNIT, EMU_PER_PX  # noqa: E402
from pptx_to_svg.preset_authoring import render_preset_shape_fragment, validate_authored_preset_group  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx import create_pptx_with_native_svg  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
}
FONT_FAMILY = "Arial, Microsoft YaHei"


def _spec(**changes) -> dict:
    return {
        "id": "flow", "kind": "sequence", "frame": [60, 60, 1160, 600],
        "theme": {
            "font_family": FONT_FAMILY, "title_font_family": "Calibri, Microsoft YaHei",
            "title_size": 24, "body_size": 18, "surface": "#F1F5F8", "accent": "#097E74",
            "text": "#103145", "secondary_text": "#475568", "border": "#B7C7D2", "connector": "#557180",
        },
        "item_style": "card",
        "nodes": [
            {"id": "start", "title": "发现"},
            {"id": "review", "title": "证据交叉验证 Evidence review", "body": "核对来源与日期\n记录例外"},
            {"id": "end", "title": "Deliver"},
        ],
        **changes,
    }


def _invoke(*argv: str, stdin: str = "") -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with patch("sys.stdin", io.StringIO(stdin)), redirect_stdout(out), redirect_stderr(err):
        code = diagram_fragment_svg.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _boxes(summary: dict) -> dict:
    return {node["id"]: node["box"] for node in summary["nodes"]}


def _compact(text: str) -> str:
    return "".join(text.split())


def _native_routes(xml: ET.Element) -> list[list[tuple[float, float]]]:
    """Recover page vertices from exported Office guides, flips and center rotation."""
    routes = []
    for props in xml.findall(".//p:spPr", NS):
        geom = props.find("a:prstGeom", NS)
        if geom is None or geom.get("prst") not in ("straightConnector1", "bentConnector3", "bentConnector5"):
            continue
        transform = props.find("a:xfrm", NS)
        off, ext = transform.find("a:off", NS), transform.find("a:ext", NS)
        w, h = (int(ext.get(k)) / EMU_PER_PX for k in ("cx", "cy"))
        cx, cy = int(off.get("x")) / EMU_PER_PX + w / 2, int(off.get("y")) / EMU_PER_PX + h / 2
        angle = math.radians(int(transform.get("rot", 0)) / ANGLE_UNIT)
        cos, sin = math.cos(angle), math.sin(angle)
        adj = {g.get("name"): int(g.get("fmla").split()[1]) / 100000 for g in geom.findall("a:avLst/a:gd", NS)}
        points = [(0, 0)]
        if geom.get("prst") == "bentConnector3":
            points.extend([(w * adj["adj1"], 0), (w * adj["adj1"], h)])
        elif geom.get("prst") == "bentConnector5":
            x1, y2, x3 = w * adj["adj1"], h * adj["adj2"], w * adj["adj3"]
            points.extend([(x1, 0), (x1, y2), (x3, y2), (x3, h)])
        points.append((w, h))
        route = []
        for x, y in points:
            dx = (x - w / 2) * (-1 if transform.get("flipH") == "1" else 1)
            dy = (y - h / 2) * (-1 if transform.get("flipV") == "1" else 1)
            route.append((round(cx + dx * cos - dy * sin, 2), round(cy + dx * sin + dy * cos, 2)))
        routes.append(route)
    return routes


class DiagramFragmentTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        (self.project / "svg_output").mkdir()

    def _render(self, spec: dict) -> tuple[ET.Element, dict]:
        code, svg, stderr = _invoke("render", "--input", "-", "--json-summary", stdin=json.dumps(spec))
        self.assertEqual(code, 0, stderr)
        root, summary = ET.fromstring(svg), json.loads(stderr)
        self.assertEqual((root.tag, root.get("id")), ("g", spec["id"]))
        self.assertEqual(len(root.attrib["data-pptx-bounds"].split()), 4)
        self.assertIsNone(root.find(".//polygon"))
        self.assertIsNone(root.find(".//line"))
        edges = root.findall("./g[@data-pptx-object='connector']")
        visible = spec.get("connector") not in ("none", "interlock")
        self.assertEqual(len(edges), summary["edge_count"] if visible else 0)
        default = "arrow" if spec["kind"] == "sequence" else "elbow"
        arrowed = spec.get("connector", default) in ("arrow", "elbow-arrow")
        markers = root.findall("./defs/marker")
        self.assertEqual(len(markers), int(arrowed and bool(edges)))
        if markers:
            self.assertEqual(markers[0].get("id"), spec["id"] + "--arrow")
            self.assertIsNotNone(markers[0].find("path"))
        ends = root.findall(".//path[@marker-end]")
        if not arrowed or spec["kind"] == "sequence":
            self.assertEqual(len(ends), len(edges) if arrowed else 0)
        for path in ends:
            self.assertEqual(path.get("marker-end"), f"url(#{spec['id']}--arrow)")
        self.assertEqual(summary["status"], "ok")
        self.assertEqual(summary["frame"], spec["frame"])
        boxes = _boxes(summary)
        self.assertEqual(len(boxes), summary["node_count"])
        if "nodes" in spec:
            self.assertEqual(set(boxes), {n["id"] for n in spec["nodes"]})
            self.assertEqual(summary["edge_count"], len(spec["edges"]) if "edges" in spec else len(boxes) - 1)
            labels = [node[k] for node in spec["nodes"] for k in ("title", "body", "badge") if k in node]
            self.assertCountEqual(
                (_compact("".join(el.itertext())) for el in root.iter("text")),
                map(_compact, labels),
            )
        left, top, width, height = spec["frame"]
        for x, y, w, h in [summary["used_bounds"], *boxes.values()]:
            self.assertTrue(left <= x < x + w <= left + width + 0.001)
            self.assertTrue(top <= y < y + h <= top + height + 0.001)
        if spec.get("connector") != "interlock":
            for (x, y, w, h), (u, v, a, b) in combinations(boxes.values(), 2):
                self.assertTrue(x + w <= u or u + a <= x or y + h <= v or v + b <= y, boxes)
        return root, summary

    def _export(self, *fragments: ET.Element) -> ET.Element:
        body = "".join(ET.tostring(el, encoding="unicode") for el in fragments)
        slide = self.project / "svg_output/01_flow.svg"
        slide.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" '
            f'lang="zh-CN" font-family="{FONT_FAMILY}" data-pptx-page-role="content">{body}</svg>',
            encoding="utf-8",
        )
        result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(slide))
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        expected = [el for f in fragments for el in f.findall("./g[@data-pptx-object='connector']")]
        arrows = sum(edge.find("path[@marker-end]") is not None for edge in expected)
        self.assertEqual(result["info"]["carrier_receipt"]["geometry"]["marker_uses"]["end"], arrows)
        output = self.project / "flow.pptx"
        self.assertTrue(create_pptx_with_native_svg(
            [slide], output, resource_root=self.project, pptx_structure="flat", verbose=False,
            enable_notes=False, animation=None,
        ))
        with tempfile.TemporaryDirectory(dir=self.project) as tmp:
            unpacked = Path(tmp)
            with ZipFile(output) as package:
                package.extractall(unpacked)
            self.assertEqual(verify_internal_relationships(unpacked), [])
            xml = ET.parse(unpacked / "ppt/slides/slide1.xml").getroot()
        self.assertEqual(validate_slide_animation_structure(xml), [])
        self.assertIsNone(xml.find(".//p:pic", NS))
        self.assertIsNotNone(xml.find(".//p:sp", NS))
        # Icons inside nodes may have custom paths. No edge or arrow may use one.
        if not any(f.find(".//use") is not None for f in fragments):
            self.assertIsNone(xml.find(".//a:custGeom", NS))
        self.assertIsNone(xml.find(".//a:headEnd", NS))
        self.assertEqual(len(xml.findall(".//a:tailEnd", NS)), arrows)
        actual = [el for group in xml.findall("p:cSld/p:spTree/p:grpSp", NS)
                  for el in group if el.tag in (f"{{{NS['p']}}}sp", f"{{{NS['p']}}}cxnSp")]
        self.assertEqual(len(actual), len(expected))
        for edge, obj in zip(expected, actual):
            props = obj.find("p:spPr", NS)
            self.assertIsNone(props.find("a:custGeom", NS))
            preset = props.find("a:prstGeom", NS).get("prst")
            self.assertIn(preset, ("straightConnector1", "bentConnector3", "bentConnector5"))
            self.assertEqual(preset, edge.get("data-pptx-prst"))
            self.assertEqual(obj.find(".//p:cNvPr", NS).get("name"), edge.get("data-pptx-shape-name"))
            self.assertEqual(obj.tag.split("}")[-1], "cxnSp" if preset == "straightConnector1" else "sp")
            ends = props.findall("a:ln/a:tailEnd", NS)
            self.assertEqual([end.get("type") for end in ends],
                             ["triangle"] if edge.find("path[@marker-end]") is not None else [])
        original = [_compact("".join(t.itertext())) for f in fragments for t in f.iter("text")]
        native = [_compact("".join(t.text or "" for t in block.findall(".//a:t", NS)))
                  for block in xml.findall(".//p:txBody", NS)]
        self.assertCountEqual(filter(None, native), original)
        return xml

    def _error(self, spec: dict) -> dict:
        code, out, err = _invoke("render", "--input", "-", stdin=json.dumps(spec))
        self.assertEqual((code, out), (2, ""), err)
        diagnostic = json.loads(err)
        self.assertEqual(diagnostic["status"], "error")
        self.assertTrue(diagnostic["issues"])
        return diagnostic

    def test_describe_file_stdin_check_only_and_repeatability(self) -> None:
        for kinds in ((), ("sequence",), ("hierarchy",)):
            code, out, err = _invoke("describe", *kinds)
            self.assertEqual((code, err), (0, ""))
            for kind in kinds or ("sequence", "hierarchy"):
                self.assertIn(kind, out)
        spec = _spec()
        payload = json.dumps(spec, ensure_ascii=False)
        source = self.project / "input.json"
        source.write_text(payload, encoding="utf-8")
        code, expected, err = _invoke("render", "--input", str(source))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(source.read_text(encoding="utf-8"), payload)
        self.assertEqual(list((self.project / "svg_output").iterdir()), [])
        self.assertEqual(_invoke("render", "--input", "-", stdin=payload), (0, expected, ""))
        code, out, err = _invoke("render", "--input", "-", "--check-only", stdin=payload)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), self._render(spec)[1])

    def test_horizontal_content_equal_and_multiline_native_text(self) -> None:
        root, summary = self._render(_spec())
        boxes = _boxes(summary)
        self.assertGreater(boxes["review"][2], boxes["start"][2])
        self.assertEqual(len(root.findall(".//path[@marker-end]")), 2)
        self.assertIsNotNone(root.find(".//text/tspan[@dy]"))
        xml = self._export(root)
        self.assertIsNotNone(xml.find(".//a:br", NS))
        _, equal = self._render(_spec(sizing="equal", direction="horizontal", connector="none"))
        self.assertEqual(len({tuple(b[2:]) for b in _boxes(equal).values()}), 1)

    def test_vertical_measures_each_height(self) -> None:
        root, summary = self._render(_spec(direction="vertical", connector="line"))
        boxes = _boxes(summary)
        self.assertGreater(boxes["review"][3], boxes["start"][3])
        self.assertLess(boxes["review"][1], boxes["end"][1])
        self.assertEqual(len(root.findall(".//g[@data-pptx-prst='straightConnector1']")), 2)
        self.assertIsNone(root.find(".//defs"))
        self._export(root)

    def test_wraps_mixed_text_without_losing_latin_words(self) -> None:
        body = "重建证据链并检查每个字段的来源 Validate evidence before closing the review"
        spec = _spec(frame=[110, 110, 264, 480], nodes=[{"id": "a", "body": body}])
        root, _ = self._render(spec)
        lines = list(root.find(".//text").itertext())
        self.assertGreater(len(lines), 1)
        for word in ("Validate", "evidence", "closing"):
            self.assertTrue(any(word in line for line in lines), lines)
        xml = self._export(root)
        self.assertGreater(len(xml.findall(".//a:br", NS)), 0)

    def test_switchback_icons_turns_and_auto_split(self) -> None:
        icon = "tabler-outline/compass"
        asset = Path("icons") / f"{icon}.svg"
        (self.project / asset).parent.mkdir(parents=True)
        (self.project / asset).write_bytes((SCRIPTS_DIR.parent / "templates" / asset).read_bytes())
        nodes = [
            {"id": f"s{i}", "title": title, "icon": icon, "stroke_width": 1.5, "badge": f"0{i}"}
            for i, title in enumerate(("界定问题", "收集样本", "方案设计", "试点验证", "评估反馈", "推广应用"), 1)
        ]
        spec = _spec(direction="switchback", item_style="top-rule", per_row=3, nodes=nodes, connector="arrow")
        root, summary = self._render(spec)
        a, b, c, d, e, f = [_boxes(summary)[n["id"]] for n in nodes]
        self.assertTrue(a[0] < b[0] < c[0] and d[0] > e[0] > f[0] and c[1] < d[1])
        self.assertEqual(len(root.findall(".//path[@marker-end]")), 5)
        uses = list(root.iter("use"))
        self.assertEqual(len(uses), 6)
        for use in uses:
            self.assertEqual(use.get("data-icon"), icon)
            self.assertEqual(float(use.get("stroke-width")), 1.5)
            self.assertEqual(use.get("fill"), spec["theme"]["accent"])
        routes = _native_routes(self._export(root))
        self.assertEqual([len(r) for r in routes], [2] * 5)
        self.assertEqual(routes[2], [(round(c[0] + c[2] / 2, 2), c[1] + c[3]),
                                     (round(d[0] + d[2] / 2, 2), d[1])])
        self.assertGreater(routes[3][0][0], routes[3][-1][0])
        del spec["per_row"]
        spec["frame"] = [120, 60, 650, 600]
        auto, summary = self._render(spec)
        self.assertGreater(len({b[1] for b in _boxes(summary).values()}), 1)
        self._export(auto)

    def test_offset_switchback_uses_one_downward_elbow_in_the_row_gap(self) -> None:
        root, summary = self._render(_spec(direction="switchback", per_row=2, row_gap=0))
        a, b = (_boxes(summary)[k] for k in ("review", "end"))
        x1, y1 = a[0] + a[2] / 2, a[1] + a[3]
        x2, y2 = b[0] + b[2] / 2, b[1]
        self.assertNotEqual(x1, x2)
        rail = (y1 + y2) / 2
        routes = _native_routes(self._export(root))
        self.assertEqual(routes[1], [(x1, y1), (x1, rail), (x2, rail), (x2, y2)])

    def test_equal_rows_stay_aligned_across_fractional_rounding_ties(self) -> None:
        spec = _spec(direction="switchback", per_row=3, sizing="equal", frame=[60, 60, 1000.01, 600],
                     nodes=[{"id": str(i), "title": "A"} for i in range(6)])
        root, _ = self._render(spec)
        turn = _native_routes(self._export(root))[2]
        self.assertEqual(len(turn), 2)
        self.assertEqual(turn[0][0], turn[1][0])

    def test_fixed_routing_is_opt_in_for_bent_presets_only(self) -> None:
        attrs = dict(element_id="edge", object_kind="connector",
                     style={"fill": "none", "stroke": "#123456", "stroke-width": "2"})
        frame = (100, 100, 80, 100)
        with self.assertRaisesRegex(ValueError, "fixed-route"):
            render_preset_shape_fragment("straightConnector1", frame, fixed_route=True, **attrs)
        fragment = render_preset_shape_fragment("bentConnector3", frame, **attrs)
        slide = self.project / "svg_output/01_default.svg"
        slide.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
                         f'{fragment}</svg>', encoding="utf-8")
        xml = ET.fromstring(convert_svg_to_slide_shapes(slide, resource_root=self.project)[0])
        self.assertIsNotNone(xml.find(".//p:cxnSp/p:spPr/a:prstGeom[@prst='bentConnector3']", NS))
        group = ET.fromstring(fragment)
        self.assertNotIn("data-pptx-fixed-route", group.attrib)
        group.set("data-pptx-fixed-route", "0")
        self.assertTrue(validate_authored_preset_group(group))

    def test_presets_keep_even_seams_through_native_export(self) -> None:
        for style in ("chevron", "homePlate"):
            with self.subTest(style=style):
                root, _ = self._render(_spec(item_style=style, connector="interlock", gap=6))
                shapes = root.findall(f".//g[@data-pptx-prst='{style}']")
                self.assertEqual(len(shapes), 3)
                # Compare tip-to-notch and shoulder-to-corner distances on the actual SVG paths.
                points = []
                for shape in shapes:
                    coords = re.findall(r"-?\d+(?:\.\d+)?", shape.find("path").attrib["d"])
                    points.append(list(map(float, coords[::2])))
                for left, right in zip(points, points[1:]):
                    next_edge = right[-1] if style == "chevron" else right[0]
                    self.assertAlmostEqual(next_edge - left[2], 6, delta=0.01)
                    if style == "chevron":
                        self.assertAlmostEqual(right[0] - left[1], 6, delta=0.01)
                xml = self._export(root)
                self.assertEqual(len(xml.findall(f".//a:prstGeom[@prst='{style}']", NS)), 3)

    def test_styles_preserve_badges_body_only_text_alt_and_overrides(self) -> None:
        nodes = [
            {"id": "a", "title": "R&D <1>", "badge": "01", "alt": 'A & B "team"',
             "fill": "#FEEAC9", "accent": "#9A5213", "text_color": "#2A3139"},
            {"id": "b", "body": "只提供正文\n保留第二行"},
        ]
        for style in ("card", "top-rule", "left-accent", "pill", "chevron", "homePlate", "minimal-line"):
            with self.subTest(style=style):
                root, _ = self._render(_spec(item_style=style, nodes=nodes))
                self.assertIn(nodes[0]["alt"], [el.get("data-pptx-alt") for el in root.iter()])
                self.assertIn(nodes[0]["text_color"], [el.get("fill") for el in root.iter()])
                self._export(root)

    def test_two_fragments_namespace_all_ids_including_presets(self) -> None:
        first, _ = self._render(_spec(item_style="chevron", frame=[50, 30, 1180, 310]))
        second, _ = self._render(_spec(item_style="chevron", frame=[50, 370, 1180, 310], id="again"))
        ids = [el.get("id") for part in (first, second) for el in part.iter() if el.get("id")]
        self.assertEqual(len(set(ids)), len(ids))
        self._export(first, second)

    def test_asymmetric_nested_tree_allocates_distinct_subtree_spans(self) -> None:
        tree = {
            "id": "root", "title": "业务组织", "item_style": "card", "children": [
                {"id": "research", "title": "产品与研发", "children": [
                    {"id": "design", "title": "交互设计"},
                    {"id": "ops", "title": "运维", "body": "服务保障\n重大事件响应"},
                    {"id": "dev", "title": "工程开发与质量测试"},
                ]},
                {"id": "hr", "title": "人事", "children": [{"id": "hiring", "title": "招聘"}]},
            ],
        }
        spec = _spec(kind="hierarchy", item_style="left-accent", tree=tree, connector="elbow-arrow")
        del spec["nodes"]
        root, summary = self._render(spec)
        self.assertEqual((summary["node_count"], summary["edge_count"]), (7, 6))
        boxes = _boxes(summary)
        self.assertLess(boxes["root"][1], boxes["research"][1])
        self.assertLess(boxes["research"][1], boxes["ops"][1])
        self.assertGreater(boxes["ops"][3], boxes["design"][3])
        self.assertLess(boxes["dev"][0] + boxes["dev"][2], boxes["hiring"][0])
        self.assertEqual(len(root.findall(".//path[@marker-end]")), 6)
        routes = _native_routes(self._export(root))
        for edge, route in zip(("research", "design", "ops", "dev", "hr", "hiring"), routes):
            x, y, w, _ = boxes[edge]
            self.assertEqual(route[-1], (x + w / 2, y))
            self.assertEqual(route[0][0], route[1][0])
        self.assertEqual(routes[0][1][1], routes[4][1][1])
        self.assertEqual(routes[1][1][1], routes[3][1][1])

    def test_left_right_tree_and_three_way_collection_bus(self) -> None:
        nodes = [{"id": name, "title": name.upper()} for name in ("root", "a", "b", "c", "outcome")]
        edges = [{"from": "root", "to": n} for n in ("a", "b", "c")]
        spec = _spec(kind="hierarchy", direction="left-right", root="root", connector="elbow",
                     nodes=nodes[:-1], edges=edges)
        tree, summary = self._render(spec)
        self.assertEqual(summary["edge_count"], 3)
        self._export(tree)
        spec.update(nodes=nodes, edges=edges + [[n, "outcome"] for n in ("a", "b", "c")])
        root, summary = self._render(spec)
        boxes = _boxes(summary)
        start, end = boxes["root"], boxes["outcome"]
        routes = _native_routes(self._export(root))
        self.assertEqual([len(route) for route in routes], [4, 2, 4, 4, 2, 4])
        for fork, merge, name, fraction in zip(routes[:3], routes[3:], "abc", (0.25, 0.5, 0.75)):
            x, y, w, h = boxes[name]
            self.assertEqual(fork[0], (start[0] + start[2], start[1] + start[3] / 2))
            self.assertEqual(fork[-1], (x, y + h / 2))
            self.assertEqual(merge[0], (x + w, y + h / 2))
            self.assertEqual(merge[-1], (end[0], end[1] + end[3] * fraction))
        for top, bottom in ((routes[0], routes[2]), (routes[3], routes[5])):
            self.assertEqual(len({point[0] for r in (top, bottom) for point in r[1:3]}), 1)
        arrowed, _ = self._render({**spec, "connector": "elbow-arrow"})
        xml = self._export(arrowed)
        self.assertEqual(_native_routes(xml), routes)
        self.assertEqual(len(xml.findall(".//a:ln/a:tailEnd[@type='triangle']", NS)), 6)

    def test_top_down_merge_has_distinct_native_tips_in_lane_order(self) -> None:
        spec = _spec(
            kind="hierarchy", connector="elbow-arrow",
            nodes=[{"id": name, "title": name} for name in ("Design", "Cost", "Time", "Approve")],
            edges=[["Design", "Approve"], ["Time", "Approve"], ["Cost", "Approve"]],
        )
        root, summary = self._render(spec)
        boxes = _boxes(summary)
        for key in ("Design", "Cost", "Time"):
            self.assertLess(boxes[key][1] + boxes[key][3], boxes["Approve"][1])
        routes = _native_routes(self._export(root))
        x, y, w, _ = boxes["Approve"]
        self.assertEqual([r[-1] for r in routes], [(x + w * f, y) for f in (0.25, 0.75, 0.5)])
        self.assertEqual(len(root.findall(".//path[@marker-end]")), 3)

        # A capsule's left cap has one entry port even with three parents.
        spec.update(direction="left-right")
        spec["nodes"][-1]["item_style"] = "pill"
        shared, _ = self._render(spec)
        xml = self._export(shared)
        self.assertEqual(len(_native_routes(xml)), 3)
        self.assertEqual(len(xml.findall(".//a:tailEnd", NS)), 1)

    def test_partial_merge_leaves_the_independent_branch_before_collection(self) -> None:
        nodes = [{"id": name, "title": name.upper()} for name in "rabxy"]
        edges = [["r", "a"], ["r", "b"], ["a", "x"], ["b", "x"], ["b", "y"]]
        spec = _spec(kind="hierarchy", nodes=nodes, edges=edges)
        partial, summary = self._render(spec)
        boxes = _boxes(summary)
        bottom = boxes["a"][1] + boxes["a"][3]
        routes = _native_routes(self._export(partial))
        tracks = {r[1][1] for r in routes if len(r) == 4 and r[1][1] > bottom}
        self.assertEqual(len(tracks), 2)
        complete, _ = self._render({**spec, "edges": edges + [["a", "y"]]})
        self.assertNotEqual(ET.tostring(partial), ET.tostring(complete))

    def test_unequal_paths_converge_through_an_empty_lane(self) -> None:
        nodes = [{"id": name, "title": name.upper()} for name in "rabxy"]
        edges = [["r", "a"], ["r", "b"], ["a", "x"], ["x", "y"], ["b", "y"]]
        root, summary = self._render(_spec(kind="hierarchy", nodes=nodes, edges=edges,
                                           connector="elbow-arrow"))
        self.assertEqual(len(root.findall(".//path[@marker-end]")), 5)
        boxes = _boxes(summary)
        self.assertLess(boxes["x"][1], boxes["y"][1])
        self.assertLess(boxes["x"][0] + boxes["x"][2], boxes["b"][0] + boxes["b"][2] / 2)
        self._export(root)

    def test_skip_level_keeps_all_five_segments_in_one_native_elbow(self) -> None:
        edges = [["start", "review"], ["review", "end"], ["start", "end"]]
        for direction in ("top-down", "left-right"):
            with self.subTest(direction=direction):
                root, summary = self._render(_spec(kind="hierarchy", direction=direction,
                                                   edges=edges, connector="elbow-arrow"))
                route = _native_routes(self._export(root))[2]
                self.assertEqual(len(route), 6)
                x, y, w, h = _boxes(summary)["review"]
                axis = 0 if direction == "top-down" else 1
                self.assertGreater(route[2][axis], (x + w, y + h)[axis])
                self.assertEqual(route[2][axis], route[3][axis])
                self.assertLess(route[1][1 - axis], (x, y)[1 - axis])
                self.assertGreater(route[4][1 - axis], (x + w, y + h)[1 - axis])

    def test_aligned_skip_level_preserves_the_outside_lane(self) -> None:
        spec = _spec(kind="hierarchy", connector="elbow-arrow",
                     nodes=[{"id": k, "title": "A"} for k in "abcde"],
                     edges=[["a", "c"], ["b", "c"], ["b", "e"], ["c", "e"], ["d", "e"]])
        root, summary = self._render(spec)
        route = _native_routes(self._export(root))[2]
        self.assertEqual(len(route), 6)
        x, y, w, h = _boxes(summary)["b"]
        self.assertTrue(x < route[0][0] < x + w)
        self.assertEqual(route[0][1], y + h)
        self.assertEqual(route[-1][0], x + w / 2)
        self.assertGreater(route[2][0], x + w)

    def test_reverse_row_rotates_only_the_native_preset(self) -> None:
        nodes = [{"id": key, "title": key.upper()} for key in "abcdef"]
        for style in ("homePlate", "chevron"):
            with self.subTest(style=style):
                spec = _spec(direction="switchback", per_row=2, item_style=style, nodes=nodes)
                root, _ = self._render(spec)
                shapes = root.findall(f".//g[@data-pptx-prst='{style}']")
                self.assertEqual([i for i, s in enumerate(shapes) if s.get("transform")], [2, 3])
                self.assertFalse(any(t.get("transform") for t in root.iter("text")))
                xml = self._export(root)
                self.assertEqual(len(xml.findall(f".//a:prstGeom[@prst='{style}']", NS)), 6)

    def test_fractional_gap_and_indivisible_words_have_a_retryable_minimum(self) -> None:
        spec = _spec(frame=[0, 0, 20, 40], gap=37.2, connector="line",
                     nodes=[{"id": k, "title": k} for k in "ab"])
        required = self._error(spec)["min_required"]
        spec["frame"][2:] = [required["width"], required["height"]]
        self._render(spec)

    def test_cramped_frame_is_retryable_without_shrinking_or_dropping_nodes(self) -> None:
        for extra in ({}, {"kind": "hierarchy", "edges": [["start", "review"], ["start", "end"]]}):
            with self.subTest(extra=extra):
                spec = _spec(frame=[30, 50, 32, 20], **extra)
                diagnostic = self._error(spec)
                self.assertEqual(diagnostic["kind"], spec["kind"])
                self.assertEqual(diagnostic["frame"], spec["frame"])
                self.assertIn("review", json.dumps(diagnostic["issues"]))
                required = diagnostic["min_required"]
                self.assertGreater(required["width"], 32)
                self.assertGreater(required["height"], 20)
                spec["frame"][2:] = [required["width"], required["height"]]
                root, _ = self._render(spec)
                sizes = {float(el.get("font-size")) for el in root.iter() if el.get("font-size")}
                self.assertEqual(sizes, {18, 24})

    def test_rejects_invalid_fields_and_graphs_without_svg(self) -> None:
        for changes in (
            {"nodes": []}, {"nodes": [{"id": "", "title": "X"}]}, {"nodes": [{"id": "x"}]},
            {"nodes": [{"id": "x", "title": "A"}, {"id": "x", "title": "B"}]},
            {"nodes": [{"id": "x", "title": "A", "icon": "../compass"}]},
            {"nodes": [{"id": "x", "title": "A", "icon": "compass"}]},
            {"nodes": [{"id": "x", "title": "A", "icon": "tabler-outline/compass", "stroke_width": 4}]},
            {"nodes": [{"id": "x", "title": "A", "accent": "url(#paint)"}]},
            {"direction": "diagonal"}, {"gap": -1}, {"direction": "switchback", "per_row": 1},
            {"id": "flow--node-1"}, {"id": "flow--shape-2"}, {"id": ""},
            {"id": "flow--edge-1"}, {"id": "flow--arrow"},
            {"nodes": [{"id": "x", "body": "text", "icon": "tabler-outline/no-such-bundled-icon"}]},
            {"item_style": "rainbow"}, {"connector": "elbow"}, {"frame": [0, 0, True, 500]},
            {"connector": "interlock"}, {"kind": "hierarchy", "tree": {"id": "b", "title": "B"}},
            {"kind": "hierarchy"}, {"kind": "hierarchy", "edges": [["start", "absent"]]},
            {"kind": "hierarchy", "edges": [["start", "review"], ["review", "start"]]},
            {"kind": "hierarchy", "edges": [["start", "review"]]},
        ):
            with self.subTest(changes=changes):
                self._error(_spec(**changes))
        code, out, err = _invoke("render", "--input", "-", stdin="{")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(json.loads(err)["issues"])
        for raw in ('{"id":"once","id":"twice"}', '{"gap":NaN}', '{"gap":1e999}'):
            code, out, err = _invoke("render", "--input", "-", stdin=raw)
            self.assertEqual((code, out), (2, ""))
            self.assertTrue(json.loads(err)["issues"])
