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
import os
import re
import shutil
import tempfile
from collections import Counter
from contextlib import contextmanager
from itertools import islice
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
        if (not roles
                or not all(math.isfinite(v) for v in (frame.x, frame.y, frame.w, frame.h))
                or min(frame.w, frame.h) <= 0):
            continue
        transforms = (frame, *ancestors)
        corners = [(x, y) for x in (frame.x, frame.x + frame.w) for y in (frame.y, frame.y + frame.h)]
        xs, ys = zip(*_project(corners, transforms))
        if not all(math.isfinite(v) for v in (*xs, *ys)):
            continue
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


def _same_file(first: Path, second: Path) -> bool:
    try:
        if first.exists() and second.exists():
            return os.path.samefile(first, second)
    except OSError:
        pass
    return first.resolve(strict=False) == second.resolve(strict=False)


def _xml_part_cached(archive: ZipFile, path: str, cache: dict[str, ET._Element | None]) -> ET._Element | None:
    if path not in cache:
        try:
            cache[path] = parse_xml(archive.read(path))
        except (KeyError, ValueError, SyntaxError, ET.XMLSyntaxError):
            cache[path] = None
    return cache[path]


def _resolve_slide_parents(
    archive: ZipFile,
    part_name: str,
    cache: dict[str, ET._Element | None],
    *,
    prefix: str = "",
) -> tuple[ET._Element | None, ET._Element | None]:
    """Return optional (layout_xml, master_xml) for placeholder geometry inheritance."""
    try:
        rels = _slide_relationships(archive, prefix + _rels_name_for_part(part_name))
    except (KeyError, ValueError, RuntimeError, SyntaxError, ET.XMLSyntaxError):
        return None, None
    layout_part = next(
        (_normalize_part(info["target"], part_name) for info in rels.values()
         if str(info.get("type", "")).endswith("/slideLayout") and info.get("target")),
        None,
    )
    if not layout_part:
        return None, None
    layout_xml = _xml_part_cached(archive, prefix + layout_part, cache)
    try:
        layout_rels = _slide_relationships(archive, prefix + _rels_name_for_part(layout_part))
    except (KeyError, ValueError, RuntimeError, SyntaxError, ET.XMLSyntaxError):
        return layout_xml, None
    master_part = next(
        (_normalize_part(info["target"], layout_part) for info in layout_rels.values()
         if str(info.get("type", "")).endswith("/slideMaster") and info.get("target")),
        None,
    )
    master_xml = _xml_part_cached(archive, prefix + master_part, cache) if master_part else None
    return layout_xml, master_xml


def _populate_slide_study(
    entry: dict,
    frame: ET._Element,
    width: float,
    height: float,
    *,
    layout_xml: ET._Element | None = None,
    master_xml: ET._Element | None = None,
) -> None:
    """Attach content-free spatial cues, picture clips, and visual treatments for one slide."""
    from .layout_techniques import treatment_study
    from pptx_to_svg.shape_walker import walk_sp_tree

    entry["design"] = treatment_study(frame)
    entry["regions"], entry["clips"], entry["picture_ids"] = [], {}, {}
    entry["canvas_px"] = [width, height]
    ids = Counter(_catalog_id(n.get("id")) for n in frame.iterfind(".//p:cNvPr", NS))
    pictures = 0
    nodes = walk_sp_tree(frame, layout_xml=layout_xml, master_xml=master_xml)
    for rect, clip, raw in _anchor_boxes(nodes, width, height):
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


def _column_count(boxes: list[tuple[str, int, int, int, int]]) -> int:
    body = [r for r in boxes if r[2] >= 160 and r[3] <= 560]
    if len(body) < 2:
        return 0
    centers = sorted(r[1] + r[3] / 2 for r in body)
    clusters = [[centers[0]]]
    for cx in centers[1:]:
        if cx - clusters[-1][-1] <= 95:
            clusters[-1].append(cx)
        else:
            clusters.append([cx])
    return len(clusters)


def _is_stepped_sequence(pics: list[tuple[int, int, int, int, int]]) -> bool:
    if not 3 <= len(pics) <= 6:
        return False
    ordered = sorted(pics, key=lambda r: r[1])
    if any(ordered[i][1] + ordered[i][3] > ordered[i + 1][1] + 40 for i in range(len(ordered) - 1)):
        return False
    ys = [r[2] for r in ordered]
    hs = [r[4] for r in ordered]
    mono_y = all(b - a >= 25 for a, b in zip(ys, ys[1:])) or all(a - b >= 25 for a, b in zip(ys, ys[1:]))
    mono_h = all(b - a >= 25 for a, b in zip(hs, hs[1:])) or all(a - b >= 25 for a, b in zip(hs, hs[1:]))
    return mono_y or mono_h


_BOILERPLATE_RE = re.compile(
    r"^(?:(?:thank\s+you|thanks|q\s*&\s*a|the\s+end|agenda|table\s+of\s+contents|"
    r"disclaimer|copyright|all\s+rights\s+reserved|colophon|(?:image\s+|photo\s+)?credits|"
    r"references|scan\s+(?:me|to|the\s+qr)|qr\s+code)\b|(?:questions|contents|appendix)\s*\??$|"
    r"谢谢|感谢聆听|感谢观看|敬请指正|欢迎提问|答疑|目录|免责声明|版权声明|扫码|扫描二维码|图源与参考|参考文献|参考资料|致谢)",
    re.IGNORECASE,
)
_CHAPTER_RE = re.compile(
    r"^(?:(?:chapter|section|part)\s+\w+|\d{1,2}\s*/\s*\d{1,2}\b|epilogue\b|第.{1,4}[章节部]|结语|尾声)",
    re.IGNORECASE,
)


def _study_texts(regions: list) -> list:
    """Ignore footers and small labels when assessing the main composition."""
    return [r for r in regions if r[0] == "text" and r[2] < 890 and not (r[4] <= 35 and r[3] <= 120)]


def _title_stack(texts: list) -> bool:
    """Look for a shared left, center or right edge across lines of different widths."""
    for align in (0, .5, 1):
        anchors = Counter(round((x + w * align) / 40) for _, x, _, w, _ in texts)
        if max(anchors.values(), default=0) >= .6 * len(texts):
            return True
    return False


def _layout_signature(entry: dict) -> tuple:
    """Compare normalized geometry and its clips independently of copy, job and drawing order."""
    boxes = []
    picture = 0
    for region in entry["regions"]:
        if region[0] == "text" and region[2] >= 900 and region[4] <= 50:
            continue
        clip = ""
        if region[0] == "picture":
            picture += 1
            clip = json.dumps(entry.get("clips", {}).get(f"picture-{picture}"), sort_keys=True)
        boxes.append((*region, clip))
    return tuple(sorted(boxes))


def _low_value_reason(
    frame: ET._Element,
    entry: dict,
    *,
    page_index: int,
    total_pages: int,
) -> str | None:
    """Filter out obvious filler, cover/closing, screenshot dumps, text walls, and fragments."""
    from composition_recall import _principal_pictures

    regions = entry.get("regions") or []
    if not regions:
        return "no-regions"
    pics = [r for r in regions if r[0] == "picture"]
    principal = _principal_pictures(entry)
    texts = _study_texts(regions)
    has_data = any(r[0] in ("chart", "table", "graphic") for r in regions)
    connectors = entry.get("objects", {}).get("cxnSp", 0)
    largest = max((w * h for _, _, _, w, h in principal), default=0)
    has_bg = any(r[3] * r[4] >= 980_000 for r in pics)

    # Join formatting runs within each heading. Never attach slide copy to a study.
    lines = ("".join(t.text or "" for t in runs).strip() for runs in _paragraphs(frame))
    headings = list(islice(filter(None, lines), 3))
    if not has_data and len(principal) <= 1 and any(_BOILERPLATE_RE.match(line) for line in headings):
        return "boilerplate-or-filler"

    # Dense maps, schedules and galleries can have more regions than an exploded PDF.
    if len(regions) >= 24 and not has_data and not connectors and largest < 50_000:
        tiny = sum(r[0] == "text" and r[3] <= 120 and r[4] <= 80 for r in regions)
        if tiny >= len(regions) * (0.55 if len(regions) > 60 else 0.8):
            return "fragmented-layout"

    # Recall excludes full-canvas pictures from its principal windows.
    if (not has_data and len(pics) == 1 and (has_bg or largest >= 650_000) and len(texts) <= 1
            and not entry.get("clips") and not entry.get("design", {}).get("treatments")):
        return "single-screenshot-dump"

    area = sum(w * h for role, _, _, w, h in regions if role != "picture" or w * h < 980_000)
    if area < 20_000 or (area < 100_000 and len(regions) <= 3 and not has_bg):
        return "too-sparse"
    if has_data or len(principal) >= 2 or connectors >= 2:
        return None

    # A chapter can pair a full-height photograph with a narrow stack of headings.
    chapter = any(_CHAPTER_RE.match(line) for line in headings)
    if not principal or largest < 25_000:
        body = [r for r in texts if r[2] >= 160]
        wall = (len(texts) <= 2 or len(body) == 1) and any(r[3] >= 650 and r[4] >= 350 for r in texts)
        if not has_bg and (wall or (len(body) >= 4 and all(r[3] >= 600 for r in body))):
            return "unstructured-text-wall"
        minimal = len(texts) <= 3 and _column_count(texts) < 2
        # A title sharing one edge with the first of two columns is not a title stack.
        stacked = 4 <= len(texts) <= 9 and _title_stack(texts)
        if total_pages >= 2 and page_index in (1, total_pages) and (
            minimal or (stacked and len(texts) <= 5) or (has_bg and len(texts) <= 12)
        ):
            return "cover-or-closing"
        if (chapter or has_bg) and (minimal or stacked):
            return "section-divider"
        if minimal:
            return "unstructured-or-minimal"
    elif chapter and len(texts) <= 9 and principal[0][4] >= 950:
        return "section-divider"
    return None


def _infer_page_job(entry: dict) -> str | None:
    """Infer a content-free communication job using recall's own principal-picture contract."""
    from composition_recall import _principal_pictures

    regions = entry.get("regions") or []
    if not regions:
        return None
    pics = [r for r in regions if r[0] == "picture"]
    principal = _principal_pictures(entry)
    charts = [r for r in regions if r[0] == "chart"]
    tables = [r for r in regions if r[0] == "table"]
    texts = _study_texts(regions)

    if tables and not principal and not charts:
        return "review"
    if charts:
        return "metrics"
    if len(principal) == 2:
        areas = sorted((r[3] * r[4] for r in principal), reverse=True)
        if areas[0] >= 2.2 * areas[1]:
            return "inspect" if areas[1] <= 160_000 else "lead"
        return "compare"
    if len(principal) >= 3:
        areas = sorted((r[3] * r[4] for r in principal), reverse=True)
        if areas[0] >= 2.2 * areas[1]:
            return "lead"
        if _is_stepped_sequence(principal):
            return "sequence"
        return "collection"
    if len(principal) == 1:
        area = principal[0][3] * principal[0][4]
        if len(texts) >= 4 and area < 550_000:
            return "features"
        if area >= 260_000 and len(texts) <= 3:
            return "overview"
        return "inspect"

    has_bg = any(r[3] * r[4] >= 980_000 for r in pics)
    if has_bg:
        return "overview" if len(texts) <= 3 else "features"
    if len(texts) < 2:
        return None
    cols = _column_count(texts)
    if entry.get("objects", {}).get("cxnSp", 0) >= 2:
        if 3 <= cols <= 8:
            body_h = [r[4] for r in texts if r[2] >= 160]
            return "timeline" if body_h and max(body_h) <= 260 else "process"
        return "process"
    if 3 <= cols <= 4:
        return "channels"
    if 5 <= cols <= 6:
        return "timeline"
    if cols == 2:
        return "compare"
    if len(texts) >= 4:
        return "review"
    return None


def learn_deck_studies(
    source: Path,
    *,
    labels: dict | None = None,
    include_hidden: bool = False,
    skipped: list[dict] | None = None,
) -> list[dict]:
    """Learn content-free layout studies directly from a PPTX without copying media or text."""
    from composition_recall import RECIPES
    from pptx_to_svg.emu_units import emu_attr_to_px, ooxml_bool

    def _skip(page: int, reason: str) -> None:
        if skipped is not None:
            skipped.append({"page": page, "reason": reason})

    with ZipFile(source) as archive:
        _validate_names(archive)
        refs = _parse_slide_refs(archive)
        if not refs:
            raise ValueError("Use a nonempty presentation with slide parts")
        valid_pages = {str(ref.index) for ref in refs}
        if labels is not None:
            if not isinstance(labels, dict) or labels.keys() - valid_pages:
                raise ValueError("Label only existing pages by number")
        size = parse_xml(archive.read("ppt/presentation.xml")).find("p:sldSz", NS)
        if size is None:
            raise ValueError("Missing slide size in presentation.xml")
        width, height = emu_attr_to_px(size, "cx"), emu_attr_to_px(size, "cy")
        if not (math.isfinite(width) and math.isfinite(height)) or min(width, height) <= 0:
            raise ValueError("Expected a positive finite native canvas size for layout studies")

        xml_cache: dict[str, ET._Element | None] = {}
        seen_layouts: set[tuple] = set()
        catalog: list[dict] = []
        total_pages = len(refs)
        for ref in refs:
            key = str(ref.index)
            explicit = labels.get(key) if labels is not None and key in labels else ...
            if explicit is None:
                _skip(ref.index, "excluded-by-label")
                continue
            try:
                frame = parse_xml(archive.read(ref.part_name))
            except (KeyError, ValueError, SyntaxError, ET.XMLSyntaxError):
                if explicit is not ...:
                    raise
                _skip(ref.index, "unreadable-slide-xml")
                continue
            hidden = not ooxml_bool(frame.get("show"), default=True)
            if hidden and not include_hidden and explicit is ...:
                _skip(ref.index, "hidden")
                continue
            layout_xml, master_xml = _resolve_slide_parents(archive, ref.part_name, xml_cache)
            entry: dict = dict(
                page=ref.index,
                job="overview",
                items=None,
                images=sum(1 for node in _pictures(frame) if node.get(_EMBED)),
                paragraphs=sum(1 for _ in _paragraphs(frame)),
                charts=sum(1 for node in _charts(frame) if node.get(_RID)),
                objects=_counts(frame),
            )
            try:
                _populate_slide_study(entry, frame, width, height, layout_xml=layout_xml, master_xml=master_xml)
            except (ValueError, TypeError, KeyError, ArithmeticError, RuntimeError, SyntaxError):
                if explicit is not ...:
                    raise
                _skip(ref.index, "extraction-failed")
                continue
            if not entry["regions"]:
                if explicit is not ...:
                    raise ValueError(f"Page {ref.index} has no extractable layout regions")
                _skip(ref.index, "no-regions")
                continue
            if explicit is not ...:
                if not isinstance(explicit, dict) or explicit.get("job") not in RECIPES:
                    raise ValueError(f"Choose a known job for page {ref.index}")
                items = explicit.get("items")
                if items is not None and (type(items) is not int or items < 1):
                    raise ValueError(f"Supply a positive semantic item count for page {ref.index} or omit it")
                entry["job"], entry["items"] = explicit["job"], items
            else:
                low_value = _low_value_reason(frame, entry, page_index=ref.index, total_pages=total_pages)
                if low_value is not None:
                    _skip(ref.index, low_value)
                    continue
                inferred = _infer_page_job(entry)
                if inferred is None:
                    _skip(ref.index, "not-classifiable")
                    continue
                entry["job"], entry["items"] = inferred, None
            sig = _layout_signature(entry)
            if explicit is ... and sig in seen_layouts:
                _skip(ref.index, "duplicate-layout")
                continue
            seen_layouts.add(sig)
            catalog.append(entry)
    return catalog


def write_learned_catalog(
    source: Path,
    output: Path,
    *,
    labels: dict | None = None,
    labels_path: Path | None = None,
    include_hidden: bool = False,
    overwrite: bool = False,
    skipped: list[dict] | None = None,
) -> list[dict]:
    """Learn a scrubbed study catalog from a PPTX and write it safely."""
    if _same_file(source, output):
        raise ValueError("Output path must differ from source presentation")
    if labels_path is not None and _same_file(labels_path, output):
        raise ValueError("Output path must differ from labels file")
    if output.suffix.lower() != ".json":
        raise ValueError(f"Study catalog output must end with .json: {output}")
    if output.exists() and not overwrite:
        raise FileExistsError(f"Select a new output path or pass --overwrite: {output}")
    catalog = learn_deck_studies(source, labels=labels, include_hidden=include_hidden, skipped=skipped)
    if not catalog:
        raise ValueError(f"No learnable slide layouts found in {source.name}")
    output.parent.mkdir(parents=True, exist_ok=True)
    # Publish only a complete file. A competing writer must win without --overwrite.
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / "study.json"
        staged.write_bytes(_encode(catalog))
        if overwrite:
            os.replace(staged, output)
        else:
            os.link(staged, output)
    return catalog


def add_catalog_regions(bank: ZipFile, catalog: list[dict]) -> None:
    """Attach spatial cues and explicit treatments without original copy or artwork."""
    from pptx_to_svg.emu_units import emu_attr_to_px

    size = parse_xml(bank.read("base/ppt/presentation.xml")).find("p:sldSz", NS)
    if size is None:
        raise ValueError("Missing slide size in presentation.xml")
    width, height = emu_attr_to_px(size, "cx"), emu_attr_to_px(size, "cy")
    if not (math.isfinite(width) and math.isfinite(height)) or min(width, height) <= 0:
        raise ValueError("Expected a positive finite native canvas size for layout studies")
    parts_by_page = {row["page"]: row["part"] for row in bank_pages(bank)}
    xml_cache: dict[str, ET._Element | None] = {}
    for entry in catalog:
        page = entry["page"]
        frame = parse_xml(bank.read(f"frames/{page}.xml"))
        _restore(frame, json.loads(bank.read(f"slots/{page}.json")), {})
        part_name = parts_by_page.get(page)
        layout_xml, master_xml = (
            _resolve_slide_parents(bank, part_name, xml_cache, prefix="base/") if part_name else (None, None)
        )
        _populate_slide_study(entry, frame, width, height, layout_xml=layout_xml, master_xml=master_xml)
        if not entry["regions"]:
            raise ValueError(f"Page {page} has no extractable layout regions")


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
