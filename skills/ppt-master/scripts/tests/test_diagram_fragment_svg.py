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

import hashlib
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
from xml.sax.saxutils import escape
from zipfile import ZipFile

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import diagram_fragment_svg  # noqa: E402
import pptx_delivery_check  # noqa: E402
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
PALETTE = ["#145C58", "#B34732", "#235485", "#693A73"]
ICON = "tabler-outline/compass"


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


def _diagram_stub(spec, key="flow", attrs="") -> str:
    data = escape(spec if isinstance(spec, str) else json.dumps(spec, ensure_ascii=False))
    return (f'<g id="{key}" data-pptx-diagram="1" {attrs}>'
            f'<metadata type="application/json">{data}</metadata></g>')


def _diagram_page(body: str) -> bytes:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" lang="zh-CN" '
            f'font-family="{FONT_FAMILY}" data-pptx-page-role="content">'
            f'<!-- preserve 中文 -->\r\n{body}</svg>').encode()


def _boxes(summary: dict) -> dict:
    return {node["id"]: node["box"] for node in summary["nodes"]}


def _swimlane(**changes) -> dict:
    spec = _spec(
        kind="swimlane", lanes=[{"id": "a", "label": "策划"}, {"id": "b", "label": "发行"}],
        nodes=[{"id": k, "title": title, "lane": lane} for k, title, lane in
               (("w", "接收选题", "a"), ("x", "初审", "a"), ("y", "排期", "b"), ("z", "复盘", "a"))],
        edges=[["w", "x"], {"source": "x", "target": "y"}, {"from": "y", "to": "z"}],
    )
    return {**spec, **changes}


def _cycle(count: int = 5, **changes) -> dict:
    steps = ("发现", "访谈", "构思", "原型", "验证", "上线", "追踪", "反馈")
    spec = _spec(kind="cycle", nodes=[{"id": t, "title": t} for t in steps[:count]],
                 center={"id": "hub", "title": "用户需求", "item_style": "pill"})
    return {**spec, **changes}


def _quadrant(**changes) -> dict:
    spec = _spec(
        kind="quadrant", item_style="left-accent",
        quadrants=[{"id": k, "title": t, "items": ["核对来源", "检查日期"]}
                   for k, t in zip("SWOT", ("优势", "劣势", "机会", "风险"))],
        axes=dict(x_low="低", x_high="高", y_low="外部", y_high="内部",
                  x_label="影响", y_label="来源", arrows=True),
    )
    del spec["nodes"]
    return {**spec, **changes}


def _pyramid(**changes) -> dict:
    spec = _spec(kind="pyramid", nodes=[
        {"id": k, "title": t, "body": "分层说明", "badge": f"0{i}"}
        for i, (k, t) in enumerate(zip("abcd", ("目标", "策略", "执行", "基础")), 1)
    ])
    return {**spec, **changes}


def _compare(**changes) -> dict:
    spec = _spec(kind="compare", item_style="badge-card", sides=[
        dict(id="left", title="传统", subtitle="逐项执行",
             items=[dict(id="a", title="汇总", body="整理来源", badge="A", alt="手工汇总"),
                    dict(id="b", title="复核")]),
        dict(id="right", title="协作", items=[dict(id="c", title="同步", body="共用数据")]),
    ])
    del spec["nodes"]
    return {**spec, **changes}


def _wave_three() -> dict[str, dict]:
    """Build independent fixtures covering every specialized diagram."""
    branches = [
        dict(id=f"b{i}", title=f"分支 {i}", children=[
            dict(id=f"l{i}{j}", title=f"叶片 {i}.{j}") for j in range(2)
        ]) for i in range(4)
    ]
    hierarchy = _spec(kind="hierarchy")
    del hierarchy["nodes"]
    stack = [dict(id="top", title="入口", children=[dict(id="web", title="网站"), dict(id="app", title="应用")]),
             dict(id="core", title="平台", children=branches[:2])]
    specs = {
        "mindmap": dict(hierarchy, tree=dict(id="root", title="项目", children=branches)),
        "architecture": dict(hierarchy, layers=stack),
        "hierarchy-left-right": _compare(),
        "circle-arrows": _cycle(4, item_style="indexed-card"),
    }
    for variant, count, style in (("funnel", 5, "card"), ("color-snake", 6, "card"),
                                  ("stairs-front", 5, "card"), ("waterfall", 4, "indexed-card"),
                                  ("zigzag-vertical", 6, "candy-card")):
        nodes = _cycle(count)["nodes"]
        for i, node in enumerate(nodes):
            node["body"] = "说明文字"
            if variant == "funnel":
                node["value_label"] = f"{100 - i * 19}%"
        specs[variant] = _spec(nodes=nodes, item_style=style)
    for variant, spec in specs.items():
        spec["variant"] = variant
        spec["theme"].update(palette=PALETTE, shadow=True)
    return specs


def _wave_four() -> dict[str, dict]:
    nodes = [dict(id=k, title=t) for k, t in zip("abcdefgh", ("选题", "通过", "初审", "面谈", "修订", "核实", "汇总", "发布"))]
    network = _spec(kind="relation", variant="network", nodes=[dict(nodes[0], hub=True), *nodes[1:6]],
                    edges=[{"from": "a", "to": "b", "label": "约稿", "bidirectional": True,
                            "dashed": True, "accent": "#ad4321"}, ["b", "c"], ["a", "c"],
                           ["a", "d"], ["e", "a"], ["a", "f"], ["f", "b"]])
    dag = _spec(kind="relation", variant="dagre-flow", nodes=[nodes[0], dict(nodes[1], shape="diamond"), *nodes[2:]],
                edges=[["a", "b"], {"from": "b", "to": "c", "label": "Pass"},
                       {"from": "b", "to": "d", "label": "Retry"}, ["c", "e"],
                       ["d", "f"], ["e", "g"], ["f", "g"], ["g", "h"]])
    base = _spec()
    del base["nodes"]
    cloud = dict(base, kind="wordcloud", words=[
        dict(text=("话题" if i % 2 else "Word") + str(i), weight=i + 1) for i in range(24)
    ])
    actors = [dict(n, subtitle="参与人") for n in nodes[:3]]
    messages = [{"id": f"step{i}", "from": a, "to": b, "title": "确认", "body": "回复日期",
                 "bidirectional": i == 1} for i, (a, b) in enumerate(("ab", "bc", "ca", "ab"))]
    specs = {
        "network": network, "dagre-flow": dag, "wordcloud": cloud,
        "interaction": dict(base, variant="interaction", actors=actors, steps=messages),
        "filter-mesh": dict(base, variant="filter-mesh", inputs=nodes[:4], filters=nodes[4:6], outputs=nodes[6:]),
    }
    for variant, count in (("ribbon-overlap", 4), ("cylinders-3d", 5), ("ascending-stairs-3d", 5),
                           ("zigzag-pucks-3d", 5), ("mountain", 4)):
        rows = [dict(n, body="整理资料\n核对原文") for n in nodes[:count]]
        if variant == "ribbon-overlap":
            rows[0]["icon"] = ICON
        specs[variant] = _spec(variant=variant, nodes=rows)
    for spec in specs.values():
        spec["theme"].update(palette=PALETTE, shadow=True)
    return specs


def _card_grid() -> dict:
    nodes = [
        dict(id="ring", title="完成率", value=63.5, item_style="circular-progress"),
        dict(id="bar", title="覆盖面", value=42, value_label="21/50", item_style="progress-card"),
        dict(id="index", title="排期", item_style="indexed-card"),
        dict(id="yes", title="已完成", item_style="done-list"),
        dict(id="no", title="待办", item_style="done-list", done=False),
        dict(id="cap", title="发布", badge="A", item_style="candy-card"),
    ]
    for node in nodes:
        node["body"] = "第一行\n第二行"
    spec = _spec(kind="grid", nodes=nodes)
    spec["theme"].update(palette=PALETTE, shadow=True)
    return spec


def _native_shapes(xml: ET.Element, preset: str) -> list[ET.Element]:
    return [props for props in xml.findall(".//p:spPr", NS)
            if props.find(f"a:prstGeom[@prst='{preset}']", NS) is not None]


def _native_box(props: ET.Element) -> tuple[float, float, float, float]:
    """Read the page bounds of a native shape or a quarter-turned textbox."""
    transform = props.find("a:xfrm", NS)
    offset, extent = transform.find("a:off", NS), transform.find("a:ext", NS)
    x, y = (int(offset.get(k)) / EMU_PER_PX for k in ("x", "y"))
    w, h = (int(extent.get(k)) / EMU_PER_PX for k in ("cx", "cy"))
    if int(transform.get("rot", "0")) % (180 * ANGLE_UNIT):
        return x + (w - h) / 2, y + (h - w) / 2, h, w
    return x, y, w, h


def _columns(**changes) -> dict:
    spec = _compare()
    groups = spec.pop("sides")
    groups[0].update(emblem="S", fill="#E9F2FC")
    groups[1].update(badge="W", accent="#2B6D8D")
    return dict(spec, kind="columns", columns=groups, **changes)


def _circle(props: ET.Element) -> tuple[float, float, float]:
    """Recover center and outer radius in page units for a circular preset."""
    off, ext = props.find("a:xfrm/a:off", NS), props.find("a:xfrm/a:ext", NS)
    diameter = int(ext.get("cx"))
    if diameter != int(ext.get("cy")):
        raise AssertionError("Expected a square preset frame")
    r = diameter / EMU_PER_PX / 2
    return int(off.get("x")) / EMU_PER_PX + r, int(off.get("y")) / EMU_PER_PX + r, r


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

    def test_expand_scopes_definitions_keeps_links_and_syncs_hash_once(self) -> None:
        page = self.project / "svg_output/01_flow.svg"
        spec = _spec()
        del spec["frame"], spec["id"]
        spec["theme"]["shadow"] = True
        spec["nodes"][0].update(icon=ICON, title="R&D")
        self._prepare_icon(ICON)
        attrs = 'data-pptx-bounds="60 60 1160 600" href="https://example.org" data-pptx-alt="Process"'
        source = _diagram_page('<defs id="flow--arrow"/>' + _diagram_stub(spec, attrs=attrs))
        page.write_bytes(source)
        manifest = self.project / "validation/svg_slide_hashes.json"
        manifest.parent.mkdir()
        key = "svg_output/01_flow.svg"
        state = {"schema_version": 1, "hashes": {key: hashlib.sha256(source).hexdigest()}}
        manifest.write_text(json.dumps(state), encoding="utf-8")
        code, out, err = _invoke("expand", str(self.project), page.name, "--check", "--json")
        self.assertEqual((code, err, json.loads(out)), (0, "", {"checked": 1, "changed": 0, "expanded": 1}))
        self.assertEqual(page.read_bytes(), source)
        self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), state)
        code, out, err = _invoke("expand", str(page.parent))
        self.assertEqual((code, err, json.loads(out)), (0, "", {"checked": 1, "changed": 1, "expanded": 1}))
        expanded = page.read_bytes()
        self.assertIn("<!-- preserve 中文 -->\r\n".encode(), expanded)
        digest = json.loads(manifest.read_text(encoding="utf-8"))["hashes"][key]
        self.assertEqual(digest, hashlib.sha256(expanded).hexdigest())
        root = ET.fromstring(expanded)
        group = root.find("./{*}a[@href='https://example.org']/{*}g[@id='flow']")
        self.assertEqual(group.get("data-pptx-bounds"), "60 60 1160 600")
        self.assertEqual(group.get("data-pptx-alt"), "Process")
        self.assertEqual(group.get("data-pptx-diagram-expanded"), "sequence")
        self.assertIsNone(group.find(".//{*}defs"))
        marker = root.find("./{*}defs/{*}marker").get("id")
        self.assertNotEqual(marker, "flow--arrow")
        self.assertEqual({e.get("marker-end") for e in group.findall(".//*[@marker-end]")}, {f"url(#{marker})"})
        self.assertIsNotNone(root.find("./{*}defs/{*}filter"))
        self.assertEqual(diagram_fragment_svg.expand(page), {"checked": 1, "changed": 0, "expanded": 0})
        self.assertEqual(page.read_bytes(), expanded)
        slide, _, links, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project)
        xml = ET.fromstring(slide)
        self.assertEqual(links[0]["target"], "https://example.org")
        self.assertIsNotNone(xml.find(".//p:cNvPr[@descr='Process']", NS))
        self.assertIsNotNone(xml.find(".//a:custGeom", NS))
        self.assertIsNotNone(xml.find(".//a:stCxn", NS))
        self.assertIsNotNone(xml.find(".//a:tailEnd", NS))
        self.assertIsNotNone(xml.find(".//a:outerShdw", NS))
        self.assertIn("R&D", "".join(xml.itertext()))

    def test_expand_rejects_native_replacement_ancestors_during_preflight(self) -> None:
        page = self.project / "svg_output/01_flow.svg"
        stub = _diagram_stub(_spec())
        for attr in ("data-pptx-replace-with", "data-pptx-native"):
            with self.subTest(attr=attr):
                original = _diagram_page(f'<g {attr}="formula"><g>{stub}</g></g>')
                page.write_bytes(original)
                code, out, err = _invoke("expand", str(page), "--check")
                self.assertEqual((code, out), (2, ""))
                self.assertIn("native replacement", json.loads(err)["error"])
                self.assertEqual(page.read_bytes(), original)

    def test_expand_preserves_comments_and_link_on_wrapped_diagram(self) -> None:
        page = self.project / "svg_output/01_flow.svg"
        stub = _diagram_stub(_spec())
        page.write_bytes(_diagram_page(f'<a href="https://example.org/"><!-- click -->{stub}</a>'))
        code, out, err = _invoke("expand", str(page))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["expanded"], 1)
        self.assertIn(b'<a href="https://example.org/"><!-- click -->', page.read_bytes())
        slide, _, links, *_ = convert_svg_to_slide_shapes(page, resource_root=self.project)
        self.assertEqual(links[0]["target"], "https://example.org/")
        self.assertIn("Deliver", "".join(ET.fromstring(slide).itertext()))

    def test_expand_lifts_nested_gradients_and_preserves_wordcloud_weights(self) -> None:
        variants = _wave_four()
        cloud = variants["wordcloud"]
        second = dict(variants["cylinders-3d"], id="solid")
        page = self.project / "svg_output/01_cloud.svg"
        other = page.with_name("02_solid.svg")
        page.write_bytes(_diagram_page(_diagram_stub(cloud)))
        other.write_bytes(_diagram_page(f'<a href="#slide-1">{_diagram_stub(second, "solid")}</a>'))
        code, out, err = _invoke("expand", str(page), str(other))
        self.assertEqual((code, err, json.loads(out)), (0, "", {"checked": 2, "changed": 2, "expanded": 2}))
        self.assertIn(b"chart-plot-area: object=flow ", page.read_bytes())
        group = ET.parse(page).find("./{*}g")
        self.assertIsNotNone(group.find("./{*}g[@id='flow-chartArea']"))
        self.assertEqual(json.loads(group.find("./{*}metadata").text), {"words": cloud["words"]})
        result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(page))
        self.assertEqual((result["errors"], result["warnings"]), ([], []))
        host = ET.parse(other)
        self.assertIsNotNone(host.find("./{*}defs/{*}linearGradient"))
        self.assertIsNone(host.find(".//{*}g/{*}defs"))
        self.assertIsNotNone(host.find("./{*}a[@href='#slide-1']/{*}g[@id='solid']"))

    def test_expand_fails_closed_across_pages_and_stubs(self) -> None:
        page = self.project / "svg_output/01_flow.svg"
        valid = _diagram_page(_diagram_stub(_spec()))
        page.write_bytes(valid)
        with self.assertRaisesRegex(RuntimeError, "diagram_fragment_svg.py expand"):
            convert_svg_to_slide_shapes(page, resource_root=self.project)
        other = page.with_name("02_bad.svg")
        for data, message in (
            ("{", "Invalid diagram JSON"),
            ('{"id":"flow","id":"flow"}', "Duplicate JSON field"),
            (_spec(kind="unknown"), "kind"),
            (_spec(id="mismatch"), "group id"),
            (_spec(frame=[0, 0, 20, 10]), "min_required"),
            (_spec(frame=[60, 60, 1280, 600]), "viewBox"),
        ):
            with self.subTest(message=message):
                bad = _diagram_page(_diagram_stub(_spec(id="first"), "first") + _diagram_stub(data))
                other.write_bytes(bad)
                code, out, err = _invoke("expand", str(self.project))
                self.assertEqual((code, out), (2, ""))
                error = json.loads(err)["error"]
                self.assertIn("02_bad.svg: flow:", error)
                self.assertIn(message, error)
                self.assertEqual((page.read_bytes(), other.read_bytes()), (valid, bad))
        self.assertEqual(diagram_fragment_svg.expand(self.project, [page.name])["checked"], 1)
        self.assertEqual(other.read_bytes(), bad)

    def test_expand_rejects_invalid_declarations_without_replacing_them(self) -> None:
        page = self.project / "svg_output/01_flow.svg"
        stub = _diagram_stub(_spec())
        for body, message in (
            ('<g id="broken" data-pptx-diagram="1"/>', "metadata"),
            (_diagram_stub(_spec(), attrs='data-pptx-bounds="0 0 600 480"'), "frame"),
            (_diagram_stub(_spec(), attrs='href="javascript:bad"'), "hyperlink"),
            (f'<g transform="translate(1)">{stub}</g>', "untransformed"),
            (f'<a href="#slide-1"><!-- click -->{stub}<g/></a>', "untransformed"),
            (stub + '<use href="#flow"/>', "<use>"),
            (stub + stub, "Duplicate id"),
        ):
            with self.subTest(message=message):
                original = _diagram_page(body)
                page.write_bytes(original)
                code, out, err = _invoke("expand", str(page))
                self.assertEqual((code, out), (2, ""))
                self.assertIn(message, json.loads(err)["error"])
                self.assertEqual(page.read_bytes(), original)

    def test_batch_writes_sequence_and_cycle_groups(self) -> None:
        source = self.project / "diagrams.json"
        sequence = _spec(key="steps")
        del sequence["id"]
        source.write_text(json.dumps([sequence, _cycle(key="loop", id="review")]), encoding="utf-8")
        folder = self.project / "fragments"
        code, out, err = _invoke("batch", "--input", str(source), "--output-dir", str(folder))
        self.assertEqual((code, err), (0, ""))
        report = json.loads(out)
        self.assertEqual((report["ok"], report["failed"]), (2, 0))
        for result, (key, group_id, kind) in zip(report["results"], (("steps", "steps", "sequence"),
                                                                   ("loop", "review", "cycle"))):
            path = folder / f"{key}.svg"
            self.assertEqual((result["key"], result["status"], result["layout"]), (key, "ok", kind))
            self.assertEqual(result["output_path"], str(path))
            group = ET.parse(path).getroot()
            self.assertEqual((group.tag, group.get("id")), ("g", group_id))
            self.assertEqual(len(result["bounds"]), 4)
            self.assertTrue(all(n > 0 for n in result["bounds"][2:]))

    def test_batch_keeps_retry_and_layout_error_diagnostics(self) -> None:
        tiny = _spec(key="tiny", frame=[0, 0, 20, 10])
        invisible = _spec(key="cloud", kind="wordcloud", words=[{"text": "\u00ad", "weight": 1}] * 6)
        del invisible["nodes"]
        folder = self.project / "fragments"
        code, out, err = _invoke("batch", "--input", "-", "--check-only", "--output-dir", str(folder),
                                 stdin=json.dumps({"objects": [tiny, invisible, _spec(key="valid")]}))
        self.assertEqual((code, err), (1, ""))
        self.assertFalse(folder.exists())
        small, cloud, valid = json.loads(out)["results"]
        self.assertEqual([r["status"] for r in (small, cloud, valid)], ["error", "error", "ok"])
        self.assertTrue(small["fix_hint"] and cloud["fix_hint"])
        self.assertGreater(small["min_required"]["width"], 20)
        self.assertEqual(cloud["nodes"], ["word-1"])
        self.assertIn("width", cloud["error"])
        self.assertIsNone(cloud["min_required"])
        self.assertIsNone(valid["output_path"])

    def test_batch_rejects_paths_and_duplicate_keys_without_losing_other_fragments(self) -> None:
        objects = [_spec(key=k) for k in ("one", "../escape", "one", "two")]
        folder = self.project / "fragments"
        code, out, err = _invoke("batch", "--input", "-", "--output-dir", str(folder),
                                 stdin=json.dumps(objects))
        self.assertEqual((code, err), (1, ""))
        self.assertEqual([r["status"] for r in json.loads(out)["results"]], ["ok", "error", "error", "ok"])
        self.assertFalse((self.project / "escape.svg").exists())
        self.assertEqual({p.name for p in folder.iterdir()}, {"one.svg", "two.svg"})

    def test_batch_uses_safe_ids_only_for_missing_keys(self) -> None:
        objects = [_spec(), _spec(key="FLOW"), _spec(id="bad:name"), _spec(id="../escape"),
                   _spec(key=None), _spec(key=""), _spec(key="valid", id="other:name")]
        folder = self.project / "fragments"
        code, out, err = _invoke("batch", "--input", "-", "--output-dir", str(folder),
                                 stdin=json.dumps(objects))
        self.assertEqual((code, err), (1, ""))
        results = json.loads(out)["results"]
        self.assertEqual((results[0]["key"], results[0]["status"]), ("flow", "ok"))
        self.assertIn("Duplicate key", results[1]["error"])
        for result in results[2:-1]:
            self.assertIn("filename-safe", result["error"])
        self.assertEqual({p.name for p in folder.iterdir()}, {"flow.svg", "valid.svg"})
        self.assertEqual(ET.parse(folder / "flow.svg").getroot().get("id"), "flow")
        self.assertEqual(ET.parse(folder / "valid.svg").getroot().get("id"), "other:name")
        self.assertFalse((self.project / "escape.svg").exists())

    def _render(self, spec: dict) -> tuple[ET.Element, dict]:
        code, svg, stderr = _invoke("render", "--input", "-", "--json-summary", stdin=json.dumps(spec))
        self.assertEqual(code, 0, stderr)
        root, summary = ET.fromstring(svg), json.loads(stderr)
        self.assertEqual((root.tag, root.get("id")), ("g", spec["id"]))
        self.assertEqual([root.get(k) for k in ("text-anchor", "font-weight", "font-style", "letter-spacing")],
                         ["start", "normal", "normal", "0"])
        self.assertEqual(len(root.attrib["data-pptx-bounds"].split()), 4)
        self.assertIsNone(root.find(".//foreignObject"))
        self.assertIsNone(root.find(".//image"))
        self.assertIsNone(root.find(".//polygon"))
        self.assertIsNone(root.find(".//line"))
        edges = root.findall("./g[@data-pptx-object='connector']")
        if spec.get("variant") == "interaction":
            edges = [e for e in edges if "--edge-" in e.get("id")]
        visible = spec.get("connector") not in ("none", "interlock") and spec.get("variant") != "architecture"
        # Milestone stems are decorations, not directed edges between steps.
        variant = spec.get("variant")
        milestones = variant in ("roadmap", "ascending-steps", "winding-road", "color-snake", "stairs-front",
                                 "ribbon-overlap", "cylinders-3d", "ascending-stairs-3d", "mountain")
        zigzag = variant in ("zigzag-diamonds", "zigzag-pucks-3d")
        if not milestones:
            self.assertEqual(len(edges), summary["edge_count"] if visible else 0)
        default = {"sequence": "arrow", "swimlane": "elbow-arrow", "cycle": "arrow",
                   "relation": "arrow"}.get(spec["kind"])
        if milestones:
            default = "none"
        if zigzag or variant in ("funnel", "zigzag-vertical"):
            default = "line"
        arrowed = spec.get("connector", default) in ("arrow", "elbow-arrow", "inward", "bidirectional")
        arrowed = arrowed or spec.get("axes", {}).get("arrows", False)
        markers = root.findall("./defs/marker")
        colors = {e.get("stroke") for e in edges if e.find("path[@marker-end]") is not None}
        self.assertEqual(bool(markers), arrowed and bool(edges))
        self.assertEqual(len(markers), len(colors))
        if markers:
            self.assertEqual(markers[0].get("id"), spec["id"] + "--arrow")
        tips = {f"url(#{m.get('id')})": m.find("path").get("fill") for m in markers}
        self.assertEqual(set(tips.values()), colors)
        ends = root.findall(".//path[@marker-end]")
        if not arrowed or spec["kind"] != "hierarchy":
            self.assertEqual(len(ends), len(edges) if arrowed else 0)
        for edge in edges:
            path = edge.find("path[@marker-end]")
            if path is not None:
                self.assertEqual(tips[path.get("marker-end")], edge.get("stroke"))
        self.assertEqual(summary["status"], "ok")
        self.assertEqual(summary["frame"], spec["frame"])
        boxes = _boxes(summary)
        self.assertEqual(len(boxes), summary["node_count"])
        if "nodes" in spec and spec["kind"] in ("sequence", "hierarchy"):
            self.assertEqual(set(boxes), {n["id"] for n in spec["nodes"]})
            expected = len(spec["edges"]) if "edges" in spec else len(boxes) - 1
            if variant in ("zigzag-vertical", "funnel"):
                expected = len(boxes) if variant == "zigzag-vertical" or any(
                    set(n) & {"body", "value_label", "badge", "icon"} for n in spec["nodes"]
                ) else 0
            self.assertEqual(summary["edge_count"], 0 if milestones else expected)
            labels = [node[k] for node in spec["nodes"] for k in ("title", "body", "badge", "value_label")
                      if k in node]
            if milestones or variant == "zigzag-vertical" or spec["item_style"] == "indexed-card":
                labels.extend(f"{i:02d}" for i, n in enumerate(spec["nodes"], 1)
                              if "badge" not in n and ("icon" not in n or variant == "ribbon-overlap"))
            if zigzag:
                labels.extend(f"{i:02d}" for i, n in enumerate(spec["nodes"], 1)
                              if "badge" not in n and ("icon" not in n or variant == "zigzag-diamonds"))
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

    def _export(self, *fragments: ET.Element, host_attrs: str = "", facets: int = 0,
                view_box: str = "0 0 1280 720", expected_panel_gap: float | None = None,
                expected_readability: str | None = None) -> ET.Element:
        body = "".join(ET.tostring(el, encoding="unicode") for el in fragments)
        slide = self.project / "svg_output/01_flow.svg"
        slide.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view_box}" lang="zh-CN" '
            f'font-family="{FONT_FAMILY}" data-pptx-page-role="content" {host_attrs}>{body}</svg>',
            encoding="utf-8",
        )
        result = SVGQualityChecker(quick_generate=True, canonical_authoring=True).check_file(str(slide))
        self.assertEqual(result["errors"], [])
        # Preserve the measured type sizes of fixtures that exercise tight geometry and wrapping.
        expected_rules = [expected_readability] if expected_readability else []
        if expected_panel_gap is not None:
            # These dense fixtures exercise card borders and native shape recovery.
            finding, = [item for item in result["diagnostics"] if item["rule"] == "crowded_sibling_panels"]
            self.assertEqual(finding["metrics"]["gap_px"], expected_panel_gap)
            expected_rules.append("crowded_sibling_panels")
        self.assertCountEqual([item["rule"] for item in result["diagnostics"]], expected_rules, result["warnings"])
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
        self.assertIsNone(xml.find(".//{*}foreignObject"))
        self.assertIsNotNone(xml.find(".//p:sp", NS))
        # Icons, check strokes, mountain facets and the continuous road may use native freeforms.
        if not any(f.find(".//use") is not None for f in fragments):
            lines = sum(len(f.findall("./path[@stroke-dasharray]")) for f in fragments)
            checks = sum(len(f.findall(".//g/path[@stroke-linejoin='round']")) for f in fragments)
            self.assertEqual(len(xml.findall(".//a:custGeom", NS)), lines + checks + facets)
        starts = sum(edge.find("path[@marker-start]") is not None for edge in expected)
        self.assertEqual(len(xml.findall(".//a:headEnd", NS)), starts)
        self.assertEqual(len(xml.findall(".//a:tailEnd", NS)), arrows)
        actual = [el for group in xml.findall("p:cSld/p:spTree/p:grpSp", NS)
                  for el in group if el.tag in (f"{{{NS['p']}}}sp", f"{{{NS['p']}}}cxnSp")
                  and (el.tag.endswith("cxnSp") or any("Connector" in g.get("prst")
                       for g in el.findall("p:spPr/a:prstGeom", NS)))]
        self.assertEqual(len(actual), len(expected))
        for edge, obj in zip(expected, actual):
            props = obj.find("p:spPr", NS)
            self.assertIsNone(props.find("a:custGeom", NS))
            preset = props.find("a:prstGeom", NS).get("prst")
            self.assertIn(preset, ("straightConnector1", "bentConnector3", "bentConnector5"))
            self.assertEqual(preset, edge.get("data-pptx-prst"))
            self.assertEqual(obj.find(".//p:cNvPr", NS).get("name"), edge.get("data-pptx-shape-name"))
            bound = [end for end in ("start", "end") if edge.get(f"data-pptx-{end}-shape-id")]
            fixed = preset.startswith("bent") and not bound
            self.assertEqual(obj.tag.split("}")[-1], "sp" if fixed else "cxnSp")
            self.assertEqual(edge.get("data-pptx-fixed-route"), "1" if fixed else None)
            for end, tag in (("start", "stCxn"), ("end", "endCxn")):
                endpoint = obj.find(f"p:nvCxnSpPr/p:cNvCxnSpPr/a:{tag}", NS)
                self.assertEqual(endpoint is not None, end in bound)
                if endpoint is not None:
                    self.assertEqual(endpoint.get("idx"), edge.get(f"data-pptx-{end}-site"))
            heads = props.findall("a:ln/a:headEnd", NS)
            self.assertEqual([head.get("type") for head in heads],
                             ["triangle"] if edge.find("path[@marker-start]") is not None else [])
            ends = props.findall("a:ln/a:tailEnd", NS)
            self.assertEqual([end.get("type") for end in ends],
                             ["triangle"] if edge.find("path[@marker-end]") is not None else [])
        original = [_compact("".join(t.itertext())) for f in fragments for t in f.iter("text")]
        native = [_compact("".join(t.get("char", t.text or "") for t in block.iter()
                                   if t.tag in (f"{{{NS['a']}}}buChar", f"{{{NS['a']}}}t")))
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

    def test_partial_theme_defaults_follow_surface_and_reach_svg(self) -> None:
        for custom, surface, text, secondary, border in (
            ({"accent": "#097e74"}, "#FFFFFF", "#103145", "#475568", "#B7C7D2"),
            ({"bg": "#0f172a", "accent": "#38BDF8"}, "#0F172A", "#F8FAFC", "#CBD5E1", "#64748B"),
        ):
            with self.subTest(custom=custom):
                spec = _spec(theme=custom)
                theme = diagram_fragment_svg.parse_spec(spec).theme
                self.assertEqual((theme.surface, theme.accent), (surface, custom["accent"].upper()))
                self.assertEqual((theme.text, theme.secondary_text), (text, secondary))
                self.assertEqual((theme.border, theme.connector), (border, border))
                self.assertEqual((theme.title_size, theme.body_size), (24, 18))
                self.assertTrue(theme.font_family)
                self.assertEqual(theme.title_font_family, theme.font_family)
                root, _ = self._render(spec)
                self.assertEqual(root.find(".//rect").get("fill"), surface)
                self.assertTrue({text, secondary} <= {t.get("fill") for t in root.iter("text")})
        self._render(_spec(theme={}))

    def test_theme_preserves_explicit_overrides_and_validates_before_inheritance(self) -> None:
        custom = dict(surface="#0F172A", font_family="Arial", title_size=26, body_size=17,
                      text="#112233", secondary_text="#123456", connector="#ABCDEF")
        for fields in (custom, _spec()["theme"]):
            theme = diagram_fragment_svg.parse_spec(_spec(theme=fields)).theme
            for key, value in fields.items():
                self.assertEqual(getattr(theme, key), value)
        partial = diagram_fragment_svg.parse_spec(_spec(theme=custom)).theme
        self.assertEqual((partial.title_font_family, partial.border), ("Arial", "#ABCDEF"))
        for field, value in (("bg", "black"), ("surface", None), ("accent", "#abc"), ("text", ""),
                             ("secondary_text", False), ("border", "#12345Z"), ("connector", 0),
                             ("title_size", 0), ("body_size", -2), ("body_size", True), ("font_family", "")):
            with self.subTest(field=field, value=value):
                error = self._error(_spec(theme={**custom, field: value}))
                self.assertIn(f"theme.{field}", error["issues"][0]["message"])

    def test_host_typography_preserves_measured_text_frames(self) -> None:
        card = {"id": "a", "title": "Sample with long title", "body": "Body text for card"}
        root, _ = self._render(_spec(frame=[60, 60, 450, 300], direction="vertical",
                                     nodes=[card, dict(id="b", title="End")]))
        for name, expected in (("text-anchor", "start"), ("font-weight", "normal"),
                               ("font-style", "normal"), ("letter-spacing", "0")):
            self.assertEqual(root.get(name), expected)
        self.assertEqual(root.find(".//text").get("font-weight"), "bold")

        def text_frames(xml):
            return [ET.tostring(shape.find("p:spPr/a:xfrm", NS))
                    for shape in xml.findall(".//p:sp[p:txBody]", NS)]

        reference = text_frames(self._export(root))
        self.assertEqual(len(reference), 3)
        for attrs in ('text-anchor="middle"', 'text-anchor="end"', 'letter-spacing="10"',
                      'font-weight="bold" font-style="italic"'):
            with self.subTest(host=attrs):
                self.assertEqual(text_frames(self._export(root, host_attrs=attrs)), reference)

        peers, _ = self._render(_spec(frame=[60, 60, 730, 300],
                                     nodes=[card, dict(card, id="b", item_style="pill")]))
        self.assertIsNotNone(peers.find(".//text[@text-anchor='middle']"))
        self._export(peers, host_attrs='letter-spacing="10"')

    def test_lowercase_hex_is_canonical_in_markers_nodes_and_lanes(self) -> None:
        for spec in (_spec(), _swimlane()):
            with self.subTest(kind=spec["kind"]):
                spec["theme"]["connector"] = "#1a2b3c"
                if spec["kind"] == "swimlane":
                    spec["theme"].update(surface="#f1f5f8", border="#b7c7d2", text="#103a45")
                    spec["nodes"][0].update(badge="01", accent="#037d5a", fill="#fcffee", text_color="#103a45")
                    spec["lanes"][0].update(accent="#125a67", fill="#eafbff", text_color="#213c4a")
                root, _ = self._render(spec)
                self.assertEqual(root.find("./defs/marker/path").get("fill"), "#1A2B3C")
                for element in root.iter():
                    for paint in (element.get("fill", ""), element.get("stroke", "")):
                        if paint.startswith("#"):
                            self.assertEqual(paint, paint.upper())
                self._export(root)

    def _prepare_icon(self, icon: str) -> None:
        asset = Path("icons") / f"{icon}.svg"
        (self.project / asset).parent.mkdir(parents=True, exist_ok=True)
        (self.project / asset).write_bytes((SCRIPTS_DIR.parent / "templates" / asset).read_bytes())

    def test_one_stylistic_icon_library_allows_brand_marks(self) -> None:
        first, second = "tabler-outline/compass", "tabler-filled/home"
        self._prepare_icon(first)
        self._prepare_icon(second)
        spec = _spec(nodes=[dict(id="a", title="Start", icon=first), dict(id="b", title="End", icon=second)])
        self.assertIn("libraries", self._error(spec)["issues"][0]["message"])
        spec["nodes"][1]["icon"] = "simple-icons/github"
        self._prepare_icon("simple-icons/github")
        root, _ = self._render(spec)
        outline, brand = root.iter("use")
        self.assertEqual(outline.get("stroke-width"), "2")
        self.assertIsNone(brand.get("stroke-width"))
        self._export(root)

    def test_outline_icon_stroke_width_defaults_overrides_and_lock(self) -> None:
        icon = "tabler-outline/compass"
        self._prepare_icon(icon)
        spec = _spec(nodes=[dict(id="a", title="Start", icon=icon), dict(id="b", title="End", icon=icon)])
        (self.project / "spec_lock.md").write_text(
            "# Execution Lock\n\n## icons\n- library: tabler-outline\n- stroke_width: 1.5\n",
            encoding="utf-8",
        )
        slide = self.project / "svg_output/01_flow.svg"
        root, _ = self._render(spec)
        self._export(root)
        # The explicit default still differs from a non-default project lock.
        result = SVGQualityChecker(canonical_authoring=True).check_file(str(slide))
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("stroke-width differs from spec_lock", result["warnings"][0])

        spec["theme"]["icon_stroke_width"] = 4
        self.assertIn("icon_stroke_width", self._error(spec)["issues"][0]["message"])
        spec["theme"]["icon_stroke_width"] = 1.5
        spec["nodes"][0]["stroke_width"] = 3
        root, _ = self._render(spec)
        self.assertEqual([use.get("stroke-width") for use in root.iter("use")], ["3", "1.5"])
        del spec["nodes"][0]["stroke_width"]
        root, _ = self._render(spec)
        self.assertEqual([use.get("stroke-width") for use in root.iter("use")], ["1.5", "1.5"])
        self._export(root)
        result = SVGQualityChecker(canonical_authoring=True).check_file(str(slide))
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])

    def test_extreme_frames_return_one_json_diagnostic(self) -> None:
        for spec in (_spec(direction="switchback", frame=[0, 0, 1e-308, 100]),
                     _spec(frame=[0, 0, 1e10, 300], nodes=[{"id": "a", "title": "A"}]),
                     _spec(frame=[2e9, 0, 2e9, 300])):
            with self.subTest(frame=spec["frame"]):
                diagnostic = self._error(spec)
                self.assertEqual(diagnostic["frame"], spec["frame"])
                self.assertIn("frame", diagnostic["issues"][0]["message"])

    def test_describe_multiple_preserves_single_schemas(self) -> None:
        catalog = json.loads(_invoke("describe")[1])
        expected = {}
        for kind in ("sequence", "hierarchy"):
            schema = {k: v for k, v in catalog.items() if k not in diagram_fragment_svg.INPUTS or k == kind}
            single = json.dumps(schema, ensure_ascii=False, separators=(",", ":")) + "\n"
            self.assertEqual(_invoke("describe", kind), (0, single, ""))
            expected[kind] = schema
        code, out, err = _invoke("describe", *expected)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {"items": expected})

    def test_compact_describe_examples_render_for_every_kind(self) -> None:
        full = json.loads(_invoke("describe")[1])
        catalog = json.loads(_invoke("describe", "--compact")[1])["items"]
        self.assertEqual(set(catalog), set(diagram_fragment_svg.INPUTS))
        for kind, card in catalog.items():
            with self.subTest(kind=kind):
                code, out, err = _invoke("describe", kind, "--compact")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(json.loads(out), card)
                self.assertLess(len(out), len(_invoke("describe", kind)[1]))
                self.assertEqual(card["variants"], full[kind].get("variant", []))
                self.assertEqual(card["example"]["kind"], kind)
                self.assertEqual(set(card["required"]), set(card["example"]))
                self._render(card["example"])
        self.assertIn("item_style", catalog["sequence"]["required"])
        self.assertNotIn("item_style", catalog["relation"]["required"])
        pair = json.loads(_invoke("describe", "sequence", "grid", "--compact")[1])
        self.assertEqual(pair, {"items": {k: catalog[k] for k in ("sequence", "grid")}})

    def test_describe_unknown_kind_never_prints_partial_schemas(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            diagram_fragment_svg.main(["describe", "sequence", "unknown_kind"])
        self.assertEqual((caught.exception.code, out.getvalue()), (2, ""))
        self.assertIn("unknown_kind", err.getvalue())

    def test_object_frame_preserves_geometry_and_retry_size(self) -> None:
        frame = dict(height=477, x=60, width=760, y=157)
        args = ("render", "--input", "-", "--json-summary")
        expected = _invoke(*args, stdin=json.dumps(_spec(frame=[60, 157, 760, 477])))
        self.assertEqual(expected[0], 0, expected[2])
        self.assertEqual(_invoke(*args, stdin=json.dumps(_spec(frame=frame))), expected)

        tiny = dict(frame, width=20, height=10)
        error = self._error(_spec(frame=tiny))
        self.assertEqual(error["frame"], tiny)
        self.assertEqual(error["min_required"], self._error(_spec(frame=[60, 157, 20, 10]))["min_required"])
        tiny.update(error["min_required"])
        code, _, err = _invoke("render", "--input", "-", "--check-only", stdin=json.dumps(_spec(frame=tiny)))
        self.assertEqual((code, err), (0, ""))

    def test_invalid_object_frames_are_rejected(self) -> None:
        valid = dict(x=60, y=157, width=760, height=477)
        for frame in (
            dict(valid, extra=3), dict(x=60, y=157, height=477), dict(valid, width=0),
            dict(valid, height=-1), dict(valid, x=False), dict(valid, y="157"),
            dict(valid, width=True), dict(valid, x=math.nan), dict(valid, y=math.inf),
        ):
            with self.subTest(frame=frame):
                self._error(_spec(frame=frame))

    def test_describe_file_stdin_check_only_and_repeatability(self) -> None:
        all_kinds = ("sequence", "hierarchy", "swimlane", "cycle", "quadrant", "pyramid", "compare",
                     "grid", "columns", "relation", "wordcloud")
        for kinds in ((), *((k,) for k in all_kinds)):
            code, out, err = _invoke("describe", *kinds)
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(set(all_kinds).intersection(json.loads(out)), set(kinds or all_kinds))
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

    def test_render_output_matches_stdout_and_respects_check_only(self) -> None:
        payload = json.dumps(_spec())
        args = ("render", "--input", "-", "--json-summary")
        code, svg, summary = _invoke(*args, stdin=payload)
        self.assertEqual(code, 0, summary)
        for flag in ("-o", "--output"):
            with self.subTest(flag=flag):
                path = self.project / f"流程{flag}.svg"
                write = (*args, flag, str(path))
                self.assertEqual(_invoke(*write, "--check-only", stdin=payload), (0, summary, summary))
                self.assertFalse(path.exists())
                self.assertEqual(_invoke(*write, stdin=payload), (0, "", summary))
                self.assertEqual(path.read_text(encoding="utf-8"), svg)
                self.assertEqual(_invoke(*write, stdin="{}")[:2], (2, ""))
                self.assertEqual(path.read_text(encoding="utf-8"), svg)
        code, out, err = _invoke(*args, "-o", str(self.project), stdin=payload)
        self.assertEqual((code, out, json.loads(err)["status"]), (2, "", "error"))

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

    def test_authored_and_wrapped_lines_only_diverge_on_reflow(self) -> None:
        from diagram_layout.measure import _block

        hard, soft = "第一段\n第二段", "第一段第二段"
        spec = _spec(sizing="equal", direction="vertical", frame=[0, 0, 108, 450],
                     nodes=[dict(id="a", body=hard), dict(id="b", body=soft)])
        spec["theme"]["body_size"] = 20
        theme = diagram_fragment_svg.parse_spec(spec).theme
        authored, wrapped = _block("body", hard, theme, 500), _block("body", soft, theme, 68)
        self.assertEqual(authored.lines, wrapped.lines)
        self.assertEqual(authored.envelope(), wrapped.envelope())
        self.assertEqual(authored.paragraph_starts, {1})
        self.assertFalse(wrapped.paragraph_starts)

        root, _ = self._render(spec)
        spans = root.findall(".//text/tspan")
        self.assertEqual([t.get("data-paragraph-soft-break") for t in spans], ["0", None])
        bodies = self._export(root).findall(".//p:txBody", NS)
        self.assertEqual(len(bodies), 2)
        for body in bodies:
            self.assertEqual(body.find("a:bodyPr", NS).get("wrap"), "none")
            self.assertEqual(len(body.findall("a:p/a:br", NS)), 1)
            self.assertEqual([t.text for t in body.findall(".//a:t", NS)], hard.splitlines())
        slide = self.project / "svg_output/01_flow.svg"
        xml, *_ = convert_svg_to_slide_shapes(slide, resource_root=self.project, text_flow="reflow")
        bodies = ET.fromstring(xml).findall(".//p:txBody", NS)
        self.assertEqual([[p.findtext("a:r/a:t", namespaces=NS) for p in body.findall("a:p", NS)]
                          for body in bodies], [hard.splitlines(), [soft]])
        self.assertFalse(any(body.findall(".//a:br", NS) for body in bodies))

    def test_reflow_restores_only_consumed_label_spaces(self) -> None:
        labels = ["系统集成方案页面主标题 Wi-Fi", "系统集成方案页面主标题Wi-Fi"]
        spec = _spec(sizing="equal", direction="vertical", frame=[40, 40, 270, 450],
                     nodes=[dict(id=key, body=value) for key, value in zip("ab", labels)])
        root, _ = self._render(spec)
        spans = root.findall(".//text/tspan")
        self.assertEqual([s.get("data-paragraph-join-space") for s in spans], ["1", "0"])
        self._export(root)
        slide = self.project / "svg_output/01_flow.svg"
        xml, *_ = convert_svg_to_slide_shapes(slide, resource_root=self.project, text_flow="reflow")
        bodies = ET.fromstring(xml).findall(".//p:txBody", NS)
        self.assertEqual(["".join(t.text for t in b.findall(".//a:t", NS)) for b in bodies], labels)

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
        spec = _spec(frame=[110, 110, 264, 480], direction="vertical",
                     nodes=[dict(id="a", body=body), dict(id="b", title="B")])
        root, _ = self._render(spec)
        lines = list(root.find(".//text").itertext())
        self.assertGreater(len(lines), 1)
        for word in ("Validate", "evidence", "closing"):
            self.assertTrue(any(word in line for line in lines), lines)
        xml = self._export(root)
        self.assertGreater(len(xml.findall(".//a:br", NS)), 0)

    def test_switchback_icons_turns_and_auto_split(self) -> None:
        icon = "tabler-outline/compass"
        self._prepare_icon(icon)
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
        group.set("data-pptx-fixed-route", "1")
        self.assertEqual(validate_authored_preset_group(group), [])
        xml = self._export(group)
        self.assertIsNotNone(xml.find(".//p:sp/p:spPr/a:prstGeom[@prst='bentConnector3']", NS))
        self.assertIsNone(xml.find(".//p:cxnSp", NS))

    def test_diagram_emits_canonical_presets_and_keeps_bound_elbows_live(self) -> None:
        root, _ = self._render(_swimlane(item_style="homePlate"))
        presets = root.findall(".//g[@data-pptx-authoring='preset']")
        self.assertEqual(len(presets), 7)
        for group in presets:
            self.assertEqual(validate_authored_preset_group(group), [])
            self.assertNotIn("data-pptx-fixed-route", group.attrib)
        xml = self._export(root)
        self.assertEqual(len(xml.findall(".//p:cxnSp/p:spPr/a:prstGeom[@prst='bentConnector3']", NS)), 2)
        self.assertEqual(len(xml.findall(".//a:stCxn[@idx='3']", NS)), 3)
        self.assertEqual(len(xml.findall(".//a:endCxn[@idx='1']", NS)), 3)
        self.assertEqual(len(xml.findall(".//p:cxnSp/p:spPr/a:prstGeom[@prst='straightConnector1']", NS)), 1)

    def test_preset_layout_options_preflight_and_render_the_same_nodes(self) -> None:
        nodes = [{"id": name, "title": name.title()} for name in ("plan", "build", "review")]
        for options, preset in (
            ({"kind": "pyramid"}, "trapezoid"),
            ({"kind": "sequence", "variant": "funnel"}, "trapezoid"),
            ({"kind": "sequence", "variant": "ribbon-overlap"}, "parallelogram"),
            ({"kind": "cycle", "variant": "segmented-ring"}, "blockArc"),
            ({"kind": "cycle", "variant": "circle-arrows"}, "blockArc"),
            ({"kind": "sequence", "direction": "horizontal", "item_style": "chevron", "connector": "interlock"},
             "chevron"),
            ({"kind": "sequence", "direction": "horizontal", "item_style": "homePlate", "connector": "interlock"},
             "homePlate"),
        ):
            with self.subTest(options=options):
                spec = _spec(nodes=nodes, **options)
                code, out, err = _invoke("render", "--input", "-", "--check-only", stdin=json.dumps(spec))
                self.assertEqual(code, 0, err)
                root, summary = self._render(spec)
                self.assertEqual(summary, json.loads(out))
                self.assertEqual(len(root.findall(f".//g[@data-pptx-prst='{preset}']")), len(nodes))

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

    def test_rich_styles_preserve_icons_badges_and_one_native_shadow_per_container(self) -> None:
        self._prepare_icon(ICON)
        for style in ("card", "badge-card", "ribbon-step", "capsule", "icon-medallion", "underline"):
            with self.subTest(style=style):
                shadow = style in ("card", "badge-card", "ribbon-step", "capsule")
                spec = _spec(variant="standard", item_style=style, nodes=[
                    dict(id="a", title="选择目标", icon=ICON, stroke_width=1.5, alt="方向", badge="A1"),
                    dict(id="b", title="确定计划", body="明确范围\n约定交付日", badge="B2"),
                ])
                spec["theme"].update(palette=PALETTE, shadow=shadow)
                root, _ = self._render(spec)
                icon, = root.iter("use")
                self.assertEqual((icon.get("data-icon"), icon.get("stroke-width")), (ICON, "1.5"))
                self.assertIsNotNone(root.find(".//g[@data-pptx-alt='方向']"))
                self.assertEqual(len(root.findall("./defs/filter")), int(shadow))
                if shadow:
                    self.assertIsNotNone(root.find("./defs/filter[@id='flow--shadow']/feDropShadow"))
                    self.assertEqual(len(root.findall(".//*[@filter='url(#flow--shadow)']")), 2)
                xml = self._export(root)
                self.assertEqual(len(xml.findall(".//a:outerShdw", NS)), 2 if shadow else 0)
                self.assertIsNotNone(xml.find(".//a:custGeom", NS))
                if style == "icon-medallion":
                    self.assertGreaterEqual(len(_native_shapes(xml, "ellipse")), 4)
                if shadow:
                    self.assertGreaterEqual(len(_native_shapes(xml, "roundRect")), 2)

    def test_long_medallion_reserves_its_whole_halo(self) -> None:
        spec = _spec(item_style="icon-medallion", frame=[0, 0, 342, 375],
                     direction="vertical", nodes=[dict(id="a", title="A", badge="CUSTOMER EXPERIENCE"),
                                                  dict(id="b", title="B", item_style="card")])
        needed = self._error(spec)["min_required"]
        spec["frame"][2:] = [needed["width"], needed["height"]]
        root, _ = self._render(spec)
        halo = next(root.iter("circle"))
        cx, cy, r = (float(halo.get(k)) for k in ("cx", "cy", "r"))
        self.assertGreaterEqual(cx - r, 0)
        self.assertLessEqual(cx + r, needed["width"])
        title = root.find(".//text[.='A']")
        self.assertLess(cy + r, float(title.get("y")) - 0.85 * spec["theme"]["title_size"])

    def test_reverse_rows_keep_discs_inside_non_directional_nodes(self) -> None:
        for style in ("badge-card", "ribbon-step", "underline"):
            with self.subTest(style=style):
                spec = _spec(item_style=style, direction="switchback", per_row=2,
                             nodes=[dict(id=str(i), title="尝试", badge="T") for i in range(4)])
                root, summary = self._render(spec)
                for i, box in enumerate(_boxes(summary).values(), 1):
                    for disc in root.findall(f"./g[@id='flow--node-{i}']/circle"):
                        self.assertGreaterEqual(float(disc.get("cx")) - float(disc.get("r")), box[0])

    def test_palette_derives_tints_and_preserves_explicit_node_paints(self) -> None:
        for bg, accent, low, high in (("#FFFFFF", "#000000", 0.10, 0.14), ("#000000", "#FFFFFF", 0.18, 0.24)):
            with self.subTest(bg=bg):
                spec = _spec(nodes=[dict(id=k, title=k) for k in "abc"])
                spec["theme"].update(surface=bg, palette=[accent, "#307ec2"], text=accent)
                spec["nodes"][1].update(fill="#F7F7F7", accent="#654321", badge="X", text_color="#222222")
                root, _ = self._render(spec)
                cards = root.findall("./g/rect")
                self.assertEqual(cards[0].get("fill"), cards[2].get("fill"))
                self.assertEqual(cards[1].get("fill"), "#F7F7F7")
                self.assertIsNotNone(root.find(".//text[@fill='#654321']"))
                for paint, lo, hi in (("fill", low, high), ("stroke", 0.25, 0.35)):
                    channel = int(cards[0].get(paint)[1:3], 16)
                    ratio = abs(channel - int(bg[1:3], 16)) / 255
                    self.assertTrue(lo <= ratio <= hi, (paint, ratio))
                self.assertIsNone(root.find(".//filter"))
                self._export(root)

        spec = _spec(item_style="capsule", nodes=[dict(id=k, title=k, badge=k.lower()) for k in "ABC"])
        spec["theme"]["palette"] = ["#0E2829", "#FFE999", "#777777"]
        root, _ = self._render(spec)
        titles = {t.text: t.get("fill") for t in root.iter("text")}
        self.assertEqual(titles["A"], "#FFFFFF")
        self.assertLess(int(titles["B"][1:3], 16), 64)
        self.assertEqual(titles["C"], "#000000")
        self._export(root)

    def test_hierarchy_clamps_level_styles_and_colors_subtree_connectors(self) -> None:
        tree = dict(id="r", title="计划", children=[
            dict(id="a", title="设计", children=[dict(id="x", title="原型", children=[dict(id="z", title="测试")])]),
            dict(id="b", title="发布", children=[dict(id="y", title="排期"),
                                               dict(id="w", title="完成", item_style="homePlate")]),
        ])
        spec = _spec(kind="hierarchy", direction="left-right", connector="elbow-arrow", tree=tree,
                     level_styles=["capsule", "badge-card", "underline"])
        del spec["nodes"]
        spec["theme"].update(palette=PALETTE, shadow=True)
        root, summary = self._render(spec)
        self.assertEqual(summary["edge_count"], 6)
        xml = self._export(root)
        self.assertEqual(len(_native_shapes(xml, "homePlate")), 1)
        self.assertEqual(len(xml.findall(".//a:outerShdw", NS)), 3)
        self.assertGreaterEqual(len(_native_shapes(xml, "bentConnector3")), 2)
        self.assertEqual(len(xml.findall(".//a:tailEnd", NS)), 6)
        for index, color in ((3, PALETTE[0]), (4, PALETTE[0]), (6, PALETTE[1])):
            node = root.find(f"./g[@id='flow--node-{index}']")
            self.assertIsNotNone(node.find(f".//*[@fill='{color}']"))
            self.assertIsNone(node.find(".//rect[@filter]"))
        strokes = [ln.find("a:solidFill/a:srgbClr", NS).get("val") for ln in xml.findall(".//a:ln[a:tailEnd]", NS)]
        self.assertEqual(strokes, [PALETTE[0][1:]] * 3 + [PALETTE[1][1:]] * 3)

    def test_two_fragments_namespace_all_ids_including_presets(self) -> None:
        first, _ = self._render(_spec(item_style="chevron", frame=[50, 30, 1180, 310]))
        second, _ = self._render(_spec(item_style="chevron", frame=[50, 370, 1180, 310], id="again"))
        ids = [el.get("id") for part in (first, second) for el in part.iter() if el.get("id")]
        self.assertEqual(len(set(ids)), len(ids))
        self._export(first, second)

    def test_bound_diagrams_resolve_to_their_own_cards_and_projected_sites(self) -> None:
        chain = [["start", "review"], ["review", "end"]]
        cases = [
            (_spec(), chain),
            (_spec(kind="hierarchy", edges=[["start", "review"], ["start", "end"]]),
             [["start", "review"], ["start", "end"]]),
            (_spec(kind="relation", variant="dagre-flow", edges=chain), chain),
            (_swimlane(), [["w", "x"], ["x", "y"], ["y", "z"]]),
        ]
        for spec, edges in cases:
            with self.subTest(kind=spec["kind"]):
                group, _ = self._render(spec)
                root = self._export(group)
                out = io.StringIO()
                with redirect_stdout(out):
                    status = pptx_delivery_check.main([str(self.project / "flow.pptx"), "--json"])
                report = json.loads(out.getvalue())
                self.assertEqual((status, report["blocking_count"], report["warning_count"]), (0, 0, 0), report)
                cards = {}
                for shape in root.findall(".//p:sp", NS):
                    nv = shape.find("p:nvSpPr/p:cNvPr", NS)
                    cards[nv.get("name")] = (nv.get("id"), shape.find("p:spPr", NS))
                nodes = {node["id"]: cards[f"flow--shape-{i}"] for i, node in enumerate(spec["nodes"], 1)}
                connectors = root.findall(".//p:cxnSp", NS)
                self.assertEqual(len(connectors), len(edges))
                for obj, route, edge in zip(connectors, _native_routes(root), edges):
                    nv = obj.find("p:nvCxnSpPr", NS)
                    self.assertEqual(nv.find("p:cNvPr", NS).get("name"), " → ".join(edge))
                    ends = nv.find("p:cNvCxnSpPr", NS)
                    self.assertEqual([n.tag for n in ends], [f"{{{NS['a']}}}stCxn", f"{{{NS['a']}}}endCxn"])
                    for connection, key, point in zip(ends, edge, (route[0], route[-1])):
                        target_id, props = nodes[key]
                        self.assertEqual(connection.get("id"), target_id)
                        x, y, w, h = _native_box(props)
                        sites = [(x + w / 2, y), (x, y + h / 2), (x + w / 2, y + h), (x + w, y + h / 2)]
                        self.assertLessEqual(math.dist(sites[int(connection.get("idx"))], point), 0.52)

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

    def test_crossing_bus_failure_identifies_the_conflicting_nodes(self) -> None:
        spec = _spec(kind="hierarchy", nodes=[{"id": k, "title": k.upper()} for k in "abxy"],
                     edges=[["a", "x"], ["b", "x"], ["a", "y"]])
        issue, = self._error(spec)["issues"]
        self.assertIn("crossing buses", issue["message"])
        self.assertEqual(issue["nodes"], ["x", "y"])

    def test_native_rounding_at_a_shared_bus_junction_is_not_an_overlap(self) -> None:
        spec = _spec(kind="hierarchy", direction="left-right",
                     nodes=[dict(id=k, title=k.upper()) for k in "abcdfh"],
                     edges=[["a", k] for k in "bcdfh"] + [["b", "d"], ["c", "d"], ["c", "h"]])
        root, _ = self._render(spec)
        routes = _native_routes(self._export(root))
        self.assertEqual(routes[5][1], routes[6][-2])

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

    def test_near_coaxial_detour_keeps_its_native_rail_clear_of_the_middle_node(self) -> None:
        spec = _spec(kind="hierarchy", frame=[60, 60, 1800, 960], gap=1.18, connector="elbow-arrow",
                     nodes=[{"id": k, "title": v} for k, v in zip("ADBEC", ("A", "D", "W" * 64, "A", "W" * 10))],
                     edges=[["A", "B"], ["D", "E"], ["A", "C"], ["B", "C"], ["D", "C"], ["E", "C"]])
        root, summary = self._render(spec)
        xml = self._export(root, view_box="0 0 1920 1080")
        for guide in xml.findall(".//a:prstGeom[@prst='bentConnector5']/a:avLst/a:gd", NS):
            self.assertLessEqual(abs(int(guide.get("fmla").split()[1])), 2147483647)
        route = _native_routes(xml)[2]
        self.assertEqual(len(route), 6)
        x, y, w, h = _boxes(summary)["B"]
        self.assertLess(route[2][1], y)
        self.assertGreater(route[3][1], y + h)
        self.assertEqual(route[2][0], route[3][0])
        self.assertGreater(route[2][0] - 1, x + w)
        self.assertAlmostEqual(route[2][0], x + w + spec["gap"] + 1, delta=0.01)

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

    def test_swimlane_reflow_uses_inner_width_and_reserves_pill_caps(self) -> None:
        spec = _swimlane(item_style="left-accent", edges=[["w", "x"], ["y", "z"]])
        spec["nodes"][-1]["lane"] = "b"
        spec["nodes"][0]["body"] = "中微：射频/匹配器/RPS/高压\n拓荆：RPS · 华创：CVD/PVD"
        spec["nodes"][2].update(item_style="pill", body="2025-09 大连厂切换后继续服务\nSK 海力士大连厂，沉淀工况")
        root, summary = self._render(spec)
        preserve = self._export(root)
        slide = self.project / "svg_output/01_flow.svg"
        xml, *_ = convert_svg_to_slide_shapes(slide, resource_root=self.project, text_flow="reflow")
        reflow = ET.fromstring(xml)
        for index in (0, 2):
            node = spec["nodes"][index]
            x, _, w, h = _boxes(summary)[node["id"]]
            title, body = root.findall(f".//g[@id='flow--node-{index + 1}']/text")
            self.assertIsNone(title.get("data-pptx-reflow-width"))
            width = float(body.attrib["data-pptx-reflow-width"])
            if index == 0:
                self.assertAlmostEqual(width, w - 2 * spec["theme"]["body_size"], delta=0.01)
            else:
                self.assertLessEqual(width, w - h)
            for page in (preserve, reflow):
                shape, = [sp for sp in page.findall(".//p:sp", NS) if sp.findtext(".//a:t", namespaces=NS) == body.text]
                self.assertEqual([t.text for t in shape.findall(".//a:t", NS)], node["body"].splitlines())
                frame = shape.find("p:spPr/a:xfrm", NS)
                cx = int(frame.find("a:ext", NS).get("cx")) / EMU_PER_PX
                if page is preserve:
                    self.assertLess(cx, width)
                    self.assertIsNotNone(shape.find(".//a:bodyPr[@wrap='none']/a:spAutoFit", NS))
                    self.assertIsNotNone(shape.find(".//a:br", NS))
                else:
                    self.assertAlmostEqual(cx, width, delta=0.001)
                    left = int(frame.find("a:off", NS).get("x")) / EMU_PER_PX
                    self.assertAlmostEqual(left, x + (w - width) / 2, delta=0.01)
                    self.assertIsNotNone(shape.find(".//a:bodyPr[@wrap='square']/a:noAutofit", NS))
                    self.assertEqual(len(shape.findall(".//a:p", NS)), 2)

    def test_swimlane_native_handoffs_follow_longest_path_in_both_directions(self) -> None:
        for direction in ("horizontal", "vertical"):
            with self.subTest(direction=direction):
                spec = _swimlane(direction=direction)
                spec["nodes"].reverse()
                root, summary = self._render(spec)
                self.assertEqual((summary["node_count"], summary["edge_count"]), (4, 3))
                boxes = _boxes(summary)
                axis = int(direction == "vertical")
                for a, b in zip("wxy", "xyz"):
                    self.assertLess(boxes[a][axis] + boxes[a][axis + 2], boxes[b][axis])
                xml = self._export(root)
                routes = _native_routes(xml)
                self.assertEqual([len(r) for r in routes], [2, 4, 4])
                self.assertEqual(len(xml.findall(".//a:ln/a:tailEnd", NS)), 3)
                for route, a, b in zip(routes[1:], "xy", "yz"):
                    self.assertEqual(route[1][axis], route[2][axis])
                    self.assertGreater(route[1][axis], boxes[a][axis] + boxes[a][axis + 2])
                    self.assertLess(route[1][axis], boxes[b][axis])

    def test_swimlane_parallel_merge_keeps_the_direct_edge_and_each_arrow(self) -> None:
        spec = _swimlane(edges=[["w", "z"], ["x", "z"], ["y", "z"]])
        spec["nodes"][-1].update(item_style="pill", badge="3", body="验收", alt="三方会签")
        root, summary = self._render(spec)
        self.assertEqual(_boxes(summary)["w"][0], _boxes(summary)["x"][0])
        self.assertIn("三方会签", [el.get("data-pptx-alt") for el in root])
        xml = self._export(root)
        routes = _native_routes(xml)
        self.assertEqual(len(xml.findall(".//a:stCxn[@idx='3']", NS)), 3)
        self.assertEqual(len(xml.findall(".//a:endCxn[@idx='1']", NS)), 1)
        self.assertEqual([len(r) for r in routes], [2, 4, 4])
        self.assertEqual(len({r[-1] for r in routes}), 3)

    def test_swimlane_swap_separates_opposing_stubs(self) -> None:
        for direction in ("horizontal", "vertical"):
            with self.subTest(direction=direction):
                spec = _swimlane(direction=direction, edges=[["A", "D"], ["B", "C"]],
                                 nodes=[dict(id=k, title=k, lane=lane) for k, lane in zip("ABCD", "abab")])
                root, _ = self._render(spec)
                first, second = _native_routes(self._export(root))
                axis = int(direction == "horizontal")
                self.assertNotEqual(first[0][axis], second[-1][axis])
                self.assertNotEqual(second[0][axis], first[-1][axis])

    def test_swimlane_cross_stage_stubs_do_not_invent_a_handoff(self) -> None:
        for direction in ("vertical", "horizontal"):
            with self.subTest(direction=direction):
                spec = _swimlane(
                    direction=direction, lanes=[dict(id=k, label=k.upper()) for k in "abc"],
                    nodes=[dict(id=k, title=k.upper(), lane=k[0], stage=int(k[1]))
                           for k in ("a0", "b0", "a1", "b2", "c2")],
                    edges=[["a0", "b2"], ["b0", "c2"]],
                )
                root, _ = self._render(spec)
                first, second = _native_routes(self._export(root))
                axis = int(direction == "horizontal")
                self.assertEqual([len(first), len(second)], [4, 4])
                self.assertLess(first[-2][1 - axis], second[1][1 - axis])
                self.assertGreater(abs(first[-1][axis] - second[0][axis]), 2)

                # Reintroduce the original center port after solving. The independent
                # verifier must still reject the layout and identify both routes.
                solve = diagram_fragment_svg.swimlane.solve

                def overlapping(spec, metrics):
                    layout = solve(spec, metrics)
                    route = layout.routes["a0", "b2"]
                    x, y = layout.nodes["b2"].port("top" if direction == "vertical" else "left")
                    route[-2] = (x, route[-2][1]) if direction == "vertical" else (route[-2][0], y)
                    route[-1] = (x, y)
                    return layout

                with patch.object(diagram_fragment_svg.swimlane, "solve", overlapping):
                    issue, = self._error(spec)["issues"]
                    self.assertEqual(issue["edges"], spec["edges"])

    def test_swimlane_single_native_detour_clears_occupied_stage(self) -> None:
        for direction in ("horizontal", "vertical"):
            with self.subTest(direction=direction):
                spec = _swimlane(direction=direction, connector="elbow", edges=[["w", "y"]])
                for i, node in enumerate(spec["nodes"]):
                    node.update(stage=10 * i, lane="a")
                root, summary = self._render(spec)
                route, = _native_routes(self._export(root))
                self.assertEqual(len(route), 6)
                middle = _boxes(summary)["x"]
                axis = int(direction == "horizontal")
                self.assertGreater(route[2][axis], middle[axis] + middle[axis + 2])
                self.assertEqual(route[2][axis], route[3][axis])

    def test_ring_without_hub_supports_three_through_eight_peers(self) -> None:
        for count in range(3, 9):
            with self.subTest(count=count):
                spec = _cycle(count)
                del spec["center"]
                spec["nodes"][0].update(item_style="pill", title="访谈 Interview")
                root, summary = self._render(spec)
                self.assertEqual((summary["node_count"], summary["edge_count"]), (count, count))
                self.assertEqual(len(_native_routes(self._export(root))), count)

    def test_ring_clockwise_chords_and_radial_native_line_ends(self) -> None:
        for variant, count, connectors in (("ring", 5, ("arrow", "line", "none")),
                                           ("radial", 6, ("arrow", "inward", "bidirectional", "line"))):
            for connector in connectors:
                with self.subTest(variant=variant, connector=connector):
                    spec = _cycle(count, variant=variant)
                    if connector != "arrow":
                        spec["connector"] = connector
                    root, summary = self._render(spec)
                    self.assertEqual((summary["node_count"], summary["edge_count"]), (count + 1, count))
                    boxes = _boxes(summary)
                    centers = {k: (x + w / 2, y + h / 2) for k, (x, y, w, h) in boxes.items()}
                    self.assertEqual(centers["hub"], (640, 360))
                    peers = [n["id"] for n in spec["nodes"]]
                    radii = [math.dist(centers[k], centers["hub"]) for k in peers]
                    self.assertLess(max(radii) - min(radii), 0.001)
                    xml = self._export(root)
                    routes = _native_routes(xml)
                    self.assertEqual([len(r) for r in routes], [2] * (0 if connector == "none" else count))
                    self.assertEqual(len(xml.findall(".//a:headEnd", NS)), count if connector == "bidirectional" else 0)
                    for i, (start, end) in enumerate(routes):
                        if variant == "ring":
                            a, b = peers[i], peers[(i + 1) % count]
                            (x, y), (u, v) = centers[a], centers[b]
                            self.assertGreater((x - 640) * (v - 360) - (y - 360) * (u - 640), 0)
                        else:
                            a, b = ("hub", peers[i]) if connector != "inward" else (peers[i], "hub")
                        length = math.dist(centers[a], centers[b])
                        self.assertAlmostEqual(math.dist(centers[a], start) + math.dist(start, end)
                                               + math.dist(end, centers[b]), length, delta=0.04)
                        for key, (x, y) in ((a, start), (b, end)):
                            cx, cy = centers[key]
                            w, h = boxes[key][2:]
                            r = h / 2 if key == "hub" else 18 * 0.4 + 0.5
                            distance = math.hypot(max(0, abs(x - cx) - w / 2 + r),
                                                  max(0, abs(y - cy) - h / 2 + r))
                            self.assertAlmostEqual(distance, r, delta=0.04)

    def test_radial_capsule_keeps_a_halo_and_native_spokes(self) -> None:
        spec = _cycle(4, variant="radial", item_style="icon-medallion",
                      center=dict(id="hub", title="计划", item_style="capsule"))
        spec["theme"]["palette"] = PALETTE
        root, _ = self._render(spec)
        xml = self._export(root)
        self.assertGreaterEqual(len(_native_shapes(xml, "roundRect")), 3)
        self.assertGreaterEqual(len(_native_shapes(xml, "ellipse")), 8)
        self.assertEqual(len(_native_shapes(xml, "straightConnector1")), 4)
        self.assertEqual(len(xml.findall(".//a:tailEnd", NS)), 4)

    def _assert_arcs(self, xml: ET.Element, count: int, *, quadrant: bool = False) -> None:
        """Check the OOXML angles, seams and medallion centers after quantization."""
        arcs = _native_shapes(xml, "blockArc")
        self.assertEqual(len(arcs), count)
        frame, = {_circle(a) for a in arcs}
        cx, cy, radius = frame
        self.assertAlmostEqual(cx, 640, delta=0.02)
        self.assertAlmostEqual(cy, 360, delta=0.02)
        discs = [_circle(p) for p in _native_shapes(xml, "ellipse")]
        starts, thicknesses = [], set()
        for arc in arcs:
            guides = {g.get("name"): int(g.get("fmla").split()[1])
                      for g in arc.findall("a:prstGeom/a:avLst/a:gd", NS)}
            start, end = (guides[k] / ANGLE_UNIT for k in ("adj1", "adj2"))
            sweep = (end - start) % 360
            self.assertTrue(0 <= start < 360 and 0 <= end < 360)
            self.assertTrue(0 < guides["adj3"] <= 50000)
            starts.append(start)
            thicknesses.add(guides["adj3"])
            angle = math.radians(start + sweep / 2)
            if quadrant:
                # Quarter-disc centroids lie 4R/(3π) from the two axes.
                self.assertEqual(sweep, 90)
                self.assertIsNotNone(arc.find("a:ln/a:solidFill", NS))
                mid = radius * 4 * math.sqrt(2) / (3 * math.pi)
            else:
                # The guide uses the full diameter, not the radius, as its unit.
                self.assertTrue(0 < sweep < 360 / count)
                mid = radius * (1 - guides["adj3"] / 100000)
            seat = cx + mid * math.cos(angle), cy + mid * math.sin(angle)
            self.assertTrue(any(r >= 10 and math.dist((x, y), seat) < 0.05 for x, y, r in discs), seat)
        self.assertEqual(len(thicknesses), 1)
        starts.sort()
        for a, b in zip(starts, starts[1:]):
            self.assertAlmostEqual(b - a, 360 / count, delta=0.001)

    def test_segmented_ring_preserves_callouts_and_native_arc_midpoints(self) -> None:
        for count in range(3, 9):
            with self.subTest(count=count):
                spec = _cycle(count, variant="segmented-ring")
                spec["theme"]["palette"] = PALETTE
                if count == 3:
                    spec["item_style"] = "capsule"
                spec["center"]["subtitle"] = "每周更新"
                spec["nodes"][0].update(badge="A", body="第一轮\n检查结果", alt="访谈记录")
                root, _ = self._render(spec)
                self.assertIsNotNone(root.find(".//g[@data-pptx-alt='访谈记录']"))
                self.assertNotEqual(root.find(".//text[.='发现']").get("fill"), "#FFFFFF")
                xml = self._export(root)
                self._assert_arcs(xml, count)
                text = "".join(t.text or "" for t in xml.findall(".//a:t", NS))
                for label in ("每周更新", "用户需求", "第一轮检查结果", "A", *(n["title"] for n in spec["nodes"])):
                    self.assertIn(label, text)
                colors = [a.find("a:solidFill/a:srgbClr", NS).get("val") for a in _native_shapes(xml, "blockArc")]
                self.assertEqual(colors, [PALETTE[i % len(PALETTE)][1:] for i in range(count)])

    def test_quarter_circular_keeps_icons_bullets_axes_and_grid_alternative(self) -> None:
        self._prepare_icon(ICON)
        for variant in ("quarter-circular", "grid"):
            with self.subTest(variant=variant):
                spec = _quadrant(variant=variant, item_style="badge-card")
                spec["theme"].update(palette=PALETTE, shadow=True)
                for node in spec["quadrants"]:
                    node.update(icon=ICON, stroke_width=3)
                root, _ = self._render(spec)
                self.assertEqual([u.get("stroke-width") for u in root.iter("use")], ["3"] * 4)
                xml = self._export(root)
                self.assertEqual(len(xml.findall(".//a:buChar", NS)), 8)
                self.assertEqual(len(xml.findall(".//a:tailEnd", NS)), 2)
                self.assertIsNotNone(xml.find(".//a:custGeom", NS))
                if variant == "quarter-circular":
                    self._assert_arcs(xml, 4, quadrant=True)
                else:
                    self.assertEqual(len(xml.findall(".//a:outerShdw", NS)), 4)

    def test_quadrant_axes_cross_at_center_and_plain_grid_keeps_row_heights(self) -> None:
        spec = _quadrant()
        positions = ("top-left", "top-right", "bottom-left", "bottom-right")
        for item, position in zip(spec["quadrants"], positions):
            item["position"] = position
        spec["quadrants"].reverse()
        spec["quadrants"][0].update(subtitle="外部因素", body="市场变化")
        root, summary = self._render(spec)
        self.assertEqual(list(_boxes(summary)), list("SWOT"))
        self.assertEqual("".join(root.itertext()).count("•"), 8)
        self.assertIsNotNone(root.find(".//text/tspan"))
        xml = self._export(root)
        horizontal, vertical = _native_routes(xml)
        self.assertEqual(len(xml.findall(".//a:buChar[@char='•']", NS)), 8)
        self.assertEqual([p[1] for p in horizontal], [360, 360])
        self.assertEqual([p[0] for p in vertical], [640, 640])
        self.assertLess(horizontal[0][0], horizontal[1][0])
        self.assertGreater(vertical[0][1], vertical[1][1])
        self.assertEqual(len(xml.findall(".//a:tailEnd", NS)), 2)
        del spec["axes"]
        root, summary = self._render(spec)
        self.assertFalse(_native_routes(self._export(root)))
        tl, tr, bl, br = _boxes(summary).values()
        self.assertEqual((tl[3], bl[3]), (tr[3], br[3]))
        self.assertLess(tl[3], bl[3])
        self.assertEqual(tr[0] - tl[0] - tl[2], bl[1] - tl[1] - tl[3])

    def test_quadrant_minimum_keeps_bullets_attached_to_text(self) -> None:
        spec = _quadrant(frame=[60, 60, 20, 10])
        for item in spec["quadrants"]:
            item["items"] = ["Keypoints", "检查版本号和日期"]
        required = self._error(spec)["min_required"]
        spec["frame"][2:] = [required["width"], required["height"]]
        root, _ = self._render(spec)
        for block in root.iter("text"):
            self.assertNotIn("•", [line.strip() for line in block.itertext()])
        xml = self._export(root)
        self.assertEqual(len(xml.findall(".//a:buChar", NS)), 8)

    def test_shared_pyramid_taper_is_collinear_in_native_drawingml(self) -> None:
        for direction, mode, apex in (("up", "side", "flat"), ("down", "inside", "flat"),
                                      ("down", "side", "triangle"), ("up", "inside", "triangle")):
            with self.subTest(direction=direction, mode=mode, apex=apex):
                spec = _pyramid(direction=direction, label_mode=mode, apex=apex)
                if mode == "inside":
                    spec["tiers"] = spec.pop("nodes")
                    for node in spec["tiers"]:
                        del node["badge"]
                root, _ = self._render(spec)
                xml = self._export(root)
                routes = _native_routes(xml)
                self.assertEqual([len(r) for r in routes], [2] * (4 if mode == "side" else 0))
                edges = []
                for props in xml.findall(".//p:spPr", NS):
                    geom = props.find("a:prstGeom", NS)
                    if geom is None or geom.get("prst") not in ("trapezoid", "triangle"):
                        continue
                    xf = props.find("a:xfrm", NS)
                    self.assertEqual(int(xf.get("rot", 0)), (180 if direction == "down" else 0) * ANGLE_UNIT)
                    x, y = (int(xf.find("a:off", NS).get(k)) / EMU_PER_PX for k in ("x", "y"))
                    w, h = (int(xf.find("a:ext", NS).get(k)) / EMU_PER_PX for k in ("cx", "cy"))
                    guide = geom.find("a:avLst/a:gd[@name='adj']", NS)
                    inset = (w / 2 if geom.get("prst") == "triangle"
                             else min(w, h) * int(guide.get("fmla").split()[1]) / 100000)
                    lo, hi = (inset, 0) if direction == "up" else (0, inset)
                    edges.extend([(y, x + lo, x + w - lo), (y + h, x + hi, x + w - hi)])
                self.assertEqual(len(edges), 8)
                self.assertEqual(len(xml.findall(".//a:prstGeom[@prst='triangle']", NS)), int(apex == "triangle"))
                for i in (1, 2):
                    slope = (edges[-1][i] - edges[0][i]) / (edges[-1][0] - edges[0][0])
                    for pt in edges:
                        self.assertAlmostEqual(pt[i], edges[0][i] + slope * (pt[0] - edges[0][0]), delta=0.02)
                for start, end in routes:
                    self.assertEqual(start[1], end[1])
                    self.assertLess(start[0], end[0])
                    self.assertAlmostEqual(start[0], edges[0][2] + slope * (start[1] - edges[0][0]), delta=0.03)

    def test_comparison_pairs_asymmetric_rows_around_a_native_label(self) -> None:
        self._prepare_icon(ICON)
        for options in ({}, {"variant": "mirror-bars", "center_label": "对照"}):
            with self.subTest(options=options):
                spec = _compare(**options)
                spec["theme"].update(palette=PALETTE, shadow=True)
                spec["sides"][0].update(icon=ICON, fill="#F8F8F8")
                spec["sides"][1]["items"][0].update(icon=ICON)
                root, summary = self._render(spec)
                boxes = _boxes(summary)
                self.assertEqual(set(boxes), {"left", "right", "a", "b", "c"})
                self.assertEqual(boxes["a"][1::2], boxes["c"][1::2])
                self.assertLess(boxes["a"][0] + boxes["a"][2], 640)
                self.assertGreater(boxes["c"][0], 640)
                self.assertIsNotNone(root.find(".//g[@data-pptx-alt='手工汇总']"))
                self.assertEqual(len(root.findall(".//use")), 2)
                xml = self._export(root)
                text = [t.text for t in xml.findall(".//a:t", NS)]
                for label in ("传统", "逐项执行", "汇总", "A", "复核", "协作", "同步", "共用数据",
                              options.get("center_label", "VS")):
                    self.assertIn(label, text)
                self.assertGreaterEqual(sum(abs(_circle(p)[0] - 640) < 0.05
                                            for p in _native_shapes(xml, "ellipse")), 2)
                if options:
                    bars = _native_shapes(xml, "homePlate")
                    self.assertEqual(len(bars), 3)
                    self.assertEqual(sum(int(p.find("a:xfrm", NS).get("rot", 0)) == 180 * ANGLE_UNIT
                                         for p in bars), 1)

    def test_compare_wraps_center_label_and_adapts_to_dark_side_without_palette(self) -> None:
        spec = _compare(variant="mirror-bars", center_label="Before\nAfter")
        spec["sides"][0]["fill"] = spec["theme"]["text"]
        root, _ = self._render(spec)
        xml = self._export(root)
        self.assertIsNotNone(xml.find(".//a:t[.='Before']", NS))
        self.assertIsNotNone(xml.find(".//a:t[.='After']", NS))
        self.assertNotEqual(root.find(".//text[.='汇总']").get("fill"), spec["theme"]["text"])

    def test_roadmap_alternates_callouts_and_steps_rise_left_to_right(self) -> None:
        self._prepare_icon(ICON)
        for variant, direction in (("roadmap", "horizontal"), ("roadmap", "vertical"),
                                   ("ascending-steps", "horizontal")):
            with self.subTest(variant=variant, direction=direction):
                nodes = [dict(id=k, title=k) for k in "ABCDE"]
                if variant == "roadmap":
                    nodes[0].update(icon=ICON)
                nodes[1]["body"] = "定稿"
                spec = _spec(variant=variant, direction=direction, nodes=nodes)
                spec["theme"].update(palette=PALETTE, shadow=True)
                root, summary = self._render(spec)
                xml = self._export(root)
                self.assertGreaterEqual(len(_native_shapes(xml, "ellipse")), len(nodes))
                self.assertIsNotNone(xml.find(".//a:outerShdw", NS))
                boxes = list(_boxes(summary).values())
                if variant == "roadmap":
                    self.assertIsNotNone(xml.find(".//a:custGeom", NS))
                    self.assertGreaterEqual(len(_native_shapes(xml, "straightConnector1")), len(nodes))
                    axis = int(direction == "horizontal")
                    mid = (640, 360)[axis]
                    sides = [b[axis] + b[axis + 2] / 2 > mid for b in boxes]
                    self.assertTrue(all(a != b for a, b in zip(sides, sides[1:])))
                else:
                    self.assertGreaterEqual(len(_native_shapes(xml, "roundRect")), len(nodes))
                    for a, b in zip(boxes, boxes[1:]):
                        self.assertLess(a[0], b[0])
                        self.assertGreater(a[1], b[1])

    def test_pyramid_palette_survives_as_native_tiers_with_medallions(self) -> None:
        self._prepare_icon(ICON)
        spec = _pyramid()
        spec["theme"].update(palette=PALETTE, shadow=True)
        spec["nodes"][0]["icon"] = ICON
        root, _ = self._render(spec)
        xml = self._export(root)
        tiers = _native_shapes(xml, "trapezoid")
        fills = [tier.find("a:solidFill/a:srgbClr", NS).get("val") for tier in tiers]
        self.assertEqual(fills, [c[1:] for c in PALETTE])
        self.assertGreaterEqual(len(_native_shapes(xml, "ellipse")), 4)
        self.assertIsNotNone(xml.find(".//a:custGeom", NS))
        self.assertIsNotNone(xml.find(".//a:t[.='01']", NS))
        self.assertEqual(len(xml.findall(".//a:outerShdw", NS)), 4)
        self.assertEqual(len(_native_routes(xml)), 4)

    def test_grid_wraps_on_aligned_tracks_and_exports_native_cards(self) -> None:
        self._prepare_icon(ICON)
        for style in diagram_fragment_svg.STYLES:
            with self.subTest(style=style):
                spec = _spec(kind="grid", item_style=style, nodes=_cycle(6)["nodes"], row_gap=25, col_gap=21)
                spec["theme"].update(palette=PALETTE, shadow=True)
                spec["nodes"][0].update(icon=ICON, body="First line\nSecond line")
                root, summary = self._render(spec)
                cells = list(_boxes(summary).values())
                for row in (cells[:3], cells[3:]):
                    self.assertEqual(len({(y, w, h) for _, y, w, h in row}), 1)
                x, y, w, h = cells[0]
                self.assertAlmostEqual(cells[1][0] - (x + w), 21, places=4)
                self.assertAlmostEqual(cells[3][1] - (y + h), 25, places=4)
                if style in ("badge-card", "icon-medallion"):
                    xml = self._export(root)
                    self.assertEqual(len(_native_shapes(xml, "roundRect")), 6)
                    self.assertEqual(len(xml.findall(".//a:outerShdw", NS)), 6)
                    self.assertEqual(len(root.findall(".//use")), 1)
                    self.assertIn("06", [t.text for t in xml.findall(".//a:t", NS)])
        nodes = [dict(id=str(i), title=str(i)) for i in range(12)]
        _, summary = self._render(_spec(kind="grid", columns=5, nodes=nodes))
        boxes = list(_boxes(summary).values())
        self.assertEqual(len({b[0] for b in boxes}), 5)
        self.assertEqual(len({b[1] for b in boxes}), 3)

    def test_columns_native_headers_and_pillars_align_asymmetric_items(self) -> None:
        self._prepare_icon(ICON)
        for variant in ("banner-columns", "pillar-cards"):
            spec = _columns(variant=variant)
            spec["theme"].update(shadow=True)
            spec["columns"][0]["icon"] = ICON
            spec["columns"][1]["items"][0]["icon"] = ICON
            root, summary = self._render(spec)
            boxes = _boxes(summary)
            self.assertEqual(boxes["left"][1:], boxes["right"][1:])
            self.assertEqual(boxes["a"][1], boxes["c"][1])
            xml = self._export(root)
            self.assertEqual(len(xml.findall(".//a:outerShdw", NS)), 2)
            self.assertGreaterEqual(len(_native_shapes(xml, "roundRect")), 4)
            self.assertIn("S", [t.text for t in xml.findall(".//a:t", NS)])
            if variant == "banner-columns":
                emblem = next(t for t in root.iter("text") if t.text == "S")
                self.assertGreater(float(emblem.get("font-size")), spec["theme"]["title_size"] * 2)
            else:
                self.assertGreaterEqual(len(_native_shapes(xml, "ellipse")), 5)

    def test_arrows_face_inward_and_share_native_row_heights(self) -> None:
        self._prepare_icon(ICON)
        spec = _compare(variant="opposing-arrows")
        spec["sides"][0].update(icon=ICON, accent="#FFE878")
        spec["sides"][1]["items"][0].update(icon=ICON, body="One\nTwo\nThree")
        root, summary = self._render(spec)
        boxes = _boxes(summary)
        self.assertEqual(boxes["a"][1:], boxes["c"][1:])
        self.assertGreater(boxes["b"][1], boxes["a"][1] + boxes["a"][3])
        xml = self._export(root)
        for preset in ("rightArrow", "leftArrow"):
            self.assertEqual(len(_native_shapes(xml, preset)), 1)
        self.assertEqual(len(_native_shapes(xml, "roundRect")), 3)
        self.assertGreaterEqual(len(_native_shapes(xml, "ellipse")), 3)
        self.assertEqual(next(t for t in root.iter("text") if t.text == "传统").get("fill"), "#FFFFFF")

    def test_venn_centers_the_lens_and_keeps_crescents_clear(self) -> None:
        self._prepare_icon(ICON)
        spec = _compare(variant="venn", intersection=dict(title="重叠", body="共识", icon=ICON))
        spec["sides"][0]["icon"] = ICON
        spec["theme"]["palette"] = PALETTE
        root, summary = self._render(spec)
        xml = self._export(root)
        self.assertEqual(len(_native_shapes(xml, "straightConnector1")), 3)
        circles = [p for p in _native_shapes(xml, "ellipse")
                   if p.find("a:solidFill/a:srgbClr/a:alpha[@val='72000']", NS) is not None]
        self.assertEqual(len(circles), 2)
        for key, circle in zip(("left", "right"), circles):
            cx, cy, r = _circle(circle)
            for name, (x, y, w, h) in _boxes(summary).items():
                if name in (key, "intersection"):
                    far = math.hypot(max(abs(x - cx), abs(x + w - cx)), max(abs(y - cy), abs(y + h - cy)))
                    self.assertLess(far, r - 2)
                else:
                    near = math.hypot(max(0, x - cx, cx - x - w), max(0, y - cy, cy - y - h))
                    self.assertGreater(near, r + 2)
        root, _ = self._render(_compare(variant="venn", center_label="Both"))
        self.assertIn("Both", [t.text for t in root.iter("text")])
        _, empty = self._render(_compare(variant="venn"))
        self.assertNotIn("intersection", _boxes(empty))

    def test_zigzag_preserves_upright_icons_and_clips_native_diagonals(self) -> None:
        self._prepare_icon(ICON)
        nodes = [dict(node, icon=ICON, body="Action") for node in _cycle(5)["nodes"]]
        for connector in ("arrow", "line", "none"):
            spec = _spec(variant="zigzag-diamonds", connector=connector, nodes=nodes)
            root, summary = self._render(spec)
            xml = self._export(root)
            diamonds = [_circle(p) for p in _native_shapes(xml, "diamond")]
            self.assertEqual(len(diamonds), 5)
            self.assertEqual(len(root.findall("./g/use")), 5)
            self.assertTrue(all("transform" not in e.attrib for e in [*root.iter("text"), *root.iter("use")]))
            for i, ((_, cy, _), (_, y, _, h)) in enumerate(zip(diamonds, _boxes(summary).values())):
                self.assertTrue(y + h < cy if i % 2 else cy < y)
            routes = _native_routes(xml)
            self.assertEqual(len(routes), 0 if connector == "none" else 4)
            for i, route in enumerate(routes):
                self.assertNotEqual(route[0][1], route[1][1])
                for (x, y), (cx, cy, r) in zip(route, diamonds[i:i + 2]):
                    self.assertAlmostEqual(abs(x - cx) + abs(y - cy), r, delta=0.04)

    def test_road_bends_meet_bars_and_share_one_dashed_centerline(self) -> None:
        spec = _spec(variant="winding-road", nodes=_cycle(6)["nodes"])
        spec["theme"].update(palette=PALETTE, shadow=True)
        root, _ = self._render(spec)
        xml = self._export(root)
        arcs = _native_shapes(xml, "blockArc")
        self.assertEqual(len(arcs), 6)
        self.assertEqual(len(xml.findall(".//a:outerShdw", NS)), 6)
        self.assertEqual(len(root.findall("./path[@stroke-dasharray]")), 1)
        centerline, = xml.findall(".//p:spPr[a:custGeom]", NS)
        self.assertTrue(any(centerline.find("a:ln/a:" + dash, NS) is not None for dash in ("prstDash", "custDash")))
        bars = [p for p in _native_shapes(xml, "rect") if p.find("a:solidFill", NS) is not None]
        self.assertEqual(len(bars), 7)
        for i, arc in enumerate(arcs):
            cx, cy, radius = _circle(arc)
            g = {k.get("name"): int(k.get("fmla").split()[1]) for k in arc.findall(".//a:gd", NS)}
            self.assertEqual((g["adj2"] - g["adj1"]) % (360 * ANGLE_UNIT), 180 * ANGLE_UNIT)
            self.assertEqual(g["adj1"], (270 if i % 2 else 90) * ANGLE_UNIT)
            width = 2 * radius * g["adj3"] / 100000
            for bar, top in zip(bars[i:i + 2], (cy - radius, cy + radius - width)):
                offset, extent = bar.find("a:xfrm/a:off", NS), bar.find("a:xfrm/a:ext", NS)
                self.assertAlmostEqual(int(offset.get("y")) / EMU_PER_PX, top, delta=0.02)
                self.assertAlmostEqual(int(extent.get("cy")) / EMU_PER_PX, width, delta=0.02)
                left = int(offset.get("x")) / EMU_PER_PX
                right = left + int(extent.get("cx")) / EMU_PER_PX
                self.assertAlmostEqual(right if i % 2 else left, cx, delta=0.99)

    def test_inside_ring_bounds_each_label_by_arc_and_radial_edges(self) -> None:
        self._prepare_icon(ICON)
        for count in range(3, 9):
            spec = _cycle(count, variant="segmented-ring", label_mode="inside")
            spec["theme"].update(palette=PALETTE, shadow=True)
            for node in spec["nodes"]:
                node["icon"] = ICON
            spec["center"].update(subtitle="Core", icon=ICON)
            spec["nodes"][0]["subtitle"] = "A"
            root, summary = self._render(spec)
            xml = self._export(root)
            arcs = _native_shapes(xml, "blockArc")
            self.assertEqual(len(arcs), count)
            self.assertEqual(len(xml.findall(".//a:outerShdw", NS)), count + 1)
            for arc, (x, y, w, h) in zip(arcs, _boxes(summary).values()):
                cx, cy, r = _circle(arc)
                g = {k.get("name"): int(k.get("fmla").split()[1]) for k in arc.findall(".//a:gd", NS)}
                self.assertEqual(g["adj3"], 30000)
                start, end = (math.radians(g[k] / ANGLE_UNIT) for k in ("adj1", "adj2"))
                self.assertGreater(math.hypot(max(0, x - cx, cx - x - w), max(0, y - cy, cy - y - h)), 0.4 * r)
                for u in (x - cx, x + w - cx):
                    for v in (y - cy, y + h - cy):
                        self.assertLess(math.hypot(u, v), r)
                        self.assertGreater(v * math.cos(start) - u * math.sin(start), 0)
                        self.assertGreater(u * math.sin(end) - v * math.cos(end), 0)
        old = _cycle(variant="segmented-ring")
        self.assertEqual(self._render(old)[1], self._render(dict(old, label_mode="outside"))[1])

    def test_cramped_outside_ring_suggests_inside_without_changing_the_requested_layout(self) -> None:
        spec = _cycle(variant="segmented-ring", frame=[0, 0, 620, 500], theme={"title_size": 32, "body_size": 24})
        error = self._error(spec)
        self.assertEqual(error, self._error(dict(spec, label_mode="outside")))
        self.assertIn({"message": "layout exceeds frame"}, error["issues"])
        self.assertIn('"label_mode": "inside"', error["fix_hint"])
        self.assertIn('"ring"', error["fix_hint"])
        size = error["min_required"]
        self.assertGreater(size["width"], 620)
        self._render(dict(spec, frame=[0, 0, size["width"], size["height"]]))
        self._render(dict(spec, label_mode="inside"))

        code, out, err = _invoke("batch", "--input", "-", "--check-only", stdin=json.dumps([spec]))
        self.assertEqual((code, err), (1, ""))
        result = json.loads(out)["results"][0]
        self.assertIn(error["fix_hint"], result["error"])
        self.assertEqual(result["min_required"], size)
        page = self.project / "svg_output/01_flow.svg"
        page.write_bytes(_diagram_page(_diagram_stub(spec)))
        code, _, err = _invoke("expand", str(self.project), "--check")
        self.assertEqual(code, 2)
        self.assertIn(error["fix_hint"], json.loads(err)["error"])

    def test_compact_hints_apply_only_to_known_alternatives(self) -> None:
        frame = [0, 0, 20, 10]
        for spec, alternative in ((_cycle(variant="circle-arrows"), "ring"),
                                  (_quadrant(variant="quarter-circular"), "grid")):
            error = self._error(dict(spec, frame=frame))
            self.assertIn(f'"variant": "{alternative}"', error["fix_hint"])
        for spec in (_cycle(variant="segmented-ring", label_mode="inside"), _spec()):
            self.assertNotIn("fix_hint", self._error(dict(spec, frame=frame)))

    def test_wave_two_overflow_fails_closed_and_retries_at_reported_size(self) -> None:
        for spec in (_spec(kind="grid", item_style="badge-card"), _columns(), _columns(variant="pillar-cards"),
                     _compare(variant="opposing-arrows"), _compare(variant="venn", center_label="Both"),
                     _spec(variant="zigzag-diamonds"), _spec(variant="winding-road"),
                     _cycle(variant="segmented-ring", label_mode="inside")):
            with self.subTest(kind=spec["kind"], variant=spec.get("variant")):
                spec["frame"] = [12, 16, 20, 10]
                required = self._error(spec)["min_required"]
                self.assertGreater(required["width"], 20)
                self.assertGreater(required["height"], 10)
                spec["frame"][2:] = [required["width"], required["height"]]
                self._render(spec)
        spec = _cycle(variant="segmented-ring", label_mode="inside")
        spec["nodes"][0]["title"] = "W" * 80
        self.assertGreater(self._error(spec)["min_required"]["height"], 600)

    def test_wave_two_rejects_invalid_or_conflicting_inputs(self) -> None:
        groups = _columns()["columns"]
        malformed = [_spec(kind="grid", columns=v) for v in (0, 1, 6, 3.0, True, "3")]
        malformed.extend([_spec(kind="grid", nodes=[]), _spec(kind="grid", col_gap=-1),
                          _spec(kind="grid", nodes=_cycle(7)["nodes"] * 2),
                          _spec(kind="grid", row_gap=10 ** 20), _spec(kind="grid", col_gap=float("inf")),
                          dict(_columns(), columns=groups[:1]), dict(_columns(), columns=groups * 3),
                          dict(_columns(), columns=[dict(groups[0], items=[]), groups[1]]),
                          dict(_columns(), columns=[dict(groups[0], badge="A"), groups[1]]),
                          _compare(intersection={"title": "A"}), _compare(variant="venn", intersection={}),
                          _compare(variant="venn", intersection=dict(title="A"), center_label="B"),
                          _cycle(label_mode="inside"), _cycle(variant="segmented-ring", label_mode="side"),
                          _spec(variant="zigzag-diamonds", nodes=_cycle(8)["nodes"]),
                          _spec(variant="zigzag-diamonds", direction="vertical"),
                          _spec(variant="winding-road", direction="horizontal"),
                          _spec(variant="winding-road", connector="arrow"),
                          _spec(variant="winding-road", nodes=_cycle(2)["nodes"])])
        for spec in malformed:
            with self.subTest(spec=spec):
                self._error(spec)

    def test_wave_four_discovery_determinism_and_exact_size_retry(self) -> None:
        schema = json.loads(_invoke("describe")[1])
        for variant, spec in _wave_four().items():
            with self.subTest(variant=variant):
                if variant == "wordcloud":
                    self.assertIn("words", schema[variant])
                else:
                    self.assertIn(variant, schema[spec["kind"]]["variant"])
                root, summary = self._render(spec)
                repeat, second = self._render(spec)
                self.assertEqual(ET.tostring(root), ET.tostring(repeat))
                self.assertEqual(summary, second)
                size = self._error(dict(spec, frame=[30, 40, 1, 1]))["min_required"]
                self.assertGreater(size["width"], 1)
                self.assertGreater(size["height"], 1)
                self._render(dict(spec, frame=[30, 40, size["width"], size["height"]]))

    def test_network_native_chords_labels_and_bidirectional_tips(self) -> None:
        spec = _wave_four()["network"]
        root, summary = self._render(spec)
        x, y, w, h = _boxes(summary)["a"]
        self.assertAlmostEqual(x + w / 2, 640)
        self.assertAlmostEqual(y + h / 2, 360)
        xml = self._export(root)
        edges = _native_shapes(xml, "straightConnector1")
        self.assertEqual(len(edges), len(spec["edges"]))
        self.assertEqual(len(xml.findall(".//a:headEnd", NS)), 1)
        self.assertIsNotNone(edges[0].find("a:ln/a:solidFill/a:srgbClr[@val='AD4321']", NS))
        self.assertIsNotNone(edges[0].find("a:ln/a:custDash", NS))
        self.assertIn("约稿", [t.text for t in xml.findall(".//a:t", NS)])
        for layout, style in (("force", "pill"), ("ring", "icon-medallion"), ("hub", "badge-card")):
            with self.subTest(layout=layout):
                graph = dict(spec, layout=layout, item_style=style)
                self.assertEqual(self._render(graph)[1], self._render(graph)[1])

    def test_dagre_flow_branch_merge_and_skipping_rails_never_overlap(self) -> None:
        spec = _wave_four()["dagre-flow"]
        spec["edges"].append(["a", "h"])
        for direction in ("left-right", "top-down"):
            with self.subTest(direction=direction):
                root, summary = self._render(dict(spec, direction=direction))
                xml = self._export(root)
                self.assertEqual(len(_native_shapes(xml, "diamond")), 1)
                self.assertTrue(_native_shapes(xml, "bentConnector3"))
                self.assertEqual(len(_native_shapes(xml, "bentConnector5")), 1)
                self.assertEqual(len(xml.findall(".//a:tailEnd", NS)), len(spec["edges"]))
                self.assertTrue({"Pass", "Retry"} <= {t.text for t in xml.findall(".//a:t", NS)})
                segments = []
                for edge, route in zip(spec["edges"], _native_routes(xml)):
                    ends = edge if isinstance(edge, list) else (edge["from"], edge["to"])
                    for p, q in zip(route, route[1:]):
                        self.assertTrue(p[0] == q[0] or p[1] == q[1])
                        axis = 0 if p[0] == q[0] else 1
                        lo, hi = sorted((p[1 - axis], q[1 - axis]))
                        for other, pos, start, stop in segments:
                            if axis == other and abs(pos - p[axis]) < 0.1:
                                self.assertLessEqual(min(hi, stop), max(lo, start))
                        segments.append((axis, p[axis], lo, hi))
                        for key, (x, y, w, h) in _boxes(summary).items():
                            if key in ends:
                                continue
                            u, v, a, b = (x, y, w, h) if axis == 0 else (y, x, h, w)
                            self.assertFalse(u < p[axis] < u + a and lo < v + b and hi > v, (key, p, q))

    def test_wordcloud_each_text_frame_is_separate_even_after_rotation(self) -> None:
        spec = _wave_four()["wordcloud"]
        spec.pop("item_style")
        spec["words"][0].update(alt="Alternative", accent="#13569a")
        for orientation in ("horizontal", "mixed"):
            with self.subTest(orientation=orientation):
                root, summary = self._render(dict(spec, orientation=orientation))
                terms = root.findall(".//text")
                self.assertCountEqual([t.text for t in terms], [w["text"] for w in spec["words"]])
                self.assertEqual(terms[0].get("font-weight"), "bold")
                self.assertEqual(terms[-1].get("fill"), "#13569A")
                xml = self._export(root)
                self.assertIsNotNone(xml.find(".//p:cNvPr[@descr='Alternative']", NS))
                shapes = xml.findall(".//p:sp[p:txBody]", NS)
                self.assertEqual(len(shapes), summary["node_count"])
                self.assertEqual(any(s.find("p:spPr/a:xfrm", NS).get("rot") for s in shapes),
                                 orientation == "mixed")
                boxes = [_native_box(s.find("p:spPr", NS)) for s in shapes]
                for (x, y, w, h), (u, v, a, b) in combinations(boxes, 2):
                    self.assertTrue(x + w <= u or u + a <= x or y + h <= v or v + b <= y)
                for box, node in zip(boxes, reversed(summary["nodes"])):
                    for actual, expected in zip(box, node["box"]):
                        self.assertAlmostEqual(actual, expected, delta=0.03)

    def test_wordcloud_crowding_scales_all_terms_without_dropping_ties(self) -> None:
        spec = _wave_four()["wordcloud"]
        words = [dict(text=f"术语{i}", weight=1e250) for i in range(45)]
        root, summary = self._render(dict(spec, words=words, frame=[50, 70, 400, 205],
                                          min_font_size=30, max_font_size=110))
        self.assertEqual(summary["node_count"], 45)
        sizes = {float(t.get("font-size")) for t in root.iter("text")}
        self.assertEqual(len(sizes), 1)
        self.assertLess(sizes.pop(), 30)

    def test_native_messages_lifelines_repeated_endpoints_and_filter_banks(self) -> None:
        fixtures = _wave_four()
        spec = fixtures["interaction"]
        spec["interactions"] = spec.pop("steps")
        spec["actors"][0]["icon"] = ICON
        self._prepare_icon(ICON)
        root, summary = self._render(spec)
        self.assertEqual(summary["edge_count"], 4)
        xml = self._export(root)
        self.assertEqual(len(_native_shapes(xml, "straightConnector1")), 7)
        self.assertEqual(len(xml.findall(".//a:tailEnd", NS)), 4)
        self.assertEqual(len(xml.findall(".//a:headEnd", NS)), 1)
        self.assertEqual(len(xml.findall(".//a:custDash", NS)), 3)
        routes = _native_routes(xml)
        self.assertEqual(sum(a[0] == b[0] for a, b in routes), 3)
        self.assertEqual(sum(a[1] == b[1] for a, b in routes), 4)
        root, summary = self._render(fixtures["filter-mesh"])
        xml = self._export(root)
        self.assertEqual((summary["node_count"], summary["edge_count"]), (8, 7))
        self.assertEqual(len(xml.findall(".//a:tailEnd", NS)), 7)
        self.assertEqual(len(_native_shapes(xml, "bentConnector3")), 6)
        self.assertGreaterEqual(len(_native_shapes(xml, "roundRect")), 52)

    def test_native_ribbon_clearance_solids_and_mountain_caps(self) -> None:
        self._prepare_icon(ICON)
        fixtures = _wave_four()
        for variant, preset in (("ribbon-overlap", "parallelogram"), ("cylinders-3d", "can"),
                                ("ascending-stairs-3d", "cube"), ("zigzag-pucks-3d", "can"),
                                ("mountain", "triangle")):
            with self.subTest(variant=variant):
                spec = fixtures[variant]
                root, summary = self._render(spec)
                facets = 2 * len(spec["nodes"]) if variant == "mountain" else 0
                xml = self._export(root, facets=facets)
                solids = _native_shapes(xml, preset)
                self.assertEqual(len(solids), len(spec["nodes"]))
                self.assertGreaterEqual(len(xml.findall(".//a:outerShdw", NS)), len(solids))
                boxes = list(map(_native_box, solids))
                if preset == "triangle":
                    self.assertEqual(len(xml.findall(".//a:custGeom", NS)), 2 * len(solids))
                    self.assertEqual(len(_native_shapes(xml, "straightConnector1")), len(solids))
                    self.assertGreaterEqual(len(_native_shapes(xml, "ellipse")), len(solids))
                else:
                    guides = [int(s.find("a:prstGeom/a:avLst/a:gd[@name='adj']", NS).get("fmla").split()[1])
                              for s in solids]
                    self.assertTrue(all(0 < g <= 50000 for g in guides))
                if preset == "parallelogram":
                    for i, (x, y, w, h) in enumerate(boxes):
                        inset = min(w, h) * guides[i] / 100000
                        left, _, width, _ = summary["nodes"][i]["box"]
                        self.assertGreater(left, x + inset)
                        self.assertLess(left + width, x + w - inset)
                        if i + 1 < len(boxes):
                            self.assertLess(left + width, boxes[i + 1][0])
                            self.assertGreater(x + w - inset, boxes[i + 1][0])
                elif variant == "zigzag-pucks-3d":
                    self.assertEqual(guides, [50000] * len(boxes))
                    self.assertTrue(all(w > h for x, y, w, h in boxes))
                    self.assertEqual(len(xml.findall(".//a:custDash", NS)), len(boxes) - 1)
                    self.assertLess(max(b[1] for b in boxes[::2]), min(b[1] for b in boxes[1::2]))
                else:
                    self.assertTrue(all(a[1] > b[1] for a, b in zip(boxes, boxes[1:])))

    def test_wave_four_rejects_invalid_schemas_and_nonfinite_weights(self) -> None:
        fixtures = _wave_four()
        net, dag, cloud = (fixtures[k] for k in ("network", "dagre-flow", "wordcloud"))
        exchange, mesh = fixtures["interaction"], fixtures["filter-mesh"]
        invalid = [dict(net, center="missing"), dict(net, layout="random"), dict(net, edges=[["a", "a"]]),
                   dict(net, edges=[{"from": "a", "to": "b", "dashed": 1}]), dict(net, edges=[["a", "x"]]),
                   dict(net, nodes=[dict(n, hub=True) for n in net["nodes"]]),
                   dict(dag, edges=dag["edges"] + [["h", "a"]]), dict(dag, layout="ring"),
                   dict(cloud, words=cloud["words"][:5]), dict(cloud, words=cloud["words"] * 2),
                   dict(cloud, min_font_size=56, max_font_size=22), dict(cloud, max_font_size=1e12),
                   dict(cloud, orientation="diagonal"), dict(exchange, actors=exchange["actors"][:1]),
                   dict(exchange, steps=exchange["steps"] * 2), dict(exchange, interactions=[]),
                   dict(exchange, steps=[dict(s, to="unknown") for s in exchange["steps"]]),
                   dict(mesh, inputs=[]), dict(mesh, filters=[]), dict(mesh, outputs=mesh["outputs"] * 2)]
        for weight in (0, -1, True, math.nan, math.inf, "10"):
            invalid.append(dict(cloud, words=[dict(text="Sample", weight=weight)] * 6))
        for variant in ("ribbon-overlap", "cylinders-3d", "ascending-stairs-3d", "zigzag-pucks-3d", "mountain"):
            for count in (2, 8 if variant == "zigzag-pucks-3d" else 7):
                invalid.append(_spec(variant=variant, nodes=_cycle(count)["nodes"]))
        for case in invalid:
            with self.subTest(case=case):
                self._error(case)

    def test_wave_four_maximum_counts_with_short_labels(self) -> None:
        nodes = [dict(id=f"n{i}", title=f"N{i}") for i in range(14)]
        fixtures = _wave_four()
        for variant, count in (("network", 12), ("dagre-flow", 14)):
            spec = dict(fixtures[variant], nodes=nodes[:count], frame=[10, 10, 2300, 900])
            spec["edges"] = [[f"n{i}", f"n{i+1}"] for i in range(count - 1)]
            with self.subTest(variant=variant):
                self.assertEqual(self._render(spec)[1]["node_count"], count)
        mesh = dict(fixtures["filter-mesh"], inputs=nodes[:6], filters=nodes[6:9], outputs=nodes[9:12])
        self.assertEqual(self._render(mesh)[1]["edge_count"], 11)
        messages = [{"id": f"m{i}", "from": "a", "to": "b", "title": "通知"} for i in range(7)]
        exchange = fixtures["interaction"]
        two_actors = dict(exchange, actors=exchange["actors"][:2], steps=messages)
        self.assertEqual(self._render(two_actors)[1]["edge_count"], 7)
        for variant in ("ribbon-overlap", "cylinders-3d", "ascending-stairs-3d", "zigzag-pucks-3d", "mountain"):
            with self.subTest(variant=variant):
                count = 7 if variant == "zigzag-pucks-3d" else 6
                spec = dict(fixtures[variant], nodes=nodes[:count])
                self.assertEqual(self._render(spec)[1]["node_count"], count)

    def test_wordcloud_one_point_floor_can_use_a_single_tight_row(self) -> None:
        spec = _wave_four()["wordcloud"]
        words = [dict(text="ABC", weight=2)] * 6
        root, summary = self._render(dict(spec, frame=[30, 40, 24, 2], words=words, max_font_size=10))
        self.assertEqual(summary["node_count"], 6)
        self.assertTrue(all(float(t.get("font-size")) >= 1.33 for t in root.iter("text")))

    def test_wave_three_discovery_and_retry_at_reported_dimensions(self) -> None:
        schema = json.loads(_invoke("describe")[1])
        self.assertTrue({"value", "value_label", "done", "side"} <= set(schema["node"]["fields"]))
        fixtures = _wave_three()
        for variant, spec in fixtures.items():
            self.assertIn(variant, schema[spec["kind"]]["variant"])
        for style in ("circular-progress", "progress-card", "indexed-card", "done-list", "candy-card"):
            self.assertIn(style, schema["item_style"])
            fixtures[style] = _spec(kind="grid", item_style=style)
        for name, spec in fixtures.items():
            with self.subTest(name=name):
                spec["frame"] = [15, 20, 20, 10]
                size = self._error(spec)["min_required"]
                self.assertGreater(size["width"], 20)
                self.assertGreater(size["height"], 10)
                spec["frame"][2:] = [size["width"], size["height"]]
                self._render(spec)

    def test_wave_three_rejects_invalid_fields_topologies_and_counts(self) -> None:
        fixtures = _wave_three()
        for field, value in (("value", -1), ("value", 100.1), ("value", "3"), ("value", True),
                             ("value", math.inf), ("value", math.nan), ("value_label", " "),
                             ("value_label", 2), ("done", 1), ("done", "false"), ("side", "right")):
            with self.subTest(field=field, value=value):
                self._error(_spec(nodes=[dict(id="a", title="A", **{field: value}), dict(id="b", title="B")]))
        for variant, maximum in (("funnel", 7), ("circle-arrows", 6), ("stairs-front", 7),
                                 ("waterfall", 6), ("color-snake", 8), ("zigzag-vertical", 8)):
            for count in (2, maximum + 1):
                nodes = [dict(id=str(i), title="A") for i in range(count)]
                self._error(dict(fixtures[variant], nodes=nodes))
        arch, tree = fixtures["architecture"], fixtures["mindmap"]
        for children in ([], [dict(id=str(i), title="A") for i in range(9)]):
            self._error(dict(arch, layers=[arch["layers"][0], dict(id="b", title="B", children=children)]))
        self._error(dict(arch, layers=arch["layers"][:1]))
        self._error(dict(arch, layers=arch["layers"] * 4))
        self._error(dict(arch, tree=tree["tree"]))
        self._error(dict(tree, direction="top-down"))
        self._error(dict(tree, tree=dict(tree["tree"], side="left")))
        self._error(dict(tree, tree=dict(id="extra", title="A", children=[tree["tree"]])))
        tree["tree"]["children"][0]["side"] = "up"
        self._error(tree)
        self._error(dict(fixtures["circle-arrows"], connector="none"))
        self._error(dict(fixtures["waterfall"], direction="vertical"))
        self._error(dict(fixtures["funnel"], per_row=3))
        spec = _card_grid()
        spec["frame"] = [0, 0, 600000, 600000]
        spec["theme"].update(body_size=4500, title_size=4500)
        self._error(spec)

    def test_mindmap_balances_and_inherits_each_branch_color(self) -> None:
        spec = _wave_three()["mindmap"]
        root, summary = self._render(spec)
        boxes = _boxes(summary)
        x, y, w, h = boxes["root"]
        self.assertAlmostEqual(x + w / 2, 640)
        self.assertAlmostEqual(y + h / 2, 360)
        self.assertEqual(sum(boxes[f"b{i}"][0] < x for i in range(4)), 2)
        for i in range(4):
            for j in range(2):
                leaf = boxes[f"l{i}{j}"]
                self.assertEqual(leaf[0] < x, boxes[f"b{i}"][0] < x)
        xml = self._export(root)
        self.assertEqual(len(_native_shapes(xml, "bentConnector3")), 12)
        strokes = [el.get("val") for el in xml.findall(".//a:ln/a:solidFill/a:srgbClr", NS)]
        for color in PALETTE:
            self.assertEqual(strokes.count(color[1:]), 3)
        branches = spec["tree"]["children"]
        branches[0]["side"], branches[1]["side"] = "right", "left"
        _, summary = self._render(spec)
        boxes = _boxes(summary)
        self.assertGreater(boxes["b0"][0], x)
        self.assertLess(boxes["b1"][0], x)

    def test_architecture_has_equal_tracks_and_nested_native_panels(self) -> None:
        root, summary = self._render(_wave_three()["architecture"])
        boxes = _boxes(summary)
        self.assertEqual(boxes["top"][0], boxes["core"][0])
        self.assertEqual(boxes["web"][1:], boxes["app"][1:])
        self.assertEqual(boxes["l00"][1:], boxes["l01"][1:])
        self.assertGreater(boxes["l00"][1], boxes["b0"][1])
        xml = self._export(root)
        self.assertEqual(len(_native_shapes(xml, "roundRect")), 12)
        self.assertFalse(_native_routes(xml))

    def test_branched_comparison_uses_pills_discs_and_fixed_elbows(self) -> None:
        spec = _wave_three()["hierarchy-left-right"]
        root, summary = self._render(spec)
        boxes = _boxes(summary)
        self.assertLess(boxes["a"][0], boxes["left"][0])
        self.assertGreater(boxes["c"][0], boxes["right"][0])
        xml = self._export(root)
        self.assertEqual(len(_native_shapes(xml, "bentConnector3")), 2)
        self.assertEqual(len(_native_shapes(xml, "straightConnector1")), 1)
        self.assertGreaterEqual(len(_native_shapes(xml, "ellipse")), 5)
        self.assertGreaterEqual(len(_native_shapes(xml, "roundRect")), 5)
        spec["sides"][1]["items"][0].update(item_style="progress-card", value=51)
        xml = self._export(self._render(spec)[0])
        self.assertIn("51%", [t.text for t in xml.findall(".//a:t", NS)])

    def test_native_funnel_has_a_continuous_taper_and_exact_metric_leaders(self) -> None:
        root, _ = self._render(_wave_three()["funnel"])
        xml = self._export(root)
        tiers = _native_shapes(xml, "trapezoid")
        self.assertEqual(len(tiers), 5)
        self.assertEqual(len(_native_routes(xml)), 5)
        slope = 1160 * 0.55 * 0.75 / (2 * 600)
        for props, (start, end) in zip(tiers, _native_routes(xml)):
            xf = props.find("a:xfrm", NS)
            self.assertEqual(int(xf.get("rot")), 180 * ANGLE_UNIT)
            x, y = (int(xf.find("a:off", NS).get(k)) / EMU_PER_PX for k in ("x", "y"))
            w, h = (int(xf.find("a:ext", NS).get(k)) / EMU_PER_PX for k in ("cx", "cy"))
            adj = int(props.find("a:prstGeom/a:avLst/a:gd", NS).get("fmla").split()[1])
            self.assertAlmostEqual(x, 60 + slope * (y - 60), delta=0.02)
            self.assertAlmostEqual(min(w, h) * adj / 100000, slope * h, delta=0.01)
            self.assertAlmostEqual(start[0], x + w - slope * h / 2, delta=0.02)
            self.assertAlmostEqual(start[1], y + h / 2, delta=0.02)
            self.assertEqual(start[1], end[1])
            self.assertGreater(end[0], start[0])
        plain = _spec(variant="funnel", nodes=_cycle(3)["nodes"])
        self.assertFalse(_native_routes(self._export(self._render(plain)[0])))

    def test_circle_arrows_are_clockwise_native_tangent_pointers(self) -> None:
        for count in range(3, 7):
            with self.subTest(count=count):
                spec = _cycle(count, variant="circle-arrows", item_style="indexed-card")
                spec["theme"]["palette"] = PALETTE
                root, _ = self._render(spec)
                xml = self._export(root)
                arcs = _native_shapes(xml, "blockArc")
                self.assertEqual(len(arcs), count)
                self.assertEqual(len(_native_shapes(xml, "roundRect")), count)
                self.assertEqual(len(xml.findall(".//a:tailEnd[@type='triangle']", NS)), count)
                cx, cy, radius = _circle(arcs[0])
                for (x, y), (u, v) in _native_routes(xml):
                    dx, dy = (x + u) / 2 - cx, (y + v) / 2 - cy
                    self.assertGreater(dx * (v - y) - dy * (u - x), 0)
                    self.assertAlmostEqual(dx * (u - x) + dy * (v - y), 0, delta=radius * 0.03)
                    self.assertAlmostEqual(math.hypot(dx, dy), radius * 0.855, delta=0.02)

    def test_native_snake_and_staircase_alignment(self) -> None:
        specs = _wave_three()
        root, _ = self._render(specs["color-snake"])
        xml = self._export(root)
        arc, = _native_shapes(xml, "blockArc")
        _, cy, r = _circle(arc)
        guides = {g.get("name"): int(g.get("fmla").split()[1]) for g in arc.findall("a:prstGeom/a:avLst/a:gd", NS)}
        self.assertEqual((guides["adj1"], guides["adj2"]), (270 * ANGLE_UNIT, 90 * ANGLE_UNIT))
        bars = [s for s in _native_shapes(xml, "rect") if s.find("a:solidFill", NS) is not None]
        self.assertEqual(len(bars), 6)
        for i, props in enumerate(bars):
            xf = props.find("a:xfrm", NS)
            y = int(xf.find("a:off", NS).get("y")) / EMU_PER_PX
            h = int(xf.find("a:ext", NS).get("cy")) / EMU_PER_PX
            self.assertAlmostEqual(h, 2 * r * guides["adj3"] / 100000, delta=0.01)
            self.assertAlmostEqual(y if i < 3 else y + h, cy - r if i < 3 else cy + r, delta=0.02)
        xml = self._export(self._render(specs["stairs-front"])[0])
        self.assertEqual(len(_native_shapes(xml, "roundRect")), 10)
        caps = [_circle(s) for s in _native_shapes(xml, "ellipse")[::2]]
        self.assertEqual(len(caps), 5)
        for a, b in zip(caps, caps[1:]):
            self.assertGreater(b[0], a[0])
            self.assertGreater(a[1], b[1])
            self.assertAlmostEqual(a[1] - b[1], caps[0][1] - caps[1][1], delta=0.02)

    def test_waterfall_elbows_and_alternating_candy_card_arms(self) -> None:
        specs = _wave_three()
        xml = self._export(self._render(specs["waterfall"])[0])
        self.assertEqual(len(_native_shapes(xml, "bentConnector3")), 3)
        self.assertEqual(len(xml.findall(".//a:tailEnd[@type='triangle']", NS)), 3)
        for start, first, last, end in _native_routes(xml):
            self.assertLess(start[0], first[0])
            self.assertEqual(first[0], last[0])
            self.assertLess(first[1], last[1])
            self.assertLess(last[0], end[0])
        xml = self._export(self._render(specs["zigzag-vertical"])[0])
        self.assertEqual(len(_native_shapes(xml, "roundRect")), 13)
        self.assertEqual(len(_native_shapes(xml, "ellipse")), 12)
        self.assertEqual(len(_native_shapes(xml, "straightConnector1")), 6)
        for i, (start, end) in enumerate(_native_routes(xml)):
            self.assertEqual(start[1], end[1])
            self.assertEqual(start[0] > end[0], i % 2 == 0)

    def test_card_grid_preserves_native_indicators_and_states(self) -> None:
        root, _ = self._render(_card_grid())
        xml = self._export(root)
        self.assertEqual(len(_native_shapes(xml, "roundRect")), 9)
        self.assertEqual(len(_native_shapes(xml, "ellipse")), 3)
        self.assertEqual(len(xml.findall(".//a:outerShdw", NS)), 6)
        self.assertEqual(len(xml.findall(".//a:custGeom", NS)), 1)
        texts = [t.text for t in xml.findall(".//a:t", NS)]
        for value in ("64%", "21/50", "03", "A"):
            self.assertIn(value, texts)
        arc, = _native_shapes(xml, "blockArc")
        angles = [int(g.get("fmla").split()[1]) for g in arc.findall("a:prstGeom/a:avLst/a:gd", NS)]
        self.assertEqual(angles, [270 * ANGLE_UNIT, round(138.6 * ANGLE_UNIT), 10000])
        bars = [s.find("a:xfrm/a:ext", NS) for s in _native_shapes(xml, "roundRect")]
        widths = [int(t.get("cx")) for t in bars if int(t.get("cy")) <= 10 * EMU_PER_PX]
        self.assertEqual(len(widths), 2)
        self.assertAlmostEqual(min(widths) / max(widths), 0.42, places=4)

    def test_card_overrides_survive_existing_columns_and_new_sequence_tracks(self) -> None:
        for variant in ("banner-columns", "pillar-cards"):
            spec = _columns(variant=variant)
            left, right = spec["columns"]
            left["items"][0].update(item_style="progress-card", value=65)
            left["items"][1].update(item_style="done-list")
            right["items"][0].update(item_style="circular-progress", value=30)
            root, _ = self._render(spec)
            xml = self._export(root)
            self.assertEqual(len(_native_shapes(xml, "blockArc")), 1)
            self.assertEqual(len(xml.findall(".//a:custGeom", NS)), 1)
            self.assertTrue({"65%", "30%"} <= {t.text for t in xml.findall(".//a:t", NS)})
        for variant in ("standard", "color-snake", "stairs-front", "waterfall", "zigzag-vertical"):
            with self.subTest(variant=variant):
                nodes = [dict(id="bar", title="A", item_style="progress-card", value=20, value_label="1/5"),
                         dict(id="ring", title="B", item_style="circular-progress", value=50, value_label="1/2"),
                         dict(id="cap", title="C", item_style="candy-card", body="Details")]
                root, _ = self._render(_spec(nodes=nodes, variant=variant))
                ids = [e.get("id") for e in root.iter() if e.get("id")]
                self.assertEqual(len(ids), len(set(ids)))
                xml = self._export(root, expected_panel_gap=8.49 if variant == "stairs-front" else None)
                self.assertEqual(len(_native_shapes(xml, "blockArc")), 1 + int(variant == "color-snake"))
                self.assertGreaterEqual(len(_native_shapes(xml, "roundRect")), 6)


    def test_progress_endpoints_never_turn_zero_into_a_full_sweep(self) -> None:
        for value in (0, 100):
            with self.subTest(value=value):
                spec = _card_grid()
                spec["nodes"] = [dict(n, value=value, value_label="Custom") for n in spec["nodes"][:2]]
                xml = self._export(self._render(spec)[0])
                self.assertEqual(len(_native_shapes(xml, "blockArc")), int(value > 0))
                self.assertEqual(len(_native_shapes(xml, "roundRect")), 3 + int(value > 0))
                self.assertEqual([t.text for t in xml.findall(".//a:t", NS)].count("Custom"), 2)


    def test_badges_reserve_width_only_on_the_lines_they_share(self) -> None:
        self._prepare_icon(ICON)
        nodes = [dict(id=k, title="A", body="NativeDiagram", icon=ICON) for k in "ab"]
        grid = _spec(kind="grid", frame=[0, 0, 416, 220], columns=2, col_gap=16,
                     nodes=nodes, item_style="badge-card")
        grid["theme"].update(body_size=19, title_size=25)
        root, _ = self._render(grid)
        self._export(root)
        groups = [dict(id=k, title="A", emblem="T", items=[
            dict(id=k + "1", title="试", icon=ICON, badge="01")]) for k in "xy"]
        board = dict(_columns(), columns=groups, frame=[0, 0, 256, 320])
        board["theme"].update(body_size=17, title_size=22)
        root, _ = self._render(board)
        self._export(root)

    def test_rich_compositions_retry_cramped_frames_and_reject_invalid_options(self) -> None:
        for spec in (_cycle(variant="segmented-ring"), _quadrant(variant="quarter-circular"),
                     _compare(), _compare(variant="mirror-bars"), _spec(variant="ascending-steps"),
                     _spec(variant="roadmap")):
            with self.subTest(kind=spec["kind"], variant=spec.get("variant")):
                for i, node in enumerate(spec.get("nodes", []), 1):
                    node["badge"] = f"0{i}"
                spec["frame"] = [60, 60, 20, 10]
                minimum = self._error(spec)["min_required"]
                self.assertGreater(minimum["width"], 20)
                self.assertGreater(minimum["height"], 10)
                spec["frame"][2:] = [minimum["width"], minimum["height"]]
                self._render(spec)

        sides = _compare()["sides"]
        for spec in (_compare(sides=sides[:1]), _compare(sides=[sides[0]] * 2), _compare(center_label=" "),
                     _compare(sides=[sides[0], dict(sides[1], items=[])]),
                     _cycle(variant="segmented-ring", connector="arrow"), _quadrant(variant="circle"),
                     _spec(variant="roadmap", direction="switchback"), _spec(id="flow--shadow"),
                     _spec(variant="ascending-steps", direction="vertical"),
                     _spec(variant="ascending-steps", nodes=_cycle(8)["nodes"]),
                     _spec(variant="roadmap", nodes=[dict(id="a", title="A")])):
            with self.subTest(spec=spec):
                self._error(spec)
        for value in ([], "capsule", ["unknown"], [None]):
            self._error(_spec(kind="hierarchy", edges=[["start", "review"], ["review", "end"]], level_styles=value))
        for value in (None, [], "red", PALETTE[:1], PALETTE * 3, ["#112233", "#bad"], [0, "#123456"]):
            self._error(_spec(theme=dict(_spec()["theme"], palette=value)))
        for value in (0, 1, None, "true"):
            self._error(_spec(theme=dict(_spec()["theme"], shadow=value)))

    def test_new_kinds_fail_closed_and_retry_at_reported_size(self) -> None:
        for spec in (_swimlane(), _swimlane(direction="vertical"), _cycle(), _cycle(6, variant="radial"),
                     _quadrant(), _pyramid(), _pyramid(direction="down", label_mode="inside")):
            with self.subTest(kind=spec["kind"], direction=spec.get("direction"), variant=spec.get("variant")):
                spec["frame"] = [60, 60, 20, 10]
                required = self._error(spec)["min_required"]
                self.assertGreater(required["width"], 20)
                self.assertGreater(required["height"], 10)
                spec["frame"][2:] = [required["width"], required["height"]]
                root, _ = self._render(spec)
                self.assertEqual({float(e.get("font-size")) for e in root.iter() if e.get("font-size")}, {18, 24}
                                 if spec["kind"] in ("quadrant", "pyramid") else {24})

    def test_new_kinds_reject_incomplete_or_ambiguous_inputs(self) -> None:
        no_hub = _cycle(variant="radial")
        del no_hub["center"]
        malformed = [_swimlane(lanes=[]), _swimlane(lanes=[{"id": "a", "label": "A"}] * 2),
                     _swimlane(edges=[["w", "x"], ["x", "w"]]), _swimlane(edges=[["w", "missing"]]),
                     _cycle(2), no_hub, _cycle(connector="inward"), _cycle(center=None),
                     _quadrant(quadrants=[]), _quadrant(axes={"arrows": 1}), _quadrant(axes={"x": "X"}),
                     _pyramid(tiers=[]), _pyramid(nodes=[]), _pyramid(apex="round"), _pyramid(direction="left")]
        for attr in (dict(lane="other"), dict(stage=1), dict(stage=-1), dict(stage=True)):
            spec = _swimlane()
            spec["nodes"][0].update(attr)
            malformed.append(spec)
        for attr in (dict(position="top-left"), dict(items=["A", 1])):
            spec = _quadrant()
            for item in spec["quadrants"]:
                item.update(attr)
            malformed.append(spec)
        for spec in malformed:
            with self.subTest(spec=spec):
                self._error(spec)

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
                if len(changes.get("nodes", [])) == 1:
                    changes["nodes"].append(dict(id="peer", title="B"))
                self._error(_spec(**changes))
        code, out, err = _invoke("render", "--input", "-", stdin="{")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(json.loads(err)["issues"])
        for raw in ('{"id":"once","id":"twice"}', '{"gap":NaN}', '{"gap":1e999}'):
            code, out, err = _invoke("render", "--input", "-", stdin=raw)
            self.assertEqual((code, out), (2, ""))
            self.assertTrue(json.loads(err)["issues"])

    def test_fixed_slots_reject_unrendered_progress_and_state_fields(self) -> None:
        nodes = [dict(id=k, title=k, value=75, value_label="9/12") for k in "ABC"]
        for variant in ("roadmap", "ascending-steps", "zigzag-diamonds", "winding-road", "ribbon-overlap"):
            with self.subTest(variant=variant):
                self._error(_spec(variant=variant, item_style="progress-card", nodes=nodes))
                case = _spec(variant=variant)
                case["nodes"][0].update(item_style="done-list", done=False)
                self._error(case)
        for field in ({"value": 0}, {"value_label": "A"}, {"done": False}):
            for spec in (_spec(), _pyramid(), _cycle(variant="segmented-ring"),
                         _quadrant(variant="quarter-circular")):
                with self.subTest(kind=spec["kind"], field=field):
                    spec.get("nodes", spec.get("quadrants"))[0].update(field)
                    self.assertIn(next(iter(field)), self._error(spec)["issues"][0]["message"])
        fixtures = _wave_three()
        dag = _wave_four()["dagre-flow"]
        for spec, slot in ((fixtures["architecture"], fixtures["architecture"]["layers"][0]),
                           (fixtures["mindmap"], fixtures["mindmap"]["tree"]),
                           (fixtures["circle-arrows"], fixtures["circle-arrows"]["center"]),
                           (dag, dag["nodes"][1])):
            slot.update(item_style="progress-card", value=10)
            self._error(spec)
        nodes = [dict(n, body="Detail") for n in nodes]
        funnel, _ = self._render(_spec(variant="funnel", item_style="progress-card", nodes=nodes))
        self.assertEqual([t.text for t in funnel.iter("text")].count("9/12"), 3)

    def test_frame_extents_respect_powerpoint_page_limit(self) -> None:
        nodes = [dict(id=k, title=k) for k in "ab"]
        for x, y in ((1e9, 0), (4876.001, 0), (0, 5226.001)):
            with self.subTest(x=x, y=y):
                case = _spec(frame=[x, y, 500, 150], nodes=nodes)
                self.assertIn("PowerPoint", self._error(case)["issues"][0]["message"])
        self._render(_spec(frame=[4876, 5226, 500, 150], nodes=nodes))

    def test_fixed_layouts_render_like_their_declared_style_defaults(self) -> None:
        schema = json.loads(_invoke("describe")[1])
        tracks = ("roadmap", "ascending-steps", "zigzag-diamonds", "winding-road", "ribbon-overlap")
        fixtures = [
            *(_spec(variant=name, nodes=_cycle(4)["nodes"]) for name in tracks),
            _cycle(4, variant="segmented-ring"), _cycle(4, variant="segmented-ring", label_mode="inside"),
            _quadrant(variant="quarter-circular"), _pyramid(), _pyramid(label_mode="inside"),
            _wave_three()["architecture"],
            *(_compare(variant=name) for name in ("mirror-bars", "opposing-arrows", "venn")),
        ]
        for spec in fixtures:
            kind, variant = spec["kind"], spec.get("variant")
            with self.subTest(kind=kind, variant=variant, mode=spec.get("label_mode")):
                details = schema[kind][variant] if variant else schema[kind]
                default = details["default_item_style"]
                self.assertNotIn("item_style", details["required"])
                spec.pop("item_style")
                code, svg, err = _invoke("render", "--input", "-", stdin=json.dumps(spec))
                self.assertEqual((code, err), (0, ""))
                explicit = dict(spec, item_style=default)
                self.assertEqual(_invoke("render", "--input", "-", stdin=json.dumps(explicit)), (0, svg, ""))
        self.assertEqual(schema["cycle"]["segmented-ring"]["default_item_style"], "minimal-line")
        self.assertEqual(schema["hierarchy"]["architecture"]["default_item_style"], "card")
        stack = _wave_three()["architecture"]
        stack["layers"][0]["children"][0]["item_style"] = "pill"
        stack.pop("item_style")
        styles = {n.id: n.item_style for n in diagram_fragment_svg.parse_spec(stack).nodes}
        self.assertEqual((styles["web"], styles["app"]), ("pill", "card"))

    def test_describe_and_missing_style_errors_agree_for_every_variant(self) -> None:
        schema = json.loads(_invoke("describe")[1])
        for kind in diagram_fragment_svg.INPUTS:
            section = schema[kind]
            for variant in section.get("variant", [None]):
                with self.subTest(kind=kind, variant=variant):
                    details = section[variant] if variant else section
                    required = "item_style" in details["required"]
                    self.assertEqual(required, "default_item_style" not in details)
                    if required:
                        spec = _spec(kind=kind)
                        del spec["nodes"], spec["item_style"]
                        if variant:
                            spec["variant"] = variant
                        message = self._error(spec)["issues"][0]["message"]
                        style = details.get("item_style", schema["item_style"])[0]
                        self.assertIn(f'Try "item_style": "{style}"', message)
        interlock = _spec(connector="interlock")
        del interlock["item_style"]
        self.assertIn('"chevron"', self._error(interlock)["issues"][0]["message"])
        self._render(dict(interlock, item_style="chevron"))
        self._error(_pyramid(item_style=None))

    def test_describe_exposes_variant_specific_options_and_defaults(self) -> None:
        schema = json.loads(_invoke("describe")[1])
        standard = schema["sequence"]["standard"]
        self.assertEqual(standard["default_connector"], "arrow")
        self.assertIn("interlock", standard["connector"])
        roadmap = schema["sequence"]["roadmap"]
        self.assertEqual((roadmap["default_connector"], roadmap["connector"]), ("none", ["none"]))
        self.assertNotIn("progress-card", roadmap["item_style"])
        self.assertNotIn("sizing", roadmap["fields"])
        self.assertEqual((roadmap["min_nodes"], roadmap["max_nodes"]), (2, 8))
        self._error(_spec(variant="roadmap", connector="arrow"))
        self._error(_spec(variant="roadmap", sizing="equal"))
        self.assertEqual(schema["hierarchy"]["mindmap"]["direction"], ["left-right"])
        self.assertEqual(schema["hierarchy"]["architecture"]["connector"], ["none"])
        for variant in ("network", "dagre-flow"):
            graph = schema["relation"][variant]
            self.assertEqual(graph["node_required"], ["id", "title"])
            self.assertNotIn("connector", graph["fields"])
            self.assertEqual("direction" in graph["fields"], variant == "dagre-flow")
            spec = _wave_four()[variant]
            spec["nodes"][0]["body"] = spec["nodes"][0].pop("title")
            self.assertIn("title", self._error(spec)["issues"][0]["message"])

    def test_structural_relationships_require_at_least_two_nodes(self) -> None:
        node = dict(id="A", title="A")
        tree = _spec(kind="hierarchy", tree=node)
        del tree["nodes"]
        lane = _swimlane(lanes=[dict(id="L", label="Lane")], nodes=[dict(node, lane="L")], edges=[])
        for case in (_spec(nodes=[node]), _spec(kind="hierarchy", nodes=[node], edges=[]), tree, lane):
            with self.subTest(case=case):
                self.assertIn("at least 2", self._error(case)["issues"][0]["message"])
        lane["nodes"].append(dict(id="B", title="B", lane="L"))
        lane["edges"] = [["A", "B"]]
        self._render(lane)

    def test_blank_paragraphs_are_rejected_before_drawingml_export(self) -> None:
        for value in ("A\n\nB", "甲\n \n乙", "\nA", "A\n", "A\r\n\r\nB"):
            with self.subTest(value=value):
                spec = _spec(nodes=[dict(id="A", title=value), dict(id="B", title="B")])
                self.assertIn("blank lines", self._error(spec)["issues"][0]["message"])
        spec = _spec(nodes=[dict(id="A", title="A\nB"), dict(id="B", title="甲\n乙")])
        self.assertEqual(len(self._export(self._render(spec)[0]).findall(".//a:br", NS)), 2)

    def test_waterfall_arrow_clears_medallion_even_if_drop_is_corrupted(self) -> None:
        from diagram_layout import waterfall

        spec = _spec(variant="waterfall", item_style="ribbon-step", nodes=[dict(id=k, title=k) for k in "ABC"])
        code, svg, err = _invoke("render", "--input", "-", stdin=json.dumps(spec))
        self.assertEqual(code, 0, err)
        root = ET.fromstring(svg)
        for i, route in enumerate(_native_routes(self._export(root)), 2):
            rim = root.find(f"./g[@id='flow--node-{i}']/circle")
            cx, cy, radius = (float(rim.get(k)) for k in ("cx", "cy", "r"))
            self.assertAlmostEqual(route[-1][0], cx - radius, delta=0.02)
            self.assertAlmostEqual(route[-1][1], cy, delta=0.02)

        drop = waterfall._drop

        def buried(a, b):
            route = drop(a, b)
            route[-1] = b.seal_circle()[0]
            return route

        with patch.object(waterfall, "_drop", buried):
            self.assertIn("arrowhead obscured", str(self._error(spec)["issues"]))

    def test_native_ports_hit_notches_rounded_badge_panels_and_offset_ribbons(self) -> None:
        spec = _spec(kind="relation", variant="dagre-flow", item_style="chevron",
                     nodes=[dict(id=k, title=k) for k in "ABC"], edges=[["A", "B"], ["B", "C"]])
        spec["theme"].update(title_size=20, body_size=16)
        root, summary = self._render(spec)
        for key, route in zip("BC", _native_routes(self._export(root))):
            self.assertAlmostEqual(route[-1][0], _boxes(summary)[key][0] + 16, delta=0.02)

        ring = _spec(kind="cycle", variant="ring", item_style="badge-card",
                     nodes=[dict(id=k, title=k, body="x\ny") for k in "ABCD"])
        root, _ = self._render(ring)
        for i, route in zip((2, 3, 4, 1), _native_routes(self._export(root))):
            node = root.find(f"./g[@id='flow--node-{i}']")
            cx, cy, r = (float(node.find("circle").get(k)) for k in ("cx", "cy", "r"))
            x, y, w, h, radius = (float(node.find("rect").get(k)) for k in ("x", "y", "width", "height", "rx"))
            tx, ty = route[-1]
            dx = max(0, abs(tx - x - w / 2) - w / 2 + radius)
            dy = max(0, abs(ty - y - h / 2) - h / 2 + radius)
            distance = min(math.hypot(tx - cx, ty - cy) - r, math.hypot(dx, dy) - radius - 0.5)
            self.assertAlmostEqual(distance, 0, delta=0.03)

        tree = _spec(kind="hierarchy", direction="left-right", connector="elbow-arrow", edges=[["A", "B"]],
                     nodes=[dict(id="A", title="A"),
                            dict(id="B", title="B", body="x\ny\nz", item_style="ribbon-step", badge="02")])
        root, _ = self._render(tree)
        route, = _native_routes(self._export(root))
        panel = root.find("./g[@id='flow--node-2']/rect")
        self.assertAlmostEqual(route[-1][0], float(panel.get("x")) - 0.5, delta=0.02)

    def test_dagre_fan_in_reserves_projected_arrow_envelopes(self) -> None:
        from diagram_layout import dagre_flow
        from diagram_layout.geometry import ARROW_CLEARANCE

        spec = _spec(kind="relation", variant="dagre-flow", frame=[0, 0, 900, 480],
                     nodes=[dict(id=k, title=k) for k in "ABCDEFG"], edges=[[k, "G"] for k in "ABCDEF"])
        spec["theme"].update(title_size=20, body_size=16)
        for direction, axis, width, height in (("left-right", 1, 900, 480), ("top-down", 0, 960, 480)):
            with self.subTest(direction=direction):
                graph = dict(spec, direction=direction, frame=[0, 0, width, height])
                root, summary = self._render(graph)
                self.assertGreaterEqual(_boxes(summary)["G"][axis + 2], 6 * ARROW_CLEARANCE)
                tips = sorted(r[-1][axis] for r in _native_routes(self._export(root)))
                self.assertEqual(len(tips), 6)
                self.assertGreaterEqual(min(b - a for a, b in zip(tips, tips[1:])), ARROW_CLEARANCE - 0.02)

        project = dagre_flow.projected_route

        def crowded(route):
            points = project(route)
            for i in (-1, -2):
                x, y = points[i]
                points[i] = (x, 240 + (y - 240) / 2)
            return points

        with patch.object(dagre_flow, "projected_route", crowded):
            self.assertIn("Overlapping flow arrowheads", str(self._error(spec)["issues"]))

    def test_dagre_decision_miters_stay_inside_the_frame(self) -> None:
        spec = _spec(kind="relation", variant="dagre-flow", frame=[0, 0, 900, 480],
                     nodes=[dict(id=k, title=k, shape="diamond") for k in "ABC"], edges=[["A", "B"], ["B", "C"]])
        for direction in ("left-right", "top-down"):
            with self.subTest(direction=direction):
                root, _ = self._render(dict(spec, direction=direction))
                gates = _native_shapes(self._export(root), "diamond")
                self.assertEqual(len(gates), 3)
                for gate in gates:
                    x, y, w, h = _native_box(gate)
                    half = int(gate.find("a:ln", NS).get("w")) / (2 * EMU_PER_PX)
                    dx, dy = half * math.hypot(w, h) / h, half * math.hypot(w, h) / w
                    self.assertTrue(dx <= x and x + w + dx <= 900)
                    self.assertTrue(dy <= y and y + h + dy <= 480)

    def test_recall_english_and_chinese_intents(self) -> None:
        cases = (
            ("sequence", "funnel", "conversion funnel", "销售转化漏斗"),
            ("sequence", "roadmap", "project milestones", "里程碑时间线"),
            ("sequence", "winding-road", "winding road", "公路"),
            ("sequence", "stairs-front", "stairs", "阶梯"),
            ("sequence", "cylinders-3d", "cylinders", "圆柱"),
            ("sequence", "mountain", "peaks", "山峰"),
            ("hierarchy", "architecture", "layered architecture", "系统分层架构"),
            ("hierarchy", "mindmap", "mind map", "思维导图"),
            ("columns", "banner-columns", "SWOT", "四列"),
            ("compare", "paired-cards", "pros/cons", "优缺点对比"),
            ("compare", "venn", "intersection", "韦恩图交集"),
            ("relation", "network", "network", "关系网"),
            ("relation", "dagre-flow", "branching flowchart", "分支流程图"),
            ("wordcloud", None, "word cloud", "词云"),
            ("swimlane", None, "team handoffs", "泳道"),
            ("pyramid", None, "tiers", "金字塔"),
            ("quadrant", "grid", "quadrants", "象限"),
            ("quadrant", "grid", "matrix", "矩阵"),
            ("cycle", "circle-arrows", "feedback loop", "循环"),
        )
        for kind, variant, english, chinese in cases:
            for tag in (english, chinese):
                with self.subTest(tag=tag):
                    code, out, err = _invoke("recall", "--tag", tag)
                    self.assertEqual((code, err), (0, ""))
                    match = json.loads(out)["matches"][0]
                    self.assertEqual((match["kind"], match["variant"]), (kind, variant))
                    self.assertEqual(match["describe_cmd"], f"diagram_fragment_svg.py describe {kind}")
                    self.assertTrue(match["summary"])

    def test_recall_prefers_block_arc_loops_and_preserves_explicit_ring(self) -> None:
        for tag in ("五步闭环", "治理闭环", "闭环", "循环", "飞轮", "cycle", "loop", "flywheel",
                    "closed loop cycle", "governance loop"):
            with self.subTest(tag=tag):
                code, out, err = _invoke("recall", "--tag", tag)
                self.assertEqual((code, err), (0, ""))
                matches = json.loads(out)["matches"]
                self.assertEqual([m["variant"] for m in matches[:3]], ["circle-arrows", "segmented-ring", "ring"])
        for tag in ("ring", "cycle/ring"):
            with self.subTest(tag=tag):
                code, out, err = _invoke("recall", "--tag", tag, "--limit", "1")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(json.loads(out)["matches"][0]["variant"], "ring")

    def test_recall_covers_all_structures_and_styles(self) -> None:
        from diagram_layout import capabilities

        for kind in capabilities.INPUTS:
            for variant in capabilities.VARIANTS.get(kind, ("",)):
                tag = f"{kind}/{variant}" if variant else kind
                with self.subTest(tag=tag):
                    code, out, err = _invoke("recall", "--tag", tag, "--limit", "1")
                    self.assertEqual((code, err), (0, ""))
                    match, = json.loads(out)["matches"]
                    self.assertEqual((match["kind"], match["variant"]), (kind, variant or None))
                    allowed = capabilities.capability(kind, variant).styles
                    self.assertTrue(set(match["recommended_item_styles"]).issubset(allowed))
        aliases = {"progress-card": ("progress", "进度"), "done-list": ("checklist", "清单")}
        for style in capabilities.STYLES:
            for tag in (style, *aliases.get(style, ())):
                with self.subTest(tag=tag):
                    code, out, err = _invoke("recall", "--tag", tag)
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(json.loads(out)["matches"][0]["recommended_item_styles"][0], style)

    def test_recall_avoids_default_accent_stripe_styles_unless_requested(self) -> None:
        for tag, expected in (("swimlane", ("swimlane", None)), ("泳道", ("swimlane", None)),
                              ("matrix", ("quadrant", "grid")), ("矩阵", ("quadrant", "grid"))):
            with self.subTest(tag=tag):
                code, out, err = _invoke("recall", "--tag", tag, "--limit", "1")
                self.assertEqual((code, err), (0, ""))
                match, = json.loads(out)["matches"]
                self.assertEqual((match["kind"], match["variant"]), expected)
                self.assertEqual(match["recommended_item_styles"], [])
        code, out, err = _invoke("recall", "--tag", "泳道", "--tag", "极简", "--limit", "1")
        self.assertEqual((code, err), (0, ""))
        match, = json.loads(out)["matches"]
        self.assertEqual(match["kind"], "swimlane")
        self.assertEqual(match["recommended_item_styles"], ["minimal-line"])

    def test_recall_accepts_positional_phrases_and_mixed_tags(self) -> None:
        phrase = "flywheel 飞轮 循环"
        self.assertEqual(_invoke("recall", phrase), _invoke("recall", "--tag", phrase))
        expected = _invoke("recall", "--tag", "cycle", "--tag", "辐射", "--tag", "hub", "--limit", "1")
        self.assertEqual(json.loads(expected[1])["matches"][0]["variant"], "radial")
        for tags in (("cycle", "辐射", "hub"), ("cycle", "--tag", "辐射", "hub"),
                     ("--tag", "cycle", "辐射", "--tag", "hub")):
            self.assertEqual(_invoke("recall", *tags, "--limit", "1"), expected)

    def test_recall_requires_tags_and_rejects_unknown_options(self) -> None:
        for args, message in ((["recall"], "--tag"), (["recall", "cycle", "--typo"], "--typo"),
                              (["render", "--input", "-", "extra"], "extra")):
            err = io.StringIO()
            with redirect_stderr(err), self.assertRaises(SystemExit) as caught:
                diagram_fragment_svg.main(args)
            self.assertEqual(caught.exception.code, 2)
            self.assertIn(message, err.getvalue())

    def test_recall_combines_distinct_tags_and_handles_empty_results(self) -> None:
        args = ("recall", "--tag", "cycle", "--tag", "辐射", "--limit", "2")
        code, out, err = _invoke(*args)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([m["variant"] for m in json.loads(out)["matches"]], ["radial", "circle-arrows"])
        self.assertEqual(_invoke(*args, "--tag", "ＣＹＣＬＥ"), (code, out, err))
        self.assertEqual(json.loads(_invoke("recall", "--tag", "engineering")[1]), {"matches": []})
        for options in (("--tag", " "), ("--tag", "cycle", "--limit", "0")):
            code, out, err = _invoke("recall", *options)
            self.assertEqual((code, out), (2, ""))
            self.assertTrue(json.loads(err)["issues"])

    def test_zero_width_words_fail_before_scaling_or_native_frame_emission(self) -> None:
        spec = _spec(kind="wordcloud", words=[{"text": "\u00ad", "weight": 1}] * 6)
        del spec["nodes"]
        for frame in ([0, 0, 1, 1], spec["frame"]):
            with self.subTest(frame=frame):
                spec["frame"] = frame
                diagnostic = self._error(spec)
                self.assertIn("word-1", diagnostic["issues"][0]["message"])
                self.assertEqual(diagnostic["issues"][0]["nodes"], ["word-1"])
                self.assertIn("width", diagnostic["issues"][0]["message"])
        with patch("diagram_layout.measure.measure_text", return_value=0.004):
            self.assertIn("word-1", str(self._error(spec)["issues"]))

    def test_wordcloud_indistinguishable_float_weights_use_the_midpoint(self) -> None:
        words = [dict(text=k, weight=9007199254740993 if k == "A" else 9007199254740992.0) for k in "ABCDEF"]
        spec = _spec(kind="wordcloud", words=words)
        del spec["nodes"]
        root, _ = self._render(spec)
        self.assertEqual([el.text for el in root.iter("text")], list("ABCDEF"))
        sizes = {float(el.get("font-size", root.get("font-size"))) for el in root.iter("text")}
        self.assertEqual(sizes, {45})
        self._export(root)

    def test_verifier_detects_loss_before_measurement_and_after_painting(self) -> None:
        spec = _spec(nodes=[dict(id=k, title=k, value=75, value_label="9/12") for k in "ABC"],
                     item_style="progress-card")
        parse = diagram_fragment_svg.parse_spec

        def corrupt(raw):
            parsed = parse(raw)
            parsed.nodes[1].value = 0
            return parsed

        with patch.object(diagram_fragment_svg, "parse_spec", corrupt):
            self.assertIn("value", str(self._error(spec)["issues"]))
        paint = diagram_fragment_svg.items.render
        with patch.object(diagram_fragment_svg.items, "render",
                          lambda *args: paint(*args).replace("9/12", "9", 1)):
            self.assertIn("9/12", str(self._error(spec)["issues"]))
        with patch.object(diagram_fragment_svg.items, "render",
                          lambda *args: paint(*args).replace(">A</text>", ">A</text><text>A</text>", 1)):
            self.assertIn("Duplicate", str(self._error(spec)["issues"]))
        checklist = _spec(item_style="done-list", nodes=[dict(id=k, title=k, done=True) for k in "ab"])
        with patch("diagram_layout.item_cards._check"):
            self.assertIn("done", str(self._error(checklist)["issues"]))

    def test_equal_wording_with_different_hard_breaks_survives_soft_wraps(self) -> None:
        spec = _spec(sizing="equal", frame=[0, 0, 160, 580],
                     nodes=[dict(id="a", title="甲乙\n丙丁戊", body="甲\n乙丙\n丁戊"), dict(id="b", title="完")])
        spec["theme"].update(title_size=32, body_size=14)
        root, _ = self._render(spec)
        xml = self._export(root, expected_readability="readability_small_text_ratio")
        self.assertEqual(len(xml.findall(".//a:br", NS)), 6)
        paint = diagram_fragment_svg.items.render
        with patch.object(diagram_fragment_svg.items, "render",
                          lambda *args: paint(*args).replace(" dy=", " data-dy=")):
            self.assertIn("line breaks", str(self._error(spec)["issues"]))
        with patch.object(diagram_fragment_svg.items, "render",
                          lambda *args: paint(*args).replace(' data-paragraph-soft-break="0"', "", 1)):
            self.assertIn("line breaks", str(self._error(spec)["issues"]))

    def test_funnel_keeps_one_alt_per_stage_and_rejects_subpixel_progress_loss(self) -> None:
        spec = _spec(variant="funnel", nodes=[dict(id=k, title=k, body="Detail", alt=k) for k in "ABC"])
        root, _ = self._render(spec)
        self.assertEqual([el.get("data-pptx-alt") for el in root.iter() if el.get("data-pptx-alt")], list("ABC"))
        spec = _spec(item_style="progress-card", frame=[0, 0, 350, 190],
                     nodes=[dict(id=k, title=k, value=0.001, value_label="small") for k in "AB"])
        self.assertIn("indicator", str(self._error(spec)["issues"]))

    def test_host_stroke_width_cannot_expand_card_borders(self) -> None:
        spec = _spec(nodes=[dict(id=k, title=k) for k in "ab"], connector="none", gap=1)
        root, _ = self._render(spec)
        self.assertEqual((root.get("stroke"), root.get("stroke-width")), ("none", "1"))
        host = ET.Element("g", id="stage", **{"data-pptx-bounds": "0 0 1280 720", "stroke-width": "12"})
        host.append(root)
        xml = self._export(host, expected_panel_gap=2.0)
        self.assertEqual([int(p.find("a:ln", NS).get("w")) for p in _native_shapes(xml, "roundRect")],
                         [EMU_PER_PX, EMU_PER_PX])

    def test_borderless_structures_tint_the_canvas_without_a_palette(self) -> None:
        from diagram_layout.colors import surface

        for style in ("chevron", "homePlate", "pyramid"):
            with self.subTest(style=style):
                nodes = [dict(id=k, title=k) for k in "ABC"]
                nodes[1]["fill"] = "#112233"
                spec = (_pyramid(nodes=nodes) if style == "pyramid" else
                        _spec(item_style=style, connector="interlock", nodes=nodes))
                root, _ = self._render(spec)
                preset = "trapezoid" if style == "pyramid" else style
                theme = spec["theme"]
                tint = surface(theme["accent"], theme["surface"])
                self.assertNotEqual(tint, theme["surface"])
                painted = root.findall(f".//g[@data-pptx-prst='{preset}']")
                self.assertEqual([s.get("fill") for s in painted], [tint, "#112233", tint])

    def test_retry_sizes_are_verified_with_labels_and_reflow(self) -> None:
        nodes = [dict(id=k, title=k) for k in "ABCDEFG"]
        dag = _spec(kind="relation", variant="dagre-flow", nodes=nodes[:4],
                    edges=[{"from": "A", "to": k, "label": "OK"} for k in "BCD"])
        star = _spec(kind="relation", variant="network", nodes=nodes,
                     edges=[["A", k] for k in "BCDEFG"])
        cans = _spec(variant="cylinders-3d", nodes=nodes[:3])
        for spec in (dag, star, cans):
            with self.subTest(variant=spec["variant"]):
                spec["theme"].update(title_size=20, body_size=80 if spec is cans else 16)
                spec["frame"] = [0, 0, 120, 100]
                required = self._error(spec)["min_required"]
                self.assertTrue(all(type(v) is int and v > 0 for v in required.values()))
                spec["frame"][2:] = [required["width"], required["height"]]
                root, _ = self._render(spec)
                if spec is dag:
                    self.assertEqual([el.text for el in root.iter("text")].count("OK"), 3)
        dag["frame"] = [5256, 5276, 120, 100]
        failure = self._error(dag)
        self.assertEqual(failure["min_required"], dict(width=None, height=None))
        self.assertIn("No verified retry", str(failure["issues"]))

    def test_tiny_progress_fill_remains_a_native_round_rect(self) -> None:
        spec = _spec(item_style="progress-card", sizing="equal", frame=[0, 0, 350, 140],
                     nodes=[dict(id=k, title=k, value=3) for k in "ab"])
        code, svg, err = _invoke("render", "--input", "-", stdin=json.dumps(spec))
        self.assertEqual(code, 0, err)
        root = ET.fromstring(svg)
        self.assertEqual(len(root.findall(".//rect[@width='3.75'][@rx='1.87']")), 2)
        for bar in root.findall(".//rect[@rx]"):
            self.assertLessEqual(2 * float(bar.get("rx")), min(float(bar.get(k)) for k in ("width", "height")))
        self.assertEqual(len(_native_shapes(self._export(root), "roundRect")), 6)

    def test_underline_rule_is_part_of_the_measured_frame(self) -> None:
        spec = _spec(item_style="underline", frame=[0, 0, 400, 33], nodes=[dict(id=k, title=k) for k in "AB"])
        spec["theme"].update(title_size=24, body_size=2)
        size = self._error(spec)["min_required"]
        self.assertGreater(size["height"], 33)
        spec["frame"][2:] = [size["width"], size["height"]]
        root, _ = self._render(spec)
        bars = root.findall(".//rect[@height='3']")
        self.assertEqual(len(bars), 2)
        self.assertTrue(all(float(b.get("y")) + 3 <= size["height"] for b in bars))

    def test_multi_parent_inherits_first_incoming_branch_before_direct_root(self) -> None:
        spec = _spec(kind="hierarchy", nodes=[dict(id=k, title=k) for k in "ABC"],
                     edges=[["A", "B"], ["B", "C"], ["A", "C"]])
        spec["theme"]["palette"] = ["#112233", "#223344"]
        parsed = diagram_fragment_svg.parse_spec(spec)
        self.assertEqual([n.accent for n in parsed.nodes[1:]], ["#112233", "#112233"])
        self._render(spec)

    def test_indexed_tracks_emit_exactly_one_index_per_node(self) -> None:
        for variant in ("color-snake", "stairs-front", "zigzag-vertical", "cylinders-3d"):
            with self.subTest(variant=variant):
                spec = _spec(variant=variant, item_style="indexed-card", nodes=[dict(id=k, title=k) for k in "ABC"])
                root, _ = self._render(spec)
                self.assertCountEqual([t.text for t in root.iter("text")], ["01", "02", "03", "A", "B", "C"])

    def test_top_rule_and_left_accent_support_open_none_fill_without_backplate_rects(self) -> None:
        for style in ("top-rule", "left-accent"):
            with self.subTest(style=style):
                spec = _spec(
                    item_style=style,
                    frame=[0, 0, 900, 180],
                    nodes=[dict(id=k, title=f"Step {k}", body="Open prose", fill="none") for k in "ABC"],
                )
                root, _ = self._render(spec)
                rects = root.findall(".//rect")
                # Exactly one accent stripe per node — zero background box rects
                self.assertEqual(len(rects), 3)
                for rect in rects:
                    self.assertNotEqual(rect.get("fill"), "none")
                    w, h = float(rect.get("width")), float(rect.get("height"))
                    self.assertLessEqual(min(w, h), 8.0)
                # Frameless top-rule/left-accent connectors must not snap onto the 4px stripe.
                for cxn in root.findall(".//*[@data-pptx-object='connector']"):
                    self.assertIsNone(cxn.get("data-pptx-start-shape-id"))
                    self.assertIsNone(cxn.get("data-pptx-end-shape-id"))
                # Verify real DrawingML export contains no solid backplate fill for open nodes.
                xml = self._export(root)
                self.assertEqual(len(xml.findall(".//{*}cxnSp/{*}nvCxnSpPr/{*}cNvCxnSpPr/{*}stCxn")), 0)
                self.assertEqual(len(xml.findall(".//{*}cxnSp/{*}nvCxnSpPr/{*}cNvCxnSpPr/{*}endCxn")), 0)

    def test_fill_none_rejected_cleanly_on_solid_structural_and_pyramid_variants(self) -> None:
        from diagram_layout.spec import parse_spec

        for kwargs in (
            dict(kind="sequence", variant="zigzag-diamonds", item_style="top-rule"),
            dict(kind="sequence", variant="roadmap", item_style="top-rule"),
            dict(kind="sequence", variant="ascending-steps", item_style="left-accent"),
            dict(kind="pyramid", item_style="top-rule"),
        ):
            with self.subTest(**kwargs):
                raw = _spec(
                    **kwargs,
                    nodes=[dict(id=k, title=f"Step {k}", body="Copy", fill="none") for k in "ABC"],
                )
                if kwargs["kind"] == "pyramid":
                    raw.pop("variant", None)
                with self.assertRaisesRegex(ValueError, "fill: 'none' requires"):
                    parse_spec(raw)
