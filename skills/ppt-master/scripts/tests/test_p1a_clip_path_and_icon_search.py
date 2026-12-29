"""Tests for --as-clip-path on preset/boolean tools and bundled icon and sound search."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET

import pathops
from PIL import Image as PILImage

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import icon_sync  # noqa: E402
import preset_shape_svg  # noqa: E402
import shape_boolean_svg  # noqa: E402
import sound_sync  # noqa: E402
from pptx_shapes import get_preset_registry  # noqa: E402
from pptx_to_svg.preset_authoring import render_preset_clip_path_fragment  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx.drawingml.converter import SvgNativeConversionError, convert_svg_to_slide_shapes  # noqa: E402
from svg_to_pptx.drawingml.elements import project_clip_path_errors  # noqa: E402
from svg_to_pptx.drawingml.paths import (  # noqa: E402
    normalize_path_commands,
    parse_svg_path,
    svg_path_to_absolute,
)
from svg_to_pptx.shape_boolean import render_boolean_spec_fragments  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"


def _check_slide(path: Path, content: str) -> dict:
    path.write_text(content, encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        return SVGQualityChecker(quick_generate=True).check_file(str(path))


class ImageViewportTests(unittest.TestCase):
    def test_vector_viewport_has_aspect_ratio_but_no_raster_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            slide = root / "slide.svg"
            icon = (SCRIPTS_DIR.parent / "templates/icons/tabler-outline/bulb.svg").read_bytes()
            (root / "bulb.svg").write_bytes(icon)
            PILImage.new("RGB", (24, 24)).save(root / "bulb.png")
            content = (
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                '<defs><clipPath id="c"><rect width="120" height="240"/></clipPath></defs>'
                '<image href="bulb.svg" width="240" height="240" clip-path="url(#c)"/></svg>'
            )
            report = _check_slide(slide, content)
            self.assertEqual(report["errors"], [])
            self.assertFalse(any("visibly soft" in w for w in report["warnings"]))
            _, media, *_ = convert_svg_to_slide_shapes(slide, resource_root=root)
            self.assertIn(icon, media.values())

            raster = _check_slide(slide, content.replace("bulb.svg", "bulb.png"))
            self.assertTrue(any("visibly soft" in w for w in raster["warnings"]))
            mismatch = _check_slide(slide, content.replace('width="240"', 'width="480"'))
            self.assertTrue(any("combines clip-path" in e for e in mismatch["errors"]))

    def test_svg_root_css_controls_embedded_image_meet_and_slice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            slide = root / "slide.svg"
            for attrs in (
                'style="width:800px;height:400px"',
                'width="400" height="400" style="width:600pt !important"',
            ):
                with self.subTest(attrs=attrs):
                    source = (
                        f'<svg xmlns="{SVG_NS}" {attrs}>'
                        '<rect width="800" height="400" fill="#285078"/></svg>'
                    )
                    encoded = base64.b64encode(source.encode()).decode("ascii")
                    content = (
                        f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                        '<defs><clipPath id="c"><rect width="240" height="400"/></clipPath></defs>'
                        f'<image href="data:image/svg+xml;base64,{encoded}" '
                        'width="400" height="400" clip-path="url(#c)"/></svg>'
                    )
                    report = _check_slide(slide, content)
                    self.assertTrue(any("stretches the 800x400 image" in e for e in report["errors"]))
                    with self.assertRaisesRegex(SvgNativeConversionError, "combines clip-path"):
                        convert_svg_to_slide_shapes(slide, resource_root=root)
                    sliced = content.replace("<image ", '<image preserveAspectRatio="xMidYMid slice" ')
                    self.assertEqual(_check_slide(slide, sliced)["errors"], [])
                    xml, *_ = convert_svg_to_slide_shapes(slide, resource_root=root)
                    # Slice keeps the middle half. The clip then keeps its left 60%.
                    self.assertIn('<a:srcRect l="25000" t="0" r="45000" b="0"/>', xml)
                    self.assertIn('<a:ext cx="2286000" cy="3810000"/>', xml)
                    slide.write_text(sliced.replace(' clip-path="url(#c)"', ''), encoding="utf-8")
                    unclipped, *_ = convert_svg_to_slide_shapes(slide, resource_root=root)
                    self.assertIn('<a:srcRect l="25000" t="0" r="25000" b="0"/>', unclipped)


class PresetClipPathTests(unittest.TestCase):
    def test_single_contour_presets_emit_valid_clip_paths_with_optional_rotate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            PILImage.new("RGB", (600, 600), (24, 64, 120)).save(root / "photo.png")
            for preset, extra_args in (
                ("hexagon", []),
                ("star5", ["--adjust", "adj=38%"]),
                ("heart", []),
                ("snip1Rect", ["--adjust", "adj=20%"]),
                ("teardrop", ["--rotate", "90"]),
                ("rect", ["--rotate", "-90"]),
            ):
                with self.subTest(preset=preset, extra_args=extra_args):
                    stdout, stderr = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                        rc = preset_shape_svg.main([
                            "render", preset,
                            "--id", "hero-clip",
                            "--frame", "100", "100", "300", "300",
                            "--as-clip-path",
                            *extra_args,
                        ])
                    self.assertEqual(rc, 0, stderr.getvalue())
                    clip_xml = stdout.getvalue().strip()
                    self.assertTrue(clip_xml.startswith('<clipPath id="hero-clip">'), clip_xml)
                    self.assertNotIn("transform=", clip_xml)
                    self.assertNotIn("fill=", clip_xml)

                    svg_text = (
                        f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                        f"<defs>{clip_xml}</defs>"
                        '<image x="100" y="100" width="300" height="300" '
                        'href="photo.png" preserveAspectRatio="xMidYMid slice" '
                        'clip-path="url(#hero-clip)"/>'
                        "</svg>"
                    )
                    svg_path = root / "slide.svg"
                    svg_path.write_text(svg_text, encoding="utf-8")
                    self.assertEqual(project_clip_path_errors(ET.fromstring(svg_text)), [])
                    checker = SVGQualityChecker(quick_generate=True)
                    with contextlib.redirect_stdout(io.StringIO()):
                        res = checker.check_file(str(svg_path))
                    self.assertEqual(res["errors"], [], res["errors"])
                    slide_xml, *_ = convert_svg_to_slide_shapes(
                        str(svg_path), resource_root=root,
                    )
                    self.assertIn("<a:custGeom>", slide_xml)
                    # Baked rotations must stay in the actual DrawingML frame.
                    slide_root = ET.fromstring(slide_xml)
                    a_ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
                    path_el = slide_root.find(f".//{a_ns}custGeom/{a_ns}pathLst/{a_ns}path")
                    self.assertIsNotNone(path_el)
                    w_emu = int(path_el.attrib["w"])
                    h_emu = int(path_el.attrib["h"])
                    dml_po = pathops.Path()
                    for seg in path_el:
                        seg_tag = seg.tag.rsplit("}", 1)[-1]
                        pts = [(int(p.attrib["x"]), int(p.attrib["y"])) for p in seg.findall(f"{a_ns}pt")]
                        if seg_tag == "moveTo" and len(pts) == 1:
                            dml_po.moveTo(*pts[0])
                        elif seg_tag == "lnTo" and len(pts) == 1:
                            dml_po.lineTo(*pts[0])
                        elif seg_tag == "cubicBezTo" and len(pts) == 3:
                            dml_po.cubicTo(*pts[0], *pts[1], *pts[2])
                        elif seg_tag == "close":
                            dml_po.close()
                    bx0, by0, bx1, by1 = dml_po.bounds
                    tol_x = 0 if "--rotate" in extra_args else int(w_emu * 0.004)
                    tol_y = 0 if "--rotate" in extra_args else int(h_emu * 0.004)
                    self.assertGreaterEqual(bx0, -tol_x, (preset, dml_po.bounds))
                    self.assertLessEqual(bx1, w_emu + tol_x, (preset, dml_po.bounds))
                    self.assertGreaterEqual(by0, -tol_y, (preset, dml_po.bounds))
                    self.assertLessEqual(by1, h_emu + tol_y, (preset, dml_po.bounds))

    def test_post_rotation_out_of_frame_and_topology_traps_fail_closed(self) -> None:
        # H8: rotation must be checked AFTER baking against tight frame bounds (even 1 deg!).
        for name, preset, frame, rot in (
            ("rect_rot90_out_of_frame", "rect", (100.0, 100.0, 400.0, 100.0), 90.0),
            ("rect_rot1_out_of_frame", "rect", (100.0, 100.0, 500.0, 500.0), 1.0),
            ("subpixel_rotation", "rect", (100.0, 100.0, 500.0, 500.0), 0.05),
            ("one_emu_overflow", "rect", (100.0, 100.0, 500.0, 500.0), 0.000025),
            ("rotated_cubic_extrema", "heart", (100.0, 100.0, 500.0, 500.0), 90.0),
            ("hexagon_rot30_out_of_frame", "hexagon", (80.0, 120.0, 420.0, 420.0), 30.0),
        ):
            with self.subTest(case=name):
                with self.assertRaisesRegex(ValueError, "extend outside its frame"):
                    render_preset_clip_path_fragment(
                        preset, frame, element_id="bad-rot", rotate=rot,
                    )

        # M9: self-kissing hole, bowtie split (with & without tiny rotate), and zero-area fail closed.
        for name, preset, adj, rot, pattern in (
            ("blockArc_self_kissing_hole", "blockArc", {"adj1": "0deg", "adj2": "0deg"},
             None, "simplified fill topology"),
            ("flowChartCollate_bowtie", "flowChartCollate", {}, None, "simplified fill topology"),
            ("flowChartCollate_tiny_rotate", "flowChartCollate", {}, 0.00001, "simplified fill topology"),
            ("star5_zero_area", "star5", {"adj": "0%"}, None, "zero area"),
            ("parallelogram_zero_area", "parallelogram", {"adj": "100%"}, None, "zero area"),
        ):
            with self.subTest(case=name):
                with self.assertRaisesRegex(ValueError, pattern):
                    render_preset_clip_path_fragment(
                        preset, (100.0, 100.0, 200.0, 200.0), adjustments=adj, element_id="bad-topo", rotate=rot,
                    )

        # M9: missing skia-pathops must fail closed instead of falling back to bbox heuristics.
        with mock.patch.dict(sys.modules, {"pathops": None}):
            with self.assertRaisesRegex(ValueError, "skia-pathops is required"):
                render_preset_clip_path_fragment(
                    "hexagon", (0.0, 0.0, 200.0, 200.0), element_id="no-pathops",
                )

    def test_incompatible_presets_and_paint_flags_fail_closed(self) -> None:
        bad_presets = (
            "straightConnector1",
            "cube",
            "bevel",
            "foldedCorner",
            "smileyFace",
            "arc",
            "leftBracket",
            "donut",
            "frame",
            "noSmoking",
            "sun",
            "wedgeRectCallout",
        )
        for preset in bad_presets:
            with self.subTest(preset=preset):
                with self.assertRaises(ValueError):
                    render_preset_clip_path_fragment(
                        preset, (100.0, 100.0, 200.0, 200.0), element_id="bad-clip",
                    )

        # Paint / filter flags are rejected when --as-clip-path is set.
        for flag in (["--fill", "#2563EB"], ["--stroke", "#111111"], ["--filter-id", "soft"]):
            with self.subTest(flag=flag):
                stderr = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                    rc = preset_shape_svg.main([
                        "render", "hexagon",
                        "--id", "c1", "--frame", "0", "0", "200", "200",
                        "--as-clip-path", *flag,
                    ])
                self.assertEqual(rc, 1)
                self.assertIn("geometry only", stderr.getvalue())

    def test_render_batch_supports_as_clip_path(self) -> None:
        batch = [
            {"preset": "hexagon", "id": "clip-hex", "frame": [60, 80, 240, 240], "as_clip_path": True},
            {"preset": "teardrop", "id": "clip-drop", "frame": [360, 80, 240, 240], "as_clip_path": True, "rotate": 90},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            spec_file = Path(tmp) / "batch.json"
            spec_file.write_text(json.dumps(batch), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                rc = preset_shape_svg.main(["render-batch", "--input", str(spec_file)])
            self.assertEqual(rc, 0, stderr.getvalue())
            out = stdout.getvalue()
            self.assertIn('<clipPath id="clip-hex">', out)
            self.assertIn('<clipPath id="clip-drop">', out)

    def test_all_187_presets_accepted_by_as_clip_path_pass_contract_and_topology(self) -> None:
        registry = get_preset_registry()
        accepted_names: set[str] = set()
        for name in registry.names:
            try:
                clip_xml = render_preset_clip_path_fragment(
                    name, (100.0, 100.0, 200.0, 200.0), element_id="c1",
                )
            except ValueError:
                continue
            accepted_names.add(name)
            clip_el = ET.fromstring(clip_xml)
            path_d = clip_el[0].attrib["d"]
            po = pathops.Path()
            po.fillType = pathops.FillType.WINDING
            for cmd in normalize_path_commands(svg_path_to_absolute(parse_svg_path(path_d))):
                if cmd.cmd == "M":
                    po.moveTo(cmd.args[0], cmd.args[1])
                elif cmd.cmd == "L":
                    po.lineTo(cmd.args[0], cmd.args[1])
                elif cmd.cmd == "C":
                    po.cubicTo(*cmd.args)
                elif cmd.cmd == "Z":
                    po.close()
            simplified = pathops.simplify(po)
            contours = sum(1 for v, _ in simplified if v == pathops.PathVerb.MOVE)
            self.assertEqual(contours, 1, f"{name} simplified into {contours} contours")
            self.assertGreater(abs(simplified.area), 1e-3, name)
            bx0, by0, bx1, by1 = simplified.bounds
            self.assertGreaterEqual(bx0, 98.0, (name, simplified.bounds))
            self.assertLessEqual(bx1, 302.0, (name, simplified.bounds))
            self.assertGreaterEqual(by0, 98.0, (name, simplified.bounds))
            self.assertLessEqual(by1, 302.0, (name, simplified.bounds))

            svg_root = ET.fromstring(
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                f"<defs>{clip_xml}</defs>"
                '<image x="100" y="100" width="200" height="200" '
                'href="data:image/png;base64,iVBORw0KGgo=" '
                'preserveAspectRatio="xMidYMid slice" clip-path="url(#c1)"/>'
                "</svg>"
            )
            self.assertEqual(project_clip_path_errors(svg_root), [], name)

        must_accept = {
            "hexagon", "octagon", "teardrop", "heart", "star5",
            "snip1Rect", "chevron", "homePlate", "trapezoid", "parallelogram",
            "diamond", "pentagon",
        }
        must_reject = {
            "flowChartCollate", "donut", "frame", "arc", "cube", "wedgeRectCallout",
        }
        self.assertTrue(must_accept <= accepted_names, must_accept - accepted_names)
        self.assertEqual(must_reject & accepted_names, set())
        self.assertGreaterEqual(len(accepted_names), 100)


class BooleanClipPathTests(unittest.TestCase):
    def test_clip_topology_uses_the_image_origin_after_emu_rounding(self) -> None:
        spec = {
            "operation": "subtract",
            "id": "clip",
            "as_clip_path": True,
            "operands": [
                {"type": "rect", "frame": [0, 0.00006, 400, 300]},
                {"type": "rect", "frame": [200, 0.00012, 10, 330]},
            ],
        }
        for operation in ("subtract", "partition", "fragment"):
            with self.subTest(operation=operation), self.assertRaisesRegex(ValueError, "2 contours"):
                render_boolean_spec_fragments({**spec, "operation": operation})

        # The second bridge survives document and tight-frame rounding. Only
        # one of the two actual image origins collapses it to zero thickness.
        spec["operands"][0]["frame"][1] = 0.00011
        spec["operands"][1]["frame"][1] = 0.00017
        clip = render_boolean_spec_fragments(spec)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            slide = root / "slide.svg"
            PILImage.new("RGB", (400, 301)).save(root / "photo.png")
            image = (
                '<image y="0" width="400" height="301" href="photo.png" '
                'preserveAspectRatio="xMidYMid slice" clip-path="url(#clip)"/>'
            )
            content = f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720"><defs>{clip}</defs>{image}</svg>'
            self.assertEqual(_check_slide(slide, content)["errors"], [])
            xml, *_ = convert_svg_to_slide_shapes(slide, resource_root=root)
            self.assertIn("<a:custGeom>", xml)
            shifted = image.replace('y="0"', 'y="0.00005"')
            report = _check_slide(slide, content.replace("</svg>", shifted + "</svg>"))
            self.assertTrue(any("2 contours" in e for e in report["errors"]), report)
            with self.assertRaisesRegex(SvgNativeConversionError, "2 contours"):
                convert_svg_to_slide_shapes(slide, resource_root=root)

    def test_object_bounding_box_clip_uses_each_image_extent(self) -> None:
        content = (
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
            '<defs><clipPath id="clip" clipPathUnits="objectBoundingBox">'
            '<polygon points="0 0 1 0 1 1 0.55 1 0.55 0.0000004 0.5 0.0000004 0.5 1 0 1"/>'
            '</clipPath></defs><image width="400" height="400" clip-path="url(#clip)"/></svg>'
        )
        self.assertEqual(project_clip_path_errors(ET.fromstring(content)), [])
        short = content.replace('height="400"', 'height="200"')
        errors = project_clip_path_errors(ET.fromstring(short))
        self.assertTrue(any("2 contours" in error for error in errors), errors)

    def test_boolean_notch_subtract_and_partition_emit_valid_clip_paths(self) -> None:
        spec = {
            "operation": "subtract",
            "id": "notched-photo",
            "as_clip_path": True,
            "operands": [
                {"type": "rect", "frame": [100, 100, 400, 300], "rx": 16},
                {"type": "circle", "cx": 500, "cy": 100, "r": 80},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec_file = root / "spec.json"
            spec_file.write_text(json.dumps(spec), encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                rc = shape_boolean_svg.main(["render-spec", "--input", str(spec_file)])
            self.assertEqual(rc, 0, stderr.getvalue())
            clip_xml = stdout.getvalue().strip()
            self.assertTrue(clip_xml.startswith('<clipPath id="notched-photo">'), clip_xml)

            PILImage.new("RGB", (800, 600), (80, 120, 60)).save(root / "img.png")
            svg_text = (
                f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                f"<defs>{clip_xml}</defs>"
                '<image x="100" y="100" width="400" height="300" '
                'href="img.png" preserveAspectRatio="xMidYMid slice" '
                'clip-path="url(#notched-photo)"/>'
                "</svg>"
            )
            svg_path = root / "slide.svg"
            svg_path.write_text(svg_text, encoding="utf-8")
            self.assertEqual(project_clip_path_errors(ET.fromstring(svg_text)), [])
            slide_xml, *_ = convert_svg_to_slide_shapes(str(svg_path), resource_root=root)
            self.assertIn("<a:custGeom>", slide_xml)

            # Partition into 2 tiled photo clips via CLI --as-clip-path flag.
            part_spec = {
                "operation": "partition",
                "id": "tile-clip",
                "exclude_cutters": True,
                "operands": [
                    {"type": "rect", "frame": [100, 100, 400, 300]},
                    {"type": "rect", "frame": [295, 90, 10, 320]},
                ],
            }
            part_file = root / "part.json"
            part_file.write_text(json.dumps(part_spec), encoding="utf-8")
            stdout2, stderr2 = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout2), contextlib.redirect_stderr(stderr2):
                rc2 = shape_boolean_svg.main([
                    "render-spec", "--input", str(part_file), "--as-clip-path",
                ])
            self.assertEqual(rc2, 0, stderr2.getvalue())
            self.assertIn('<clipPath id="tile-clip-1">', stdout2.getvalue())
            self.assertIn('<clipPath id="tile-clip-2">', stdout2.getvalue())

    def test_boolean_hole_or_disjoint_clip_path_fails_closed(self) -> None:
        hole_spec = {
            "operation": "subtract",
            "id": "holed",
            "as_clip_path": True,
            "operands": [
                {"type": "rect", "frame": [100, 100, 400, 300]},
                {"type": "circle", "cx": 300, "cy": 250, "r": 60},
            ],
        }
        disjoint_spec = {
            "operation": "union",
            "id": "two-islands",
            "as_clip_path": True,
            "operands": [
                {"type": "rect", "frame": [100, 100, 100, 100]},
                {"type": "rect", "frame": [300, 100, 100, 100]},
            ],
        }
        sliver_spec = {
            "operation": "subtract",
            "id": "sliver-split",
            "as_clip_path": True,
            "operands": [
                {"type": "rect", "frame": [0, 0, 400, 300]},
                {"type": "rect", "frame": [200, 0.00004, 10, 330]},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, spec, expected_msg in (
                ("hole", hole_spec, "subpaths"),
                ("disjoint", disjoint_spec, "subpaths"),
                ("emu_sliver_split", sliver_spec, "simplified fill topology"),
            ):
                with self.subTest(case=name):
                    p = Path(tmp) / f"{name}.json"
                    p.write_text(json.dumps(spec), encoding="utf-8")
                    stderr = io.StringIO()
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                        rc = shape_boolean_svg.main(["render-spec", "--input", str(p)])
                    self.assertEqual(rc, 1)
                    self.assertIn(expected_msg, stderr.getvalue())

    def test_disjoint_image_clip_path_fails_for_freeform_and_primitives(self) -> None:
        disjoint_cases = (
            (
                "local_origin_polygon_user_space",
                '<clipPath id="c"><polygon points="0,0 410,0 410,202 386,226 0,226"/></clipPath>',
            ),
            (
                "bbox_overlap_but_fill_disjoint_triangle",
                '<clipPath id="c"><polygon points="750,80 850,80 750,170"/></clipPath>',
            ),
            (
                "disjoint_rect",
                '<clipPath id="c"><rect x="0" y="0" width="410" height="226" rx="12"/></clipPath>',
            ),
            (
                "disjoint_circle",
                '<clipPath id="c"><circle cx="200" cy="200" r="100"/></clipPath>',
            ),
            (
                "disjoint_ellipse",
                '<clipPath id="c"><ellipse cx="200" cy="200" rx="120" ry="80"/></clipPath>',
            ),
            (
                "disjoint_object_bbox",
                '<clipPath id="c" clipPathUnits="objectBoundingBox">'
                '<polygon points="1.2,0 2.0,0 2.0,1 1.2,1"/></clipPath>',
            ),
        )
        for name, clip_def in disjoint_cases:
            with self.subTest(case=name):
                svg_text = (
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                    f'<defs>{clip_def}</defs>'
                    '<image x="814" y="138" width="410" height="226" '
                    'preserveAspectRatio="xMidYMid slice" clip-path="url(#c)"/></svg>'
                )
                errors = project_clip_path_errors(ET.fromstring(svg_text))
                self.assertTrue(
                    any("does not intersect the target image frame" in err for err in errors),
                    errors,
                )

        valid_cases = (
            (
                "canvas_aligned_polygon",
                '<clipPath id="c">'
                '<polygon points="814,138 1224,138 1224,340 1200,364 814,364"/>'
                '</clipPath>',
            ),
            (
                "partial_overflow_arch_circle",
                '<clipPath id="c"><circle cx="1019" cy="364" r="220"/></clipPath>',
            ),
        )
        for name, clip_def in valid_cases:
            with self.subTest(case=name):
                svg_text = (
                    f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">'
                    f'<defs>{clip_def}</defs>'
                    '<image x="814" y="138" width="410" height="226" '
                    'preserveAspectRatio="xMidYMid slice" clip-path="url(#c)"/></svg>'
                )
                self.assertEqual(project_clip_path_errors(ET.fromstring(svg_text)), [])


class IconBatchSearchTests(unittest.TestCase):
    def _batch(self, *args: str, stdin: str = "", expected: int = 0) -> dict:
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ["search-batch", "--library", "tabler-outline", *args]
        with mock.patch("sys.stdin", io.StringIO(stdin)), contextlib.redirect_stdout(stdout):
            with contextlib.redirect_stderr(stderr):
                code = icon_sync.main(argv)
        self.assertEqual(code, expected, stderr.getvalue())
        if expected:
            self.assertEqual(stdout.getvalue(), "")
            self.assertIn("[ERROR]", stderr.getvalue())
            return {}
        self.assertEqual(len(stdout.getvalue().splitlines()), 1)
        return json.loads(stdout.getvalue())

    def test_stdin_loads_once_and_ranks_each_concept(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "tabler-outline"
            library.mkdir()
            for name in ("up", "arrow-up", "arrow-up-left", "bulb"):
                (library / f"{name}.svg").write_text("<svg><!-- tags: [idea] --></svg>", encoding="utf-8")
            with (
                mock.patch.object(icon_sync, "_GLOBAL_ICONS_DIR", root),
                mock.patch.object(icon_sync, "_load_icon_catalog", wraps=icon_sync._load_icon_catalog) as load,
                mock.patch.object(icon_sync, "_read_svg_header_metadata", wraps=icon_sync._read_svg_header_metadata)
                as headers,
            ):
                data = self._batch("--limit", "2", "--input", "-", stdin='["up","arrow up","idea","missing"]')
            load.assert_called_once_with("tabler-outline", root)
            self.assertEqual(headers.call_count, 4)
            self.assertEqual(data["library"], "tabler-outline")
            self.assertEqual(data["limit"], 2)
            results = data["results"]
            self.assertEqual(results["missing"], [])
            self.assertEqual([item["id"] for item in results["up"]], ["tabler-outline/up", "tabler-outline/arrow-up"])
            self.assertGreater(results["up"][0]["score"], results["up"][1]["score"])
            for term in ("up", "arrow up", "idea"):
                singles = icon_sync.search_icons([term], library=data["library"], limit=2, global_dir=root)
                self.assertEqual([item["id"] for item in results[term]], [pair[0] for pair in singles])

    def test_positional_concepts_and_json_file_match(self) -> None:
        data = self._batch("arrow up", "home")
        self.assertEqual(data["limit"], 4)
        self.assertEqual(data["results"]["arrow up"][0]["id"], "tabler-outline/arrow-up")
        self.assertEqual(data["results"]["home"][0]["id"], "tabler-outline/home")
        self.assertEqual(len(data["results"]["home"]), 4)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "terms.json"
            path.write_text('["arrow up", "home"]', encoding="utf-8")
            self.assertEqual(data, self._batch("--input", str(path)))

    def test_invalid_terms_fail_before_catalog_load(self) -> None:
        with mock.patch.object(icon_sync, "_load_icon_catalog") as load:
            for raw in ("", "[", "[]", "{}", '"home"', '["home", 42]', '[" "]', '["/"]'):
                with self.subTest(raw=raw):
                    self._batch("--input", "-", stdin=raw, expected=1)
            self._batch(expected=1)
            self._batch(" ", expected=1)
            self._batch("home", "--input", "-", stdin='["up"]', expected=1)
            self._batch("--limit", "0", "home", expected=1)
            load.assert_not_called()


class IconSearchTests(unittest.TestCase):
    def test_exact_tag_precedes_weak_name_substring(self) -> None:
        matches = icon_sync.search_icons(["risk"], library="tabler-outline", limit=20)
        self.assertIn("tags: risk", matches[0][1])
        self.assertIn("substring", dict(matches)["tabler-outline/asterisk"])

    def test_search_finds_tabler_tags_filled_mirror_and_simple_icons_titles(self) -> None:
        idea_outline = icon_sync.search_icons(["idea"], library="tabler-outline", limit=20)
        self.assertTrue(
            any(icon_id == "tabler-outline/bulb" for icon_id, _ in idea_outline),
            idea_outline,
        )

        idea_filled = icon_sync.search_icons(["idea"], library="tabler-filled", limit=20)
        self.assertTrue(
            any(icon_id == "tabler-filled/bulb" for icon_id, _ in idea_filled),
            idea_filled,
        )

        growth = icon_sync.search_icons(["growth"], limit=20)
        self.assertTrue(len(growth) > 0, growth)

        github = icon_sync.search_icons(["github"], library="simple-icons", limit=10)
        self.assertEqual(github[0][0], "simple-icons/github")

        # Title-only match on simple-icons (1&1 -> filename 1and1.svg, title 1&1)
        amp = icon_sync.search_icons(["1&1"], library="simple-icons", limit=10)
        self.assertTrue(any(icon_id == "simple-icons/1and1" for icon_id, _ in amp), amp)

    def test_search_cli_and_sync_cli_both_work(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rc = icon_sync.main(["search", "idea", "--library", "tabler-outline", "--limit", "5"])
        self.assertEqual(rc, 0, stderr.getvalue())
        self.assertIn("tabler-outline/", stdout.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "deck"
            project.mkdir()
            stderr_sync = io.StringIO()
            with contextlib.redirect_stderr(stderr_sync):
                rc_sync = icon_sync.main([str(project), "tabler-outline/bulb", "simple-icons/github"])
            self.assertEqual(rc_sync, 0, stderr_sync.getvalue())
            self.assertTrue((project / "icons/tabler-outline/bulb.svg").is_file())
            self.assertTrue((project / "icons/simple-icons/github.svg").is_file())

    def test_search_stays_read_only_even_when_search_dir_exists_in_cwd(self) -> None:
        # M10: `search` is unconditionally reserved as the read-only subcommand.
        with tempfile.TemporaryDirectory() as tmp:
            search_dir = Path(tmp) / "search"
            search_dir.mkdir()
            prev_cwd = os.getcwd()
            try:
                os.chdir(tmp)
                with mock.patch.object(icon_sync, "sync_icons", wraps=icon_sync.sync_icons) as spy:
                    for query in ("tabler-outline/bulb", "git/branch"):
                        with self.subTest(query=query):
                            stdout, stderr = io.StringIO(), io.StringIO()
                            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                                icon_sync.main(["search", query])
                            spy.assert_not_called()
                            self.assertFalse((search_dir / "icons").exists())
                # Explicitly passing ./search still syncs a directory named search.
                with contextlib.redirect_stderr(io.StringIO()):
                    rc = icon_sync.main(["./search", "tabler-outline/bulb"])
                self.assertEqual(rc, 0)
                self.assertTrue((search_dir / "icons/tabler-outline/bulb.svg").is_file())
            finally:
                os.chdir(prev_cwd)


class AssetSearchHintTests(unittest.TestCase):
    def test_no_matches_suggest_concrete_english_terms_on_stderr(self) -> None:
        for main, args, expected, example in (
            (icon_sync.main, ["search", "增长", "--library", "tabler-outline"], 1, "arrow"),
            (icon_sync.main, ["search-batch", "增长", "home", "--library", "tabler-outline"], 0, "arrow"),
            (sound_sync.main, ["list", "--query", "点击"], 0, "click"),
        ):
            with self.subTest(args=args):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = main(args)
                self.assertEqual(code, expected)
                self.assertIn("English", err.getvalue())
                self.assertIn(example, err.getvalue())
                if args[0] == "search-batch":
                    results = json.loads(out.getvalue())["results"]
                    self.assertEqual(results["增长"], [])
                    self.assertEqual(results["home"][0]["id"], "tabler-outline/home")
                else:
                    self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
