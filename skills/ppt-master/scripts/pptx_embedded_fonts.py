#!/usr/bin/env python3
"""
PPT Master - Embedded Font Bundles

Keep imported payloads opaque and generate additional curated EOT slots only
for faces used by the presentation. Both paths share one package contract.

Usage:
    Import capture_embedded_fonts or build_curated_font_bundle.

Examples:
    bundle = capture_embedded_fonts(presentation, relationships, archive.read)

Dependencies:
    Standard library and local helpers. New embedding also uses fontTools.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from font_resolver import face_has_real_weight, resolve_font_face


PML_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
FONT_REL_TYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
)
FONT_CONTENT_TYPE = "application/x-fontdata"
FONT_BUNDLE_DIR = PurePosixPath("native-payloads/embedded-fonts")
FONT_MANIFEST_PATH = FONT_BUNDLE_DIR / "manifest.json"
FONT_PRESENTATION_ATTRIBUTES = ("embedTrueTypeFonts", "saveSubsetFonts")
FONT_EMBED_MODES = ("subset", "editable", "full", "none")
_FONT_STYLE_TAGS = ("regular", "bold", "italic", "boldItalic")
_TYPEFACE_RE = re.compile(r"""typeface=["']([^"']+)["']""")
FontUsage = dict[tuple[str, bool, bool], set[int]]


class EmbeddedFontError(ValueError):
    """Reject an unsafe or incomplete embedded-font sidecar."""


@dataclass(frozen=True)
class EmbeddedFontPart:
    """One relationship-addressed source font payload."""

    relationship_id: str
    filename: str
    payload: bytes


@dataclass(frozen=True)
class EmbeddedFontBundle:
    """Source embedding settings, font-list XML and all referenced font parts."""

    font_list_xml: bytes
    parts: tuple[EmbeddedFontPart, ...]
    # Older v1 sidecars did not record whether either attribute was present.
    presentation_attributes: Mapping[str, str] | None = None


def has_curated_typeface(xml: str) -> bool:
    """Screen generated XML before parsing runs or accessing any font assets."""
    return any(
        resolve_font_face(match[1]).availability == "curated-ofl"
        for match in _TYPEFACE_RE.finditer(xml)
    )


def _family_entries(font_list: ET.Element) -> dict[str, ET.Element]:
    return {
        descriptor.get("typeface", "").strip().casefold(): entry
        for entry in font_list.findall(f"{{{PML_NS}}}embeddedFont")
        if (descriptor := entry.find(f"{{{PML_NS}}}font")) is not None
    }


def merge_font_lists(existing: ET.Element, additions: ET.Element) -> None:
    """Append new families and insert missing style slots in schema order."""
    families = _family_entries(existing)
    for name, new_entry in _family_entries(additions).items():
        if name not in families:
            existing.append(new_entry)
            continue
        entry = families[name]
        for slot in _FONT_STYLE_TAGS:
            tag = f"{{{PML_NS}}}{slot}"
            extra = new_entry.find(tag)
            if extra is not None and entry.find(tag) is None:
                entry.append(extra)
        order = ("font", *_FONT_STYLE_TAGS)
        entry[:] = sorted(entry, key=lambda node: order.index(_local_name(node.tag)))


def embedded_font_slots(font_list: ET.Element) -> dict[tuple[str, bool, bool], tuple[str, str, str]]:
    """Index actual presentation slots by face, retaining the original name, style and relationship ID."""
    slots = {}
    for name, entry in _family_entries(font_list).items():
        family = entry.find(f"{{{PML_NS}}}font").get("typeface", "").strip()
        for index, style in enumerate(_FONT_STYLE_TAGS):
            node = entry.find(f"{{{PML_NS}}}{style}")
            if node is not None:
                slots[name, bool(index & 1), bool(index & 2)] = family, style, node.get(f"{{{REL_NS}}}id")
    return slots


def curated_font_slot(family: str, bold: bool, italic: bool) -> tuple[str, bool, bool] | None:
    """Map a run to its catalog slot, including synthetic bold on regular-only faces."""
    face = resolve_font_face(family, italic=italic)
    if face.availability != "curated-ofl":
        return None
    return face.family, bold and face_has_real_weight(face, 700), italic


def build_curated_font_bundle(
    usage: FontUsage, existing: ET.Element | None, *, mode: str, allow_download: bool,
    warnings: list[str],
) -> EmbeddedFontBundle | None:
    """Build only missing OFL slots. Never re-encode an imported payload."""
    if mode == "none":
        return None
    preserved = _family_entries(existing) if existing is not None else {}
    needed: FontUsage = {}
    for key, codes in usage.items():
        resolved = curated_font_slot(*key)
        if resolved is None or not codes:
            continue
        family, bold, italic = resolved
        slot = _FONT_STYLE_TAGS[bold + 2 * italic]
        entry = preserved.get(family.casefold())
        if entry is None or entry.find(f"{{{PML_NS}}}{slot}") is None:
            needed.setdefault(resolved, set()).update(codes)
    if not needed:
        return None

    from font_assets import ensure_fonts_for_faces
    from font_subsetting import (
        FontSubsettingUnavailableError,
        build_embedded_eot_font,
        pitch_family,
        require_fonttools,
        windows_charset,
    )

    try:
        require_fonttools()
    except FontSubsettingUnavailableError as exc:
        warnings.append(f"Skipped font embedding: {exc}")
        return None

    faces = {
        key: resolve_font_face(key[0], 700 if key[1] else None, italic=key[2])
        for key in sorted(needed, key=lambda item: (item[0], item[2], item[1]))
    }
    sources = ensure_fonts_for_faces(faces.values(), allow_download=allow_download)
    for source_id, path in sources.items():
        if path is None:
            warnings.append(
                f"No verified font for {source_id} (offline or download failed). "
                f"Run font_assets.py sync --font {source_id} and rebuild."
            )
    root = ET.Element(f"{{{PML_NS}}}embeddedFontLst")
    families = {}
    parts = []
    for key, face in faces.items():
        family, bold, italic = key
        path = sources.get(face.catalog_id)
        if path is None:
            continue
        slot = _FONT_STYLE_TAGS[bold + 2 * italic]
        try:
            payload = build_embedded_eot_font(path, family, face.weight, italic, needed[key], mode=mode)
        except (FontSubsettingUnavailableError, OSError, ValueError) as exc:
            warnings.append(f"Cannot embed {family} ({slot}): {exc}")
            continue
        if family not in families:
            entry = ET.SubElement(root, f"{{{PML_NS}}}embeddedFont")
            charset = windows_charset(family)
            signed_charset = charset - 256 if charset >= 128 else charset
            ET.SubElement(entry, f"{{{PML_NS}}}font", {
                "typeface": family, "panose": payload[16:26].hex().upper(),
                "pitchFamily": str(pitch_family(family)),
                "charset": str(signed_charset),
            })
            families[family] = entry
        index = len(parts) + 1
        rid = f"rId{index}"
        ET.SubElement(families[family], f"{{{PML_NS}}}{slot}", {f"{{{REL_NS}}}id": rid})
        parts.append(EmbeddedFontPart(relationship_id=rid, filename=f"font{index}.fntdata", payload=payload))
    if not parts:
        return None
    return EmbeddedFontBundle(
        font_list_xml=ET.tostring(root, encoding="utf-8"), parts=tuple(parts),
        presentation_attributes={"embedTrueTypeFonts": "1", "saveSubsetFonts": "0" if mode == "full" else "1"},
    )


def embedded_font_summary(
    presentation: ET.Element, parts: Mapping[str, tuple[int, str]],
) -> dict:
    """Fingerprint the actual part names, sizes, digests and presentation declarations."""
    font_list = presentation.find(f"{{{PML_NS}}}embeddedFontLst")
    families = [] if font_list is None else [
        node.get("typeface", "") for node in font_list.iter(f"{{{PML_NS}}}font")
    ]
    summary = {
        "families": families,
        "part_count": len(parts),
        "bytes": sum(size for size, _ in parts.values()),
        "flags": {key: presentation.get(key) for key in FONT_PRESENTATION_ATTRIBUTES},
    }
    if parts:
        data = json.dumps([summary, parts], sort_keys=True).encode("utf-8")
        summary["fingerprint"] = hashlib.sha256(data).hexdigest()
    return summary


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _font_relationship_ids(root: ET.Element) -> tuple[str, ...]:
    """Return every embedded-font relationship id in document order."""
    if root.tag != f"{{{PML_NS}}}embeddedFontLst":
        raise EmbeddedFontError(
            "Embedded font metadata root must be p:embeddedFontLst"
        )
    relationship_ids: list[str] = []
    for font in list(root):
        if font.tag != f"{{{PML_NS}}}embeddedFont":
            raise EmbeddedFontError(
                "Embedded font list may contain only p:embeddedFont entries"
            )
        descriptor = font.find(f"{{{PML_NS}}}font")
        if descriptor is None or not descriptor.attrib.get("typeface", "").strip():
            raise EmbeddedFontError(
                "Each embedded font entry requires a non-empty p:font typeface"
            )
        for child in list(font):
            name = _local_name(child.tag)
            if name == "font":
                continue
            if name not in _FONT_STYLE_TAGS or child.tag != f"{{{PML_NS}}}{name}":
                raise EmbeddedFontError(
                    f"Unsupported embedded font list child: {name}"
                )
            if list(child) or set(child.attrib) != {f"{{{REL_NS}}}id"}:
                raise EmbeddedFontError(
                    f"Embedded font slot {name} must contain only one r:id"
                )
            relationship_id = child.attrib[f"{{{REL_NS}}}id"].strip()
            if not relationship_id:
                raise EmbeddedFontError(
                    f"Embedded font slot {name} has an empty r:id"
                )
            if relationship_id not in relationship_ids:
                relationship_ids.append(relationship_id)
    if not relationship_ids:
        raise EmbeddedFontError("Embedded font list has no font payload slots")
    return tuple(relationship_ids)


def _validate_bundle(bundle: EmbeddedFontBundle) -> ET.Element:
    """Validate XML/part correspondence and return the parsed font list."""
    attributes = bundle.presentation_attributes
    if attributes is not None and (
        not isinstance(attributes, Mapping)
        or any(
            name not in FONT_PRESENTATION_ATTRIBUTES or value not in ("0", "1", "false", "true")
            for name, value in attributes.items()
        )
    ):
        raise EmbeddedFontError("Invalid embedded font presentationAttributes")
    try:
        root = ET.fromstring(bundle.font_list_xml)
    except ET.ParseError as exc:
        raise EmbeddedFontError(
            f"Embedded font list XML is malformed: {exc}"
        ) from exc
    relationship_ids = _font_relationship_ids(root)
    parts_by_id: dict[str, EmbeddedFontPart] = {}
    filenames: set[str] = set()
    for part in bundle.parts:
        if part.relationship_id in parts_by_id:
            raise EmbeddedFontError(
                f"Duplicate embedded font relationship: {part.relationship_id}"
            )
        path = PurePosixPath(part.filename)
        if (
            not part.filename
            or path.is_absolute()
            or len(path.parts) != 1
            or path.name != part.filename
            or path.suffix.lower() != ".fntdata"
        ):
            raise EmbeddedFontError(
                f"Embedded font payload filename must be one .fntdata basename: "
                f"{part.filename!r}"
            )
        if part.filename in filenames:
            raise EmbeddedFontError(
                f"Duplicate embedded font payload filename: {part.filename}"
            )
        if not part.payload:
            raise EmbeddedFontError(
                f"Embedded font payload is empty: {part.filename}"
            )
        filenames.add(part.filename)
        parts_by_id[part.relationship_id] = part
    if set(relationship_ids) != set(parts_by_id):
        missing = sorted(set(relationship_ids) - set(parts_by_id))
        extra = sorted(set(parts_by_id) - set(relationship_ids))
        raise EmbeddedFontError(
            "Embedded font relationship roster mismatch: "
            f"missing={missing}, extra={extra}"
        )
    return root


def capture_embedded_fonts(
    presentation_root: ET.Element,
    relationships: Mapping[str, Mapping[str, str]],
    read_part: Callable[[str], bytes],
) -> EmbeddedFontBundle | None:
    """Capture the exact font-list metadata and every referenced font part."""
    font_list = presentation_root.find(f"{{{PML_NS}}}embeddedFontLst")
    if font_list is None:
        return None
    font_list_xml = ET.tostring(font_list, encoding="utf-8")
    relationship_ids = _font_relationship_ids(font_list)
    parts: list[EmbeddedFontPart] = []
    for index, relationship_id in enumerate(relationship_ids, start=1):
        relationship = relationships.get(relationship_id)
        if relationship is None:
            raise EmbeddedFontError(
                f"Embedded font relationship is missing: {relationship_id}"
            )
        if relationship.get("type") != FONT_REL_TYPE or relationship.get("external"):
            raise EmbeddedFontError(
                f"Embedded font relationship is not an internal font part: "
                f"{relationship_id}"
            )
        target = relationship.get("target", "")
        target_path = PurePosixPath(target)
        if (
            target_path.is_absolute()
            or len(target_path.parts) != 3
            or target_path.parts[:2] != ("ppt", "fonts")
            or target_path.suffix.lower() != ".fntdata"
        ):
            raise EmbeddedFontError(
                f"Embedded font relationship has an unsafe target: {target!r}"
            )
        try:
            payload = read_part(target)
        except (KeyError, OSError) as exc:
            raise EmbeddedFontError(
                f"Cannot read embedded font part {target}: {exc}"
            ) from exc
        parts.append(EmbeddedFontPart(
            relationship_id=relationship_id,
            filename=f"font{index}.fntdata",
            payload=payload,
        ))
    bundle = EmbeddedFontBundle(
        font_list_xml=font_list_xml,
        parts=tuple(parts),
        presentation_attributes={
            name: presentation_root.attrib[name]
            for name in FONT_PRESENTATION_ATTRIBUTES
            if name in presentation_root.attrib
        },
    )
    _validate_bundle(bundle)
    return bundle


def embedded_font_typefaces(bundle: EmbeddedFontBundle) -> tuple[str, ...]:
    """Return the declared source typefaces in presentation order."""
    root = _validate_bundle(bundle)
    return tuple(
        descriptor.attrib["typeface"].strip()
        for descriptor in root.findall(
            f"{{{PML_NS}}}embeddedFont/{{{PML_NS}}}font"
        )
    )


def write_embedded_font_bundle(
    output_root: Path,
    bundle: EmbeddedFontBundle,
) -> tuple[dict[str, object], tuple[str, ...]]:
    """Write one converter-owned sidecar and return report metadata/paths."""
    _validate_bundle(bundle)
    bundle_dir = output_root.joinpath(*FONT_BUNDLE_DIR.parts)
    bundle_dir.mkdir(parents=True, exist_ok=True)
    part_entries: list[dict[str, str]] = []
    managed_paths: list[str] = []
    for part in bundle.parts:
        relative_path = (FONT_BUNDLE_DIR / part.filename).as_posix()
        (output_root / relative_path).write_bytes(part.payload)
        managed_paths.append(relative_path)
        part_entries.append({
            "relationshipId": part.relationship_id,
            "path": relative_path,
            "sha256": hashlib.sha256(part.payload).hexdigest(),
        })
    manifest = {
        "schemaVersion": 1,
        "fontListOoxml": {
            "encoding": "base64",
            "sha256": hashlib.sha256(bundle.font_list_xml).hexdigest(),
            "payload": base64.b64encode(bundle.font_list_xml).decode("ascii"),
        },
        "parts": part_entries,
    }
    if bundle.presentation_attributes is not None:
        manifest["presentationAttributes"] = dict(bundle.presentation_attributes)
    manifest_relative = FONT_MANIFEST_PATH.as_posix()
    (output_root / manifest_relative).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    managed_paths.append(manifest_relative)
    descriptor: dict[str, object] = {
        "manifest": manifest_relative,
        "partCount": len(bundle.parts),
        "typefaces": list(embedded_font_typefaces(bundle)),
    }
    return descriptor, tuple(managed_paths)


def _safe_workspace_path(project_root: Path, value: object) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise EmbeddedFontError("Embedded font sidecar path must be a string")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise EmbeddedFontError(
            f"Embedded font sidecar path escapes the project: {value!r}"
        )
    expected_prefix = FONT_BUNDLE_DIR.parts
    if path.parts[:len(expected_prefix)] != expected_prefix:
        raise EmbeddedFontError(
            f"Embedded font sidecar path must stay under {FONT_BUNDLE_DIR}: "
            f"{value!r}"
        )
    resolved_root = project_root.resolve()
    resolved = (project_root / Path(*path.parts)).resolve()
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise EmbeddedFontError(
            f"Embedded font sidecar path escapes the project: {value!r}"
        ) from exc
    if not resolved.is_file():
        raise EmbeddedFontError(
            f"Embedded font sidecar file is missing: {value}"
        )
    return resolved


def load_embedded_font_bundle(
    project_root: Path,
    descriptor: object,
) -> EmbeddedFontBundle | None:
    """Load and verify a font bundle referenced by conversion-report.json."""
    if descriptor is None:
        return None
    if not isinstance(descriptor, dict):
        raise EmbeddedFontError(
            "sourceDocument.embeddedFonts must be an object"
        )
    manifest_path = _safe_workspace_path(
        project_root,
        descriptor.get("manifest"),
    )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise EmbeddedFontError(
            f"Cannot read embedded font manifest {manifest_path}: {exc}"
        ) from exc
    if not isinstance(manifest, dict) or manifest.get("schemaVersion") != 1:
        raise EmbeddedFontError(
            "Embedded font manifest requires schemaVersion 1"
        )
    ooxml = manifest.get("fontListOoxml")
    if not isinstance(ooxml, dict) or ooxml.get("encoding") != "base64":
        raise EmbeddedFontError(
            "Embedded font manifest requires base64 fontListOoxml"
        )
    payload_value = ooxml.get("payload")
    digest = ooxml.get("sha256")
    if not isinstance(payload_value, str) or not isinstance(digest, str):
        raise EmbeddedFontError(
            "Embedded font fontListOoxml requires payload and sha256"
        )
    try:
        font_list_xml = base64.b64decode(payload_value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise EmbeddedFontError(
            "Embedded font fontListOoxml payload is invalid base64"
        ) from exc
    if hashlib.sha256(font_list_xml).hexdigest() != digest.lower():
        raise EmbeddedFontError(
            "Embedded font fontListOoxml checksum does not match"
        )
    raw_parts = manifest.get("parts")
    if not isinstance(raw_parts, list) or not raw_parts:
        raise EmbeddedFontError("Embedded font manifest has no parts")
    parts: list[EmbeddedFontPart] = []
    for entry in raw_parts:
        if not isinstance(entry, dict):
            raise EmbeddedFontError(
                "Embedded font manifest part entries must be objects"
            )
        relationship_id = entry.get("relationshipId")
        expected_digest = entry.get("sha256")
        if not isinstance(relationship_id, str) or not relationship_id:
            raise EmbeddedFontError(
                "Embedded font manifest part requires relationshipId"
            )
        if not isinstance(expected_digest, str):
            raise EmbeddedFontError(
                "Embedded font manifest part requires sha256"
            )
        part_path = _safe_workspace_path(project_root, entry.get("path"))
        payload = part_path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != expected_digest.lower():
            raise EmbeddedFontError(
                f"Embedded font payload checksum does not match: {part_path}"
            )
        parts.append(EmbeddedFontPart(
            relationship_id=relationship_id,
            filename=part_path.name,
            payload=payload,
        ))
    bundle = EmbeddedFontBundle(
        font_list_xml=font_list_xml,
        parts=tuple(parts),
        presentation_attributes=manifest.get("presentationAttributes"),
    )
    _validate_bundle(bundle)
    expected_count = descriptor.get("partCount")
    if expected_count is not None and expected_count != len(parts):
        raise EmbeddedFontError(
            "Embedded font report partCount does not match the manifest"
        )
    return bundle
