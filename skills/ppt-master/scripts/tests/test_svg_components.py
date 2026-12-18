#!/usr/bin/env python3
"""PPT Master - SVG Component Authoring Tests

Check project scope, XML substitution and guarded publication through the CLI.

Usage:
    python3 -m unittest tests.test_svg_components

Examples:
    python3 -m unittest tests.test_svg_components.ComponentTests

Dependencies:
    Standard library and the local SVG component tool.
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
from xml.sax.saxutils import quoteattr

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import svg_write_guard  # noqa: E402
from svg_components import main  # noqa: E402
from svg_xml import SVG_NS  # noqa: E402


def _instance(params, name="item", attrs=""):
    encoded = quoteattr(json.dumps(params, ensure_ascii=False))
    return f'<g data-pptx-component="{name}" data-pptx-component-params={encoded} {attrs}/>'


def _page(body):
    return (f'<svg xmlns="{SVG_NS}" viewBox="0 0 1280 720">\r\n'
            f'<!-- keep bytes -->{body}\r\n</svg>\r\n').encode()


class ComponentTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.slide = self.project / "svg_output" / "01.svg"
        self.slide.parent.mkdir()
        self.manifest = self.project / "svg_components.json"
        self.item = {
            "template": '<circle r="{{r}}"/><text y="20"><tspan>{{label}}</tspan> {{label}}</text>',
            "params": {"r": {"type": "number", "default": 5}, "label": {"required": True}},
            "x": 10, "y": -7,
        }
        self._define(item=self.item)

    def _define(self, **components):
        self.manifest.write_text(json.dumps({"components": components}), encoding="utf-8")

    def _cli(self, *args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(map(str, args)))
        self.assertEqual(code, expected, out.getvalue() + err.getvalue())
        self.assertEqual((out if expected else err).getvalue(), "")
        return json.loads((err if expected else out).getvalue())

    def _reject(self, body):
        original = _page(body)
        self.slide.write_bytes(original)
        error = self._cli("expand", self.slide, expected=2)["error"]
        self.assertTrue(error)
        self.assertEqual(self.slide.read_bytes(), original)
        return error

    def test_describe_supplies_an_executable_example(self) -> None:
        description = self._cli("describe")
        self.assertIn("svg_components.json", description["file"])
        self.manifest.write_text(json.dumps(description["manifest"]), encoding="utf-8")
        self.slide.write_bytes(_page(description["stub"]))
        self.assertEqual(self._cli("expand", self.slide)["expanded"], 1)
        self.assertEqual(ET.parse(self.slide).findtext(".//{*}text"), "A")

    def test_offsets_defaults_idempotence_and_byte_preservation(self) -> None:
        first = _instance({"label": "One"}, attrs='id="step" data-pptx-bounds="0 0 100 80"')
        second = _instance({"label": "Two", "r": 8, "x": 0}, attrs='data-pptx-component-y="2.5"')
        self.slide.write_bytes(_page(first + second))
        other = self.slide.with_name("02.svg")
        other.write_bytes(_page('<g id="detail">' + first + "</g>"))
        self.assertEqual(self._cli("expand", self.slide), dict(expanded=2, changed=1, checked=1))
        self.assertEqual(self._cli("expand", self.project), dict(expanded=1, changed=1, checked=2))
        before = self.slide.read_bytes()
        self.assertTrue(before.startswith(_page("").split(b"\r\n</svg>")[0]))
        self.assertTrue(before.endswith(b"\r\n</svg>\r\n"))
        a, b = ET.fromstring(before)
        self.assertEqual(a.attrib, {
            "id": "step", "data-pptx-bounds": "0 0 100 80",
            "data-pptx-component-expanded": "item", "transform": "translate(10 -7)",
        })
        self.assertEqual(b.get("transform"), "translate(0 2.5)")
        self.assertEqual([a[0].get("r"), b[0].get("r")], ["5", "8"])
        self.assertEqual(b[1][0].tail, " Two")
        with patch("svg_write_guard.os.replace") as replace:
            self.assertEqual(self._cli("expand", self.project), dict(expanded=0, changed=0, checked=2))
            replace.assert_not_called()
        self.assertEqual(self.slide.read_bytes(), before)

    def test_xml_and_slots_in_values_cannot_introduce_markup_or_new_expansions(self) -> None:
        value = '''</text><g data-pptx-component="other"/> " ' & > {{label}} Ω'''
        self._define(item=dict(self.item, template='<text data-name="{{label}}">{{label}}</text>'))
        self.slide.write_bytes(_page(_instance({"label": value})))
        self._cli("expand", self.project)
        data = self.slide.read_bytes()
        self.assertIn(b"&lt;/text&gt;", data)
        self.assertIn(b"&amp;", data)
        self.assertIn(b"&quot;", data)
        group, = ET.fromstring(data)
        text, = group
        self.assertEqual(text.text, value)
        self.assertEqual(text.attrib, {"data-name": value})
        self.assertEqual(self._cli("expand", self.slide)["expanded"], 0)
        self._reject(_instance({"label": "\x01"}))

    def test_multi_page_expansion_preserves_namespace_and_existing_transforms(self) -> None:
        self.slide.write_bytes(_page(_instance({"label": "One"})))
        other = self.slide.with_name("02.svg")
        other.write_text(
            f'<s:svg xmlns:s="{SVG_NS}" viewBox="0 0 1280 720">'
            '<s:g transform="scale(2)" data-pptx-component="item" '
            """data-pptx-component-params='{"label":"Two"}'></s:g></s:svg>""",
            encoding="utf-8",
        )
        self.assertEqual(self._cli("expand", self.project), dict(expanded=2, changed=2, checked=2))
        for path, label in ((self.slide, "One"), (other, "Two")):
            group, = ET.parse(path).getroot()
            self.assertEqual(group.tag, f"{{{SVG_NS}}}g")
            self.assertEqual(group.findtext(f".//{{{SVG_NS}}}tspan"), label)
        self.assertEqual(ET.parse(other).getroot()[0].get("transform"), "scale(2) translate(10 -7)")

    def test_parameter_errors_are_explicit_and_leave_source_intact(self) -> None:
        self.assertIn("missing required", self._reject(_instance({})))
        self.assertIn("Unknown component", self._reject(_instance({}, "missing")))
        for params in ([], {"label": 1}, {"label": "A", "typo": 3}, {"label": "A", "r": True},
                       {"label": "A", "x": "10"}, {"label": "A", "y": float("nan")}):
            with self.subTest(params=params):
                self._reject(_instance(params))
        self._reject(_instance({"label": "A", "y": 2}, attrs='data-pptx-component-y="30"'))
        self._reject(_instance({"label": "A"}, attrs='data-pptx-component-x="inf"'))
        for raw in ('{"label":"A","label":"B"}', "{"):
            self._reject(f"""<g data-pptx-component="item" data-pptx-component-params='{raw}'/>""")

    def test_bad_schema_and_undeclared_slots_fail_before_publication(self) -> None:
        for field in ({"type": "number", "default": "A"}, {"required": True, "default": "A"},
                      {"type": "xml"}, {"required": False}, {"require": True}, []):
            with self.subTest(field=field):
                self._define(item={"template": "<text>{{label}}</text>", "params": {"label": field}})
                self._reject(_instance({}))
        self._define(item={"template": "<text>{{typo}}</text>"})
        self.assertIn("undeclared", self._reject(_instance({})))

    def test_recursive_nested_and_cyclic_definitions_are_all_rejected(self) -> None:
        for target in ("item", "other"):
            self._define(item={"template": _instance({}, target)}, other={"template": _instance({})})
            self.assertIn("recursive", self._reject(_instance({})))
        self._define(item={"template": _instance({}, "leaf")}, leaf={"template": '<circle r="2"/>'})
        self.assertIn("nested", self._reject(_instance({})))

    def test_only_empty_groups_and_concrete_geometry_are_accepted(self) -> None:
        for body in ('<rect data-pptx-component="item"/>', '<g data-pptx-component="item">text</g>',
                     '<g data-pptx-component="item"><circle/></g>', '<defs>' + _instance({"label": "A"}) + '</defs>'):
            self._reject(body)
        for fragment in ("", "<g/>", "<script/>", '<text onload="x">A</text>', '<use href="#x"/>',
                         '<g data-pptx-visual-spec="1"/>', "<rect><circle/></rect>", "<text>"):
            with self.subTest(fragment=fragment):
                self._define(item={"template": fragment})
                self._reject(_instance({}))
        self._define(item={"template": '<circle id="fixed" r="10"/>'})
        self.assertIn("Duplicate id", self._reject(_instance({}) * 2))

    def test_project_scope_rejects_outside_paths_and_linked_manifests(self) -> None:
        outside = self.project / "other.svg"
        outside.write_bytes(_page(_instance({"label": "A"})))
        self.assertIn("svg_output", self._cli("expand", outside, expected=2)["error"])
        child = self.project / "child"
        slide = child / "svg_output" / "01.svg"
        slide.parent.mkdir(parents=True)
        slide.write_bytes(outside.read_bytes())
        self.assertIn("svg_components.json", self._cli("expand", child, expected=2)["error"])
        try:
            (child / self.manifest.name).symlink_to(self.manifest)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        self.assertIn("symlink", self._cli("expand", slide, expected=2)["error"])
        self.assertEqual(slide.read_bytes(), outside.read_bytes())

    def test_batch_validates_every_page_before_writing_and_checks_stale_bytes(self) -> None:
        first = _page(_instance({"label": "Ready"}))
        self.slide.write_bytes(first)
        other = self.slide.with_name("02.svg")
        other.write_bytes(_page(_instance({})))
        self.assertIn("02.svg", self._cli("expand", self.project, expected=2)["error"])
        self.assertEqual(self.slide.read_bytes(), first)
        publish = svg_write_guard.guarded_svg_replace
        newer = _page("<text>Newer edit</text>")

        def competing_edit(path, digest, payload):
            path.write_bytes(newer)
            publish(path, digest, payload)

        with patch("svg_write_guard.guarded_svg_replace", competing_edit):
            self.assertIn("changed on disk", self._cli("expand", self.slide, expected=2)["error"])
        self.assertEqual(self.slide.read_bytes(), newer)
