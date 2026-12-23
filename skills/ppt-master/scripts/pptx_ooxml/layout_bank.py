#!/usr/bin/env python3
"""PPT Master - Reusable native page layouts

Separate DrawingML layout, placements and content. Preserve masters, chart
workbooks, relationships and unsupported artwork in their original namespaces.

Usage:
    Import capture_layouts and compose_layouts from pptx_ooxml.layout_bank.

Examples:
    capture_layouts(Path("reference.pptx"), Path("local.pptbank"))

Dependencies:
    lxml (provided by python-pptx), Pillow and local PPT Master modules.
"""

from __future__ import annotations

import json
import math
import shutil
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET

from pptx_opc_validation import canonical_opc_part_path
from .clone import clone_presentation_slides
from .ooxml import (
    NS,
    _normalize_part,
    _parse_slide_refs,
    _rels_name_for_part,
    _slide_relationships,
)

_SCHEMA = "ppt-master.layout-bank.v1"
_EMBED = "{%s}embed" % NS["r"]
_RID = "{%s}id" % NS["r"]
_XFRM = ("{%s}xfrm" % NS["a"], "{%s}xfrm" % NS["p"])
_EFFECTS = ("scene3d", "sp3d", "reflection", "innerShdw", "outerShdw", "prstTxWarp", "softEdge", "custGeom")


def parse_xml(data: bytes) -> ET._Element:
    """Keep namespace aliases (including mc:Ignorable) on native elements."""
    node = ET.fromstring(data, ET.XMLParser(resolve_entities=False, no_network=True))
    if node.getroottree().docinfo.doctype:
        raise ValueError("Use an OOXML document without DTD declarations")
    return node


def xml_bytes(root: ET._Element) -> bytes:
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def _encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def _validate_names(package):
    names = set()
    for info in package.infolist():
        if info.is_dir():
            continue
        key = canonical_opc_part_path(info.filename)
        if not key or key in names:
            raise ValueError(f"Invalid or repeated package part: {info.filename}")
        names.add(key)


@contextmanager
def _fresh_file(target):
    """Publish only a completed artifact. Never replace an input or earlier run."""
    if target.exists():
        raise FileExistsError(f"Select a new output path: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / "result.zip"
        yield staged
        with staged.open("rb") as source, target.open("xb") as stream:
            shutil.copyfileobj(source, stream)


def _paragraphs(root):
    for para in root.iter("{%s}p" % NS["a"]):
        runs = para.findall(".//a:t", NS)
        if runs:
            yield runs


def _pictures(root):
    return root.iter("{%s}blip" % NS["a"])


def _charts(root):
    return root.iter("{%s}chart" % NS["c"])


def _placements(root):
    for transform in root.iter(*_XFRM):
        for node in transform:
            if ET.QName(node).localname in {"off", "ext", "chOff", "chExt"}:
                yield node


def _split(root, ref, archive):
    """Remove variable values while leaving run formatting and group ancestry intact."""
    rels = _slide_relationships(archive, ref.rels_name)
    texts = {}
    for n, runs in enumerate(_paragraphs(root), 1):
        texts[f"t{n}"] = [run.text for run in runs]
        for run in runs:
            run.text = None
    images, charts = {}, {}
    for nodes, attr, slots, prefix in (
        (_pictures(root), _EMBED, images, "p"), (_charts(root), _RID, charts, "c"),
    ):
        for n, node in enumerate(nodes, 1):
            rid = node.get(attr)
            if rid:
                target = rels.get(rid, {}).get("target")
                if not target:
                    raise ValueError(f"Missing relationship {rid} on page {ref.index}")
                slots[f"{prefix}{n}"] = dict(rid=rid, part=_normalize_part(target, ref.part_name))
                del node.attrib[attr]
    placements = []
    for node in _placements(root):
        placements.append(dict(node.attrib))
        node.attrib.clear()
    return dict(text=texts, images=images, charts=charts, placements=placements)


def _restore(root, data, overrides):
    for node, attrs in zip(_placements(root), data["placements"], strict=True):
        node.attrib.update(attrs)
    for n, runs in enumerate(_paragraphs(root), 1):
        key = f"t{n}"
        values = overrides.get(key, data["text"][key])
        if isinstance(values, str):
            values = [values] + [None] * (len(runs) - 1)
        elif not isinstance(values, list):
            raise ValueError(f"Use a text string or a run list for {key}")
        for run, value in zip(runs, values, strict=True):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"Use text or null in run list {key}")
            run.text = value
    for nodes, attr, slots, prefix in (
        (_pictures(root), _EMBED, data["images"], "p"), (_charts(root), _RID, data["charts"], "c"),
    ):
        for n, node in enumerate(nodes, 1):
            item = slots.get(f"{prefix}{n}")
            if item:
                node.set(attr, item["rid"])


def _counts(root):
    tags = Counter(ET.QName(node).localname for node in root.iter() if isinstance(node.tag, str))
    return {key: tags[key] for key in ("sp", "pic", "grpSp", "graphicFrame", "tbl", "cxnSp", *_EFFECTS)
            if tags[key]}


def capture_layouts(source: Path, output: Path) -> list[dict]:
    """Compile a private bank with no intact slide parts and verify every decomposition."""
    with ZipFile(source) as archive, _fresh_file(output) as staged, ZipFile(staged, "w", ZIP_DEFLATED) as bank:
        _validate_names(archive)
        refs = _parse_slide_refs(archive)
        parts = {ref.part_name for ref in refs}
        if not refs or len(parts) != len(refs):
            raise ValueError("Use a nonempty presentation with unique slide parts")
        pages = []
        for ref in refs:
            original = parse_xml(archive.read(ref.part_name))
            before = ET.tostring(original, method="c14n")
            data = _split(original, ref, archive)
            frame = xml_bytes(original)
            # Round-trip serialized markup, including attribute-only and nested transforms.
            rebuilt = parse_xml(frame)
            _restore(rebuilt, data, {})
            if before != ET.tostring(rebuilt, method="c14n"):
                raise ValueError(f"Non-reversible native layout at page {ref.index}")
            bank.writestr(f"frames/{ref.index}.xml", frame)
            bank.writestr(f"slots/{ref.index}.json", _encode(data))
            pages.append(dict(page=ref.index, part=ref.part_name, hidden=original.get("show") in ("0", "false"),
                              text=len(data["text"]), images=len(data["images"]), charts=len(data["charts"]),
                              geometry=len(data["placements"]), objects=_counts(original)))
        for name in archive.namelist():
            if name not in parts and not name.endswith("/"):
                bank.writestr("base/" + name, archive.read(name))
        bank.writestr("index.json", _encode(dict(schema=_SCHEMA, pages=pages)))
    return pages


def bank_pages(bank: ZipFile) -> list[dict]:
    """Read a validated page roster in presentation order."""
    _validate_names(bank)
    index = json.loads(bank.read("index.json"))
    if index.get("schema") != _SCHEMA:
        raise ValueError("Expected a PPT Master page bank")
    pages = index["pages"]
    for i, row in enumerate(pages, 1):
        if row["page"] != i or not canonical_opc_part_path(row["part"]) or not row["part"].startswith("ppt/slides/"):
            raise ValueError(f"Invalid page entry at {i}")
    return pages


def _project(points, transforms):
    """Apply shape and group flips and rotations after the native walker's scaling."""
    for transform in transforms:
        if not (transform.rot or transform.flip_h or transform.flip_v):
            continue
        cx, cy = transform.x + transform.w / 2, transform.y + transform.h / 2
        theta = math.radians(transform.rot)
        cos, sin = math.cos(theta), math.sin(theta)
        offsets = [((x-cx) * (-1 if transform.flip_h else 1), (y-cy) * (-1 if transform.flip_v else 1))
                   for x, y in points]
        points = [(cx + cos*x - sin*y, cy + sin*x + cos*y) for x, y in offsets]
    return points


def round_rect_commands(clip: dict) -> list:
    """Expand the six distinct coordinates per axis of a rounded picture contour."""
    axes = clip.get("roundRectAxes")
    if len(clip) != 1 or not isinstance(axes, list) or len(axes) != 2:
        raise ValueError("Expected two roundRectAxes for the picture contour")
    for axis in axes:
        if (not isinstance(axis, list) or len(axis) != 6
                or any(type(v) not in (int, float) or not math.isfinite(v) for v in axis)
                or axis != sorted(set(axis), reverse=axis[0] > axis[-1])):
            raise ValueError("Use six strictly ordered finite coordinates per rounded picture axis")
    x, y = axes
    return [
        ["M", [x[2], y[0]]],
        ["L", [x[3], y[0]]], ["C", [x[4], y[0]], [x[5], y[1]], [x[5], y[2]]],
        ["L", [x[5], y[3]]], ["C", [x[5], y[4]], [x[4], y[5]], [x[3], y[5]]],
        ["L", [x[2], y[5]]], ["C", [x[1], y[5]], [x[0], y[4]], [x[0], y[3]]],
        ["L", [x[0], y[2]]], ["C", [x[0], y[1]], [x[1], y[0]], [x[2], y[0]]],
        ["Z"],
    ]


def _compact_picture_clip(commands):
    """Keep every control point, including the original corner radii and winding."""
    if "".join(op[0] for op in commands) == "MLCLCLCLCZ":
        x, y = zip(*(point for _, *points in commands for point in points))
        xs = sorted(set(x), reverse=x[0] > x[1])
        ys = sorted(set(y), reverse=y[0] > y[4])
        clip = {"roundRectAxes": [xs, ys]}
        if len(xs) == len(ys) == 6 and round_rect_commands(clip) == commands:
            return clip
    return commands


def _picture_clip(node, transforms, bounds):
    """Reduce a simple photograph boundary to unit-box commands, excluding compound artwork."""
    from pptx_to_svg.custgeom_to_svg import convert_custom_geom
    from pptx_to_svg.preset_authoring import render_clip_path_fragment
    from svg_to_pptx.drawingml.paths import normalize_path_commands, parse_svg_path, svg_path_to_absolute

    custom = node.xml.find("p:spPr/a:custGeom", NS)
    if custom is None:
        preset = node.xml.find("p:spPr/a:prstGeom", NS)
        if preset is not None and preset.get("prst") in ("roundRect", "ellipse", "parallelogram", "round2SameRect"):
            return preset.get("prst")
        return None
    paths = custom.findall("a:pathLst/a:path", NS)
    if len(paths) != 1 or len(paths[0]) > 96:
        return None
    x1, y1, x2, y2 = bounds
    try:
        path = convert_custom_geom(custom, node.xfrm)
        if not path or paths[0].get("fill") == "none":
            return None
        # DrawingML implicitly closes an open filled region. The SVG authoring
        # contract requires an explicit close and rejects compound paths.
        if not path.rstrip().lower().endswith("z"):
            path += " Z"
        render_clip_path_fragment("study", path)
        commands = normalize_path_commands(svg_path_to_absolute(parse_svg_path(path)))
    except (ValueError, ArithmeticError):
        return None
    result = []
    for op in commands:
        points = _project(list(zip(op.args[::2], op.args[1::2])), transforms)
        pairs = [[round((x-x1)/(x2-x1), 6), round((y-y1)/(y2-y1), 6)] for x, y in points]
        result.append([op.cmd, *pairs])
    return _compact_picture_clip(result)


def _anchor_boxes(nodes, width, height, ancestors=()):
    """Collect visible content bounds, in thousandths of the slide, without copying content."""
    for node in nodes:
        if node.hidden:
            continue
        xml, frame = node.xml, node.xfrm
        if node.children:
            yield from _anchor_boxes(node.children, width, height, (frame, *ancestors))
        roles = []
        if (node.kind == "pic" or xml.find("p:spPr/a:blipFill", NS) is not None
                or xml.find("p:grpSpPr/a:blipFill", NS) is not None):
            roles.append("picture")
        if any((t.text or "").strip() for t in xml.findall("p:txBody//a:t", NS)):
            roles.append("text")
        if node.kind == "graphicFrame":
            roles.append("chart" if xml.find(".//c:chart", NS) is not None else
                         "table" if xml.find(".//a:tbl", NS) is not None else "graphic")
        if not roles or min(frame.w, frame.h) <= 0:
            continue
        transforms = (frame, *ancestors)
        corners = [(x, y) for x in (frame.x, frame.x + frame.w) for y in (frame.y, frame.y + frame.h)]
        xs, ys = zip(*_project(corners, transforms))
        x1, x2 = max(0, round(1000*min(xs)/width)), min(1000, round(1000*max(xs)/width))
        y1, y2 = max(0, round(1000*min(ys)/height)), min(1000, round(1000*max(ys)/height))
        if x2 > x1 and y2 > y1:
            for role in roles:
                clip = None
                if role == "picture":
                    clip = _picture_clip(node, transforms, (min(xs), min(ys), max(xs), max(ys)))
                yield (role, x1, y1, x2-x1, y2-y1), clip, node.spid


def _catalog_id(raw):
    if raw and len(raw) <= 10 and raw.isascii() and raw.isdecimal():
        return int(raw)
    return None


def add_catalog_regions(bank: ZipFile, catalog: list[dict]) -> None:
    """Attach spatial cues and explicit treatments without original copy or artwork."""
    from .layout_techniques import treatment_study
    from pptx_to_svg.emu_units import emu_attr_to_px
    from pptx_to_svg.shape_walker import walk_sp_tree

    size = parse_xml(bank.read("base/ppt/presentation.xml")).find("p:sldSz", NS)
    width, height = emu_attr_to_px(size, "cx"), emu_attr_to_px(size, "cy")
    if min(width, height) <= 0:
        raise ValueError("Expected a positive native canvas size for layout studies")
    for entry in catalog:
        page = entry["page"]
        frame = parse_xml(bank.read(f"frames/{page}.xml"))
        _restore(frame, json.loads(bank.read(f"slots/{page}.json")), {})
        entry["design"] = treatment_study(frame)
        entry["regions"], entry["clips"], entry["picture_ids"] = [], {}, {}
        entry["canvas_px"] = [width, height]
        ids = Counter(_catalog_id(n.get("id")) for n in frame.iterfind(".//p:cNvPr", NS))
        pictures = 0
        for rect, clip, raw in _anchor_boxes(walk_sp_tree(frame), width, height):
            if rect[0] == "picture":
                pictures += 1
                key = f"picture-{pictures}"
                # Hidden siblings and alternate representations can make a number ambiguous.
                shape_id = _catalog_id(raw)
                if shape_id is not None and ids[shape_id] == 1:
                    entry["picture_ids"][key] = shape_id
                if clip:
                    entry["clips"][key] = clip
            elif rect in entry["regions"]:
                continue
            entry["regions"].append(rect)


def _assemble(bank, pages, target, overrides):
    if overrides:
        from .layout_bindings import bind_objects

    updates = {}
    with ZipFile(target, "w", ZIP_DEFLATED) as out:
        for entry in pages:
            number, part = entry["page"], entry["part"]
            root = parse_xml(bank.read(f"frames/{number}.xml"))
            data = json.loads(bank.read(f"slots/{number}.json"))
            changes = overrides.get(str(number), {})
            known = data["text"].keys() | data["images"].keys() | data["charts"].keys()
            if not isinstance(changes, dict) or changes.keys() - known:
                raise ValueError(f"Unknown slot on page {number}. Inspect the page before binding.")
            _restore(root, data, changes)
            if changes:
                bind_objects(bank, root, part, changes, data, updates)
            out.writestr(part, xml_bytes(root))
        for name in bank.namelist():
            if name.startswith("base/") and not name.endswith("/"):
                part = name[5:]
                if part not in updates:
                    out.writestr(part, bank.read(name))
        for part, payload in updates.items():
            out.writestr(part, payload)


def compose_layouts(source: Path, output: Path, selection: tuple[int, ...] | None = None,
                    overrides: dict | None = None) -> int:
    """Assemble full or selected pages. Override keys identify source page numbers."""
    with ZipFile(source) as bank, _fresh_file(output) as staged:
        pages = bank_pages(bank)
        roster = tuple(range(1, len(pages) + 1))
        chosen = roster if selection is None else selection
        if not chosen or any(n not in roster for n in chosen):
            raise ValueError(f"Select pages between 1 and {len(pages)}")
        if overrides is not None and (not isinstance(overrides, dict) or overrides.keys() - set(map(str, chosen))):
            raise ValueError("Use only selected source page numbers as binding keys")
        original = staged if chosen == roster else staged.with_name("all.pptx")
        _assemble(bank, pages, original, overrides or {})
        if chosen != roster:
            clone_presentation_slides(original, chosen, staged)
        with ZipFile(staged) as check:
            _validate_names(check)
            if len(_parse_slide_refs(check)) != len(chosen):
                raise ValueError("Rebuilt slide roster does not match the requested length")
    return len(chosen)
