#!/usr/bin/env python3
"""PPT Master - SVG Drafting Tests

Check geometry, paint and the standalone fragment contract.

Usage:
    python3 -m unittest tests.test_svg_draft

Examples:
    python3 -m unittest tests.test_svg_draft.DraftTests

Dependencies:
    Standard library and the local drafting helper.
"""

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import svg_draft as draft  # noqa: E402


class DraftTests(unittest.TestCase):
    def setUp(self) -> None:
        self.d = draft.Draft("assembly", 240, 160, font_family="Calibri")

    def test_geometry_and_groups(self) -> None:
        with self.d.group("panel", tx=12.5, ty=-3):
            self.d.rect(1, 2, 120, 60, fill=("#123456", 0.5), rx=4, elem_id="face")
            with self.d.group("inset"):
                self.d.oval(8, 10, 3, stroke=("#ABCDEF", 0.25), stroke_width=2, dash=[2, 3])
                self.d.oval(36, 10, 6, 4, fill="#123456")
        self.d.poly(self.d.cut_rect_pts(2, 3, 12, 16, 2), fill="#EEEEEE")
        self.d.poly([(0, 0), (1, 2)], closed=False, stroke="#000000")
        self.d.line([(2, 3), (4, 5), (8, 12)], dash="5 3", linecap="square")
        source = self.d.to_xml()
        self.assertIn('fill="#123456" fill-opacity="0.5"', source)
        self.assertNotIn("rgba(", source)
        self.assertNotIn("style=", source)
        svg = ET.fromstring(source)
        self.assertEqual((svg.tag, svg.get("viewBox")), ("{http://www.w3.org/2000/svg}svg", "0 0 240 160"))
        root, = svg
        self.assertEqual(root.get("id"), "assembly")
        panel, polygon, opened, line = root
        self.assertEqual(panel.attrib, {"id": "panel", "transform": "translate(12.5 -3)"})
        self.assertEqual((panel[0].get("id"), panel[0].get("rx")), ("face", "4"))
        circle, ellipse = panel[1]
        self.assertEqual((circle.get("r"), ellipse.get("ry")), ("3", "4"))
        self.assertEqual((circle.get("stroke-opacity"), circle.get("stroke-dasharray")), ("0.25", "2 3"))
        self.assertEqual(polygon.get("points"), "4,3 12,3 14,5 14,17 12,19 4,19 2,17 2,5")
        self.assertTrue(opened.tag.endswith("polyline"))
        self.assertEqual((line.get("stroke-linecap"), line.get("stroke-dasharray")), ("square", "5 3"))

    def test_signed_arcs_and_math_helpers(self) -> None:
        self.assertEqual(self.d.polar(3, 4, 5, 0), (8, 4))
        points = draft.ellipse_pts(4, 8, 4, 2, 0, 180, 2)
        self.assertEqual(points, [(8, 8), (4, 10), (0, 8)])
        commands = draft.arc_commands(0, 0, 4, 0, -180, ry=2)
        self.assertEqual([c[0] for c in commands], ["M", "C", "C"])
        self.assertAlmostEqual(commands[1][2], -8 / 3 * math.tan(math.pi / 8))
        self.assertAlmostEqual(commands[1][6], -2)
        self.assertAlmostEqual(commands[-1][5], -4)
        self.assertAlmostEqual(commands[-1][6], 0)
        self.assertEqual(len(self.d.arc_commands(0, 0, 4, 0, 181, start=False)), 3)
        self.d.arc(10, 10, 5, 0, 90, ry=3)
        self.assertTrue(ET.fromstring(self.d.to_xml())[0][0].get("d").endswith("10 13"))

    def test_compound_paths_and_command_tuples(self) -> None:
        self.d.path([("M", 0, 1), ("L", 1, 2), ("C", 1, 2, 3, 4, 5, 6), ("Q", 2, 3, 4, 5), ("Z",)],
                    fill_rule="evenodd", linejoin="bevel")
        self.d.path("M0 1L1 2")
        self.d.lines([((1, 2), (3, 4)), (5, 6, 7, 8)], elem_id="ticks")
        self.d.dots([(10, 10), (30, 10)], 4, ry=2)
        commands, raw, lines, dots = ET.fromstring(self.d.to_xml())[0]
        self.assertEqual(commands.get("d"), "M 0 1 L 1 2 C 1 2 3 4 5 6 Q 2 3 4 5 Z")
        self.assertEqual((commands.get("fill-rule"), commands.get("stroke-linejoin")), ("evenodd", "bevel"))
        self.assertEqual(raw.get("d"), "M0 1L1 2")
        self.assertEqual(lines.get("d"), "M 1 2 L 3 4 M 5 6 L 7 8")
        self.assertEqual([dots.get("d").count(op) for op in "MCZ"], [2, 8, 2])
        self.assertIn("10 12 C", dots.get("d"))

    def test_drafting_marks(self) -> None:
        self.d.band((0, 0), (3, 4), 10)
        self.d.arrow([(0, 0), (40, 0), (40, 30)], both=True, elem_id="measure")
        self.d.cross(15, 20)
        self.d.target(15, 20)
        self.d.bracket(10, 10, 60, 60)
        self.d.grid(0, 0, 2, 3, 10)
        self.d.grid(0, 0, 2, 3, 10, outline=False)
        band, arrow, cross, ring, center, left, right, grid, inside = ET.fromstring(self.d.to_xml())[0]
        self.assertEqual(band.get("points"), "-4,3 -1,7 7,1 4,-3")
        self.assertEqual(arrow[0].get("points"), "10,0 40,0 40,20")
        self.assertEqual(len(arrow.findall("{*}polygon")), 2)
        self.assertEqual(cross.get("d"), "M 9 20 L 21 20 M 15 14 L 15 26")
        self.assertEqual((ring.get("r"), center.get("r")), ("5", "2.5"))
        self.assertEqual((left.get("points").split()[0], right.get("points").split()[0]), ("24,10", "56,10"))
        self.assertEqual([p.get("d").count("M") for p in (grid, inside)], [7, 3])

    def test_isometric_axes_faces_and_paint_order(self) -> None:
        self.assertAlmostEqual(draft.iso_project(1, 0, 0)[0], math.sqrt(3) / 2)
        self.assertAlmostEqual(self.d.iso_project(0, 1, 0)[0], -math.sqrt(3) / 2)
        self.assertAlmostEqual(draft.iso_project(1, 1, 0)[1], 1)
        self.assertEqual(draft.iso_project(0, 0, 4, ox=3, oy=6, scale=2), (3, -2))
        self.d.iso_box(0, 0, 1, 20, 20, 5, ox=30, oy=60, scale=2, group_id="box")
        self.d.iso_cylinder(45, 40, 12, 6, 30, group_id="post")
        self.d.iso_slab(80, 80, 40, 40, 6, top_fill="#0000FF", left_fill="#FF0000", right_fill="#00FF00")
        box, cylinder, left, right, top = ET.fromstring(self.d.to_xml())[0]
        self.assertEqual([e.get("fill") for e in box], ["#94A3B8", "#CBD5E1", "#E2E8F0"])
        self.assertEqual(box[2].get("points").split()[::2], ["30,48", "30,88"])
        self.assertIn("45 76 C", cylinder[0].get("d"))
        self.assertEqual(cylinder[1].get("cy"), "40")
        self.assertEqual([e.get("fill") for e in (left, right, top)], ["#FF0000", "#00FF00", "#0000FF"])
        self.assertEqual(top.get("points").split()[::2], ["80,60", "80,100"])

    def test_organic_edges_preserve_anchors_and_seed(self) -> None:
        for seed in (42, 91, 42):
            self.d.organic_poly([(0, 0), (10, 0), (20, 5)], seed=seed, closed=False)
        self.d.organic_poly([(0, 0), (10, 0), (20, 5)])
        a, b, c, closed = [node.get("points").split() for node in ET.fromstring(self.d.to_xml())[0]]
        self.assertEqual(a, c)
        self.assertNotEqual(a, b)
        self.assertEqual(a[::4], ["0,0", "10,0", "20,5"])
        self.assertEqual(len(closed), 12)

    def test_gradient_paint_native_text_and_save(self) -> None:
        stops = [(0, ("#112233", 0.2)), (1, "#FFFFFF")]
        linear = self.d.linear_gradient("wash", stops, angle=90)
        radial = self.d.radial_gradient("light", stops, cx=0.4)
        self.d.rect(0, 0, 80, 20, fill=linear, stroke=radial)
        with self.d.group("legend"):
            self.d.text("R&D <1>\nΩ", 20, 30, size=10, bold=True, anchor="middle")
            self.d.text("plain", 20, 60, font="Arial")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fragments" / "assembly.svg"
            self.assertEqual(self.d.save(str(path)), dict(path=str(path), width=240, height=160, root_id="assembly",
                                                        groups=2, elements=3, defs=2))
            self.assertEqual(path.read_text(encoding="utf-8").strip(), self.d.to_xml())
            defs, root = ET.parse(path).getroot()
        self.assertEqual((linear, radial), ("url(#wash)", "url(#light)"))
        self.assertEqual([defs[0].get(k) for k in ("x1", "y1", "x2", "y2")], ["0.5", "0", "0.5", "1"])
        self.assertEqual(defs[0][0].get("stop-opacity"), "0.2")
        self.assertEqual(defs[1].get("cx"), "0.4")
        label, plain = root[1]
        self.assertEqual((label.text, label[0].text), ("R&D <1>", "Ω"))
        self.assertEqual(label[0].attrib, {"x": "20", "dy": "14"})
        self.assertEqual((label.get("font-family"), plain.get("font-family")), ("Calibri", "Arial"))
        self.assertEqual((label.get("text-anchor"), label.get("font-weight")), ("middle", "bold"))

    def test_invalid_paint_and_coordinates(self) -> None:
        for paint in ["rgba(1,2,3,0.5)", "url(file.svg#bad)", ("#123456", 1.1)]:
            with self.subTest(paint=paint), self.assertRaises(ValueError):
                self.d.rect(0, 0, 12, 3, fill=paint)
        with self.assertRaises(ValueError):
            self.d.linear_gradient("oops", [(1, "#111111"), (0.5, "#222222")])
        with self.assertRaises(ValueError):
            self.d.oval(math.inf, 8, 4)
        self.assertEqual(len(ET.fromstring(self.d.to_xml())[0]), 0)

    def test_describe_cli(self) -> None:
        result = subprocess.run([sys.executable, str(SCRIPTS_DIR / "svg_draft.py"), "describe"],
                                check=True, capture_output=True, encoding="utf-8")
        description = json.loads(result.stdout)
        self.assertIn("root_id", description["Draft"])
        self.assertIn("top_fill", description["primitives"]["iso_slab"])
        self.assertIn("svg_components.py expand", description["handoff"]["command"])
        component = description["handoff"]["svg_components.json"]["components"]["part"]
        self.assertEqual(component["file"], "fragments/part.svg")
