#!/usr/bin/env python3
"""PPT Master - SVG Drafting Tests

Check geometry, paint, the standalone fragment contract and optional PNG preview.

Usage:
    python3 -m unittest tests.test_svg_draft

Examples:
    python3 -m unittest tests.test_svg_draft.DraftTests

Dependencies:
    Standard library and the local drafting helper. Boolean tests use skia-pathops.
"""

import base64
import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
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

    def test_boolean_punch_and_preset_contour_use_local_paint(self) -> None:
        cut = {"type": "circle", "cx": 65, "cy": 55, "r": 18}
        card = {"type": "rect", "frame": [0, 0, 160, 110], "rx": 8}
        badge = {"type": "preset", "preset": "hexagon", "frame": (0, 0, 160, 110)}
        with self.d.group("panel", tx=10):
            self.d.boolean("subtract", [card, cut], fill=("#0f766e", 0.35), fill_rule="nonzero",
                           stroke="#123456", stroke_width=1.5, dash=[3, 2], elem_id="punched")
            self.d.boolean("subtract", [badge, cut], fill="#112233")
        xml = self.d.to_xml()
        self.assertNotIn("style=", xml)
        self.assertNotIn("rgba(", xml)
        first, second = ET.fromstring(xml)[0][0]
        self.assertEqual(first.get("id"), "punched")
        self.assertEqual((first.get("fill"), first.get("fill-opacity")), ("#0F766E", "0.35"))
        self.assertEqual((first.get("stroke-width"), first.get("stroke-dasharray")), ("1.5", "3 2"))
        self.assertEqual(first.get("fill-rule"), "nonzero")
        for path in (first, second):
            self.assertTrue(path.tag.endswith("path"))
            self.assertEqual(path.get("d").count("M"), 2)
            self.assertEqual(path.get("d").count("Z"), 2)

    def test_boolean_venn_lens_supports_gradient_and_alpha(self) -> None:
        paint = self.d.linear_gradient("tint", [(0, "#0F766E"), (1, ("#CCFFEE", 0.5))])
        circles = [{"type": "circle", "cx": x, "cy": 70, "r": 45} for x in (65, 120)]
        self.d.boolean("intersect", circles, fill=paint, stroke=("#123456", 0.25), elem_id="lens")
        defs, root = ET.fromstring(self.d.to_xml())
        lens, = root
        self.assertEqual(defs[0][1].get("stop-opacity"), "0.5")
        self.assertEqual((lens.get("fill"), lens.get("stroke-opacity")), ("url(#tint)", "0.25"))
        self.assertEqual((lens.get("id"), lens.get("d").count("M")), ("lens", 1))

    def test_boolean_fragment_cycles_piece_paints_and_groups_only_named_results(self) -> None:
        operands = [{"type": "rect", "frame": [x, 20, 80, 80]} for x in (0, 40)]
        paints = [("#0F766E", 0.35), "#CCCCCC"]
        self.d.boolean("fragment", operands, piece_fills=paints, elem_id="pieces")
        self.d.boolean("partition", operands, piece_fills=paints)
        group, a, b = ET.fromstring(self.d.to_xml())[0]
        self.assertEqual(group.attrib, {"id": "pieces"})
        self.assertEqual([path.get("fill") for path in group], ["#0F766E", "#CCCCCC", "#0F766E"])
        self.assertEqual([path.get("fill-opacity") for path in group], ["0.35", None, "0.35"])
        self.assertEqual([path.get("fill") for path in (a, b)], ["#0F766E", "#CCCCCC"])
        self.assertTrue(all(path.get("id") is None for path in [*group, a, b]))
        with self.assertRaisesRegex(ValueError, "piece_fills"):
            self.d.boolean("fragment", operands, piece_fills=[])
        before = self.d.to_xml()
        with self.assertRaises(ValueError):
            self.d.boolean("fragment", operands, piece_fills=["#123456", "invalid"], elem_id="invalid")
        self.assertEqual(self.d.to_xml(), before)

    def test_boolean_partition_can_exclude_cutters(self) -> None:
        operands = [{"type": "rect", "frame": [0, 0, 100, 70]},
                    {"type": "rect", "frame": [40, 0, 20, 70]}]
        paints = ["#123456", "#ABCDEF"]
        self.d.boolean("partition", operands, piece_fills=paints, exclude_cutters=True)
        self.assertEqual([path.get("fill") for path in ET.fromstring(self.d.to_xml())[0]], paints)
        with self.assertRaisesRegex(ValueError, "exclude_cutters"):
            self.d.boolean("fragment", operands, exclude_cutters=True)
        with self.assertRaisesRegex(ValueError, "boolean"):
            self.d.boolean("partition", operands, exclude_cutters=1)

    def test_boolean_alias_and_closed_operand_forms(self) -> None:
        operands = [{"type": "path", "d": "M0 0H100V80H0Z"},
                    {"type": "polygon", "points": self.d.cut_rect_pts(60, 20, 60, 40, 5)},
                    {"type": "ellipse", "cx": 40, "cy": 30, "rx": 10, "ry": 5}]
        for op in ("union", "combine", "xor"):
            self.d.boolean(op, operands, fill="#124578")
        union, combine, xor = ET.fromstring(self.d.to_xml())[0]
        self.assertEqual(combine.get("d"), xor.get("d"))
        self.assertNotEqual(union.get("d"), xor.get("d"))

    def test_pathops_is_required_only_for_boolean(self) -> None:
        operands = [{"type": "circle", "cx": x, "cy": 70, "r": 45} for x in (65, 120)]
        with patch.dict(sys.modules, {"pathops": None}):
            with self.assertRaisesRegex(RuntimeError, "skia-pathops"):
                self.d.boolean("union", operands, fill="#123456")
        with patch.dict(sys.modules, {"svg_to_pptx.shape_boolean": None, "pathops": None}):
            self.d.rect(0, 0, 40, 20, fill="#112233")
            self.assertEqual(len(ET.fromstring(self.d.to_xml())[0]), 1)
            self.assertIn("piece_fills", draft.describe()["primitives"]["boolean"])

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

    def test_isometric_default_vertices(self) -> None:
        self.d.iso_box(-20, -20, -6, 40, 40, 6, ox=80, oy=80, group_id="box")
        self.d.iso_slab(80, 80, 40, 40, 6, top_fill="#0000FF", left_fill="#FF0000",
                        right_fill="#00FF00", group_id="slab")
        expected = [
            "45.35898385,80 80,100 80,106 45.35898385,86",
            "114.64101615,80 80,100 80,106 114.64101615,86",
            "80,60 114.64101615,80 80,100 45.35898385,80",
        ]
        box, slab = ET.fromstring(self.d.to_xml())[0]
        for group in (box, slab):
            self.assertEqual([face.get("points") for face in group], expected)

    def test_iso_project_legacy_keywords(self) -> None:
        point = draft.iso_project(ix=21, iy=-14, iz=-8, angle_deg=20.0, scale=0.85, z_scale=0.75)
        self.assertEqual(point, draft.iso_project(21, -14, -8, angle_deg=20.0, scale=0.85, z_scale=0.75))

    def test_custom_isometric_vertices_match_projected_lines_exactly(self) -> None:
        projection = dict(angle_deg=20.0, scale=0.85, z_scale=0.75)
        origin = dict(ox=105, oy=62)
        corners = [(-21, -14), (21, -14), (21, 14), (-21, 14)]
        top = [draft.iso_project(x, y, **origin, **projection) for x, y in corners]
        base = [self.d.iso_project(ix=x, iy=y, iz=-8, **origin, **projection) for x, y in corners]
        self.assertAlmostEqual(top[1][0], 105 + 0.85 * 35 * math.cos(math.radians(20)))
        self.assertAlmostEqual(base[1][1], 62 + 0.85 * (7 * math.sin(math.radians(20)) + 6))

        self.d.iso_box(-21, -14, -8, 42, 28, 8, **origin, **projection, group_id="box")
        self.d.iso_slab(105, 62, 42, 28, 8, top_fill="#0000FF", left_fill="#FF0000",
                        right_fill="#00FF00", **projection, group_id="slab")
        self.d.line([top[3], top[2], base[2], base[3]])
        self.d.line([top[1], top[2], base[2], base[1]])
        self.d.line(top)
        box, slab, *lines = ET.fromstring(self.d.to_xml())[0]
        expected = [line.get("points") for line in lines]
        for group in (box, slab):
            self.assertEqual([face.get("points") for face in group], expected)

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
        command = [sys.executable, "-S", str(SCRIPTS_DIR / "svg_draft.py"), "describe"]
        result = subprocess.run(command, check=True, capture_output=True, encoding="utf-8")
        compact = subprocess.run([*command, "--compact"], check=True, capture_output=True, encoding="utf-8")
        self.assertEqual(compact.stdout, result.stdout)
        description = json.loads(result.stdout)
        self.assertIn("root_id", description["Draft"])
        self.assertIn("top_fill", description["primitives"]["iso_slab"])
        for name in ("iso_project", "iso_box", "iso_slab"):
            self.assertIn("scale=1.0, angle_deg=30.0, z_scale=1.0", description["primitives"][name])
        self.assertIn("lines()/dots() batch emits one compound <path> (one native PowerPoint shape)",
                      description["geometry"])
        # Check compactness without adding a tokenizer dependency.
        self.assertLess(len(result.stdout), 5000)
        self.assertIn("operands", description["primitives"]["boolean"])
        self.assertIn("rect/circle/ellipse/polygon/path/preset/text", description["boolean"])
        self.assertIn("svg_components.py expand", description["handoff"]["command"])
        self.assertEqual(description["handoff"]["preview"],
                         "svg_draft.py preview <fragment.svg> -o <out.png> [--bg #HEX]")
        self.assertIn("sketch_rect", description["primitives"])
        self.assertIn("sketch_oval", description["primitives"])
        self.assertIn("sketch_arrow", description["primitives"])
        self.assertIn("hachure", description["sketch"])
        self.assertIn("preset", description["primitives"])
        self.assertIn("text_rect", description["preset"])
        component = description["handoff"]["svg_components.json"]["components"]["part"]
        self.assertEqual(component["file"], "fragments/part.svg")

    def test_preset_primitive_returns_text_rect_and_expands_to_native_prst(self) -> None:
        from svg_to_pptx.drawingml.converter import convert_svg_to_slide_shapes

        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / "fragments").mkdir()
            (proj / "svg_output").mkdir()
            d = draft.Draft("rail", 480, 120)
            tr1 = d.preset("homePlate", 10, 20, 200, 80, fill="#2A5C45", stroke="#1E3A2F", stroke_width=1.5)
            tr2 = d.preset("chevron", 220, 20, 220, 80, adjustments={"adj": "25%"}, fill=("#C87A35", 0.9))
            self.assertEqual(tr1, (10.0, 20.0, 180.0, 80.0))
            self.assertEqual(tr2, (240.0, 20.0, 180.0, 80.0))
            d.save(proj / "fragments" / "rail.svg")
            (proj / "svg_components.json").write_text(
                json.dumps({"components": {"rail": {"file": "fragments/rail.svg"}}}),
                encoding="utf-8",
            )
            slide = proj / "svg_output" / "01_slide.svg"
            slide.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" width="1280" height="720">'
                '<rect width="1280" height="720" fill="#F7F5EE"/>'
                '<g id="slot" data-pptx-bounds="120 200 480 120" data-pptx-component="rail" '
                'data-pptx-component-x="120" data-pptx-component-y="200"/></svg>',
                encoding="utf-8",
            )
            import svg_components
            self.assertEqual(svg_components.main(["expand", str(proj)]), 0)
            slide_xml = convert_svg_to_slide_shapes(slide, resource_root=proj)[0]
            self.assertIn('prst="homePlate"', slide_xml)
            self.assertIn('prst="chevron"', slide_xml)
            self.assertIn('fmla="val 25000"', slide_xml)
        with self.assertRaises(ValueError):
            draft.Draft("bad", 100, 100).preset("chevron", 0, 0, -10, 40)

    def test_sketch_primitives_are_deterministic_and_clean_svg(self) -> None:
        def build() -> str:
            d = draft.Draft("whiteboard", 320, 220)
            d.sketch_rect(20, 20, 120, 70, rx=8, fill=("#FEF3C7", 0.9), hachure=("#F59E0B", 0.45),
                          stroke="#1E293B", seed=7, elem_id="card")
            d.sketch_oval(230, 60, 42, 30, fill="#E0F2FE", hachure="#0284C7", cross_hatch=True,
                          stroke="#0F172A", seed=9, elem_id="badge")
            d.sketch_poly([(30, 140), (110, 130), (95, 195), (25, 185)], hachure="#10B981",
                          stroke="#064E3B", seed=11)
            d.sketch_line([(140, 55), (185, 55)], stroke="#334155", seed=13)
            d.sketch_arrow([(120, 160), (220, 160), (220, 100)], both=True, stroke="#DC2626", seed=15)
            return d.to_xml()

        first, second = build(), build()
        self.assertEqual(first, second)
        self.assertNotIn("style=", first)
        self.assertNotIn("rgba(", first)
        root = ET.fromstring(first)[0]
        card = root.find("{http://www.w3.org/2000/svg}g[@id='card']")
        self.assertIsNotNone(card)
        # Solid fill polygon + single compound hachure path + single compound stroke path
        self.assertEqual(len(card), 3)
        badge = root.find("{http://www.w3.org/2000/svg}g[@id='badge']")
        self.assertIsNotNone(badge)
        self.assertEqual(len(badge), 3)
        with self.assertRaises(ValueError):
            draft.Draft("bad", 100, 100).sketch_rect(0, 0, -5, 10)
        with self.assertRaises(ValueError):
            draft.Draft("bad", 100, 100).sketch_oval(0, 0, 0)
        with self.assertRaises(ValueError):
            draft.Draft("bad", 100, 100).sketch_arrow([(0, 0)])


class PreviewTests(unittest.TestCase):
    # A 2x2 PNG keeps renderer tests independent of optional installations.
    PNG = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAC0lEQVR4nGNgQAcAABIAAXfx+gAAAAAASUVORK5CYII="
    )

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name).resolve() / "part.svg"
        self.out = self.src.parent / "previews" / "part.png"
        drawing = draft.Draft("part", 1, 1)
        drawing.text("Ω", 0, 1)
        drawing.save(self.src)

    def _cli(self, *args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = draft.main(["preview", str(self.src), "-o", str(self.out), *args])
        self.assertEqual(code, expected, stderr.getvalue())
        self.assertEqual((stdout if expected else stderr).getvalue(), "")
        if expected:
            self.assertEqual(len(stderr.getvalue().splitlines()), 1)
            return stderr.getvalue()
        return json.loads(stdout.getvalue())

    def test_rsvg_preview_with_and_without_background(self) -> None:
        original = self.src.read_bytes()

        def render(command, *, input, capture_output):
            self.assertTrue(capture_output)
            self.assertEqual(command[:3], ["rsvg-convert", "--zoom", "2.0"])
            self.assertEqual(command[-2], "-o")
            Path(command[-1]).write_bytes(self.PNG)
            return subprocess.CompletedProcess(command, 0, b"", b"")

        with patch("shutil.which", return_value="rsvg-convert"), patch("subprocess.run", side_effect=render) as run:
            self.assertEqual(self._cli(), dict(path=str(self.out), source=str(self.src),
                                               width=2, height=2, renderer="rsvg-convert"))
            self.assertEqual(run.call_args.kwargs["input"], original)
            self.assertNotIn("--background-color", run.call_args.args[0])
            self._cli("--bg", "#062743")
            self.assertEqual(run.call_args.args[0][3:-2], ["--background-color", "#062743"])
            rect, group = ET.fromstring(run.call_args.kwargs["input"])
        self.assertEqual(rect.tag, "{http://www.w3.org/2000/svg}rect")
        self.assertEqual(rect.attrib, dict(width="100%", height="100%", fill="#062743"))
        self.assertEqual((group.get("id"), group[0].text), ("part", "Ω"))
        self.assertEqual(self.src.read_bytes(), original)
        self.assertEqual(self.out.read_bytes(), self.PNG)

    def test_cairosvg_fallback_with_explicit_dimensions_and_scale(self) -> None:
        cairo = Mock()
        cairo.svg2png.side_effect = lambda **kw: Path(kw["write_to"]).write_bytes(self.PNG)
        with patch("shutil.which", return_value=None), patch.dict(sys.modules, cairosvg=cairo):
            for box in ("", 'viewBox="0 0 1 1"'):
                self.src.write_text(f'<svg width="4px" height="4" {box}><g/></svg>', encoding="utf-8")
                result = self._cli("--scale", "0.5")
                self.assertEqual(result["renderer"], "cairosvg")
                options = cairo.svg2png.call_args.kwargs
                self.assertEqual(options["bytestring"], self.src.read_bytes())
                self.assertEqual(options["scale"], 0.5)
                self.assertNotIn("output_width", options)
                self.assertEqual(self.out.read_bytes(), self.PNG)

    def test_cairosvg_keeps_subpixel_dimensions_renderable(self) -> None:
        cairo = Mock()
        cairo.svg2png.side_effect = lambda **kw: Path(kw["write_to"]).write_bytes(self.PNG)
        with patch("shutil.which", return_value=None), patch.dict(sys.modules, cairosvg=cairo):
            self._cli("--scale", "0.25", "--bg", "#123456")
        options = cairo.svg2png.call_args.kwargs
        self.assertEqual((options["output_width"], options["output_height"]), (1, 1))
        self.assertEqual(options["background_color"], "#123456")

    def test_missing_renderers(self) -> None:
        with patch("shutil.which", return_value=None), patch.dict(sys.modules, cairosvg=None):
            error = self._cli(expected=1)
        self.assertIn("rsvg-convert", error)
        self.assertIn("cairosvg", error)
        self.assertFalse(self.out.exists())

    def test_invalid_options(self) -> None:
        for value in ("#123", "none", "url(#ink)", "ABCDEF", "#12345678"):
            with self.subTest(bg=value):
                self.assertIn("--bg", self._cli("--bg", value, expected=1))
        for value in ("nan", "inf", "-1", "0", "0.249", "8.01"):
            with self.subTest(scale=value):
                self.assertIn("--scale", self._cli("--scale", value, expected=1))
        self.assertFalse(self.out.parent.exists())

    @patch("shutil.which")
    def test_rejects_missing_non_svg_and_invalid_fragments(self, lookup) -> None:
        for content in (b'\xff', b'<!DOCTYPE svg><svg width="1" height="1"/>', b'<!ENTITY a "b"><svg/>',
                        b'<svg>', b'<g width="1" height="1"/>', b'<svg/>', b'<svg width="0" height="2"/>',
                        b'<svg viewBox="0 0 1"/>', b'<svg viewBox="0 0 2 -1"/>', b'<svg viewBox="0 0 inf 2"/>'):
            with self.subTest(content=content):
                self.src.write_bytes(content)
                self._cli(expected=1)
        self.src = self.src.with_name("missing.svg")
        self.assertIn(".svg", self._cli(expected=1))
        self.src = self.src.with_suffix(".txt")
        self.src.write_bytes(b'<svg width="1" height="1"/>')
        self.assertIn(".svg", self._cli(expected=1))
        lookup.assert_not_called()
        self.assertFalse(self.out.parent.exists())

    def test_symlink_and_source_overwrite_rejected(self) -> None:
        original = self.src.read_bytes()
        self.out = self.src
        self.assertIn(".png", self._cli(expected=1))
        self.assertEqual(self.src.read_bytes(), original)
        self.src = self.out.with_name("alias.svg")
        try:
            self.src.symlink_to(self.out)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self.out = self.src.with_suffix(".png")
        self.assertIn("symlink", self._cli(expected=1))

    def test_empty_render_cannot_reuse_or_overwrite_an_old_png(self) -> None:
        self.out.parent.mkdir()
        self.out.write_bytes(self.PNG)
        cairo = Mock()
        cairo.svg2png.side_effect = lambda **kw: Path(kw["write_to"]).write_bytes(b"")
        with patch("shutil.which", return_value=None), patch.dict(sys.modules, cairosvg=cairo):
            self.assertIn("empty", self._cli(expected=1))
        self.assertEqual(self.out.read_bytes(), self.PNG)
