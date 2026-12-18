#!/usr/bin/env python3
"""PPT Master - Safety tests for the checker's opt-in style compaction.

Usage:
    python3 -m unittest tests.test_compact_svg_styles

Examples:
    python3 -m unittest tests.test_compact_svg_styles.MechanicalStyleTests

Dependencies:
    Standard library and local SVG helpers.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from compact_svg_styles import compact_mechanical  # noqa: E402
from svg_write_guard import SvgWriteConflict, guarded_svg_replace  # noqa: E402


class MechanicalStyleTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "01.svg"

    def test_probe_then_write_only_styles_and_converge(self) -> None:
        text = '  A &#xD;&amp; <tspan dx="-1">B</tspan><![CDATA[ <C> ]]>'
        geometry = """x='12' y="34" data-label="X > Y font-size='18'" xml:space="preserve" """
        source = (
            '<svg xmlns="http://www.w3.org/2000/svg">\r\n'
            '<g id="heading" style="fill:#123456" data-pptx-bounds="12 34 10 6">'
            f'<text {geometry}font-family="Arial" font-size="24" fill="#123456">{text}</text>'
            '<!-- keep -->'
            '<text x="12" y="60" style="fill:#123456;font-family:Arial;font-size:24">D</text>'
            '</g></svg>'
        ).encode()
        self.path.write_bytes(source)
        self.assertTrue(compact_mechanical(self.path))
        self.assertEqual(self.path.read_bytes(), source)
        self.assertTrue(compact_mechanical(self.path, write=True))
        output = self.path.read_bytes()
        root = ET.fromstring(output)
        self.assertEqual(root.get("font-family"), "Arial")
        self.assertEqual(root[0].get("fill"), "#123456")
        self.assertEqual(root[0].get("font-size"), "24")
        self.assertEqual(root[0].get("data-pptx-bounds"), "12 34 10 6")
        self.assertIn(text.encode(), output)
        self.assertIn(geometry.rstrip().encode(), output)
        self.assertIn(b"<!-- keep -->", output)
        self.assertIn(b"\r\n", output)
        self.assertEqual(output.count(b"font-size="), 2)  # group and literal data-label
        self.assertFalse(compact_mechanical(self.path, write=True))
        self.assertEqual(self.path.read_bytes(), output)

    def test_native_fallback_and_its_references_are_byte_identical(self) -> None:
        protected = (
            '<g id="external" fill="#001122"><rect width="15" height="3" fill="#001122"/></g>'
            '<g data-pptx-replace-with="table" data-pptx-fallback-sha256="stale">'
            '<metadata type="application/json"><![CDATA[{"cell":"expected"}]]></metadata>'
            '<g font-size="32"><text font-size="32" fill="url(#external)">actual</text></g>'
            '</g>'
        )
        sibling = '<g font-size="22"><text font-size="22" font-family="Arial">Title</text></g>'
        source = f'<svg>{protected}{sibling}</svg>'
        self.path.write_text(source, encoding="utf-8")
        self.assertTrue(compact_mechanical(self.path, write=True))
        self.assertEqual(self.path.read_text(encoding="utf-8"), source.replace(
            '<text font-size="22"', '<text'
        ))

    def test_local_icon_paint_survives_neighboring_text_cleanup(self) -> None:
        icon = '<use data-icon="chunk-filled/book" fill="#123456" x="20" y="32" width="40" height="40"/>'
        source = f'<svg><g fill="#123456">{icon}<text fill="#123456">Title</text></g></svg>'
        self.path.write_text(source, encoding="utf-8")
        self.assertTrue(compact_mechanical(self.path, write=True))
        self.assertEqual(self.path.read_text(encoding="utf-8"), source.replace(
            '<text fill="#123456">', '<text>'
        ))

    def test_unsafe_or_unresolved_context_is_left_for_the_checker(self) -> None:
        label = '<g id="label" fill="#111111"><text fill="#111111">A</text></g>'
        for source in (
            '<svg><g>',
            f'<svg data-pptx-layout="title">{label}</svg>',
            f'<svg><style>text{{fill:red}}</style>{label}</svg>',
            f'<svg>{label}<use href="#label" fill="blue"/></svg>',
            f'<svg><g data-pptx-native="chart">{label}</g></svg>',
            f'<svg><g data-pptx-authoring="preset">{label}</g></svg>',
            '<svg><g font-size="1.2em"><text font-size="1.2em">A</text></g></svg>',
            '<svg><g font-weight="bolder"><text font-weight="bolder">A</text></g></svg>',
            '<svg><text text-anchor="middle"><tspan text-anchor="middle">A</tspan></text></svg>',
            '<svg><g fill="red"><text style="fill:red" fill="blue">A</text></g></svg>',
            '<svg><g fill="red"><text style="fill:blue;fill:red">A</text></g></svg>',
            '<svg><g fill="red"><text style="fill:red;x:34">A</text></g></svg>',
        ):
            with self.subTest(source=source):
                self.path.write_text(source, encoding="utf-8")
                self.assertFalse(compact_mechanical(self.path, write=True))
                self.assertEqual(self.path.read_text(encoding="utf-8"), source)

    def test_concurrent_editor_write_survives(self) -> None:
        self.path.write_bytes(b'<svg font-size="24"><text font-size="24">A</text></svg>')
        edited = b'<svg><text>Edited</text></svg>'

        def edit_first(path, digest, payload):
            path.write_bytes(edited)
            guarded_svg_replace(path, digest, payload)

        with patch("compact_svg_styles.guarded_svg_replace", side_effect=edit_first):
            with self.assertRaises(SvgWriteConflict):
                compact_mechanical(self.path, write=True)
        self.assertEqual(self.path.read_bytes(), edited)
