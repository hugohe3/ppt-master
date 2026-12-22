#!/usr/bin/env python3
"""PPT Master - Mermaid compiler regression tests

Usage:
    python3 -m unittest tests.test_mermaid_to_svg
Examples:
    python3 -m unittest tests.test_mermaid_to_svg.MermaidTests
Dependencies:
    Standard library and local PPT Master modules.
"""

from __future__ import annotations

import io
import json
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

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import mermaid_to_svg as cli  # noqa: E402
import pptx_delivery_check  # noqa: E402
from finalize_svg import finalize_project  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx import create_pptx_with_native_svg  # noqa: E402
from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes  # noqa: E402
from svg_xml import SVG_NS, reject_fragment_stubs  # noqa: E402

FLOW = r'''flowchart LR
%% Cluster and quoted labels
subgraph edge [入口]
A["Hello & 你好<br/>API"]:::hot --> B(Proxy)
end
B -->|route| C{Valid?}
subgraph svc [Services]
D([Accept]) -.-> E[(Data)]
F((Stop)) -.- G{{Audit}}
end
C -- yes --> D
C ==> F
E --- H[/Output/]
G <--> I[[Review\nqueue]]
classDef hot fill:#fee,stroke:#A12424,color:#651122
class H,I hot'''
SEQUENCE = """sequenceDiagram
actor A as 用户
participant B as Shop
A->>+B: Buy
loop Verify
B->>B: Check stock
B->>C: Authorize
C-->>B: Result
end
alt Approved
Note over A,B: Paid
B-->>-A: Accepted
else Failed
Note right of C: Declined
B--xA: Error
end
opt Retry
activate B
A->B: Retry
Note left of A: Try again
B-->A: Logged
B-xC: Cancel
deactivate B
end"""
STATE = '''stateDiagram-v2
[*] --> Idle
state "Working" as Active
Idle --> Active : start
state Active {
[*] --> Packing
Packing : check goods
Packing --> Sent : ready
Sent --> [*]
}
Active --> Done : finish
Done --> [*]'''
NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}


def _stub(code, key="diagram"):
    spec = escape(json.dumps({"code": code}, ensure_ascii=False))
    return (f'<g id="{key}" data-pptx-bounds="60 60 1160 600" data-pptx-mermaid="1">'
            f'<metadata type="application/json">{spec}</metadata></g>')


def _page(body):
    return (f'<svg xmlns="{SVG_NS}" lang="en-US" viewBox="0 0 1280 720" data-pptx-page-role="content">'
            f'<!-- preserve 中文 -->\r\n{body}\r\n</svg>').encode()


class MermaidTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        self.page = self.project / "svg_output" / "01.svg"
        self.page.parent.mkdir()

    def _run(self, *args, stdin="", status=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch.object(cli, "read_utf8_stdin", return_value=stdin):
            self.assertEqual(cli.main(list(map(str, args))), status, err.getvalue())
        if status:
            self.assertFalse(out.getvalue())
            return json.loads(err.getvalue())
        text = out.getvalue()
        return ET.fromstring(text) if text.startswith("<") else json.loads(text)

    def _render(self, code):
        return self._run("render", "--input", "-", "--frame", "60,60,1160,600", stdin=code)

    def test_shapes_classes_edges_and_frame(self) -> None:
        for direction in ("LR", "TD", "RL", "BT", "TB"):
            with self.subTest(direction=direction):
                g = self._render(FLOW.replace("LR", direction))
                shapes = g.findall("./g[@data-pptx-object='shape']")
                self.assertTrue(set(cli.describe()["shapes"].values()) <= {s.get("data-pptx-prst") for s in shapes})
                self.assertEqual(len([s for s in shapes if s.get("fill") == "#FFEEEE"]), 3)
                self.assertIn("Hello & 你好", "".join(g.itertext()))
                self.assertEqual(len(g.findall(".//tspan")), 2)
                self.assertEqual(len(g.findall(".//path[@marker-start]")), 1)
                self.assertEqual(len(g.findall(".//path[@marker-end]")), 6)
                self.assertEqual(len(g.findall("./g[@stroke-dasharray]")), 2)
                self.assertIsNotNone(g.find("./g[@stroke-width='4']"))
                boxes = []
                for shape in shapes:
                    x, y, w, h = map(float, shape.get("data-pptx-frame").split())
                    self.assertTrue(60 <= x < x + w <= 1220 and 60 <= y < y + h <= 660)
                    if shape.get("data-pptx-shape-name") not in ("edge", "svc"):
                        boxes.append((x, y, x + w, y + h))
                for (x, y, r, b), (u, v, s, t) in combinations(boxes, 2):
                    self.assertTrue(r <= u or b <= v or s <= x or t <= y)

    def test_fan_chain_and_cycle(self) -> None:
        g = self._render("graph TD; A --> B & C --> D; D -->|retry| A")
        connectors = g.findall("./g[@data-pptx-object='connector']")
        self.assertEqual(len(connectors), 5)
        self.assertTrue(all(c.get("data-pptx-start-shape-id") and c.get("data-pptx-end-shape-id")
                            for c in connectors))

    def test_return_and_branch_labels_get_separate_legs(self) -> None:
        for direction in ("TD", "LR"):
            g = self._render(f"graph {direction}; A-->|read|B; B-->|reply|A; A-->|write|B")
            self.assertEqual(len(g.findall("./g[@data-pptx-prst='bentConnector3']")), 2)
            self.assertEqual(len(g.findall("./g[@data-pptx-prst='flowChartTerminator']")), 3)
        g = self._render("graph LR; A{Allowed?} -->|approved| B; A -->|rejected| C")
        labels = {t.text: float(t.get("y")) for t in g.findall("text")}
        self.assertLess(labels["approved"], labels["Allowed?"])
        self.assertGreater(labels["rejected"], labels["Allowed?"])

    def test_sequence(self) -> None:
        g = self._render(SEQUENCE)
        self.assertEqual(len(g.findall("./g[@data-pptx-prst='roundRect'][@data-pptx-shape-name]")), 3)
        self.assertEqual(len(g.findall("./g[@data-pptx-prst='bentConnector3']")), 1)
        self.assertEqual(len(g.findall("./g[@fill-opacity]")), 3)
        self.assertEqual(len(g.findall(".//path[@marker-end]")), 5)
        self.assertTrue({"Paid", "Declined", "Try again", "Check stock", "用户"} <= set(g.itertext()))

    def test_state_markers_and_composite(self) -> None:
        g = self._render(STATE.replace("stateDiagram-v2", "stateDiagram"))
        self.assertEqual(len(g.findall("./g[@data-pptx-prst='ellipse'][@data-pptx-shape-name]")), 4)
        self.assertTrue({"Working", "check goods", "finish", "ready"} <= set(g.itertext()))

    def test_cli_file_and_json(self) -> None:
        schema = self._run("describe")
        self.assertEqual(schema["kinds"], ["flowchart", "sequenceDiagram", "stateDiagram-v2"])
        self.assertEqual(ET.fromstring(schema["stub"]).get("data-pptx-mermaid"), "1")
        raw = self.project / "demo.mmd"
        raw.write_text("flowchart LR\nA --> B", encoding="utf-8")
        out = self.project / "diagram.svg"
        info = self._run("render", "--input", raw, "--out", out, "--check-only")
        self.assertTrue(info["ok"])
        self.assertFalse(out.exists())
        self.assertGreater(info["min_required"]["width"], 0)
        spec = json.dumps({"id": "source", "frame": [10, 20, 600, 300], "code": STATE})
        info = self._run("render", "--input", "-", "--id", "final", "--frame", "10,20,900,680",
                         "--theme", '{"accent":"#993311"}', "--out", out, stdin=spec)
        self.assertEqual((info["kind"], info["groups"], info["nodes"], info["edges"]), ("stateDiagram-v2", 1, 8, 7))
        root = ET.parse(out)
        self.assertEqual(root.getroot().get("viewBox"), "0 0 910 700")
        self.assertIsNotNone(root.find("./{*}g[@id='final']/{*}g[@stroke='#993311']"))
        tiny = self._run("render", "--input", raw, "--frame", "0,0,3,4", "--check-only", status=2)
        self.assertEqual(tiny["min_required"], self._run("render", "--input", raw, "--check-only")["min_required"])

    def test_numbered_errors(self) -> None:
        for code in ("graph TD\nA -->", "graph LR\nA[(Bad]", "sequenceDiagram\nelse Who",
                     "stateDiagram\nstate S {", "graph TD\nA:::missing", "sequenceDiagram\nB->>A"):
            with self.subTest(code=code):
                error = self._run("render", "--input", "-", stdin=code, status=2)
                self.assertIn("line 2:", error["error"])

    def test_expand_scopes_markers_and_preserves_bytes(self) -> None:
        body = '<defs id="saved"/><rect id="diagram--arrow" width="1" height="1"/>'
        self.page.write_bytes(_page(body + _stub("graph TD; A-->B") + _stub("graph LR; C-->D", "second")))
        stats = self._run("expand", self.project, self.page.name)
        self.assertEqual(stats, {"expanded": 2, "changed": 1, "checked": 1})
        source = self.page.read_bytes()
        self.assertIn("<!-- preserve 中文 -->\r\n".encode(), source)
        root = ET.fromstring(source)
        markers = {m.get("id") for m in root.findall("./{*}defs/{*}marker")}
        self.assertEqual(len(markers), 2)
        self.assertNotIn("diagram--arrow", markers)
        self.assertEqual({p.get("marker-end") for p in root.findall(".//*[@marker-end]")},
                         {f"url(#{k})" for k in markers})
        self.assertEqual(len(root.findall("./{*}g[@data-pptx-mermaid-expanded='flowchart']")), 2)
        self.assertEqual(self._run("expand", self.project), {"expanded": 0, "changed": 0, "checked": 1})
        self.assertEqual(self.page.read_bytes(), source)

    def test_expand_preflights_selection(self) -> None:
        source = _page(_stub(FLOW))
        self.page.write_bytes(source)
        other = self.page.with_name("02.svg")
        other.write_bytes(_page(_stub("graph LR\nA => B")))
        self.assertIn("02.svg: line 2", self._run("expand", self.project, status=2)["error"])
        self.assertEqual(self.page.read_bytes(), source)
        self.assertEqual(self._run("expand", self.project, "01.svg")["checked"], 1)

    def test_expand_rejects_symlinks(self) -> None:
        target = self.project / "target.svg"
        target.write_bytes(_page(_stub(FLOW)))
        self.page.symlink_to(target)
        self.assertIn("symlink", self._run("expand", self.project, status=2)["error"].lower())
        self.assertEqual(target.read_bytes(), _page(_stub(FLOW)))

    def test_concurrent_edit_is_preserved(self) -> None:
        self.page.write_bytes(_page(_stub(FLOW)))
        publish = cli.guarded_svg_batch

        def concurrent_edit(plans, *, sync_slide_hashes):
            self.assertTrue(sync_slide_hashes)
            self.page.write_bytes(_page("<!-- changed -->"))
            publish(plans, sync_slide_hashes=sync_slide_hashes)

        with patch.object(cli, "guarded_svg_batch", concurrent_edit):
            self._run("expand", self.project, status=2)
        self.assertEqual(self.page.read_bytes(), _page("<!-- changed -->"))

    def test_unexpanded_consumers(self) -> None:
        self.page.write_bytes(_page(_stub(FLOW)))
        checker = SVGQualityChecker(quick_generate=True)
        self.assertIn("data-pptx-mermaid", str(checker.check_file(str(self.page))["errors"]))
        with self.assertRaisesRegex(ValueError, "mermaid_to_svg.py expand"):
            reject_fragment_stubs(ET.parse(self.page).getroot(), source="Live Preview")
        with redirect_stderr(io.StringIO()) as err:
            self.assertFalse(finalize_project(self.project, {}, quiet=True))
        self.assertIn("data-pptx-mermaid", err.getvalue())
        with self.assertRaisesRegex(RuntimeError, "data-pptx-mermaid"):
            convert_svg_to_slide_shapes(self.page, resource_root=self.project)

    def test_native_export_and_delivery(self) -> None:
        pages = []
        for i, code in enumerate((FLOW, SEQUENCE, STATE), 1):
            page = self.page.with_name(f"{i:02}.svg")
            page.write_bytes(_page(_stub(code)))
            pages.append(page)
        self.assertEqual(cli.expand(self.project)["expanded"], 3)
        out = self.project / "deck.pptx"
        self.assertTrue(create_pptx_with_native_svg(
            pages, out, resource_root=self.project, pptx_structure="flat", verbose=False,
            enable_notes=False, animation=None))
        with redirect_stdout(io.StringIO()) as stdout:
            status = pptx_delivery_check.main([str(out), "--json"])
        report = json.loads(stdout.getvalue())
        self.assertEqual((status, report["blocking_count"], report["warning_count"]), (0, 0, 0), report)
        with ZipFile(out) as package:
            self.assertFalse(any(p.startswith("ppt/media/") for p in package.namelist()))
            for i, preset in enumerate(("can", "roundRect", "ellipse"), 1):
                root = ET.fromstring(package.read(f"ppt/slides/slide{i}.xml"))
                self.assertIsNone(root.find(".//a:blip", NS))
                self.assertIsNotNone(root.find(f".//p:sp/p:spPr/a:prstGeom[@prst='{preset}']", NS))
                ids = {n.get("id") for n in root.findall(".//p:sp/p:nvSpPr/p:cNvPr", NS)}
                connectors = root.findall(".//p:cxnSp", NS)
                self.assertGreaterEqual(len(connectors), 7)
                for connector in connectors:
                    for tag in ("stCxn", "endCxn"):
                        site = connector.find(f".//a:{tag}", NS)
                        self.assertIsNotNone(site)
                        self.assertIn(site.get("id"), ids)
                        self.assertTrue(site.get("idx").isdigit())
