#!/usr/bin/env python3
"""Exercise native preset stroke options from the CLI through DrawingML."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from itertools import product
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import preset_shape_svg  # noqa: E402
from pptx_to_svg.emu_units import NS  # noqa: E402
from pptx_to_svg.ln_to_svg import resolve_stroke  # noqa: E402
from pptx_to_svg.preset_authoring import (  # noqa: E402
    materialize_compact_authored_preset_tree,
    render_preset_shape_fragment,
    validate_authored_preset_tree,
)
from pptx_to_svg.preset_shorthand import expand_preset_shorthands_in_svg_text  # noqa: E402
from svg_quality.checker import SVGQualityChecker  # noqa: E402
from svg_to_pptx.drawingml.converter import (  # noqa: E402
    SvgNativeConversionError,
    convert_svg_to_slide_shapes,
)


_FRAME = (100, 100, 200, 200)
_CLI_FRAME = ["--id", "orbit", "--frame", *map(str, _FRAME)]
_DEFS = (
    '<defs><marker id="tip" orient="auto-start-reverse" markerWidth="4" markerHeight="2">'
    '<polygon points="0,0 10,5 0,10" fill="#123456"/></marker>'
    '<marker id="dot" orient="auto"><circle cx="5" cy="5" r="4" fill="#123456"/></marker></defs>'
)


class PresetLineEndTests(unittest.TestCase):
    def _run(self, *args: str, stdin: str = "", success: bool = True) -> str:
        out, err = io.StringIO(), io.StringIO()
        with (
            patch.object(preset_shape_svg, "read_utf8_stdin", return_value=stdin),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = preset_shape_svg.main(list(args))
        if success:
            self.assertEqual(code, 0, err.getvalue())
            return out.getvalue()
        self.assertNotEqual(code, 0, out.getvalue())
        self.assertEqual(out.getvalue(), "")
        return err.getvalue()

    def _export(self, fragment: str, *, valid: bool = True, defs: str = _DEFS) -> ET.Element | None:
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">{defs}'
            f'<g id="orbit-group" data-pptx-bounds="100 100 200 200">{fragment}</g></svg>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "01_arc.svg"
            source.write_text(svg, encoding="utf-8")
            result = SVGQualityChecker().check_file(str(source))
            if not valid:
                self.assertTrue(result["errors"], result)
                with self.assertRaises(SvgNativeConversionError):
                    convert_svg_to_slide_shapes(source, resource_root=source.parent)
                return None
            self.assertEqual(result["errors"], [], result)
            self.assertEqual(result["warnings"], [], result)
            xml = convert_svg_to_slide_shapes(source, resource_root=source.parent)[0]
        return ET.fromstring(xml)

    def test_arc_cli_preserves_local_markers_and_exact_miter(self) -> None:
        fragment = self._run(
            "render", "arc", *_CLI_FRAME,
            "--stroke", "#123456", "--stroke-dasharray", "6 4",
            "--stroke-linejoin", "miter", "--stroke-miterlimit", "1.123454999",
            "--marker-start", "tip", "--marker-end", "url(#dot)",
        )
        group = ET.fromstring(fragment)
        self.assertEqual(group.get("stroke-miterlimit"), "1.123454999")
        self.assertEqual(group[0].get("stroke"), "none")
        for key, target in (("marker-start", "url(#tip)"), ("marker-end", "url(#dot)")):
            self.assertIsNone(group.get(key))
            self.assertIsNone(group[0].get(key))
            self.assertEqual(group[1].get(key), target)

        self.assertEqual(materialize_compact_authored_preset_tree(group), 1)
        self.assertEqual(validate_authored_preset_tree(group), [])
        self.assertEqual(group[0].get("marker-start"), "url(#tip)")
        self.assertEqual(group[0].get("marker-end"), "url(#dot)")
        self.assertIsNone(group[1][0].get("marker-start"))
        self.assertEqual(group[1][1].get("marker-start"), "url(#tip)")
        self.assertEqual(group[1][1].get("marker-end"), "url(#dot)")

        slide = self._export(fragment)
        self.assertEqual(len(slide.findall(".//p:sp", NS)), 1)
        sp_pr = slide.find(".//p:spPr", NS)
        self.assertEqual(sp_pr.find("a:prstGeom", NS).get("prst"), "arc")
        line = sp_pr.find("a:ln", NS)
        self.assertEqual(line.find("a:miter", NS).get("lim"), "112345")
        self.assertEqual(line.find("a:headEnd", NS).attrib, {"type": "triangle", "w": "sm", "len": "lg"})
        self.assertEqual(line.find("a:tailEnd", NS).get("type"), "oval")
        imported = resolve_stroke(sp_pr, None)
        self.assertEqual(imported.attrs["stroke-miterlimit"], "1.12345")
        self.assertEqual(len(imported.defs), 2)
        self.assertIn("marker-start", imported.attrs)
        self.assertIn("marker-end", imported.attrs)

    def test_imported_line_ends_keep_all_90_buckets_on_short_lines(self) -> None:
        kinds = ("triangle", "arrow", "stealth", "diamond", "oval")
        sizes = ("sm", "med", "lg")
        defs, lines, expected = [], [], []
        seq = [0]
        for index, (kind, width, length) in enumerate(product(kinds, sizes, sizes)):
            props = ET.fromstring(
                f'<p:spPr xmlns:p="{NS["p"]}" xmlns:a="{NS["a"]}"><a:ln w="19050">'
                '<a:solidFill><a:srgbClr val="123456"/></a:solidFill></a:ln></p:spPr>'
            )
            for tag in ("headEnd", "tailEnd"):
                end = ET.SubElement(props[0], f'{{{NS["a"]}}}{tag}', type=kind, w=width, len=length)
                expected.append((tag, end.attrib))
            stroke = resolve_stroke(props, None, id_seq=seq)
            defs.extend(stroke.defs)
            x, y = 110 + 20 * (index % 9), 120 + 35 * (index // 9)
            line = ET.Element("line", x1=str(x), y1=str(y), x2=str(x + 8), y2=str(y), **stroke.attrs)
            lines.append(ET.tostring(line, encoding="unicode"))
        slide = self._export("".join(lines), defs="<defs>" + "".join(defs) + "</defs>")
        actual = [(node.tag.split("}")[1], node.attrib) for node in slide.iter()
                  if node.tag.endswith(("}headEnd", "}tailEnd"))]
        self.assertEqual(len(actual), 90)
        self.assertEqual(actual, expected)

    def test_connect_shorthand_distinguishes_automatic_and_explicit_medium(self) -> None:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
            '<rect id="a" x="110" y="120" width="40" height="40" fill="#123456"/>'
            '<rect id="b" x="158" y="120" width="40" height="40" fill="#123456"/>'
            '<g id="auto" data-pptx-connect="a -> b" stroke-width="2" marker-end="arrow"/>'
            '<g id="fixed" data-pptx-connect="a -> b" stroke-width="2" marker-end="arrow" '
            'data-pptx-marker-size="med"/></svg>'
        )
        expanded, _, _ = expand_preset_shorthands_in_svg_text(svg)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "01_connect.svg"
            source.write_text(expanded, encoding="utf-8")
            xml, *_ = convert_svg_to_slide_shapes(source, resource_root=source.parent)
        ends = ET.fromstring(xml).findall(".//p:cxnSp/p:spPr/a:ln/a:tailEnd", NS)
        self.assertEqual([end.attrib for end in ends], [
            {"type": "triangle", "w": size, "len": size} for size in ("sm", "med")
        ])

    def test_none_is_a_bare_marker_id_in_cli_and_batch(self) -> None:
        cli = self._run("render", "arc", *_CLI_FRAME, "--stroke", "#123456", "--marker-end", "none")
        batch = self._run("render-batch", "--input", "-", stdin=json.dumps([{
            "preset": "arc", "id": "orbit", "frame": _FRAME, "stroke": "#123456", "marker_end": "none",
        }]))
        self.assertEqual(cli, batch)
        self.assertIn('marker-end="url(#none)"', cli)
        slide = self._export(cli, defs=_DEFS.replace('id="dot"', 'id="none"'))
        self.assertEqual(slide.find(".//a:tailEnd", NS).get("type"), "oval")

    def test_batch_single_ends_and_connector(self) -> None:
        items = [
            {
                "preset": "arc", "id": "orbit", "frame": _FRAME,
                "adjustments": {"adj1": 16200000.0}, "rotate": 12.5,
                "stroke": "#123456", "stroke_miterlimit": 1.016,
                "marker_start": "url(#tip)", "stroke_dasharray": "none",
            },
            {
                "preset": "curvedConnector3", "object_kind": "connector",
                "id": "link", "frame": _FRAME, "stroke": "#123456",
                "stroke_miterlimit": "4.000", "marker_end": "dot",
            },
        ]
        fragments = self._run("render-batch", "--input", "-", stdin=json.dumps(items))
        self.assertIn('stroke-miterlimit="4"', fragments)
        slide = self._export(fragments)
        arc = slide.find(".//p:sp/p:spPr/a:ln", NS)
        connector = slide.find(".//p:cxnSp/p:spPr/a:ln", NS)
        self.assertEqual(arc.find("a:miter", NS).get("lim"), "101600")
        self.assertEqual(connector.find("a:miter", NS).get("lim"), "400000")
        self.assertEqual(arc.find("a:headEnd", NS).get("type"), "triangle")
        self.assertIsNone(arc.find("a:tailEnd", NS))
        self.assertIsNone(connector.find("a:headEnd", NS))
        self.assertEqual(connector.find("a:tailEnd", NS).get("type"), "oval")

    def test_clip_and_missing_stroke_fail_in_both_modes(self) -> None:
        for key, value in (("marker_start", "tip"), ("marker_end", "dot"), ("stroke_miterlimit", "4")):
            flag = "--" + key.replace("_", "-")
            for clip in (False, True):
                with self.subTest(key=key, clip=clip):
                    opts = ["--as-clip-path"] if clip else ["--fill", "#123456", "--stroke", "none"]
                    error = self._run("render", "rect", *_CLI_FRAME, *opts, flag, value, success=False)
                    self.assertIn("--as-clip-path" if clip else "--stroke", error)
                    batch = [
                        {"preset": "rect", "id": "first", "frame": _FRAME, "fill": "#123456"},
                        {"preset": "rect", "id": "second", "frame": _FRAME, "as_clip_path": clip, key: value},
                    ]
                    error = self._run("render-batch", "--input", "-", stdin=json.dumps(batch), success=False)
                    self.assertIn("items[1]", error)

    def test_miter_numeric_precision_and_invalid_values(self) -> None:
        payload = '[{"preset":"arc","id":"a","frame":[1,2,3,4],"stroke":"#123456","stroke_miterlimit":VALUE}]'
        for value in ("0.999999999999999999", "21474.836470000000001", "9" * 306):
            with self.subTest(value=value):
                error = self._run(
                    "render-batch", "--input", "-", stdin=payload.replace("VALUE", value), success=False,
                )
                self.assertIn("stroke-miterlimit", error)
        self._run("render-batch", "--input", "-", stdin=payload.replace("VALUE", "1e" + "9" * 32), success=False)
        for value in ("0.5", "4px", "\uff14", "1e2"):
            with self.subTest(value=value):
                error = self._run(
                    "render", "arc", *_CLI_FRAME,
                    "--stroke", "#123456", "--stroke-miterlimit", value, success=False,
                )
                self.assertIn("stroke-miterlimit", error)

    def test_marker_requires_one_open_unfilled_visible_contour(self) -> None:
        for preset, options in (
            ("rect", ()), ("ellipse", ()), ("blockArc", ()), ("can", ()), ("bracketPair", ()),
            ("arc", ("--adjust", "adj1=0deg", "--adjust", "adj2=0deg")),
            ("arc", ("--fill", "#123456")), ("arc", ("--stroke-opacity", "0")),
            ("arc", ("--stroke-width", "0")),
        ):
            with self.subTest(preset=preset, options=options):
                self._run(
                    "render", preset, *_CLI_FRAME, "--stroke", "#123456",
                    "--marker-end", "dot", *options, success=False,
                )
        for value in ("", "url(http://example.invalid/a)", "#tip", "bad id"):
            with self.subTest(value=value):
                self._run(
                    "render", "arc", *_CLI_FRAME, "--stroke", "#123456",
                    "--marker-start", value, success=False,
                )

    def test_checker_and_exporter_reject_invalid_marker_placement_or_definition(self) -> None:
        fragment = render_preset_shape_fragment(
            "arc", _FRAME, element_id="orbit",
            style={"fill": "none", "stroke": "#123456", "marker-start": "url(#tip)"},
        )
        for invalid in (
            fragment.replace("url(#tip)", "url(#missing)"),
            fragment.replace('fill="none"', 'fill="#112233"'),
            fragment.replace('stroke="#123456"', 'stroke="#AABBCC"'),
            fragment.replace('stroke="none"', 'stroke="none" marker-start="url(#tip)"'),
        ):
            with self.subTest(fragment=invalid):
                self._export(invalid, valid=False)
        rect = render_preset_shape_fragment(
            "rect", _FRAME, element_id="box", style={"fill": "none", "stroke": "#123456"},
        )
        self._export(rect.replace("<path ", '<path marker-end="url(#dot)" '), valid=False)
