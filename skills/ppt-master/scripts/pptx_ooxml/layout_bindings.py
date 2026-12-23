#!/usr/bin/env python3
"""PPT Master - Native layout slot bindings

Bind an individual image or chart without changing a shared resource.

Usage:
    Use layout_bank.py build --bindings changes.json.

Examples:
    {"3": {"p1": "panel.jpg", "c1": {"series": [[3, 2, 7]]}}}

Dependencies:
    Pillow, lxml and the existing native chart patcher.
"""

from __future__ import annotations

import io
import math
import posixpath
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile

from lxml import etree as ET
from PIL import Image, ImageOps

from .chart_read import _chart_types_with_series, read_chart_data
from .layout_bank import (
    _EMBED,
    _RID,
    _charts,
    _pictures,
    parse_xml,
    xml_bytes,
)
from .ooxml import CT_NS, NS, _normalize_part, _rels_name_for_part

_TYPES = "[Content_Types].xml"


def _new_part(bank, updates, name):
    base, ext = posixpath.splitext(name)
    index = 1
    while True:
        candidate = f"{base}_layout{index}{ext}"
        if "base/" + candidate not in bank.NameToInfo and candidate not in updates:
            return candidate
        index += 1


def _content_type(bank, updates, part, original=None, mime=None):
    types = parse_xml(updates.get(_TYPES) or bank.read("base/" + _TYPES))
    if original:
        for row in types:
            if row.get("PartName") == "/" + original:
                mime = row.get("ContentType")
                break
    if mime:
        ET.SubElement(types, f"{{{CT_NS}}}Override", PartName="/" + part, ContentType=mime)
        updates[_TYPES] = xml_bytes(types)


def _retarget(rels, owner, node, key, new_part):
    rel = next((r for r in rels if r.get("Id") == node.get(key)), None)
    if rel is None or rel.get("TargetMode") == "External":
        raise ValueError("Choose an embedded local object with an internal relationship")
    target = posixpath.relpath(new_part, posixpath.dirname(owner))
    # In-place retarget the final reference. Otherwise the old workbook or
    # photograph remains reachable when selecting pages from the bank.
    rid = node.get(key)
    if not any(other is not node and rid in other.attrib.values()
               for other in node.getroottree().getroot().iter()):
        rel.set("Target", target)
        return
    ids = {r.get("Id") for r in rels}
    n = len(ids) + 1
    while f"rId{n}" in ids:
        n += 1
    clone = deepcopy(rel)
    clone.set("Id", f"rId{n}")
    clone.set("Target", target)
    rels.append(clone)
    node.set(key, clone.get("Id"))


def _replace_image(bank, updates, slide, rels, node, value):
    fill = node.getparent()
    if fill is None or ET.QName(fill).localname != "blipFill" or fill.find("a:tile", NS) is not None:
        raise ValueError("Select an untiled picture or shape fill for image replacement")
    owners = {f"{{{NS['p']}}}{tag}" for tag in ("pic", "sp", "grpSp")}
    shape = next((p for p in fill.iterancestors() if p.tag in owners), None)
    # A group fill is one registered scene. Its children's local coordinates
    # describe separate windows, not the aspect ratio of the underlying image.
    if shape is None:
        raise ValueError("Select a picture, shape fill or group fill")
    props = "p:grpSpPr" if shape.tag.endswith("}grpSp") else "p:spPr"
    extent = shape.find(f"{props}/a:xfrm/a:ext", NS)
    if extent is None or not isinstance(value, str):
        raise ValueError("Supply an image path for a shape with an explicit frame")
    w, h = int(extent.get("cx")), int(extent.get("cy"))
    if min(w, h) <= 0:
        raise ValueError("Cannot crop to a zero-area picture")
    for parent in shape.iterancestors(f"{{{NS['p']}}}grpSp"):
        transform = parent.find("p:grpSpPr/a:xfrm", NS)
        if transform is not None:
            outer, inner = transform.find("a:ext", NS), transform.find("a:chExt", NS)
            if outer is not None and inner is not None:
                w *= int(outer.get("cx")) / max(1, int(inner.get("cx")))
                h *= int(outer.get("cy")) / max(1, int(inner.get("cy")))
    if min(w, h) <= 0:
        raise ValueError("Use a nondegenerate group to replace an image")
    payload = Path(value).read_bytes()
    with Image.open(io.BytesIO(payload)) as image:
        if image.format not in ("PNG", "JPEG"):
            raise ValueError("Choose a PNG or JPEG replacement")
        suffix = image.format.lower()
        if image.getexif().get(274, 1) != 1:
            buf = io.BytesIO()
            ImageOps.exif_transpose(image).save(buf, format="PNG")
            payload, suffix = buf.getvalue(), "png"
    with Image.open(io.BytesIO(payload)) as image:
        iw, ih = image.size
        image.verify()
    target = _new_part(bank, updates, "ppt/media/replacement." + suffix)
    updates[target] = payload
    _content_type(bank, updates, target, mime="image/" + suffix)
    _retarget(rels, slide, node, _EMBED, target)
    # An SVG override or a local artistic layer would re-display the old image.
    for child in list(node):
        if child.tag == f"{{{NS['a']}}}extLst":
            node.remove(child)
    node.attrib.pop(f"{{{NS['r']}}}link", None)
    crop = fill.find("a:srcRect", NS)
    if crop is None:
        crop = ET.Element(f"{{{NS['a']}}}srcRect")
        fill.insert(fill.index(node) + 1, crop)
    scale = max(w / iw, h / ih)
    dx, dy = round(50000 * (1 - w / (iw * scale))), round(50000 * (1 - h / (ih * scale)))
    if max(dx, dy) >= 50000:
        raise ValueError("Picture aspect ratio is too extreme for DrawingML cropping")
    crop.attrib.update(dict(l=str(dx), r=str(dx), t=str(dy), b=str(dy)))
    stretch = fill.find("a:stretch", NS)
    if stretch is None:
        stretch = ET.SubElement(fill, f"{{{NS['a']}}}stretch")
    area = stretch.find("a:fillRect", NS)
    if area is not None:
        area.attrib.clear()
    else:
        ET.SubElement(stretch, f"{{{NS['a']}}}fillRect")


def _replace_chart(bank, updates, slide, rels, node, part, value):
    from svg_to_pptx.native_objects.chart_patch import _patch_chart, _patch_workbook

    raw = bank.read("base/" + part)
    chart = parse_xml(raw)
    data = read_chart_data(chart)
    if not isinstance(value, dict) or not value or value.keys() - {"categories", "series", "names"}:
        raise ValueError("Bind categories, names or series to a classic native chart")
    if not data["series"]:
        raise ValueError("Select a chart with cached series")
    if "categories" in value and (not data["categories"] or any(
            "categories" in row or "x" in row for row in data["series"])):
        raise ValueError("Use common category labels only with aligned category series")
    # Patch only declared data. A scatter series binds its Y values and
    # retains original X coordinates. Keep axes and plot membership intact.
    old = {"series": [{"name": row["name"]} for row in data["series"]]}
    if "categories" in value:
        old["categories"] = data["categories"]
    if "series" in value:
        for row, source in zip(old["series"], data["series"]):
            field = "y" if "y" in source else "values"
            row[field] = source[field]
    new = deepcopy(old)
    for key, label in (("categories", "categories"), ("names", "series")):
        if key in value:
            items = value[key]
            if (not isinstance(items, list) or len(items) != len(old[label])
                    or not all(isinstance(x, str) for x in items)):
                raise ValueError(f"Keep the original number of {key} and use string labels")
            if key == "names":
                for row, name in zip(new["series"], items):
                    row["name"] = name
            else:
                new["categories"] = items
    if "series" in value:
        series = value["series"]
        if not isinstance(series, list) or len(series) != len(new["series"]):
            raise ValueError("Keep the original series count")
        for row, values in zip(new["series"], series):
            field = "y" if "y" in row else "values"
            if not isinstance(values, list) or not values or len(values) != len(row[field]) or any(
                    x is not None and (type(x) not in (int, float) or not math.isfinite(x)) for x in values):
                raise ValueError("Use the original number of finite values or blank points per series")
            row[field] = values
    if len(data["plot_types"]) > 1:
        for payload in (old, new):
            offset = 0
            payload["plots"] = []
            for plot in _chart_types_with_series(chart):
                end = offset + len(plot.findall("c:ser", NS))
                payload["plots"].append({"series": payload["series"][offset:end]})
                offset = end

    target = _new_part(bank, updates, part)
    updates[target], cells = _patch_chart(raw, old, new)
    _content_type(bank, updates, target, original=part)
    _retarget(rels, slide, node, _RID, target)
    link = chart.find("c:externalData", NS)
    relname = "base/" + _rels_name_for_part(part)
    if relname in bank.NameToInfo:
        chart_rels = parse_xml(bank.read(relname))
        if cells and link is not None:
            workbook = next((r for r in chart_rels if r.get("Id") == link.get(_RID)), None)
            if workbook is None or workbook.get("TargetMode") == "External":
                raise ValueError("Use a chart with a local embedded workbook")
            book = _normalize_part(workbook.get("Target"), part)
            copy = _new_part(bank, updates, book)
            updates[copy] = _patch_workbook(bank.read("base/" + book), cells)
            _content_type(bank, updates, copy, original=book)
            workbook.set("Target", posixpath.relpath(copy, posixpath.dirname(part)))
        updates[_rels_name_for_part(target)] = xml_bytes(chart_rels)
    elif link is not None:
        raise ValueError("Chart workbook relationship is missing")


def bind_objects(bank: ZipFile, root: ET._Element, part: str, changes: dict, data: dict, updates: dict) -> None:
    """Retarget only the addressed objects. All other references keep their data."""
    if changes.keys() <= data["text"].keys():
        return
    relname = _rels_name_for_part(part)
    rels = parse_xml(bank.read("base/" + relname))
    for i, node in enumerate(list(_pictures(root)), 1):
        if f"p{i}" in changes:
            _replace_image(bank, updates, part, rels, node, changes[f"p{i}"])
    for i, node in enumerate(_charts(root), 1):
        key = f"c{i}"
        if key in changes:
            _replace_chart(bank, updates, part, rels, node, data["charts"][key]["part"], changes[key])
    updates[relname] = xml_bytes(rels)
