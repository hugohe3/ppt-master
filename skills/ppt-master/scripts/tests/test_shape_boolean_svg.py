#!/usr/bin/env python3
"""PPT Master - Inline Boolean SVG Tests

Exercise the public CLI, byte-preserving expansion and publication guard.

Usage:
    python3 -m unittest tests.test_shape_boolean_svg

Examples:
    python3 -m unittest tests.test_shape_boolean_svg.BooleanExpansionTests

Dependencies:
    Local PPT Master modules and skia-pathops.
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import shape_boolean_svg as boolean  # noqa: E402
from resource_paths import svg_image_payload_error  # noqa: E402
from stamp_native_fallbacks import NativeFallbackStampError, stamp_file  # noqa: E402
from svg_finalize.icon_contract import reject_icon_presets  # noqa: E402
from svg_to_pptx.shape_boolean import render_boolean_spec_fragments  # noqa: E402
from svg_xml import BOOLEAN_ATTR, SVG_NS, boolean_stubs  # noqa: E402

BOX = {"type": "rect", "frame": [0, 0, 80, 80]}
CUT = {"type": "circle", "cx": 40, "cy": 40, "r": 16}
OVERLAP = {"type": "rect", "frame": [40, 0, 80, 80]}


def _stub(operation="subtract", operands=(BOX, CUT), **fields):
    spec = {"operation": operation, "operands": operands, "fill": "#0F766E", **fields}
    return f"<g {BOOLEAN_ATTR}={quoteattr(json.dumps(spec))}/>"


def _page(body):
    return f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">{body}</svg>'.encode()


class BooleanExpansionTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        self.page = self.project / "svg_output" / "01.svg"
        self.page.parent.mkdir()

    def _cli(self, *args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = boolean.main(list(map(str, args)))
        self.assertEqual(code, expected, stderr.getvalue())
        self.assertEqual((stdout if expected else stderr).getvalue(), "")
        output = (stderr if expected else stdout).getvalue()
        self.assertEqual(len(output.splitlines()), 1)
        return json.loads(output)

    def test_describe_example_is_executable_and_idempotent(self) -> None:
        contract = self._cli("describe")
        self.assertEqual(self._cli("describe", "--compact"), contract)
        self.assertEqual(set(contract["operations"]),
                         {"union", "intersect", "subtract", "combine", "xor", "fragment", "partition"})
        self.assertEqual(set(contract["operands"]), {"rect", "ellipse", "circle", "polygon", "path", "preset", "text"})
        self.assertIn("expand", contract["expand"])
        self.assertIn("Draft.boolean", contract["draft"])
        self.assertIn("render-spec", contract["render-spec"])
        self.page.write_bytes(_page(contract["stub"]))
        self.assertEqual(self._cli("expand", self.project), {"expanded": 1, "changed": 1, "checked": 1})
        before = self.page.read_bytes()
        root = ET.fromstring(before)
        self.assertEqual(boolean_stubs(root), [])
        group, = root
        self.assertEqual(group.attrib, {"id": "cutout", "data-pptx-bounds": "0 0 160 80",
                                        "data-pptx-boolean-expanded": "subtract"})
        path, = group
        self.assertEqual(path.tag, f"{{{SVG_NS}}}path")
        self.assertEqual(path.get("d").count("M"), 2)
        self.assertNotIn("id", path.attrib)
        self.assertEqual(self._cli("expand", self.project), {"expanded": 0, "changed": 0, "checked": 1})
        self.assertEqual(self.page.read_bytes(), before)

    def test_prefixed_group_preserves_outer_attributes_and_all_surrounding_bytes(self) -> None:
        before = (f'\ufeff<s:svg xmlns:s="{SVG_NS}">\r\n<!-- Ω data-pptx-boolean -->\r\n<s:g>  ').encode()
        after = b"  </s:g>\r\n<s:text>A&amp;B</s:text></s:svg>\r\n"
        attrs = {
            "id": "part", "data-pptx-bounds": "10 20 80 80", "data-pptx-placeholder": "body",
            "data-pptx-alt": "A & B", "transform": "translate(10 20)", "opacity": "0.8",
        }
        stub = ET.fromstring(_stub(fill="rgba(15,118,110,0.5)", fill_opacity=0.7, fill_rule="nonzero",
                                   stroke="#ABCDEF", stroke_width=2.5, stroke_opacity=0.2))
        stub.tag = "s:g"
        stub.attrib.update(attrs)
        self.page.write_bytes(before + ET.tostring(stub, short_empty_elements=False) + after)
        self._cli("expand", self.page)
        result = self.page.read_bytes()
        self.assertTrue(result.startswith(before) and result.endswith(after))
        group = ET.fromstring(result)[0][0]
        self.assertEqual(group.tag, f"{{{SVG_NS}}}g")
        self.assertEqual(group.attrib, {**attrs, "data-pptx-boolean-expanded": "subtract"})
        path, = group
        self.assertEqual({k: v for k, v in path.items() if k != "d"}, {
            "fill": "#0F766E", "fill-opacity": "0.35", "fill-rule": "nonzero",
            "stroke": "#ABCDEF", "stroke-width": "2.5", "stroke-opacity": "0.2",
        })

    def test_singles_match_render_spec_and_xor_matches_combine(self) -> None:
        operations = ("union", "intersect", "subtract", "xor", "combine")
        operands = [{"type": "preset", "preset": "hexagon", "frame": [0, 0, 100, 80]}, OVERLAP]
        self.page.write_bytes(_page("".join(_stub(op, operands) for op in operations)))
        self.assertEqual(self._cli("expand", self.project), {"expanded": 5, "changed": 1, "checked": 1})
        root = ET.parse(self.page).getroot()
        for op, group in zip(operations, root, strict=True):
            spec = {"id": "reference", "operation": op, "operands": operands, "fill": "#0F766E"}
            path, = group
            self.assertEqual(path.get("d"), ET.fromstring(render_boolean_spec_fragments(spec)).get("d"))
            self.assertEqual(group.get("data-pptx-boolean-expanded"), op)
        self.assertEqual(root[-1][0].get("d"), root[-2][0].get("d"))

    def test_fragment_partition_and_selected_roster(self) -> None:
        colors = ["#334455", "#CCDDEE"]
        second = self.page.with_name("02.svg")
        untouched = self.page.with_name("03.svg")
        self.page.write_bytes(_page(_stub("fragment", (BOX, OVERLAP), fills=colors)))
        second.write_bytes(_page(_stub("partition", (BOX, OVERLAP), id="band", fills=colors)))
        original = _page(_stub())
        untouched.write_bytes(original)
        self.assertEqual(self._cli("expand", self.project, second, self.page.name),
                         {"expanded": 2, "changed": 2, "checked": 2})
        self.assertEqual(untouched.read_bytes(), original)
        group = ET.parse(self.page).getroot()[0]
        self.assertEqual(group.get("data-pptx-boolean-expanded"), "fragment")
        self.assertEqual([part.get("fill") for part in group], colors + colors[:1])
        self.assertEqual([part.get("id") for part in ET.parse(second).getroot()[0]], ["band-1", "band-2"])
        self.assertEqual(self._cli("expand", self.project), {"expanded": 1, "changed": 1, "checked": 3})

    def test_piece_fills_alias_shares_validation_and_rejects_ambiguity(self) -> None:
        colors = ["#334455", "#CCDDEE"]
        for operation in ("fragment", "partition"):
            with self.subTest(operation=operation):
                spec = {"id": "pieces", "operation": operation, "operands": [BOX, OVERLAP]}
                alias = {**spec, "piece_fills": colors}
                self.assertEqual(render_boolean_spec_fragments(alias),
                                 render_boolean_spec_fragments({**spec, "fills": colors}))
                with self.assertRaisesRegex(ValueError, "both fills and piece_fills"):
                    render_boolean_spec_fragments({**alias, "fills": colors})
                with self.assertRaisesRegex(ValueError, "paint/style"):
                    render_boolean_spec_fragments(alias, as_clip_path=True)

    def test_invalid_last_page_never_publishes_first(self) -> None:
        original = _page(_stub())
        self.page.write_bytes(original)
        last = self.page.with_name("10.svg")
        stub = _stub()
        for body in (
            '<g data-pptx-boolean="{"/>', '<g data-pptx-boolean="[]"/>',
            stub.replace('"operation":', '"operation":"union","operation":'),
            stub.replace("<g ", "<path "), stub.replace("/>", ">text</g>"),
            stub.replace("/>", "><!--keep--></g>"), stub.replace("/>", "><rect/></g>"),
            stub.replace("/>", f">{stub}</g>"), f"<defs>{stub}</defs>",
            stub.replace("<g ", '<g data-pptx-preset="hexagon" '), stub.replace("<g ", '<g style="fill:red" '),
            _stub("invalid"), _stub(operands=[BOX]), _stub(operands=[BOX, {"type": "circle"}]),
            stub.replace("<g ", '<g fill="rgba(0,0,0,1)" '),
            _stub(fill_rule="invalid"), _stub(as_clip_path=True), _stub(operands=[BOX, BOX]),
            _stub(id="dup") + '<g id="dup"/>',
        ):
            with self.subTest(body=body):
                last.write_bytes(_page(body))
                self.assertIn(last.name, self._cli("expand", self.project, expected=2)["error"])
                self.assertEqual(last.read_bytes(), _page(body))
                self.assertEqual(self.page.read_bytes(), original)

    def test_rejects_symlinks_and_out_of_project_selection(self) -> None:
        original = _page(_stub())
        self.page.write_bytes(original)
        outside = self.project / "other.svg"
        outside.write_bytes(original)
        self.assertIn("svg_output", self._cli("expand", self.project, outside, expected=2)["error"])
        try:
            self.page.with_name("02.svg").symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self.assertIn("symlink", self._cli("expand", self.project, expected=2)["error"])
        self.assertEqual(self.page.read_bytes(), original)
        self.assertEqual(outside.read_bytes(), original)

    def test_concurrent_edit_aborts_batch(self) -> None:
        original, newer = _page(_stub()), _page("<g/>")
        self.page.write_bytes(original)
        other = self.page.with_name("02.svg")
        other.write_bytes(original)
        publish = boolean.guarded_svg_batch

        def competing_edit(plans, *, sync_slide_hashes):
            self.assertTrue(sync_slide_hashes)
            other.write_bytes(newer)
            publish(plans, sync_slide_hashes=sync_slide_hashes)

        with patch.object(boolean, "guarded_svg_batch", competing_edit):
            self.assertIn("changed on disk", self._cli("expand", self.project, expected=2)["error"])
        self.assertEqual(self.page.read_bytes(), original)
        self.assertEqual(other.read_bytes(), newer)

    def test_unexpanded_assets_and_fallback_stamping_are_blocked(self) -> None:
        original = _page('<metadata data-pptx-boolean=""/>')
        self.page.write_bytes(original)
        self.assertIn(BOOLEAN_ATTR, svg_image_payload_error(original))
        with self.assertRaisesRegex(ValueError, BOOLEAN_ATTR):
            reject_icon_presets(ET.fromstring(original), source="icon.svg")
        with self.assertRaisesRegex(NativeFallbackStampError, BOOLEAN_ATTR):
            stamp_file(self.page, write=True)
        self.assertEqual(self.page.read_bytes(), original)
