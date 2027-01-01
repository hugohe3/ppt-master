#!/usr/bin/env python3
"""
PPT Master - Embedded Font Regression Tests

Build miniature static and variable TrueType fonts and inspect the resulting
EOT payloads independently of the package writer, network and font cache.

Usage:
    python3 -m unittest tests.test_font_subsetting

Examples:
    python3 -m unittest tests.test_font_subsetting.FontSubsettingTests

Dependencies:
    Standard library, fontTools and PPT Master sibling modules.
"""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.TupleVariation import TupleVariation
from fontTools.varLib import instancer

from font_subsetting import (
    FontSubsettingUnavailableError,
    build_embedded_eot_font,
    collect_font_usage,
    eot_header_error,
    font_codepoints,
    pitch_family,
    theme_font_map,
    windows_charset,
)


_TEXT = " ABé—，中臺あ한龘"
_NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
_CHART_NS = 'xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"'


def _write_font(path: Path, *, variable=False, fs_type=0):
    builder = FontBuilder(1000, isTTF=True)
    cmap = {ord(ch): f"uni{ord(ch):04X}" for ch in _TEXT}
    names = [".notdef", *cmap.values()]
    builder.setupGlyphOrder(names)
    builder.setupCharacterMap(cmap)
    glyphs = {}
    for name in names:
        pen = TTGlyphPen(None)
        if name != cmap[32]:
            pen.moveTo((0, 0))
            pen.lineTo((200, 0))
            pen.lineTo((200, 400))
            pen.lineTo((0, 400))
            pen.closePath()
        glyphs[name] = pen.glyph()
    builder.setupGlyf(glyphs)
    builder.setupHorizontalMetrics(dict.fromkeys(names, (500, 0)))
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({
        1: {"en": "Source", "zh": "旧名称"}, 2: "ExtraLight",
        4: "Source ExtraLight", 5: "Version 1.25", 6: "Source-ExtraLight",
        13: "Test license", 14: "https://example.invalid/license",
    })
    builder.setupOS2(
        version=4, usWeightClass=200 if variable else 400,
        fsType=fs_type, fsSelection=0xC0, ulCodePageRange1=1,
    )
    builder.font["OS/2"].panose.bWeight = 4
    builder.setupPost()
    if variable:
        builder.setupFvar([
            ("wght", 200, 200, 900, "Weight"), ("opsz", 8, 14, 60, "Optical size"),
        ], [])
        # Vary the right and top edges, respectively, plus four phantom points.
        builder.setupGvar({cmap[65]: [
            TupleVariation({"wght": (0, 1, 1)}, [(0, 0), (70, 0), (70, 0)] + [(0, 0)] * 5),
            TupleVariation({"opsz": (0, 1, 1)}, [(0, 0)] * 2 + [(0, 46)] * 2 + [(0, 0)] * 4),
        ]})
    builder.save(path)


def _open_payload(data: bytes) -> TTFont:
    size = struct.unpack_from("<I", data, 4)[0]
    return TTFont(BytesIO(data[-size:]))


class FontSubsettingTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "tiny.ttf"
        _write_font(self.path)

    def test_header_and_static_medium(self) -> None:
        family = "Noto Serif SC Medium"
        data = build_embedded_eot_font(self.path, family, 500, False, {ord("中")})
        self.assertIsNone(eot_header_error(data))
        size, ttf_size, version, flags = struct.unpack_from("<4I", data)
        self.assertEqual((size, version, flags), (len(data), 0x00020001, 0))
        self.assertEqual(struct.unpack_from("<BBIHH", data, 26), (0x86, 0, 500, 0, 0x504C))
        offset = 80
        for name in (family, "Regular", "Version 1.25", family, ""):
            padding, length = struct.unpack_from("<HH", data, offset)
            self.assertEqual((padding, length), (0, len(name.encode("utf-16-le"))))
            offset += 4
            self.assertEqual(data[offset:offset + length].decode("utf-16-le"), name)
            offset += length
        self.assertEqual((offset + ttf_size, data[offset:offset + 4]), (len(data), b"\0\1\0\0"))
        with _open_payload(data) as font:
            os2 = font["OS/2"]
            self.assertEqual(data[16:26], font.getTableData("OS/2")[32:42])
            self.assertEqual(struct.unpack_from("<7I", data, 36), (
                os2.ulUnicodeRange1, os2.ulUnicodeRange2, os2.ulUnicodeRange3, os2.ulUnicodeRange4,
                os2.ulCodePageRange1, os2.ulCodePageRange2, font["head"].checkSumAdjustment,
            ))
            self.assertEqual((os2.usWeightClass, os2.fsSelection, os2.fsType), (500, 0xC0, 0))
            self.assertEqual(font["head"].macStyle, 0)
            for key, expected in (
                (1, family), (2, "Regular"), (4, family), (6, "Noto-Serif-SC-Medium"),
                (16, family), (17, "Regular"), (13, "Test license"),
            ):
                names = {n.toUnicode() for n in font["name"].names if n.nameID == key}
                self.assertEqual(names, {expected})

    def test_actual_variable_outlines_and_order(self) -> None:
        _write_font(self.path, variable=True)
        original = instancer.instantiateVariableFont
        calls = []

        def record(font, coordinates, **kwargs):
            calls.append((set(font.getBestCmap()), coordinates))
            return original(font, coordinates, **kwargs)

        for weight, opsz, mode in ((400, None, "subset"), (500, 37, "editable"), (700, 60, "full")):
            family = "Noto Serif SC Medium" if weight == 500 else "Noto Serif SC"
            with self.subTest(weight=weight), patch.object(instancer, "instantiateVariableFont", record):
                data = build_embedded_eot_font(self.path, family, weight, False, {65}, mode, opsz)
                before, axes = calls[-1]
                self.assertEqual(axes, {"wght": weight, "opsz": opsz or 14})
                self.assertEqual(ord("龘") in before, mode == "full")
                with _open_payload(data) as font:
                    self.assertNotIn("fvar", font)
                    self.assertNotIn("gvar", font)
                    glyph = font["glyf"][font.getBestCmap()[65]]
                    self.assertEqual(glyph.xMax, 200 + (weight - 200) // 10)
                    self.assertEqual(glyph.yMax, 400 + (opsz or 14) - 14)
                    self.assertEqual(font["OS/2"].usWeightClass, weight)
                    self.assertEqual(font["name"].getDebugName(2), "Bold" if weight == 700 else "Regular")

    def test_static_slot_style_and_coverage(self) -> None:
        for weight, italic, selection, mac, name in (
            (400, False, 0xC0, 0, "Regular"), (400, True, 0x81, 2, "Italic"),
            (700, False, 0xA0, 1, "Bold"), (700, True, 0xA1, 3, "Bold Italic"),
        ):
            with self.subTest(slot=name):
                data = build_embedded_eot_font(self.path, "Inter", weight, italic, {65})
                self.assertEqual(data[26:28], bytes((0, italic)))
                with _open_payload(data) as font:
                    self.assertEqual(set(font.getBestCmap()), {32, 65})
                    self.assertEqual(font["OS/2"].fsSelection, selection)
                    self.assertEqual(font["head"].macStyle, mac)
                    self.assertEqual(font["name"].getDebugName(2), name)
        self.assertEqual([pitch_family(f) for f in ("LXGW WenKai", "Inter", "IBM Plex Mono")], [18, 34, 49])
        self.assertEqual(
            [windows_charset(f) for f in (
                "Noto Serif SC", "LXGW WenKai", "Noto Serif TC", "Noto Serif JP", "Noto Sans KR", "Inter",
            )],
            [0x86, 0x86, 0x88, 0x80, 0x81, 0x00],
        )

    def test_editable_language_baselines_and_full(self) -> None:
        for family, common in (
            ("Inter", " ABé—"), ("Noto Serif SC", "中，"), ("Noto Serif TC", "臺，"),
            ("Noto Serif JP", "あ，"), ("Noto Sans KR", "한，"),
        ):
            with self.subTest(family=family):
                data = build_embedded_eot_font(self.path, family, 400, False, {ord("龘")}, "editable")
                with _open_payload(data) as font:
                    self.assertTrue(set(map(ord, common + "龘")).issubset(font.getBestCmap()))
                    if family == "Inter":
                        self.assertNotIn(ord("中"), font.getBestCmap())
        full = build_embedded_eot_font(self.path, "Inter", 400, False, set(), "full")
        with _open_payload(full) as font:
            self.assertEqual(set(font.getBestCmap()), set(map(ord, _TEXT)))

    def test_smiley_oblique_outlines_embed_as_editable_regular(self) -> None:
        _write_font(self.path, fs_type=8)
        with TTFont(self.path) as source:
            source["head"].macStyle = 2
            source["OS/2"].fsSelection = 1
            source["post"].italicAngle = -8
            source.save(self.path)
        data = build_embedded_eot_font(self.path, "Smiley Sans", 400, False, {65})
        self.assertIsNone(eot_header_error(data))
        self.assertEqual(struct.unpack_from("<BBIHH", data, 26), (0x86, 0, 400, 8, 0x504C))
        with _open_payload(data) as font:
            self.assertEqual(font["OS/2"].fsType, 8)
            self.assertEqual(font["OS/2"].fsSelection, 0x40)
            self.assertEqual(font["head"].macStyle, 0)
            self.assertEqual(font["post"].italicAngle, 0)
            self.assertEqual(font["name"].getDebugName(1), "Smiley Sans")
            self.assertEqual(font["name"].getDebugName(2), "Regular")

    def test_display_pitch_and_charset(self) -> None:
        for family, pitch, charset in (
            ("ZCOOL KuaiLe", 34, 134), ("LXGW Marker Gothic", 34, 134),
            ("Swei Gothic CJK SC", 34, 134), ("Smiley Sans", 34, 134), ("ZCOOL XiaoWei", 18, 134),
            ("Ma Shan Zheng", 18, 134), ("KaiTi", 18, 134), ("Fredoka", 34, 0), ("Playfair Display", 18, 0),
        ):
            self.assertEqual((pitch_family(family), windows_charset(family)), (pitch, charset), family)

    def test_reject_restricted_embedding_and_missing_tools(self) -> None:
        for fs_type in (2, 4, 0x100, 0x200, 0x108, 0x8000):
            _write_font(self.path, fs_type=fs_type)
            with self.subTest(fs_type=fs_type), self.assertRaisesRegex(ValueError, "fsType"):
                build_embedded_eot_font(self.path, "Inter", 400, False, {65})
        with patch.dict(sys.modules, {"fontTools": None}):
            with self.assertRaisesRegex(FontSubsettingUnavailableError, "fonttools"):
                build_embedded_eot_font(self.path, "Inter", 400, False, {65})

    def test_cmap_distinguishes_empty_subsets_from_unreadable_payloads(self) -> None:
        data = build_embedded_eot_font(self.path, "Inter", 400, False, set())
        self.assertEqual(font_codepoints(data), set())
        self.assertIsNone(font_codepoints(data[:-1]))
        self.assertIsNone(font_codepoints(data[:12] + struct.pack("<I", 4) + data[16:]))

    def test_malformed_headers(self) -> None:
        data = build_embedded_eot_font(self.path, "Inter", 400, False, {65})
        for index in (0, 4, 8, 34, 80, 82, len(data) - struct.unpack_from("<I", data, 4)[0]):
            with self.subTest(index=index):
                bad = bytearray(data)
                bad[index] ^= 1
                self.assertIsNotNone(eot_header_error(bytes(bad)))
        self.assertIsNotNone(eot_header_error(b""))


class DrawingMLUsageTests(unittest.TestCase):
    def test_mixed_clusters_fields_and_theme_tokens(self) -> None:
        theme = theme_font_map(f'''<a:fontScheme {_NS}>
            <a:majorFont><a:latin typeface="Inter"/><a:ea typeface="Noto Serif SC Medium"/></a:majorFont>
            <a:minorFont><a:latin typeface="Arial"/><a:ea typeface=""/>
                <a:font script="Jpan" typeface="Noto Serif JP"/></a:minorFont>
        </a:fontScheme>''')
        slide = f'''<a:txBody {_NS}>
            <a:lstStyle><a:lvl1pPr><a:defRPr b="1"/></a:lvl1pPr></a:lstStyle>
            <a:p><a:pPr><a:buFont typeface="IBM Plex Mono"/><a:buChar char="•"/>
                <a:defRPr i="true"><a:latin typeface="+mj-lt"/></a:defRPr></a:pPr>
                <a:r><a:rPr><a:ea typeface="+mj-ea"/></a:rPr><a:t>Aé—中，字&#xE0100;</a:t></a:r>
                <a:fld type="slidenum"><a:rPr b="0"/><a:t>2</a:t></a:fld>
            </a:p>
            <a:p><a:r><a:rPr lang="ja-JP"/><a:t>あ</a:t></a:r></a:p>
            <a:p><a:r><a:rPr><a:latin typeface="Unused"/></a:rPr><a:t/></a:r></a:p>
        </a:txBody>'''
        self.assertEqual(collect_font_usage(slide, theme), {
            ("Inter", True, True): set(map(ord, "Aé—")),
            ("Noto Serif SC Medium", True, True): set(map(ord, "中，字\U000E0100")),
            ("IBM Plex Mono", True, True): {ord("•")},
            ("Inter", False, True): set(map(ord, "0123456789")),
            ("Noto Serif JP", True, False): {ord("あ")},
        })
        actual = collect_font_usage(slide, theme, reserve_numbers=False)
        self.assertEqual(actual["Inter", False, True], {ord("2")})

    def test_automatic_number_and_empty_slide_number_field(self) -> None:
        xml = f'''<a:txBody {_NS}>
            <a:p><a:pPr><a:buFont typeface="Inter"/><a:buAutoNum type="arabicPeriod"/></a:pPr>
                <a:r><a:t>Title</a:t></a:r></a:p>
            <a:p><a:fld type="slidenum"><a:rPr b="1"/></a:fld></a:p>
        </a:txBody>'''
        usage = collect_font_usage(xml, {"+mn-lt": "Source Serif 4"})
        self.assertEqual(usage["Source Serif 4", False, False], set(map(ord, "Title")))
        self.assertEqual(usage["Source Serif 4", True, False], set(map(ord, "0123456789")))
        self.assertTrue(set(map(ord, "0123456789.")).issubset(usage["Inter", False, False]))
        actual = collect_font_usage(xml, {"+mn-lt": "Source Serif 4"}, reserve_numbers=False)
        self.assertEqual(actual, {("Source Serif 4", False, False): set(map(ord, "Title"))})

    def test_classic_chart_uses_visible_caches_and_axis_styles(self) -> None:
        chart = f'''<c:chartSpace {_NS} {_CHART_NS}><c:chart><c:plotArea>
            <c:barChart><c:ser><c:idx val="0"/>
                <c:tx><c:strRef><c:f>Hidden!A1</c:f><c:strCache>
                    <c:pt idx="0"><c:v>Sales</c:v></c:pt></c:strCache></c:strRef></c:tx>
                <c:cat><c:strRef><c:f>Hidden!B2:B3</c:f><c:strCache>
                    <c:pt idx="0"><c:v>春</c:v></c:pt><c:pt idx="1"><c:v>夏</c:v></c:pt>
                </c:strCache></c:strRef></c:cat></c:ser>
                <c:ser><c:idx val="1"/><c:tx><c:v>Hidden</c:v></c:tx></c:ser>
                <c:axId val="1"/><c:axId val="2"/>
            </c:barChart>
            <c:catAx><c:axId val="1"/><c:txPr><a:p><a:pPr><a:defRPr b="1">
                <a:ea typeface="Noto Sans SC"/></a:defRPr></a:pPr></a:p></c:txPr></c:catAx>
            <c:valAx><c:axId val="2"/><c:txPr><a:p><a:pPr><a:defRPr>
                <a:latin typeface="IBM Plex Mono"/></a:defRPr></a:pPr></a:p></c:txPr></c:valAx>
            <c:valAx><c:tickLblPos val="none"/></c:valAx>
            <c:catAx><c:delete val="1"/><c:title><c:tx><c:rich><a:p>
                <a:r><a:t>Invisible</a:t></a:r></a:p></c:rich></c:tx></c:title></c:catAx>
        </c:plotArea>
        <c:legend><c:legendEntry><c:idx val="1"/><c:delete val="1"/></c:legendEntry>
            <c:txPr><a:p><a:pPr><a:defRPr i="1">
                <a:latin typeface="+mj-lt"/></a:defRPr></a:pPr></a:p></c:txPr>
        </c:legend></c:chart></c:chartSpace>'''
        usage = collect_font_usage(chart, {"+mj-lt": "Inter", "+mn-lt": "Arial"})
        ticks = usage.pop(("IBM Plex Mono", False, False))
        self.assertTrue(set(map(ord, "-0123456789.%")).issubset(ticks))
        actual = collect_font_usage(chart, {"+mj-lt": "Inter", "+mn-lt": "Arial"}, reserve_numbers=False)
        self.assertEqual(actual, usage)
        self.assertEqual(usage, {
            ("Inter", False, True): set(map(ord, "Sales")),
            ("Noto Sans SC", True, False): set(map(ord, "春夏")),
        })

    def test_pie_legend_and_point_label_overrides(self) -> None:
        chart = f'''<c:chartSpace {_NS} {_CHART_NS}><c:chart><c:plotArea>
            <c:pieChart><c:ser><c:tx><c:v>Unused series title</c:v></c:tx>
                <c:cat><c:strLit><c:pt idx="0"><c:v>A</c:v></c:pt>
                    <c:pt idx="1"><c:v>B</c:v></c:pt></c:strLit></c:cat>
            </c:ser>
            <c:dLbls><c:dLbl><c:idx val="0"/><c:delete val="1"/></c:dLbl>
                <c:txPr><a:p><a:pPr><a:defRPr b="1"/></a:pPr></a:p></c:txPr>
                <c:showCatName val="1"/></c:dLbls>
            </c:pieChart></c:plotArea><c:legend/>
        </c:chart><c:txPr><a:p><a:pPr><a:defRPr>
            <a:latin typeface="Inter"/></a:defRPr></a:pPr></a:p></c:txPr></c:chartSpace>'''
        self.assertEqual(collect_font_usage(chart, {}), {
            ("Inter", False, False): {65, 66}, ("Inter", True, False): {66},
        })
