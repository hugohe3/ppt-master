"""Shared OOXML primitives for PPTX intake and source-preserving export.

Read-side helpers only: namespaces and content-type constants, part /
relationship resolution, EMU unit conversion, slide-shape discovery, and small
JSON readers / writers. Write-side package plumbing lives in ``package.py``.
"""

from __future__ import annotations

import json
import posixpath
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from pptx_opc_validation import resolve_internal_opc_target


NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
P14_NS = "http://schemas.microsoft.com/office/powerpoint/2010/main"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
C14_NS = "http://schemas.microsoft.com/office/drawing/2007/8/2/chart"
C16_NS = "http://schemas.microsoft.com/office/drawing/2014/chart"
C16R2_NS = "http://schemas.microsoft.com/office/drawing/2015/06/chart"

SLIDE_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
NOTES_SLIDE_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
CHART_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart"
PACKAGE_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/package"
SLIDE_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
NOTES_SLIDE_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
CHART_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EMU_PER_INCH = 914400
PX_PER_INCH = 96


for prefix, uri in NS.items():
    ET.register_namespace(prefix, uri)
ET.register_namespace("", REL_NS)
ET.register_namespace("mc", MC_NS)
ET.register_namespace("c14", C14_NS)
ET.register_namespace("c16", C16_NS)
ET.register_namespace("c16r2", C16R2_NS)
ET.register_namespace("p14", P14_NS)


@dataclass(frozen=True)
class SlideRef:
    """Presentation slide reference resolved from presentation.xml.rels."""

    index: int
    rel_id: str
    target: str
    part_name: str
    rels_name: str


def _qn(namespace: str, tag: str) -> str:
    return f"{{{namespace}}}{tag}"


def _read_xml(zf: zipfile.ZipFile | Path, name: str) -> ET.Element:
    try:
        payload = (zf / name).read_bytes() if isinstance(zf, Path) else zf.read(name)
    except (KeyError, FileNotFoundError) as exc:
        raise RuntimeError(f"Missing required PPTX part: {name}") from exc
    try:
        return ET.fromstring(payload)
    except (LookupError, ValueError) as exc:
        # ElementTree reports unknown and unsupported encodings outside
        # ParseError. Let each caller decide whether this part is optional.
        raise ET.ParseError(f"Invalid XML in {name}: {exc}") from exc


def _xml_bytes(root: ET.Element) -> bytes:
    root_namespace = root.tag[1:].split("}", 1)[0] if root.tag.startswith("{") else ""
    if root_namespace in {REL_NS, CT_NS}:
        # OPC relationship/content-type roots conventionally use the default
        # namespace. ElementTree's global prefix registry can be changed while
        # parsing source parts; restore the package-root form before writing so
        # strict consumers such as LibreOffice accept the generated package.
        ET.register_namespace("", root_namespace)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _normalize_part(target: str, base: str = "ppt/presentation.xml") -> str:
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    normalized = posixpath.normpath(posixpath.join(posixpath.dirname(base), target))
    return normalized.lstrip("/")


def _rels_name_for_part(part_name: str) -> str:
    parent = posixpath.dirname(part_name)
    basename = posixpath.basename(part_name)
    return posixpath.join(parent, "_rels", f"{basename}.rels")


def _emu_to_px(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return round(int(value) / EMU_PER_INCH * PX_PER_INCH)
    except ValueError:
        return None


def _parse_relationships(
    zf: zipfile.ZipFile | Path, *, strict: bool = False,
) -> dict[str, dict[str, str]]:
    rels_name = "ppt/_rels/presentation.xml.rels"
    rels_root = _read_xml(zf, rels_name)
    if strict and rels_root.tag != _qn(REL_NS, "Relationships"):
        raise ValueError(f"Expected Relationships root in {rels_name}")
    relationships: dict[str, dict[str, str]] = {}
    for rel in rels_root.findall(_qn(REL_NS, "Relationship")):
        rel_id = rel.get("Id", "")
        if strict and (not rel_id or any(c.isspace() for c in rel_id)):
            raise ValueError(f"Invalid relationship Id {rel_id!r} in {rels_name}")
        if rel_id:
            if rel_id in relationships:
                raise RuntimeError(
                    f"Duplicate relationship Id {rel_id!r} in {rels_name}"
                )
            relationships[rel_id] = rel.attrib
    return relationships


def parse_slide_refs(
    package: zipfile.ZipFile | Path,
    *,
    expected_count: int | None = None,
    expected_parts: tuple[str, ...] | None = None,
) -> dict[int, SlideRef]:
    """Resolve every logical slide in a ZIP or extracted package, rejecting partial rosters."""
    try:
        refs = _parse_slide_refs(package, strict=True)
    except (RuntimeError, ET.ParseError) as exc:
        raise ValueError(f"Invalid presentation slide roster: {exc}") from exc
    if expected_count is not None and len(refs) != expected_count:
        raise ValueError(f"Expected {expected_count} slides in ppt/presentation.xml, found {len(refs)}")
    if expected_parts is not None:
        if len(refs) != len(expected_parts):
            raise ValueError(f"Expected {len(expected_parts)} source slides, found {len(refs)}")
        for ref, expected in zip(refs, expected_parts):
            if ref.part_name != expected:
                raise ValueError(f"Slide {ref.index} resolves to {ref.part_name!r}, expected {expected!r}")
    return {ref.index: ref for ref in refs}


def _parse_slide_refs(
    zf: zipfile.ZipFile | Path, *, strict: bool = False,
) -> list[SlideRef]:
    """Read slide references in presentation order. Intake may skip unresolved entries."""
    pres_root = _read_xml(zf, "ppt/presentation.xml")
    relationships = _parse_relationships(zf, strict=strict)
    slide_ids = pres_root.findall("p:sldIdLst/p:sldId", NS)
    if strict:
        if pres_root.tag != _qn(NS["p"], "presentation"):
            raise ValueError("Expected p:presentation in ppt/presentation.xml")
        # Empty templates may omit the optional slide list altogether.
        lists = pres_root.findall("p:sldIdLst", NS)
        has_slides = any(rel.get("Type") == SLIDE_REL_TYPE for rel in relationships.values())
        if len(lists) > 1 or (not lists and has_slides):
            raise ValueError("Expected one p:sldIdLst in ppt/presentation.xml")

    slides: list[SlideRef] = []
    seen_rel_ids: set[str] = set()
    seen_slide_ids: set[int] = set()
    seen_parts: set[str] = set()
    for index, sld_id in enumerate(slide_ids, start=1):
        rel_id = sld_id.get(_qn(NS["r"], "id"), "")
        rel = relationships.get(rel_id)
        label = f"Slide {index} (r:id={rel_id!r})"
        if not strict and (not rel or rel.get("Type") != SLIDE_REL_TYPE or not rel.get("Target")):
            continue
        if rel is None:
            raise ValueError(f"{label}: missing presentation relationship")
        if rel.get("Type") != SLIDE_REL_TYPE:
            raise ValueError(f"{label}: expected a slide relationship, got {rel.get('Type')!r}")
        target = rel.get("Target", "")
        if not target:
            raise ValueError(f"{label}: missing slide relationship Target")
        part_name = _normalize_part(target)
        if strict:
            if rel_id in seen_rel_ids:
                raise ValueError(f"{label}: duplicate r:id in p:sldIdLst")
            seen_rel_ids.add(rel_id)
            if "id" in sld_id.attrib:
                try:
                    slide_id = int(sld_id.attrib["id"])
                except ValueError as exc:
                    raise ValueError(f"{label}: invalid p:sldId/@id {sld_id.attrib['id']!r}") from exc
                if slide_id in seen_slide_ids:
                    raise ValueError(f"{label}: duplicate p:sldId/@id {slide_id!r}")
                seen_slide_ids.add(slide_id)
            if rel.get("TargetMode", "Internal") != "Internal":
                raise ValueError(f"{label}: expected an internal slide target, got {rel.get('TargetMode')!r}")
            key = resolve_internal_opc_target("ppt/_rels/presentation.xml.rels", target)
            if key is None or "#" in target or target.startswith("//") or part_name.startswith("../"):
                raise ValueError(f"{label}: invalid slide target {target!r}")
            if key in seen_parts:
                raise ValueError(f"{label}: duplicate slide part {part_name!r}")
            seen_parts.add(key)
            if isinstance(zf, Path):
                exists = (zf / part_name).is_file()
            else:
                try:
                    exists = not zf.getinfo(part_name).is_dir()
                except KeyError:
                    exists = False
            if not exists:
                raise ValueError(f"{label}: missing slide part {part_name!r}")
        slides.append(
            SlideRef(
                index=index,
                rel_id=rel_id,
                target=target,
                part_name=part_name,
                rels_name=_rels_name_for_part(part_name),
            )
        )
    return slides


def _slide_relationships(zf: zipfile.ZipFile, rels_name: str) -> dict[str, dict[str, str]]:
    try:
        rels_root = _read_xml(zf, rels_name)
    except RuntimeError:
        return {}
    relationships: dict[str, dict[str, str]] = {}
    for rel in rels_root.findall(_qn(REL_NS, "Relationship")):
        rel_id = rel.attrib.get("Id")
        target = rel.attrib.get("Target")
        rel_type = rel.attrib.get("Type")
        if rel_id and target and rel_type:
            relationships[rel_id] = {"target": target, "type": rel_type}
    return relationships


def _paragraph_texts(container: ET.Element) -> list[str]:
    paragraphs: list[str] = []
    for paragraph in container.findall(".//a:p", NS):
        text = "".join(node.text or "" for node in paragraph.findall(".//a:t", NS)).strip()
        if text:
            paragraphs.append(text)
    if paragraphs:
        return paragraphs
    text = "".join(node.text or "" for node in container.findall(".//a:t", NS)).strip()
    return [text] if text else []


def _group_chain(container: ET.Element, slide_root: ET.Element) -> list[ET.Element]:
    """Return the ``p:grpSp`` ancestors of ``container``, innermost first."""
    parents = {child: parent for parent in slide_root.iter() for child in parent}
    chain: list[ET.Element] = []
    node = parents.get(container)
    group_tag = f"{{{NS['p']}}}grpSp"
    while node is not None:
        if node.tag == group_tag:
            chain.append(node)
        node = parents.get(node)
    return chain


def _container_geometry(
    container: ET.Element,
    slide_root: ET.Element | None = None,
) -> dict[str, int | None]:
    """Return the container's slide-space box in px.

    A shape inside ``p:grpSp`` stores its ``a:xfrm`` in the group's child
    space; with ``slide_root`` every enclosing group's ``off/ext`` versus
    ``chOff/chExt`` mapping is applied so nested siblings do not all report
    the same local corner.
    """
    xfrm = container.find("p:spPr/a:xfrm", NS)
    if xfrm is None:
        xfrm = container.find("p:xfrm", NS)
    if xfrm is None:
        xfrm = container.find(".//a:xfrm", NS)
    if xfrm is None:
        return {"x": None, "y": None, "width": None, "height": None}
    off = xfrm.find("a:off", NS)
    ext = xfrm.find("a:ext", NS)
    try:
        x = float(off.attrib["x"]) if off is not None else None
        y = float(off.attrib["y"]) if off is not None else None
        width = float(ext.attrib["cx"]) if ext is not None else None
        height = float(ext.attrib["cy"]) if ext is not None else None
    except (KeyError, ValueError):
        return {"x": None, "y": None, "width": None, "height": None}
    if slide_root is not None:
        for group in _group_chain(container, slide_root):
            group_xfrm = group.find("p:grpSpPr/a:xfrm", NS)
            if group_xfrm is None:
                continue
            parts = [group_xfrm.find(name, NS) for name in ("a:off", "a:ext", "a:chOff", "a:chExt")]
            if any(part is None for part in parts):
                continue
            g_off, g_ext, ch_off, ch_ext = parts
            try:
                ch_cx = float(ch_ext.attrib["cx"])
                ch_cy = float(ch_ext.attrib["cy"])
                scale_x = float(g_ext.attrib["cx"]) / ch_cx if ch_cx else 1.0
                scale_y = float(g_ext.attrib["cy"]) / ch_cy if ch_cy else 1.0
                if x is not None:
                    x = float(g_off.attrib["x"]) + (x - float(ch_off.attrib["x"])) * scale_x
                if y is not None:
                    y = float(g_off.attrib["y"]) + (y - float(ch_off.attrib["y"])) * scale_y
            except (KeyError, ValueError):
                continue
            if width is not None:
                width *= scale_x
            if height is not None:
                height *= scale_y

    def _px(value: float | None) -> int | None:
        return None if value is None else round(value / EMU_PER_INCH * PX_PER_INCH)

    return {"x": _px(x), "y": _px(y), "width": _px(width), "height": _px(height)}


def _remove_author_hidden_shapes(root: ET.Element) -> list[ET.Element]:
    """Remove author-hidden shape subtrees from an in-memory extraction view."""
    removed: list[ET.Element] = []
    shape_tags = {f"{{{NS['p']}}}{name}" for name in ("sp", "pic", "cxnSp", "grpSp", "graphicFrame")}

    def visit(parent: ET.Element) -> None:
        for child in list(parent):
            properties = child.find("./*/p:cNvPr", NS) if child.tag in shape_tags else None
            if properties is not None and properties.get("hidden", "").strip().lower() in {"1", "true", "on"}:
                parent.remove(child)
                removed.append(child)
            else:
                visit(child)

    visit(root)
    return removed


def _text_containers(slide_root: ET.Element) -> list[ET.Element]:
    # mc:Fallback repeats its Choice for other clients; it is not slide content.
    fallback_nodes = {
        node
        for fallback in slide_root.iter(f"{{{MC_NS}}}Fallback")
        for node in fallback.iter()
    }
    containers: list[ET.Element] = []
    for tag in ("p:sp", "p:graphicFrame"):
        for element in slide_root.findall(f".//{tag}", NS):
            if element in fallback_nodes:
                continue
            if element.find(".//p:txBody", NS) is not None or element.findall(".//a:t", NS):
                containers.append(element)
    return containers


def _table_containers(slide_root: ET.Element) -> list[ET.Element]:
    return [
        frame
        for frame in slide_root.findall(".//p:graphicFrame", NS)
        if frame.find(".//a:tbl", NS) is not None
    ]


def _chart_containers(slide_root: ET.Element) -> list[ET.Element]:
    return [
        frame
        for frame in slide_root.findall(".//p:graphicFrame", NS)
        if frame.find(".//c:chart", NS) is not None
    ]


def _shape_identity(container: ET.Element, order: int) -> tuple[str, str]:
    c_nv_pr = container.find(".//p:cNvPr", NS)
    shape_id = c_nv_pr.attrib.get("id") if c_nv_pr is not None else str(order)
    shape_name = c_nv_pr.attrib.get("name") if c_nv_pr is not None else ""
    return shape_id, shape_name


def _load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON: {path}: {exc}") from exc


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
