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
from zipfile import ZipFile

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import svg_write_guard  # noqa: E402
from pptx_to_svg.preset_authoring import render_preset_shape_fragment, validate_authored_preset_tree  # noqa: E402
from svg_components import main  # noqa: E402
from svg_to_pptx import create_pptx_with_native_svg  # noqa: E402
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

    def _fragment(self, xml, **fields):
        path = self.project / "fragments" / "item.svg"
        path.parent.mkdir(exist_ok=True)
        path.write_text(xml, encoding="utf-8")
        self._define(item={"file": "fragments/item.svg", **fields})
        return path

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
        self.assertEqual(self._cli("describe", "--compact"), description)
        self.assertIn("svg_components.json", description["file"])
        self.assertIn("svg_draft.py", description["source"])
        self.manifest.write_text(json.dumps(description["manifest"]), encoding="utf-8")
        self.slide.write_bytes(_page(description["stub"]))
        self.assertEqual(self._cli("expand", self.slide)["expanded"], 1)
        self.assertEqual(ET.parse(self.slide).findtext(".//{*}text"), "A")

    def test_file_scopes_defs_and_internal_ids_without_reformatting_host(self) -> None:
        self._fragment(
            f'<svg xmlns="{SVG_NS}" viewBox="0 0 40 40" font-family="Arial"><defs>'
            '<linearGradient id="paint"><stop offset="0" stop-color="#123456"/>'
            '<stop offset="1" stop-color="#FFFFFF" stop-opacity="0.4"/></linearGradient>'
            '<radialGradient id="light"><stop offset="0" stop-color="#000000"/>'
            '<stop offset="1" stop-color="#FFFFFF"/></radialGradient>'
            '<clipPath id="window"><rect id="clip" width="20" height="20" fill="url(#paint)"/></clipPath>'
            '</defs><g id="local" transform="translate(3 2)"><g id="housing">'
            '<path id="edge" fill-rule="evenodd" stroke-linecap="round" stroke-linejoin="bevel" '
            'stroke-dasharray="2 3" d="M0 0L10 0L10 10Z" fill="url(#paint)" stroke="url(#light)" '
            'fill-opacity="0.4" stroke-opacity="0.5" opacity="0.8" clip-path="url(#window)"/>'
            '</g></g></svg>', x=5, y=10,
        )
        a = _instance({"x": 15}, attrs='id="left" data-pptx-bounds="15 10 40 40" transform="scale(2)"')
        b = _instance({}, attrs='id="right" data-pptx-component-y="22"')
        original = '<linearGradient id="paint"><!-- keep gradient --></linearGradient>'
        for host in ("", f'<defs data-note="x > y">{original}</defs>', "<defs/>"):
            with self.subTest(host=host):
                source = _page(host + a + '<!-- divider -->' + b).replace(b"<svg ", b'<svg data-note="a > b" ')
                self.slide.write_bytes(source)
                self.assertEqual(self._cli("expand", self.project)["expanded"], 2)
                data = self.slide.read_bytes()
                self.assertIn(b"<!-- divider -->", data)
                self.assertIn(b"\r\n<!-- keep bytes -->", data)
                self.assertTrue(data.endswith(b"\r\n</svg>\r\n"))
                if original in host:
                    self.assertIn(original.encode(), data)
                root = ET.fromstring(data)
                defs, left, right = root
                self.assertEqual(defs.tag, f"{{{SVG_NS}}}defs")
                self.assertEqual(len(defs), 6 + int(original in host))
                ids = [node.get("id") for node in root.iter() if node.get("id")]
                self.assertEqual(len(ids), len(set(ids)))
                self.assertEqual([left.get("id"), right.get("id")], ["left", "right"])
                self.assertEqual(left.get("data-pptx-bounds"), "15 10 40 40")
                self.assertEqual(left.get("transform"), "scale(2) translate(15 10) translate(3 2)")
                self.assertEqual(right.get("transform"), "translate(5 22) translate(3 2)")
                for index, group in enumerate((left, right), 1):
                    prefix = f"cmp_item_{index}_"
                    self.assertEqual(group.get("font-family"), "Arial")
                    self.assertEqual(group[0].get("id"), prefix + "housing")
                    path = group[0][0]
                    for attr, ref in [("fill", "paint"), ("stroke", "light"), ("clip-path", "window")]:
                        self.assertEqual(path.get(attr), f"url(#{prefix}{ref})")
                        self.assertIsNotNone(defs.find(f"./*[@id='{prefix}{ref}']"))
                    clip = defs.find(f"./*[@id='{prefix}window']")
                    self.assertEqual(clip[0].get("fill"), path.get("fill"))
                self.assertEqual(self._cli("expand", self.slide)["changed"], 0)
                self.assertEqual(self.slide.read_bytes(), data)

    def test_fragment_preserves_shape_and_group_names(self) -> None:
        tags = ("path", "rect", "circle", "ellipse", "polygon", "polyline", "line")
        shapes = "".join(f'<{tag} data-pptx-shape-name="{tag}"/>' for tag in tags)
        self._fragment(f'<g data-pptx-shape-name="Regions">{shapes}</g>')
        self.slide.write_bytes(_page(_instance({})))
        self.assertEqual(self._cli("expand", self.slide)["expanded"], 1)
        group, = ET.parse(self.slide).getroot()
        self.assertEqual(group.get("data-pptx-shape-name"), "Regions")
        self.assertEqual(tuple(node.get("data-pptx-shape-name") for node in group), tags)

    def test_fragment_rejects_blank_names_and_unsupported_metadata(self) -> None:
        for source in (
            '<g><path data-pptx-shape-name=""/></g>',
            '<g data-pptx-shape-name="   "><rect/></g>',
            '<g><text data-pptx-shape-name="Label">A</text></g>',
            '<g><rect data-pptx-shape-name="Box" data-pptx-extra="1"/></g>',
        ):
            with self.subTest(source=source):
                self._fragment(source)
                self.assertIn("data-pptx-", self._reject(_instance({})))
        self._fragment('<g><path data-pptx-shape-name="{{label}}"/></g>', params={"label": {}})
        self.assertIn("data-pptx-shape-name", self._reject(_instance({"label": "  "})))

    def test_unexpanded_preset_suggests_native_atoms_before_publication(self) -> None:
        shorthand = '<g data-pptx-frame="0 0 100 50" data-pptx-preset="chevron" fill="#123456"/>'
        for source in ("template", "file"):
            with self.subTest(source=source):
                if source == "template":
                    self._define(item={"template": shorthand})
                else:
                    self._fragment(shorthand)
                error = self._reject(_instance({}))
                self.assertIn("data-pptx-preset", error)
                self.assertIn("Draft.preset()", error)
                self.assertIn("preset_shape_svg.py expand", error)

    def test_single_preset_file_keeps_placement_on_wrapper_and_exports(self) -> None:
        atom = render_preset_shape_fragment(
            "chevron", (0, 0, 200, 80), element_id="stage", adjustments={"adj": "25%"},
            style={"fill": "#2563EB", "stroke": "none"}, rotate=180,
        )
        for source in (atom, f'<svg xmlns="{SVG_NS}" font-family="Arial">{atom}</svg>'):
            with self.subTest(root=source[:4]):
                self._fragment(source, x=10, y=20)
                attrs = 'id="slot" data-pptx-bounds="50 80 200 80" transform="translate(40 60)"'
                self.slide.write_bytes(_page(_instance({}, attrs=attrs)))
                self._cli("expand", self.slide)
                root = ET.parse(self.slide).getroot()
                self.assertEqual(validate_authored_preset_tree(root), [])
                wrapper, = root
                self.assertEqual(wrapper.get("id"), "slot")
                self.assertEqual(wrapper.get("data-pptx-bounds"), "50 80 200 80")
                self.assertEqual(wrapper.get("data-pptx-component-expanded"), "item")
                self.assertEqual(wrapper.get("transform"), "translate(40 60) translate(10 20)")
                self.assertEqual(wrapper[0].attrib, ET.fromstring(atom).attrib)
                native = self._export_component()
                self.assertEqual(native.find(".//{*}prstGeom").get("prst"), "chevron")
                self.assertEqual(native.find(".//{*}avLst/{*}gd").get("fmla"), "val 25000")

    def _export_component(self) -> ET.Element:
        deck = self.project / "component.pptx"
        self.assertTrue(create_pptx_with_native_svg(
            [self.slide], deck, resource_root=self.project, pptx_structure="flat",
            enable_notes=False, animation=None, verbose=False,
        ))
        with ZipFile(deck) as package:
            return ET.fromstring(package.read("ppt/slides/slide1.xml"))

    def test_nonuniform_component_scale_loses_aspect_sensitive_preset_handles(self) -> None:
        for width, transform in ((200, 'transform="scale(2 1)"'), (400, "")):
            with self.subTest(width=width):
                self._fragment(render_preset_shape_fragment(
                    "chevron", (0, 0, width, 80), element_id="stage",
                    style={"fill": "#2563EB", "stroke": "none"},
                ))
                attrs = f'id="slot" data-pptx-bounds="0 0 400 80" {transform}'
                self.slide.write_bytes(_page(_instance({}, attrs=attrs)))
                self._cli("expand", self.slide)
                native = self._export_component()
                if transform:
                    self.assertIsNotNone(native.find(".//{*}custGeom"))
                    self.assertIsNone(native.find(".//{*}prstGeom"))
                else:
                    self.assertEqual(native.find(".//{*}prstGeom").get("prst"), "chevron")

    def test_rejects_modified_preset_paths_and_instance_metadata_before_write(self) -> None:
        atom = render_preset_shape_fragment(
            "homePlate", (0, 0, 100, 40), element_id="stage", style={"fill": "#2563EB", "stroke": "none"},
        )
        self._fragment(atom.replace(' d="', ' d="M1 1 ', 1))
        self.assertIn("differs from registry", self._reject(_instance({})))
        self._fragment(atom.replace('<g ', '<g data-pptx-extra="1" ', 1))
        self.assertIn("data-pptx-extra", self._reject(_instance({})))
        self._fragment(atom)
        error = self._reject(_instance({}, attrs='id="slot" data-pptx-authoring="preset"'))
        self.assertIn("Invalid preset after component expansion", error)

    def test_bare_group_params_and_collision_with_existing_and_inline_ids(self) -> None:
        self._fragment(
            '<g id="original"><rect id="panel" width="5" height="6"/><circle id="inline" r="1"/>'
            '<text id="legend" x="0" y="8" font-size="12" font-weight="bold" text-anchor="start">'
            '<tspan dx="1" dy="2">{{label}}</tspan></text></g>'
        )
        self._define(item={"file": "fragments/item.svg", "params": {"label": {}}},
                     other={"template": '<rect id="inline" width="1" height="1"/>'})
        self.slide.write_bytes(_page('<g id="panel"/><g id="cmp_item_1_panel"/>' +
                                    _instance({"label": "A & B"}) + _instance({}, "other")))
        self._cli("expand", self.project)
        root = ET.parse(self.slide).getroot()
        self.assertEqual(len(root), 4)
        self.assertEqual(root[2].get("id"), "original")
        self.assertNotIn(root[2][0].get("id"), {"panel", "cmp_item_1_panel"})
        self.assertNotEqual(root[2][1].get("id"), "inline")
        self.assertEqual(root[3][0].get("id"), "inline")
        self.assertEqual(root[2][2].get("id"), "legend")
        self.assertEqual(root[2][2][0].text, "A & B")

    def test_template_defs_in_prefixed_svg_and_empty_defs(self) -> None:
        self._define(item={"template": '<defs><linearGradient id="a"><stop offset="0" stop-color="{{color}}"/>'
                                      '</linearGradient></defs><rect id="face" fill="url(#a)"/>',
                           "params": {"color": {"default": "#ABCDEF"}}})
        for host in ("", "<s:defs />", "<s:defs><!-- retained --></s:defs>"):
            with self.subTest(host=host):
                self.slide.write_text(
                    f'<s:svg xmlns:s="{SVG_NS}">{host}<s:g data-pptx-component="item"/></s:svg>',
                    encoding="utf-8",
                )
                self._cli("expand", self.slide)
                defs, group = ET.parse(self.slide).getroot()
                self.assertTrue(all(n.tag.startswith(f"{{{SVG_NS}}}") for n in defs.iter()))
                self.assertEqual(defs[0][0].get("stop-color"), "#ABCDEF")
                self.assertEqual(group[0].get("fill"), f"url(#{defs[0].get('id')})")

    def test_file_exclusivity_and_project_relative_paths(self) -> None:
        path = self._fragment("<g><rect/></g>")
        path.with_suffix(".txt").write_bytes(path.read_bytes())
        for spec in ({}, {"template": "<rect/>", "file": "fragments/item.svg"}):
            self._define(item=spec)
            self.assertIn("exactly one", self._reject(_instance({})))
        for source in (None, 1, str(path), "../outside.svg", "fragments/../fragments/item.svg",
                       "C:/tmp/item.svg", r"..\outside.svg", "fragments/item.txt", "fragments/missing.svg"):
            with self.subTest(source=source):
                self._define(item={"file": source})
                self.assertIn("project", self._reject(_instance({})))

    def test_linked_file_or_parent_is_rejected(self) -> None:
        path = self._fragment("<g><rect/></g>")
        try:
            (self.project / "alias.svg").symlink_to(path)
            (self.project / "alias").symlink_to(path.parent, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"Symlinks unavailable: {exc}")
        for source in ("alias.svg", "alias/item.svg"):
            self._define(item={"file": source})
            self.assertIn("symlink", self._reject(_instance({})))

    def test_rejects_invalid_file_content_including_defs_before_publication(self) -> None:
        for source in (
            '<!DOCTYPE g [<!ENTITY a "boom">]><g><text>&a;</text></g>', "<g>", "<rect/>", "<svg><g/></svg>",
            "<svg><g><rect/></g><g><rect/></g></svg>", "<g><script/></g>", "<g><image/></g>",
            '<svg style="color:red"><g><rect/></g></svg>', '<g><rect style="fill:#111111"/></g>',
            '<g><rect fill="url(https://example.com/image.svg#x)"/></g>',
            '<g xmlns="urn:foreign"><rect/></g>', '<g><text onClick="foo">A</text></g>',
            '<g><rect data-pptx-role="title"/></g>', '<g><g data-pptx-component="item"/></g>',
            '<g id="part" data-pptx-object="group"><rect/></g>',
            '<g><rect id="same"/><rect id="same"/></g>', '<g visibility="hidden"><rect/></g>',
            '<g><defs><clipPath id="a"><script/></clipPath></defs><rect/></g>',
            '<g><defs><linearGradient id="a"><stop class="x"/></linearGradient></defs><rect/></g>',
            '<g><defs><linearGradient id="a" href="#b"/></defs><rect/></g>',
            '<g xmlns:xlink="http://www.w3.org/1999/xlink"><rect xlink:href="#b"/></g>',
            '<g><defs><radialGradient/></defs><rect/></g>', '<g><rect display="none"/></g>',
        ):
            with self.subTest(source=source):
                self._fragment(source)
                self._reject(_instance({}))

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
