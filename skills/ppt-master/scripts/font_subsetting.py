#!/usr/bin/env python3
"""
PPT Master - PowerPoint Font Subsetting

Collect the actual DrawingML text for each font slot and produce an uncompressed
EOT v2.1 containing a static TrueType face. XML and EOT inspection work without
loading fontTools.

Usage:
    Import collect_font_usage and build_embedded_eot_font from this module.

Examples:
    slots = collect_font_usage(slide_xml, theme_font_map(theme_xml))
    data = build_embedded_eot_font(path, "Inter", 400, False, slots["Inter", False, False])

Dependencies:
    Standard library, PPT Master sibling modules and fontTools for embedding.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable
from functools import cache
from io import BytesIO
from pathlib import Path
from types import ModuleType
from xml.etree import ElementTree as ET

from font_assets import require_embedding_rights
from font_resolver import EAST_ASIAN_SCRIPTS, is_east_asian_face, resolve_font_face
from pptx_ooxml.ooxml import _remove_author_hidden_shapes
from svg_to_pptx.drawingml.utils import (
    east_asian_script,
    is_cjk_char,
    split_project_text_clusters,
    text_has_rtl_characters,
)


_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_DIGITS = "0123456789"
_NUMERIC_LABEL = _DIGITS + "+-−.,%/:()"
_EOT_HEADER = struct.Struct("<4I10sBBIHH7I16x")
_EOT_VERSION = 0x00020001
_EOT_MAGIC = 0x504C
_FONT_SLOTS = {"latin": "lt", "ea": "ea", "cs": "cs"}
_MINOR = {slot: "+mn-" + code for slot, code in _FONT_SLOTS.items()}
_MAJOR = {slot: "+mj-" + code for slot, code in _FONT_SLOTS.items()}
FontUsage = dict[tuple[str, bool, bool], set[int]]


class FontSubsettingUnavailableError(RuntimeError):
    """Report an unavailable optional fontTools installation."""


def require_fonttools() -> tuple[ModuleType, ModuleType, ModuleType]:
    """Load the font processing modules only for a requested embedding."""
    try:
        from fontTools import subset, ttLib
        from fontTools.varLib import instancer
    except ImportError as exc:
        raise FontSubsettingUnavailableError(
            "Install fonttools from the skill requirements to embed fonts, "
            "or use --font-embed none."
        ) from exc
    return subset, ttLib, instancer


_EA_WINDOWS_CHARSET = {
    "Hans": 0x86,
    "Hant": 0x88,
    "Jpan": 0x80,
    "Hang": 0x81,
}


def windows_charset(family: str) -> int:
    """Return the unsigned Win32 LOGFONT charset byte for a catalog face."""
    face = resolve_font_face(family)
    for script in face.scripts:
        if script in _EA_WINDOWS_CHARSET:
            return _EA_WINDOWS_CHARSET[script]
    return 0x86 if is_east_asian_face(face) else 0


def pitch_family(family: str) -> int:
    """Return the Windows pitch and family byte for a catalog face."""
    category = resolve_font_face(family).category
    if category in {"mono", "monospace"}:
        return 49
    if category in {"serif", "display-serif", "calligraphy", "calligraphic", "display-brush"}:
        return 18
    return 34  # Sans, display-sans and unclassified display faces.


def theme_font_map(theme_xml: bytes | str) -> dict[str, str]:
    """Resolve theme tokens and retain supplemental faces for empty EA slots."""
    root = ET.fromstring(theme_xml)
    result = {}
    for tag, prefix in (("majorFont", "+mj-"), ("minorFont", "+mn-")):
        collection = root.find(f".//{_A}{tag}")
        if collection is None:
            continue
        for node in collection:
            key = _FONT_SLOTS.get(node.tag.removeprefix(_A)) or node.get("script")
            face = node.get("typeface", "").strip()
            if key and face:
                result[prefix + key] = face
    return result


def _run_style(props: ET.Element | None, defaults: dict[str, str]) -> dict[str, str]:
    """Overlay just the font properties present at the more specific level."""
    if props is None:
        return defaults
    style = {**defaults, **props.attrib}
    for slot in _FONT_SLOTS:
        face = props.find(_A + slot)
        if face is not None and face.get("typeface"):
            style[slot] = face.get("typeface")
    return style


def _record_text(usage, text, style, theme, bullet_face=None):
    bold = style.get("b") in ("1", "true")
    italic = style.get("i") in ("1", "true")
    latin = style.get("latin", "")
    for cluster in split_project_text_clusters(text):
        if any(is_cjk_char(char) for char in cluster):
            token = style.get("ea", "")
        elif text_has_rtl_characters(cluster):
            token = style.get("cs", "")
        else:
            token = latin
        token = bullet_face or token
        face = theme.get(token, "") if token.startswith("+") else token
        if not face and token.endswith("-ea"):
            script = east_asian_script(style.get("lang")) or "Hans"
            face = theme.get(token[:-2] + script)
        if not face:
            face = theme.get(latin, "") if latin.startswith("+") else latin
        if face:
            usage.setdefault((face, bold, italic), set()).update(map(ord, cluster))


def _chart_style(node, defaults):
    if node is None:
        return defaults
    return _run_style(node.find(f"{_C}txPr/{_A}p/{_A}pPr/{_A}defRPr"), defaults)


def _chart_value(node, name, default=None):
    child = node.find(_C + name) if node is not None else None
    return child.get("val", "1") if child is not None else default


def _deleted(node):
    return _chart_value(node, "delete") in ("1", "true")


def _cache_points(series, name):
    """Read only point values, never the workbook formula or format string."""
    source = series.find(_C + name)
    if source is None:
        return {}
    direct = source.findtext(_C + "v")
    if direct:
        return {"0": direct}
    return {pt.get("idx"): pt.findtext(_C + "v", "") for pt in source.iter(_C + "pt")}


def _record_data_labels(usage, theme, defaults, labels, series, categories, title, numeric_label):
    if labels is None or _deleted(labels):
        return
    style = _chart_style(labels, defaults)
    points = {_chart_value(p, "idx"): p for p in labels.findall(_C + "dLbl")}
    values = _cache_points(series, "val") or _cache_points(series, "yVal")
    for index in values or categories:
        point = points.get(index)
        if _deleted(point) or (point is not None and point.find(_C + "tx") is not None):
            continue
        text = ""
        for flag, value in (
            ("showCatName", categories.get(index, "")), ("showSerName", title),
            ("showVal", numeric_label), ("showPercent", numeric_label),
            ("showBubbleSize", numeric_label),
        ):
            if _chart_value(point, flag, _chart_value(labels, flag)) in ("1", "true"):
                text += value
        if text:
            _record_text(usage, text, _chart_style(point, style), theme)


def _record_chart(usage, root, theme, defaults, numeric_label):
    """Resolve visible classic-chart labels against their own text styles."""
    plot = root.find(f"{_C}chart/{_C}plotArea")
    if plot is None:
        return
    axes = {}
    for axis in plot:
        if _deleted(axis) or _chart_value(axis, "tickLblPos") == "none":
            continue
        if axis.tag in (_C + "valAx", _C + "dateAx"):
            _record_text(usage, numeric_label, _chart_style(axis, defaults), theme)
        elif axis.tag == _C + "catAx":
            axes[_chart_value(axis, "axId")] = _chart_style(axis, defaults)

    legend = root.find(f"{_C}chart/{_C}legend")
    entries = {}
    if legend is not None:
        entries = {_chart_value(e, "idx"): e for e in legend.findall(_C + "legendEntry")}
    legend_style = _chart_style(legend, defaults)
    for group in plot:
        pie = group.tag in {_C + tag for tag in ("pieChart", "pie3DChart", "doughnutChart", "ofPieChart")}
        ids = {ref.get("val") for ref in group.findall(_C + "axId")}
        for index, series in enumerate(group.findall(_C + "ser")):
            if _deleted(series):
                continue
            categories = _cache_points(series, "cat")
            title = "".join(_cache_points(series, "tx").values())
            for axis_id, style in axes.items():
                if not ids or axis_id is None or axis_id in ids:
                    _record_text(usage, "".join(categories.values()), style, theme)
            labels = series.find(_C + "dLbls")
            if labels is None:
                labels = group.find(_C + "dLbls")
            _record_data_labels(usage, theme, defaults, labels, series, categories, title, numeric_label)
            if legend is None or _deleted(legend):
                continue
            names = categories if pie else {_chart_value(series, "idx", str(index)): title}
            for key, name in names.items():
                entry = entries.get(key)
                if not _deleted(entry):
                    _record_text(usage, name, _chart_style(entry, legend_style), theme)


def collect_font_usage(
    slide_xml: bytes | str, theme_fonts: dict[str, str], *, reserve_numbers: bool = True,
) -> FontUsage:
    """Group text, fields and bullets by exported family, bold and italic.

    Visit DrawingML paragraphs in slide shapes, table cells or chart rich text.
    A declared theme face alone never causes a font to be embedded.
    Export reserves characters for dynamic numbering. Delivery checks only
    explicit text, since the reserved digits and punctuation may never appear.
    """
    root = ET.fromstring(slide_xml)
    if root.tag in {_P + "sld", _P + "sldLayout", _P + "sldMaster"}:
        _remove_author_hidden_shapes(root)
    if root.tag in {_P + "sldLayout", _P + "sldMaster"}:
        # A placeholder on a template carries prompts, not the slide's text.
        for tree in root.iter(_P + "spTree"):
            for shape in list(tree):
                if shape.find(f"{_P}nvSpPr/{_P}nvPr/{_P}ph") is not None:
                    tree.remove(shape)
    parents = {child: parent for parent in root.iter() for child in parent}
    usage: FontUsage = {}
    chart = root.tag == _C + "chartSpace"
    base = _chart_style(root, _MINOR) if chart else _MINOR
    if chart:
        _record_chart(usage, root, theme_fonts, base, _NUMERIC_LABEL if reserve_numbers else "")
    for paragraph in root.iter(_A + "p"):
        body = parents.get(paragraph)
        shape = parents.get(body)
        defaults = base
        if chart:
            owner = parents.get(shape)
            if _deleted(owner) or _deleted(parents.get(owner)):
                continue
            defaults = _chart_style(owner, base)
        elif shape is not None:
            ref = shape.find(f"{_P}style/{_A}fontRef")
            ph = shape.find(f"{_P}nvSpPr/{_P}nvPr/{_P}ph")
            if (ref is not None and ref.get("idx") == "major") or (
                ph is not None and ph.get("type") in ("title", "ctrTitle")
            ):
                defaults = _MAJOR
        props = paragraph.find(_A + "pPr")
        if body is not None:
            raw_level = props.get("lvl", "0") if props is not None else "0"
            level = int(raw_level) + 1 if raw_level in "012345678" and len(raw_level) == 1 else 1
            for name in ("defPPr", f"lvl{level}pPr"):
                inherited = body.find(f"{_A}lstStyle/{_A}{name}/{_A}defRPr")
                defaults = _run_style(inherited, defaults)
        if props is not None:
            defaults = _run_style(props.find(_A + "defRPr"), defaults)
        bullet = paragraph.find(f"{_A}pPr/{_A}buChar")
        marker = bullet.get("char", "") if bullet is not None else ""
        if reserve_numbers and paragraph.find(f"{_A}pPr/{_A}buAutoNum") is not None:
            marker = _DIGITS + ".()"
        for run in paragraph:
            if run.tag not in (_A + "r", _A + "fld"):
                continue
            text = run.findtext(_A + "t", "")
            if reserve_numbers and run.get("type") == "slidenum":
                text += _DIGITS
            elif reserve_numbers and run.get("type", "").startswith("datetime"):
                text += _NUMERIC_LABEL
            if not text:
                continue
            style = _run_style(run.find(_A + "rPr"), defaults)
            if marker:
                font = props.find(_A + "buFont")
                face = font.get("typeface") if font is not None else None
                _record_text(usage, marker, style, theme_fonts, face)
                marker = ""
            _record_text(usage, text, style, theme_fonts)
    return usage


@cache
def _editable_baseline(script: str) -> frozenset[int]:
    """Include Latin, punctuation and the common first tier of the local encoding."""
    chars = set(range(0x100)) | set(range(0x2000, 0x2070))
    if script in EAST_ASIAN_SCRIPTS:
        chars.update(range(0x3000, 0x3040))
        chars.update(range(0xFF01, 0xFF61))
        codec, first, last = {
            "Hans": ("gb2312", 0xB0, 0xD7),
            "Hant": ("big5", 0xA4, 0xC6),
            "Jpan": ("euc_jp", 0xB0, 0xCF),
            "Hang": ("euc_kr", 0xB0, 0xC8),
        }[script]
        trails = list(range(0xA1, 0xFF))
        if script == "Hant":
            trails.extend(range(0x40, 0x7F))
        if script == "Jpan":
            chars.update(range(0x3040, 0x3100))
        for lead in range(first, last + 1):
            for trail in trails:
                chars.update(map(ord, bytes((lead, trail)).decode(codec, errors="ignore")))
    return frozenset(chars)


def _normalize_face(font, family, weight, italic):
    """Link only the four PowerPoint styles, leaving named weights standalone."""
    bold = weight >= 600
    subfamily = "Bold" if bold else "Regular"
    if italic:
        subfamily = "Bold Italic" if bold else "Italic"
    full = family if subfamily == "Regular" else f"{family} {subfamily}"
    names = font["name"]
    for key, value in (
        (1, family), (2, subfamily), (4, full), (6, full.replace(" ", "-")),
        (16, family), (17, subfamily),
    ):
        # Drop localized axis-default names that could override the static face.
        names.removeNames(nameID=key)
        names.setName(value, key, 3, 1, 0x0409)
        if value.isascii():
            names.setName(value, key, 1, 0, 0)
    os2 = font["OS/2"]
    os2.usWeightClass = weight
    style = (0x20 if bold else 0) | (0x01 if italic else 0)
    os2.fsSelection = (os2.fsSelection & 0x80) | (style or 0x40)
    head = font["head"]
    head.macStyle = (head.macStyle & ~3) | int(bold) | (2 if italic else 0)
    if not italic and "post" in font:
        # Smiley Sans carries its slant in the outlines of its Regular face.
        font["post"].italicAngle = 0


def _pack_eot(ttf: bytes, font, family: str, italic: bool) -> bytes:
    """Copy metadata from the serialized instance, including its final checksum."""
    names = font["name"]
    fields = (
        family, names.getDebugName(2), names.getDebugName(5) or "Version 1.0",
        names.getDebugName(4), "",
    )
    strings = bytearray()
    for value in fields:
        encoded = value.encode("utf-16-le")
        strings.extend(struct.pack("<HH", 0, len(encoded)))
        strings.extend(encoded)
    os2 = font["OS/2"]
    # PANOSE occupies bytes 32..41 of every OS/2 table version.
    panose = font.getTableData("OS/2")[32:42]
    header = _EOT_HEADER.pack(
        _EOT_HEADER.size + len(strings) + len(ttf), len(ttf), _EOT_VERSION, 0,
        panose, windows_charset(family), italic,
        os2.usWeightClass, os2.fsType, _EOT_MAGIC,
        os2.ulUnicodeRange1, os2.ulUnicodeRange2, os2.ulUnicodeRange3, os2.ulUnicodeRange4,
        getattr(os2, "ulCodePageRange1", 0), getattr(os2, "ulCodePageRange2", 0),
        font["head"].checkSumAdjustment,
    )
    return header + strings + ttf


def build_embedded_eot_font(
    ttf_path: str | Path,
    target_family: str,
    weight: int,
    italic: bool,
    unicodes: Iterable[int],
    mode: str = "subset",
    opsz: float | None = None,
) -> bytes:
    """Build a static TrueType face in an uncompressed EOT v2.1.

    Keep the requested codepoints plus spaces in subset mode, include common
    editing characters in editable mode, and retain all glyphs in full mode.
    Pin every axis, using the source optical size default unless overridden.
    """
    if mode not in {"subset", "editable", "full"}:
        raise ValueError(f"Unknown font embedding mode: {mode}")
    subset, tt_lib, instancer = require_fonttools()
    face = resolve_font_face(target_family, weight, italic=italic)
    try:
        with tt_lib.TTFont(ttf_path, recalcTimestamp=False) as font:
            if font.sfntVersion != "\x00\x01\x00\x00" or font.flavor or "glyf" not in font:
                raise ValueError("Embedding requires TrueType glyf outlines.")
            require_embedding_rights(font["OS/2"].fsType if "OS/2" in font else None)
            # Reduce the variation data before instancing large CJK outlines.
            if mode != "full":
                chars = set(unicodes)
                if chars:
                    chars.update((0x20, 0xA0))
                if mode == "editable":
                    script = next((s for s in face.scripts if s in EAST_ASIAN_SCRIPTS), "Latn")
                    chars.update(_editable_baseline(script))
                options = subset.Options(
                    layout_features=["*"], notdef_outline=True, hinting=True,
                    recalc_bounds=True, recalc_timestamp=False,
                    name_IDs=[0, 1, 2, 3, 4, 5, 6, 13, 14, 16, 17],
                    name_languages=["*"],
                )
                options.drop_tables.append("FFTM")  # FontForge source timestamps in Swei Gothic.
                subsetter = subset.Subsetter(options=options)
                subsetter.populate(unicodes=chars)
                subsetter.subset(font)
            if "fvar" in font:
                coordinates = {axis.axisTag: axis.defaultValue for axis in font["fvar"].axes}
                if "wght" in coordinates:
                    coordinates["wght"] = face.weight
                if "opsz" in coordinates and opsz is not None:
                    coordinates["opsz"] = opsz
                instancer.instantiateVariableFont(font, coordinates, inplace=True)
            _normalize_face(font, target_family, face.weight, italic)
            output = BytesIO()
            font.save(output)
        with tt_lib.TTFont(BytesIO(output.getvalue()), lazy=True) as instance:
            return _pack_eot(output.getvalue(), instance, target_family, italic)
    except tt_lib.TTLibError as exc:
        raise ValueError(f"Invalid TrueType font: {exc}") from exc


def eot_header_error(data: bytes) -> str | None:
    """Return a diagnostic for a malformed EOT part without loading fontTools."""
    if len(data) < _EOT_HEADER.size:
        return "Empty or truncated EOT header"
    fields = _EOT_HEADER.unpack_from(data)
    size, payload, version, flags = fields[:4]
    magic = fields[9]
    if version != _EOT_VERSION:
        return f"Expected EOT v2.1, got version 0x{version:08X}"
    if magic != _EOT_MAGIC:
        return f"Invalid EOT magic 0x{magic:04X}"
    if size != len(data) or not payload or payload >= size:
        return "Invalid EOT file or payload size"
    offset = _EOT_HEADER.size
    for field in ("family", "style", "version", "full name", "root"):
        if offset + 4 > size - payload:
            return f"Truncated EOT {field} field"
        padding, length = struct.unpack_from("<HH", data, offset)
        offset += 4
        if padding or length % 2 or offset + length > size - payload:
            return f"Invalid EOT {field} length or padding"
        try:
            data[offset:offset + length].decode("utf-16-le")
        except UnicodeDecodeError:
            return f"Invalid EOT {field} encoding"
        offset += length
    if offset != size - payload:
        return "Inconsistent EOT payload offset"
    if not flags and (payload < 12 or data[offset:offset + 4] != b"\x00\x01\x00\x00"):
        return "Invalid EOT TrueType payload"
    return None


def font_codepoints(source: bytes | Path) -> set[int] | None:
    """Read a packaged EOT or cached TTF. An unreadable cmap is not evidence of missing glyphs."""
    if isinstance(source, bytes):
        if eot_header_error(source):
            return None
        _, payload, _, flags = _EOT_HEADER.unpack_from(source)[:4]
        if flags:
            return None  # Only uncompressed, unobfuscated TrueType payloads are inspectable.
        source = BytesIO(source[-payload:])
    _, tt_lib, _ = require_fonttools()
    try:
        with tt_lib.TTFont(source, lazy=True) as font:
            if not font["cmap"].tables:
                return set()  # A subset with no retained characters has an empty cmap.
            cmap = font.getBestCmap()
            return set(cmap) if cmap is not None else None
    except (tt_lib.TTLibError, OSError, ValueError, LookupError, struct.error, AssertionError):
        return None
